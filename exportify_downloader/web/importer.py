"""Add or update playlists from Exportify CSV files and "Export All" zips.

An import changes which songs are in a playlist. It never changes a song's link, status or MP3.
"""

from __future__ import annotations

import csv
import io
import re
import threading
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

import psycopg

from ..core.backup import make_backup
from ..core.csv_work_state import ROW_KEY_COLUMN, derive_row_keys, is_removed
from ..core.library_db import OWN_COLUMNS, normalise_name
from .library import Library, LibraryError, Row, display_name, text

REQUIRED_COLUMNS = ["Track Name", "Artist Name(s)", "Track Duration (ms)"]
MAX_UPLOAD_BYTES = 50_000_000
MAX_CSV_BYTES = 20_000_000
MAX_ZIP_FILES = 500
MAX_ZIP_BYTES = 100_000_000
MAX_HELD_FILES = 1000
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}


class ImportProblem(Exception):
    """The file can't be imported; the message is shown to the user."""


@dataclass
class HeldFile:
    stem: str
    data: bytes
    columns: List[str]
    rows: List[Row]
    from_zip: bool

    @property
    def keys(self) -> Set[str]:
        return {row[ROW_KEY_COLUMN] for row in self.rows}


def parse_csv(data: bytes) -> Tuple[List[str], List[Row]]:
    """The Exportify columns and the rows, with each song's key filled in."""
    if len(data) > MAX_CSV_BYTES:
        raise ImportProblem("This file is too large to be a playlist.")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
        fieldnames = reader.fieldnames or []
        rows = [dict(row) for row in reader]
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ImportProblem("This file can't be read as a CSV.") from exc
    missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
    if missing:
        raise ImportProblem(f"This isn't an Exportify playlist. Missing columns: {', '.join(missing)}.")
    if any(None in row for row in rows):
        raise ImportProblem("Some lines have more values than there are columns. Try exporting it again.")
    if not rows:
        raise ImportProblem("This playlist has no songs.")
    derive_row_keys(rows)
    return [column for column in fieldnames if column and column not in OWN_COLUMNS], rows


def without_copy_number(stem: str) -> str:
    """Browsers save a repeated download as "name (1).csv"."""
    return re.sub(r"\s+\(\d+\)$", "", stem)


def clean_name(value: str, what: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", value).strip(" .")[:100].strip(" .")
    if not cleaned:
        raise LibraryError(400, f"Enter a name for the {what}.")
    if cleaned.split(".")[0].strip().casefold() in WINDOWS_RESERVED:
        raise LibraryError(400, f"Windows doesn't allow the name {cleaned}.")
    return cleaned


def song(row: Row) -> Dict[str, str]:
    return {"title": text(row, "Track Name"), "artist": text(row, "Artist Name(s)")}


class Importer:
    def __init__(self, library: Library) -> None:
        self.library = library
        self._held: "OrderedDict[str, HeldFile]" = OrderedDict()
        self._lock = threading.Lock()

    # ---------- reading and previewing ----------

    def read(self, filename: str, data: bytes) -> List[Dict[str, Any]]:
        """Previews for every playlist in an uploaded file. Nothing on disk changes."""
        name = filename.replace("\\", "/").split("/")[-1]
        if name.lower().endswith(".zip"):
            return self._read_zip(name, data)
        if not name.lower().endswith(".csv"):
            return [self._problem(name, "Choose an Exportify .csv or .zip file.")]
        return [self._read_one(name, data, from_zip=False)]

    def _read_zip(self, name: str, data: bytes) -> List[Dict[str, Any]]:
        previews = []
        total = 0
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = [
                    entry
                    for entry in archive.infolist()
                    if entry.filename.lower().endswith(".csv") and not entry.filename.startswith("__MACOSX")
                ]
                if not entries:
                    return [self._problem(name, "There are no CSV files in this zip.")]
                if len(entries) > MAX_ZIP_FILES:
                    return [self._problem(name, f"This zip has more than {MAX_ZIP_FILES} files.")]
                for entry in entries:
                    with archive.open(entry) as handle:
                        # Read one byte past the limit rather than trusting the size the zip claims.
                        content = handle.read(MAX_CSV_BYTES + 1)
                    total += len(content)
                    if total > MAX_ZIP_BYTES:
                        previews.append(self._problem(name, "This zip is too large, so the rest was skipped."))
                        break
                    # Only the last part of the name is used, so an entry can't point at another folder.
                    entry_name = entry.filename.replace("\\", "/").split("/")[-1]
                    previews.append(self._read_one(entry_name, content, from_zip=True))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
            previews.append(self._problem(name, "This zip can't be opened. Try exporting it again."))
        return previews

    def _read_one(self, name: str, data: bytes, from_zip: bool) -> Dict[str, Any]:
        stem = name[: -len(".csv")]
        if stem.lower().endswith("_work"):
            return self._problem(name, "This is a tracking file made by the downloader, not an Exportify file.")
        try:
            held = HeldFile(stem, data, *parse_csv(data), from_zip)
        except ImportProblem as exc:
            return self._problem(name, str(exc))
        file_id = uuid.uuid4().hex
        with self._lock:
            self._held[file_id] = held
            while len(self._held) > MAX_HELD_FILES:
                self._held.popitem(last=False)
        return self.preview(file_id, self._match(held))

    @staticmethod
    def _problem(name: str, problem: str) -> Dict[str, Any]:
        return {"id": uuid.uuid4().hex, "file": name, "kind": "problem", "problem": problem}

    def _get(self, file_id: str) -> HeldFile:
        with self._lock:
            held = self._held.get(file_id)
        if held is None:
            raise LibraryError(410, "The app no longer has this file. Add it again.")
        return held

    def _members(self, playlist_id: int) -> Dict[str, Row]:
        """The playlist's songs now, without the ones already removed from it."""
        rows = self.library.db.load_rows(playlist_id)
        return {row[ROW_KEY_COLUMN]: row for row in rows if not is_removed(row)}

    def _match(self, held: HeldFile) -> Optional[str]:
        playlists = list(self.library.db.playlists())
        for wanted in (normalise_name(held.stem), normalise_name(without_copy_number(held.stem))):
            named = [p for p in playlists if normalise_name(p["name"]) == wanted]
            if len(named) == 1:
                return str(named[0]["id"])
            if named:
                playlists = named
                break

        # Renamed on Spotify, or the same name in two folders: go by the songs.
        # Both sides must mostly agree, or a small playlist would match any big one containing it.
        best: Optional[str] = None
        best_shared = 0
        for playlist in playlists:
            members = set(self._members(playlist["id"]))
            shared = len(members & held.keys)
            if shared > best_shared and shared * 2 >= max(len(members), len(held.keys)):
                best, best_shared = str(playlist["id"]), shared
        return best

    def preview(self, file_id: str, playlist_id: Optional[str]) -> Dict[str, Any]:
        held = self._get(file_id)
        base = {
            "id": file_id,
            "file": f"{held.stem}.csv",
            "fromZip": held.from_zip,
            "total": len(held.rows),
            "suggestedName": without_copy_number(held.stem).replace("_", " ").strip(),
            "playlistId": playlist_id,
        }
        if playlist_id is None:
            return {**base, "kind": "new", "added": [song(row) for row in held.rows], "removed": [], "mostRemoved": False}
        members = self._members(self.library.find(playlist_id)["id"])
        added = [song(row) for row in held.rows if row[ROW_KEY_COLUMN] not in members]
        removed = [song(row) for key, row in members.items() if key not in held.keys]
        return {
            **base,
            "kind": "update" if added or removed else "same",
            "added": added,
            "removed": removed,
            "mostRemoved": len(removed) * 2 > len(members),
        }

    # ---------- applying ----------

    def apply(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Apply each item on its own: one that fails changes nothing and doesn't stop the others."""
        targets = [item["playlistId"] for item in items if item["playlistId"]]
        if len(targets) != len(set(targets)):
            raise LibraryError(400, "Two files are set to update the same playlist. Untick one of them.")
        make_backup(self.library.db, "before-import")
        results = []
        for item in items:
            label = item["name"]
            try:
                held = self._get(item["id"])
                target: Dict[str, Any] = {}
                if item["playlistId"]:
                    playlist = self.library.find(item["playlistId"])
                    target["playlist_id"] = playlist["id"]
                    label = display_name(playlist)
                else:
                    target = self._new_playlist(item["folder"], item["name"])
                    label = target["name"].replace("_", " ")
                preview = self.preview(item["id"], item["playlistId"])
                playlist_id = self.library.db.import_playlist(
                    held.rows, held.columns, f"{held.stem}.csv", held.data, **target
                )
            except (LibraryError, psycopg.Error, OSError, RuntimeError) as exc:
                results.append({"id": item["id"], "name": label, "ok": False, "error": str(exc)})
                continue
            with self._lock:
                self._held.pop(item["id"], None)
            results.append(
                {
                    "id": item["id"],
                    "name": label,
                    "ok": True,
                    "playlistId": str(playlist_id),
                    "isNew": not item["playlistId"],
                    "added": len(preview["added"]),
                    "removed": len(preview["removed"]),
                }
            )
        return results

    def _new_playlist(self, folder: str, name: str) -> Dict[str, Any]:
        db = self.library.db
        folder_name = clean_name(folder, "folder") if folder.strip() else ""
        if folder_name.startswith("_"):
            raise LibraryError(400, "Folder names can't start with an underscore; the app ignores those folders.")
        stem = re.sub(r"\s+", "_", clean_name(name, "playlist"))
        wanted = (folder_name.casefold(), normalise_name(stem))
        if any((p["folder"].casefold(), normalise_name(p["name"])) == wanted for p in db.playlists()):
            raise LibraryError(409, "A playlist with this name already exists in that folder.")
        directory = db.stored_path(self.library.playlists_dir / folder_name / stem)
        return {"name": stem, "folder": folder_name, "directory": directory}
