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

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.backup import backup_dir, list_backups, make_backup, restore_backup, try_daily_backup
from ..core.env_file import load_env_file
from ..core.file_scan import scan_files
from ..core.library_db import (
    LibraryBusy,
    LibraryDB,
    LibraryProblem,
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
from .search import search_tracks

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
BUSY_MESSAGE = "A download or match job is running. Stop it or wait for it to finish first."


class TrackUpdate(BaseModel):
    action: Literal["link", "retry"]
    url: str = ""
    title: str = ""
    duration: Optional[int] = Field(default=None, ge=0)


class JobRequest(BaseModel):
    kind: Literal["download", "match", "match_ai"]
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


class ApplyRequest(BaseModel):
    items: List[ImportItem] = Field(min_length=1)


class ReviewRequest(BaseModel):
    action: Literal["use", "ignore"]


class RestoreRequest(BaseModel):
    name: str


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    Playlist: str
    DurationTolerance: int = Field(ge=0, le=120)
    SearchResults: int = Field(ge=1, le=50)
    DownloadEnabled: bool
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

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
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
        old_csvs = 0
        if state == "missing":
            found = library.playlists_dir.rglob("*.csv")
            old_csvs = sum(not any(part.startswith("_") for part in p.relative_to(ROOT).parts) for p in found)
        return {
            "state": state,
            "message": message,
            "backups": list_backups(backup_dir(ROOT)),
            "oldCsvFiles": old_csvs,
        }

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
        return {"settings": settings, "aiKeySet": key_set}

    @app.get("/api/settings")
    def get_settings() -> Dict[str, Any]:
        return settings_response(current_settings())

    @app.put("/api/settings")
    def put_settings(body: Settings) -> Dict[str, Any]:
        settings = body.model_dump()
        problem = settings_problem(settings)
        if problem:
            raise HTTPException(400, problem)
        if settings["Playlist"].strip():
            try:
                db.find_playlist(settings["Playlist"])
            except LibraryProblem:
                raise
            except RuntimeError as exc:
                raise HTTPException(400, str(exc).split("\n")[0]) from exc
        try:
            merged = {**load_config(config_path), **settings}
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc
        save_config(config_path, {k: v for k, v in merged.items() if k not in {"CsvPath", "CsvFolder"}})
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
