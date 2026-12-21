"""A copy of every imported Exportify file in playlists/_exportify, laid out like the music folders.

The library keeps the real copy (the `imports` table); this folder lets you see and open the files.
It can always be rebuilt from the library, so writing it is best effort and never overwrites a file.
The underscore keeps the downloader and the file search from treating it as music.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .library_db import LibraryDB

FOLDER_NAME = "_exportify"


def root_folder(db: LibraryDB) -> Path:
    return db.playlists_dir / FOLDER_NAME


def playlist_folder(db: LibraryDB, playlist: Any) -> Path:
    """Where a playlist's copies go: the same place as its MP3s, under _exportify."""
    try:
        relative = db.output_dir(playlist).relative_to(db.playlists_dir)
    except ValueError:
        relative = None
    if relative is None or not relative.parts or relative.parts[0].startswith("_"):
        # MP3s kept outside playlists/: go by the folder and name shown in the app.
        relative = Path(playlist["folder"], playlist["name"]) if playlist["folder"] else Path(playlist["name"])
    return root_folder(db) / relative


def local_time(imported_at: str) -> dt.datetime:
    return dt.datetime.fromisoformat(imported_at).astimezone()


def copy_name(record: Any) -> str:
    """For example "2026-12-19 010318 dubstep_(wandy).csv", in this PC's time."""
    return f"{local_time(record['imported_at']):%Y-%m-%d %H%M%S} {Path(record['filename']).name}"


def write_copies(db: LibraryDB) -> int:
    """Write every imported file that isn't in the folder yet. Returns how many were written."""
    playlists = {p["id"]: p for p in db.playlists()}
    written = 0
    with db.read() as con:
        records = con.execute("SELECT id, playlist_id, filename, imported_at FROM imports ORDER BY id").fetchall()
        for record in records:
            playlist = playlists.get(record["playlist_id"])
            if playlist is None:
                continue
            target = playlist_folder(db, playlist) / copy_name(record)
            if target.exists():
                continue
            content = con.execute("SELECT content FROM imports WHERE id = %s", (record["id"],)).fetchone()["content"]
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".partial-")
            try:
                with os.fdopen(handle, "wb") as out:
                    out.write(bytes(content))
                if target.exists():  # appeared meanwhile: keep it
                    os.remove(temp)
                    continue
                os.replace(temp, target)
            except BaseException:
                if os.path.exists(temp):
                    os.remove(temp)
                raise
            written += 1
    return written


def try_write_copies(db: LibraryDB) -> Optional[str]:
    """write_copies, but a problem only comes back as a message: the library already has every file."""
    try:
        write_copies(db)
        return None
    except OSError as exc:
        return f"The copies in playlists\\{FOLDER_NAME} couldn't all be saved ({exc})."


def song_count(content: bytes) -> int:
    try:
        return sum(1 for _ in csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))
    except (UnicodeDecodeError, csv.Error):
        return 0


def list_files(db: LibraryDB) -> List[Dict[str, Any]]:
    """Every playlist with its imported files, newest first, in the order the app lists playlists."""
    with db.read() as con:
        records = con.execute(
            "SELECT id, playlist_id, filename, imported_at, content FROM imports ORDER BY imported_at DESC, id DESC"
        ).fetchall()
    by_playlist: Dict[int, List[Any]] = {}
    for record in records:
        by_playlist.setdefault(record["playlist_id"], []).append(record)
    result = []
    for playlist in db.playlists():
        folder = playlist_folder(db, playlist)
        files = [
            {
                "id": record["id"],
                "filename": Path(record["filename"]).name,
                "importedAt": record["imported_at"],
                "songs": song_count(bytes(record["content"])),
                "size": len(record["content"]),
                "path": db.stored_path(folder / copy_name(record)),
            }
            for record in by_playlist.get(playlist["id"], [])
        ]
        result.append(
            {
                "playlistId": str(playlist["id"]),
                "name": playlist["name"].replace("_", " ").strip(),
                "folder": playlist["folder"],
                "path": db.stored_path(folder),
                "files": files,
            }
        )
    return result


def import_file(db: LibraryDB, import_id: int) -> Optional[Any]:
    with db.read() as con:
        return con.execute("SELECT filename, content FROM imports WHERE id = %s", (import_id,)).fetchone()
