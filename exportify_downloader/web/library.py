"""Read playlists and tracks for the web app, and apply single-track fixes."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from ..core.csv_work_state import (
    IN_PLAYLIST_COLUMN,
    ROW_KEY_COLUMN,
    STATUS_DOWNLOADED,
    STATUS_ERROR,
    STATUS_RESOLVED,
    STATUS_RETRY,
    STATUS_UNRESOLVED,
    derive_row_keys,
    ensure_row_keys,
    is_removed,
    playlist_stem,
    prepare_work_csv,
    read_csv,
    work_csv_path_for,
    write_csv,
)
from ..core.utils import utc_now
from ..core.yt_dlp_interface import AUDIO_EXTENSIONS

STATUS_NEW = "new"
STATUS_MISSING = "missing"  # marked downloaded, but the file is gone
ATTENTION_STATUSES = {STATUS_UNRESOLVED, STATUS_ERROR, STATUS_RETRY, STATUS_MISSING}
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}

Row = Dict[str, str]


class LibraryError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def text(row: Row, column: str) -> str:
    # Exportify escapes commas inside names as "\,".
    return (row.get(column) or "").replace("\\,", ",").strip()


def to_int(value: Optional[str]) -> Optional[int]:
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def youtube_video_id(url: str) -> Optional[str]:
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    if host == "youtu.be":
        video_id = parsed.path.strip("/")
    elif host in YOUTUBE_HOSTS:
        if parsed.path.startswith("/shorts/"):
            video_id = parsed.path.split("/")[2]
        else:
            video_id = parse_qs(parsed.query).get("v", [""])[0]
    else:
        return None
    return video_id if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) else None


def row_status(row: Row) -> str:
    status = (row.get("download_status") or "").strip().lower()
    if status == STATUS_DOWNLOADED:
        output = (row.get("output_file") or "").strip()
        return STATUS_DOWNLOADED if output and Path(output).is_file() else STATUS_MISSING
    return status or STATUS_NEW


def track_json(row: Row) -> Dict[str, Any]:
    duration_ms = to_int(row.get("Track Duration (ms)"))
    return {
        "key": row[ROW_KEY_COLUMN],
        "title": text(row, "Track Name"),
        "artist": text(row, "Artist Name(s)"),
        "album": text(row, "Album Name"),
        "image": text(row, "Album Image URL"),
        "durationSeconds": round(duration_ms / 1000) if duration_ms is not None else None,
        "addedAt": text(row, "Added At"),
        "status": row_status(row),
        "removed": is_removed(row),
        "youtubeUrl": text(row, "youtube_url"),
        "matchTitle": text(row, "selected_title"),
        "error": text(row, "error_message"),
    }


class Library:
    def __init__(self, playlists_dir: Path, audio_roots: List[Path]) -> None:
        self.playlists_dir = playlists_dir.resolve()
        self.audio_roots = [root.resolve() for root in audio_roots]
        self._cache: Dict[Path, Tuple[Tuple[int, int], List[Row]]] = {}

    def csv_files(self) -> Dict[str, Path]:
        """Playlist id -> source CSV, or the work CSV when it has no source."""
        found: Dict[str, Path] = {}
        for path in sorted(self.playlists_dir.rglob("*.csv"), key=lambda p: [part.lower() for part in p.parts]):
            relative = path.relative_to(self.playlists_dir)
            if any(part.startswith("_") for part in relative.parts[:-1]):
                continue
            is_work = path.stem.lower().endswith("_work")
            if is_work and path.with_name(playlist_stem(path) + path.suffix).exists():
                continue
            name = relative.with_name(playlist_stem(path)).as_posix().lower()
            found[hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]] = path
        return found

    def csv_path(self, playlist_id: str) -> Path:
        path = self.csv_files().get(playlist_id)
        if path is None:
            raise LibraryError(404, "Playlist not found.")
        return path

    def _read(self, path: Path) -> List[Row]:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._cache.get(path)
        if cached is None or cached[0] != stamp:
            cached = (stamp, read_csv(path)[1])
            self._cache[path] = cached
        return [dict(row) for row in cached[1]]

    def rows(self, path: Path) -> List[Row]:
        """Work rows plus any source rows a download run hasn't synced yet."""
        rows = self._read(path)
        if path.stem.lower().endswith("_work"):
            ensure_row_keys(rows)
            return rows
        derive_row_keys(rows)
        work_path = work_csv_path_for(path)
        if not work_path.exists():
            return rows
        work_rows = self._read(work_path)
        ensure_row_keys(work_rows)
        known = {row[ROW_KEY_COLUMN] for row in work_rows}
        in_source = {row[ROW_KEY_COLUMN] for row in rows}
        for row in work_rows:
            row[IN_PLAYLIST_COLUMN] = "" if row[ROW_KEY_COLUMN] in in_source else "no"
        return work_rows + [row for row in rows if row[ROW_KEY_COLUMN] not in known]

    def _summary(self, playlist_id: str, path: Path, tracks: List[Dict[str, Any]]) -> Dict[str, Any]:
        removed = sum(track["removed"] for track in tracks)
        tracks = [track for track in tracks if not track["removed"]]
        counts: Dict[str, int] = {}
        for track in tracks:
            counts[track["status"]] = counts.get(track["status"], 0) + 1
        folder = path.parent.relative_to(self.playlists_dir).as_posix()
        return {
            "id": playlist_id,
            "name": playlist_stem(path).replace("_", " ").strip(),
            "folder": "" if folder == "." else folder,
            "total": len(tracks),
            "removed": removed,
            "counts": counts,
            "attention": sum(counts.get(status, 0) for status in ATTENTION_STATUSES),
            "covers": list(dict.fromkeys(t["image"] for t in tracks if t["image"]))[:4],
        }

    def _load_all(self) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
        loaded = []
        for playlist_id, path in self.csv_files().items():
            try:
                rows = self.rows(path)
            except (OSError, RuntimeError, UnicodeDecodeError) as exc:
                print(f"Skipping {path}: {exc}", flush=True)
                continue
            if rows and "Track Name" not in rows[0]:
                continue  # some other CSV, not a playlist
            tracks = [track_json(row) for row in rows]
            loaded.append((self._summary(playlist_id, path, tracks), tracks))
        return loaded

    def playlists(self) -> List[Dict[str, Any]]:
        return [summary for summary, _ in self._load_all()]

    def playlist(self, playlist_id: str) -> Dict[str, Any]:
        path = self.csv_path(playlist_id)
        tracks = [track_json(row) for row in self.rows(path)]
        return {**self._summary(playlist_id, path, tracks), "tracks": tracks}

    def attention(self) -> List[Dict[str, Any]]:
        groups = []
        for summary, tracks in self._load_all():
            needing = [t for t in tracks if t["status"] in ATTENTION_STATUSES and not t["removed"]]
            if needing:
                groups.append({**summary, "tracks": needing})
        return groups

    def audio_file(self, playlist_id: str, row_key: str) -> Path:
        for row in self.rows(self.csv_path(playlist_id)):
            if row[ROW_KEY_COLUMN] != row_key:
                continue
            output = (row.get("output_file") or "").strip()
            if not output:
                break
            path = Path(output).resolve()
            inside = any(path.is_relative_to(root) for root in self.audio_roots)
            if inside and path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file():
                return path
            break
        raise LibraryError(404, "Audio file not found.")

    def update_track(
        self, playlist_id: str, row_key: str, url: Optional[str], title: str, duration: Optional[int]
    ) -> Dict[str, Any]:
        """Save a chosen link (url given), or clear the row so it is searched again (url None)."""
        video_id = None
        if url is not None:
            video_id = youtube_video_id(url)
            if video_id is None:
                raise LibraryError(400, "That isn't a link to a YouTube or YouTube Music track.")

        path = self.csv_path(playlist_id)
        work_path = path if path.stem.lower().endswith("_work") else prepare_work_csv(path)
        fieldnames, rows = read_csv(work_path)
        ensure_row_keys(rows)
        row = next((r for r in rows if r[ROW_KEY_COLUMN] == row_key), None)
        if row is None:
            raise LibraryError(404, "Track not found.")
        if row_status(row) == STATUS_DOWNLOADED:
            raise LibraryError(409, "This track is already downloaded.")

        row.update(
            download_status="",
            youtube_url="",
            selected_title="",
            selected_duration_s="",
            duration_delta_s="",
            output_file="",
            attempted_at=utc_now(),
            error_message="",
        )
        if video_id:
            row["download_status"] = STATUS_RESOLVED
            row["youtube_url"] = f"https://www.youtube.com/watch?v={video_id}"
            row["selected_title"] = title
            if duration is not None:
                row["selected_duration_s"] = str(duration)
                expected_ms = to_int(row.get("Track Duration (ms)"))
                if expected_ms is not None:
                    row["duration_delta_s"] = str(abs(duration - round(expected_ms / 1000)))
        write_csv(work_path, fieldnames, rows)
        return track_json(row)
