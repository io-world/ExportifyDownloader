"""Local web app server. Start it with start_app.bat or `python -m exportify_downloader.web.app`."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import socket
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Literal, Optional
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.backup import backup_dir, list_backups, make_backup, restore_backup, try_daily_backup
from ..core.env_file import load_env_file
from ..core.exportify_files import import_file, list_files, playlist_folder, root_folder, try_write_copies
from ..core.file_scan import scan_files
from ..core.housekeeping import clean_logs, clean_staging
from ..core.library_db import (
    LibraryBusy,
    LibraryDB,
    LibraryProblem,
    MoveRefused,
    library_lock,
    new_library,
)
from ..core.utils import parse_rate_limit, shorten_error_message
from ..launcher.config import (
    apply_default_cookies,
    load_config,
    resolve_cookies_file,
    save_config,
    settings_from_config,
    ydl_kwargs_from_settings,
)
from .importer import MAX_UPLOAD_BYTES, Importer
from .jobs import JobManager, JobsBusy
from .library import Library, LibraryError, display_name
from .paths import BrowseBusy, browse, describe_cookies, describe_ffmpeg, start_folder
from .schedules import ScheduleStore, Scheduler
from .search import search_tracks
from .versions import UpdateBusy, Versions

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
BUSY_MESSAGE = "A download or match job is running. Stop it or wait for it to finish first."


class TrackUpdate(BaseModel):
    action: Literal["link", "retry"]
    url: str = ""
    title: str = ""
    duration: Optional[int] = Field(default=None, ge=0)


class JobRequest(BaseModel):
    kind: Literal["download", "find", "retry_failed", "match", "match_ai", "tags"]
    playlistIds: List[str] = Field(min_length=1)
    limit: int = Field(default=0, ge=0)


class CompareRequest(BaseModel):
    id: str
    playlistId: Optional[str] = None


class ImportItem(BaseModel):
    id: str
    playlistId: Optional[str] = None
    name: str = ""
    folder: str = ""


class MoveRequest(BaseModel):
    folder: str = ""


class OpenFolderRequest(BaseModel):
    playlistId: Optional[str] = None


class RenameFolderRequest(BaseModel):
    name: str
    newName: str


class ApplyRequest(BaseModel):
    items: List[ImportItem] = Field(min_length=1)


class ReviewRequest(BaseModel):
    action: Literal["use", "ignore"]


class RestoreRequest(BaseModel):
    name: str


class BrowseRequest(BaseModel):
    setting: Literal["CookiesFile", "FfmpegPath"]
    value: str = ""


class PathsRequest(BaseModel):
    CookiesFile: str = ""
    CookiesFromBrowser: str = ""
    FfmpegPath: str = ""


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # No Playlist setting: every job names its playlist itself.
    DurationTolerance: int = Field(ge=0, le=120)
    SearchResults: int = Field(ge=1, le=50)
    ForceRedownload: bool
    Limit: int = Field(ge=0)
    SleepRequests: float = Field(ge=0, le=600)
    LimitRate: str
    ThrottledRate: str
    SleepInterval: float = Field(ge=0, le=3600)
    MaxSleepInterval: float = Field(ge=0, le=3600)
    IdOrder: Literal["default", "priority", "ascending", "descending"]
    CookiesFromBrowser: str
    CookiesFile: str
    FfmpegPath: str
    KeepLogsDays: int = Field(default=30, ge=0, le=3650)


def settings_problem(settings: Dict[str, Any]) -> str:
    try:
        parse_rate_limit(settings["LimitRate"].strip(), "download speed limit")
        parse_rate_limit(settings["ThrottledRate"].strip(), "slow-download threshold")
        resolve_cookies_file(ROOT, settings)
    except (RuntimeError, ValueError) as exc:
        return str(exc)
    if settings["MaxSleepInterval"] < settings["SleepInterval"]:
        return "The longest pause must be at least as long as the shortest pause."
    return ""


def create_app(config_path: Path, port: int, dev: bool = False) -> FastAPI:
    load_env_file(ROOT / ".env")
    db = LibraryDB(ROOT)
    library = Library(db, [ROOT])
    jobs = JobManager(ROOT, config_path, ROOT / "run_logs")
    importer = Importer(library)
    search_lock = threading.Lock()

    def write_copies_quietly() -> None:
        try:
            problem = try_write_copies(db)
        except Exception as exc:  # no library yet, or a damaged one: the restore screen deals with that
            problem = f"Copies of the Exportify files weren't checked ({exc})."
        if problem:
            print(problem, flush=True)

    def clean_up() -> Dict[str, int]:
        """Delete old logs, and the empty folders downloads leave (only while nothing is downloading)."""
        try:
            days = int(current_settings().get("KeepLogsDays") or 0)
        except (HTTPException, TypeError, ValueError):
            days = 0  # can't read the settings, so keep everything
        logs = clean_logs(ROOT / "run_logs", days)
        folders = 0 if jobs.busy else clean_staging(library.playlists_dir)
        return {"logs": logs, "folders": folders}

    def quiet_clean_up() -> None:
        result = clean_up()
        if result["logs"] or result["folders"]:
            print(f"Cleanup: deleted {result['logs']} old logs and {result['folders']} empty folders.", flush=True)

    scheduler = Scheduler(
        ScheduleStore(ROOT / "schedules.json"),
        playlists=lambda: [(str(p["id"]), display_name(p)) for p in db.playlists()],
        add_job=lambda kind, playlist_id, name, scheduled: jobs.add(kind, playlist_id, name, scheduled=scheduled),
        housekeeping=quiet_clean_up,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Fill in any missing copies in playlists/_exportify, in the background so the app opens at once.
        threading.Thread(target=write_copies_quietly, daemon=True).start()
        scheduler.start()
        yield
        scheduler.stop()
        jobs.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{host}" for host in hosts}
    if dev:
        origins |= {"http://localhost:5173", "http://127.0.0.1:5173"}

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Any:
        """Keep other websites open in the browser from driving this server."""
        origin = request.headers.get("origin")
        cross_site = request.headers.get("sec-fetch-site") == "cross-site" and request.url.path.startswith("/api/")
        if request.headers.get("host") not in hosts or (origin and origin not in origins) or cross_site:
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(LibraryError)
    async def library_error(_: Request, exc: LibraryError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    @app.exception_handler(JobsBusy)
    async def jobs_busy(_: Request, __: JobsBusy) -> JSONResponse:
        return JSONResponse({"detail": BUSY_MESSAGE}, status_code=409)

    @app.exception_handler(LibraryProblem)
    async def library_problem(_: Request, exc: LibraryProblem) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "library": exc.kind}, status_code=503)

    @app.exception_handler(LibraryBusy)
    async def library_busy(_: Request, exc: LibraryBusy) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def current_settings() -> Dict[str, Any]:
        try:
            return settings_from_config(load_config(config_path))
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc

    @app.get("/api/playlists")
    def playlists() -> List[Dict[str, Any]]:
        return library.playlists()

    @app.get("/api/playlists/{playlist_id}")
    def playlist(playlist_id: str) -> Dict[str, Any]:
        return library.playlist(playlist_id)

    @app.patch("/api/playlists/{playlist_id}/tracks/{row_key}")
    def update_track(playlist_id: str, row_key: str, body: TrackUpdate) -> Dict[str, Any]:
        url = body.url if body.action == "link" else None
        return library.update_track(playlist_id, row_key, url, body.title, body.duration)

    @app.get("/api/audio/{playlist_id}/{row_key}")
    def audio(playlist_id: str, row_key: str) -> FileResponse:
        return FileResponse(library.audio_file(playlist_id, row_key))

    @app.get("/api/attention")
    def attention() -> List[Dict[str, Any]]:
        return library.attention()

    @app.get("/api/review")
    def reviews() -> List[Dict[str, Any]]:
        return library.reviews()

    @app.post("/api/review/{file_id}")
    def review(file_id: int, body: ReviewRequest) -> Dict[str, bool]:
        library.review(file_id, use=body.action == "use")
        return {"ok": True}

    @app.get("/api/review/{file_id}/audio")
    def review_audio(file_id: int) -> FileResponse:
        return FileResponse(library.review_audio(file_id))

    @app.get("/api/library")
    def library_status() -> Dict[str, Any]:
        """Whether the library can be used, and what it can be restored from."""
        state, message = "ok", ""
        try:
            db.check()
        except LibraryProblem as exc:
            state, message = exc.kind, str(exc)
        return {
            "state": state,
            "message": message,
            "backups": list_backups(backup_dir(ROOT)),
        }

    @app.post("/api/housekeeping/clean")
    def clean_now() -> Dict[str, int]:
        return clean_up()

    def ffmpeg_folder() -> str:
        try:
            return describe_ffmpeg(ROOT, str(current_settings().get("FfmpegPath") or ""))["path"]
        except HTTPException:
            return ""

    versions = Versions(ROOT, ffmpeg_folder, jobs)

    @app.get("/api/versions")
    def list_versions(refresh: bool = False) -> Dict[str, Any]:
        return versions.describe(refresh)

    @app.post("/api/versions/yt-dlp")
    def update_yt_dlp() -> Dict[str, Any]:
        try:
            return versions.update_yt_dlp()
        except UpdateBusy as exc:
            raise HTTPException(409, "yt-dlp is already updating.") from exc

    @app.get("/api/schedules")
    def list_schedules() -> List[Dict[str, Any]]:
        try:
            return scheduler.describe()
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc

    @app.post("/api/schedules")
    def create_schedule(body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return scheduler.create(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/schedules/{schedule_id}")
    def update_schedule(schedule_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return scheduler.update(schedule_id, body)
        except KeyError as exc:
            raise HTTPException(404, "This schedule isn't there any more.") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/schedules/{schedule_id}")
    def delete_schedule(schedule_id: str) -> Dict[str, bool]:
        if not scheduler.store.delete(schedule_id):
            raise HTTPException(404, "This schedule isn't there any more.")
        return {"ok": True}

    @app.post("/api/schedules/{schedule_id}/run")
    def run_schedule(schedule_id: str) -> Dict[str, Any]:
        """Run now: queue its jobs straight away. Its timetable doesn't change."""
        schedule = scheduler.store.get(schedule_id)
        if schedule is None:
            raise HTTPException(404, "This schedule isn't there any more.")
        return scheduler.run(schedule, dt.datetime.now(), manual=True)

    @app.post("/api/library/backup")
    def back_up() -> Dict[str, str]:
        db.check()
        try:
            return {"name": make_backup(db, "manual").name}
        except OSError as exc:
            raise HTTPException(500, f"The backup couldn't be saved: {exc}") from exc

    @app.post("/api/library/restore")
    def restore(body: RestoreRequest) -> Dict[str, bool]:
        with jobs.idle():
            try:
                restore_backup(db, body.name)
            except (LibraryProblem, LibraryBusy):
                raise
            except (OSError, RuntimeError) as exc:
                raise HTTPException(500, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/library/new")
    def start_new_library() -> Dict[str, bool]:
        """Only ever on request, and only when there is no library at all."""
        try:
            new_library(ROOT)
        except LibraryProblem:
            raise
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/library/scan")
    def scan() -> Dict[str, Any]:
        with jobs.idle(), library_lock():
            make_backup(db, "before-scan")
            return scan_files(db, library.playlists_dir).as_json()

    def change_folders(backup_reason: str, change: Any) -> Any:
        """Run a move or rename with no download running anywhere, after a backup."""
        with jobs.idle(), library_lock(exclusive=True):
            make_backup(db, backup_reason)
            try:
                result = change()
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except MoveRefused as exc:
                raise HTTPException(409, str(exc)) from exc
        write_copies_quietly()  # in case a copy couldn't follow its playlist
        return result

    @app.post("/api/playlists/{playlist_id}/move")
    def move_playlist(playlist_id: str, body: MoveRequest) -> Dict[str, Any]:
        playlist = library.find(playlist_id)
        moved = change_folders("before-move", lambda: db.move_playlist(playlist["id"], body.folder))
        return {"id": str(moved["id"]), "folder": moved["folder"]}

    @app.post("/api/folders/rename")
    def rename_folder(body: RenameFolderRequest) -> Dict[str, Any]:
        count = change_folders("before-rename", lambda: db.rename_folder(body.name, body.newName))
        return {"playlists": count}

    @app.get("/api/exportify")
    def exportify_files() -> List[Dict[str, Any]]:
        return list_files(db)

    @app.get("/api/exportify/{import_id}")
    def exportify_file(import_id: int) -> Response:
        record = import_file(db, import_id)
        if record is None:
            raise HTTPException(404, "This file isn't in the library.")
        name = Path(record["filename"]).name
        ascii_name = name.encode("ascii", "replace").decode().replace('"', "_")
        headers = {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"}
        return Response(bytes(record["content"]), media_type="text/csv", headers=headers)

    @app.post("/api/exportify/open")
    def open_exportify_folder(body: OpenFolderRequest) -> Dict[str, bool]:
        """Show the folder in Explorer. The server only answers this PC."""
        write_copies_quietly()
        folder = playlist_folder(db, library.find(body.playlistId)) if body.playlistId else root_folder(db)
        while not folder.is_dir() and folder != db.playlists_dir:
            folder = folder.parent
        try:
            os.startfile(folder)  # type: ignore[attr-defined]  # Windows only, like the rest of this app
        except (OSError, AttributeError) as exc:
            raise HTTPException(500, f"The folder couldn't be opened ({exc}).") from exc
        return {"ok": True}

    @app.get("/api/library/export")
    def export() -> Response:
        headers = {"Content-Disposition": f'attachment; filename="playlists_{dt.date.today():%Y%m%d}.zip"'}
        return Response(library.export_zip(), media_type="application/zip", headers=headers)

    @app.post("/api/import/files")
    async def read_import(name: str, request: Request) -> List[Dict[str, Any]]:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "This file is too large.")
        return await run_in_threadpool(importer.read, name, bytes(data))

    @app.post("/api/import/compare")
    def compare_import(body: CompareRequest) -> Dict[str, Any]:
        return importer.preview(body.id, body.playlistId)

    @app.post("/api/import/apply")
    def apply_import(body: ApplyRequest) -> List[Dict[str, Any]]:
        with jobs.idle():
            return importer.apply([item.model_dump() for item in body.items])

    @app.get("/api/search")
    def search(q: str) -> List[Dict[str, Any]]:
        if not q.strip():
            raise HTTPException(400, "Type something to search for.")
        if jobs.busy:
            raise JobsBusy()
        settings = current_settings()
        apply_default_cookies(settings, ROOT)
        try:
            with search_lock:  # yt-dlp rewrites the cookies file, so one search at a time
                return search_tracks(q, ydl_kwargs_from_settings(ROOT, settings))
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(502, shorten_error_message(str(exc))) from exc

    @app.post("/api/jobs", status_code=202)
    def start_jobs(body: JobRequest) -> Dict[str, bool]:
        playlists = [library.find(pid) for pid in body.playlistIds]
        for found in playlists:
            jobs.add(body.kind, str(found["id"]), display_name(found), body.limit)
        return {"ok": True}

    @app.post("/api/jobs/stop", status_code=202)
    def stop_jobs() -> Dict[str, bool]:
        jobs.stop()
        return {"ok": True}

    @app.get("/api/jobs/events")
    async def job_events(request: Request) -> StreamingResponse:
        async def stream() -> AsyncIterator[str]:
            version, last_line, quiet = -1, 0, 0
            while not await request.is_disconnected():
                if jobs.version != version:
                    first = version == -1
                    version = jobs.version
                    data = {**jobs.snapshot(last_line), "reset": first}
                    if data["lines"]:
                        last_line = data["lines"][-1]["n"]
                    quiet = 0
                    yield f"data: {json.dumps(data)}\n\n"
                else:
                    quiet += 1
                    if quiet % 30 == 0:
                        yield ": still here\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    def settings_response(settings: Dict[str, Any]) -> Dict[str, Any]:
        key_set = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
        # Not settings any more: jobs name their playlist, and Find matches replaced "Download the audio".
        shown = {k: v for k, v in settings.items() if k not in {"Playlist", "DownloadEnabled"}}
        return {"settings": shown, "aiKeySet": key_set}

    @app.post("/api/settings/browse")
    async def browse_path(body: BrowseRequest) -> Dict[str, Optional[str]]:
        """Open a Windows dialog on this PC to choose a file or folder. The server only answers this PC."""
        kind = "file" if body.setting == "CookiesFile" else "folder"
        title = "Choose your YouTube cookies file" if kind == "file" else "Choose the folder that has ffmpeg.exe"
        try:
            chosen = await run_in_threadpool(browse, kind, title, start_folder(ROOT, body.value))
        except BrowseBusy as exc:
            raise HTTPException(409, str(exc)) from exc
        except (RuntimeError, OSError) as exc:
            raise HTTPException(500, str(exc)) from exc
        return {"path": chosen}

    @app.post("/api/settings/paths")
    def setting_paths(body: PathsRequest) -> Dict[str, Any]:
        """The full path each file or folder setting points at, for the values being edited."""
        return {
            "CookiesFile": describe_cookies(ROOT, body.CookiesFile, body.CookiesFromBrowser),
            "FfmpegPath": describe_ffmpeg(ROOT, body.FfmpegPath),
        }

    @app.get("/api/settings")
    def get_settings() -> Dict[str, Any]:
        return settings_response(current_settings())

    @app.put("/api/settings")
    def put_settings(body: Settings) -> Dict[str, Any]:
        settings = body.model_dump()
        problem = settings_problem(settings)
        if problem:
            raise HTTPException(400, problem)
        try:
            merged = {**load_config(config_path), **settings}
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc
        save_config(config_path, {k: v for k, v in merged.items() if k not in {"CsvPath", "CsvFolder", "Playlist", "DownloadEnabled"}})
        return settings_response(settings)

    @app.get("/{path:path}")
    def front_end(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        target = (DIST / path).resolve()
        if path and target.is_relative_to(DIST) and target.is_file():
            return FileResponse(target)
        index = DIST / "index.html"
        if not index.is_file():
            raise HTTPException(503, "The front end isn't built yet. Run start_app.bat.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the playlist downloader web app on this PC.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config-path", type=Path, default=ROOT / "downloader.config.json")
    parser.add_argument("--no-browser", action="store_true", help="Don't open the browser.")
    parser.add_argument("--dev", action="store_true", help="Also accept the Vite dev server (npm run dev).")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    if port_in_use(args.port):
        print(f"Port {args.port} is already in use. If the app is already running, open {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 1

    db = LibraryDB(ROOT)
    try:
        db.check()
        try_daily_backup(db)
    except LibraryProblem as exc:
        print(f"{exc}\nThe app will offer to restore a backup.", flush=True)

    app = create_app(args.config_path.resolve(), args.port, args.dev)
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    print(f"Playlist downloader is running at {url}\nClose this window to stop it.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", timeout_graceful_shutdown=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
