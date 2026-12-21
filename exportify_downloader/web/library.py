"""Read playlists and tracks for the web app, and apply single-track fixes."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from ..core.csv_work_state import (
    ROW_KEY_COLUMN,
    STATUS_DOWNLOADED,
    STATUS_ERROR,
    STATUS_RESOLVED,
    STATUS_RETRY,
    STATUS_UNRESOLVED,
    is_removed,
)
from ..core.file_scan import review_list
from ..core.library_db import LibraryDB, RowChanged, playlist_label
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


def display_name(playlist: Any) -> str:
    return playlist["name"].replace("_", " ").strip()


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
    def __init__(self, db: LibraryDB, audio_roots: List[Path]) -> None:
        self.db = db
        self.playlists_dir = db.root / "playlists"
        self.audio_roots = [root.resolve() for root in audio_roots]

    def find(self, playlist_id: str) -> Any:
        playlist = self.db.playlist(int(playlist_id)) if playlist_id.isdigit() else None
        if playlist is None:
            raise LibraryError(404, "Playlist not found.")
        return playlist

    def _summary(self, playlist: Any, tracks: List[Dict[str, Any]], updated_at: Optional[str] = None) -> Dict[str, Any]:
        removed = sum(track["removed"] for track in tracks)
        tracks = [track for track in tracks if not track["removed"]]
        counts: Dict[str, int] = {}
        for track in tracks:
            counts[track["status"]] = counts.get(track["status"], 0) + 1
        return {
            "id": str(playlist["id"]),
            "name": display_name(playlist),
            "label": playlist_label(playlist),
            "folder": playlist["folder"],
            "total": len(tracks),
            "removed": removed,
            "updatedAt": updated_at,
            "counts": counts,
            "attention": sum(counts.get(status, 0) for status in ATTENTION_STATUSES),
            "covers": list(dict.fromkeys(t["image"] for t in tracks if t["image"]))[:4],
        }

    def _load_all(self) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
        loaded = []
        updated = self.db.last_imported()
        for playlist in self.db.playlists():
            tracks = [track_json(row) for row in self.db.load_rows(playlist["id"])]
            loaded.append((self._summary(playlist, tracks, updated.get(playlist["id"])), tracks))
        return loaded

    def playlists(self) -> List[Dict[str, Any]]:
        return [summary for summary, _ in self._load_all()]

    def playlist(self, playlist_id: str) -> Dict[str, Any]:
        playlist = self.find(playlist_id)
        tracks = [track_json(row) for row in self.db.load_rows(playlist["id"])]
        updated = self.db.last_imported().get(playlist["id"])
        return {**self._summary(playlist, tracks, updated), "tracks": tracks}

    def attention(self) -> List[Dict[str, Any]]:
        groups = []
        for summary, tracks in self._load_all():
            needing = [t for t in tracks if t["status"] in ATTENTION_STATUSES and not t["removed"]]
            if needing:
                groups.append({**summary, "tracks": needing})
        return groups

    def _playable(self, path: Path) -> Path:
        path = path.resolve()
        inside = any(path.is_relative_to(root) for root in self.audio_roots)
        if not inside or path.suffix.lower() not in AUDIO_EXTENSIONS or not path.is_file():
            raise LibraryError(404, "Audio file not found.")
        return path

    def audio_file(self, playlist_id: str, row_key: str) -> Path:
        row = self.db.find_row(self.find(playlist_id)["id"], row_key)
        if row is None or not row["output_file"]:
            raise LibraryError(404, "Audio file not found.")
        return self._playable(Path(row["output_file"]))

    def update_track(
        self, playlist_id: str, row_key: str, url: Optional[str], title: str, duration: Optional[int]
    ) -> Dict[str, Any]:
        """Save a chosen link (url given), or clear the song so it is searched again (url None)."""
        video_id = None
        if url is not None:
            video_id = youtube_video_id(url)
            if video_id is None:
                raise LibraryError(400, "That isn't a link to a YouTube or YouTube Music track.")

        row = self.db.find_row(self.find(playlist_id)["id"], row_key)
        if row is None:
            raise LibraryError(404, "Track not found.")
        if row_status(row) == STATUS_DOWNLOADED:
            raise LibraryError(409, "This track is already downloaded.")
        # The link belongs to the song, so changing it here would rewrite the other playlist's history.
        copies = self.db.copies(row)
        if copies:
            where = copies[0][1].replace("_", " ")
            raise LibraryError(
                409, f'This song is already downloaded in "{where}". Download this playlist and it will be copied.'
            )

        row.update(
            download_status="",
            youtube_url="",
            selected_title="",
            selected_duration_s="",
            duration_delta_s="",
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
        try:
            self.db.save_row(row)
        except RowChanged as exc:
            raise LibraryError(409, "A download just changed this track. Look at it again, then retry.") from exc
        return track_json(row)

    # ---------- files to review ----------

    def _review_item(self, file_id: int) -> Dict[str, Any]:
        item = next((item for item in review_list(self.db) if item["id"] == file_id), None)
        if item is None:
            raise LibraryError(404, "This file is no longer waiting for review.")
        return item

    def reviews(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": item["id"],
                "file": item["path"].name,
                "folder": self.db.stored_path(item["path"].parent),
                "playlistId": item["playlistId"],
                "playlist": item["playlist"],
                "title": text(item["details"], "Track Name"),
                "artist": text(item["details"], "Artist Name(s)"),
                "image": text(item["details"], "Album Image URL"),
            }
            for item in review_list(self.db)
        ]

    def review_audio(self, file_id: int) -> Path:
        return self._playable(self._review_item(file_id)["path"])

    def review(self, file_id: int, use: bool) -> None:
        item = self._review_item(file_id)
        if use:
            self.db.connect_file(item["entry"], item["path"])
        else:
            self.db.ignore_file(file_id)

    # ---------- export ----------

    def export_zip(self) -> bytes:
        """Every playlist as a CSV with its full history, in the old work file layout."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for playlist in self.db.playlists():
                columns, rows = self.db.export_rows(playlist["id"])
                out = io.StringIO(newline="")
                writer = csv.DictWriter(out, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
                archive.writestr(f"{playlist_label(playlist)}.csv", out.getvalue().encode("utf-8-sig"))
        return buffer.getvalue()
