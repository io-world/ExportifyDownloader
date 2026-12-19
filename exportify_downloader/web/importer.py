"""Add or update playlists from Exportify CSV files and "Export All" zips."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import shutil
import threading
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..core.csv_work_state import (
    ROW_KEY_COLUMN,
    derive_row_keys,
    is_removed,
    playlist_stem,
    prepare_work_csv,
    replace_with_retry,
    work_csv_path_for,
)
from ..core.downloader import REQUIRED_COLUMNS
from .library import Library, LibraryError, Row, text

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
    rows: List[Row]
    from_zip: bool

    @property
    def keys(self) -> Set[str]:
        return {row[ROW_KEY_COLUMN] for row in self.rows}


def parse_csv(data: bytes) -> List[Row]:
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
    return rows


def without_copy_number(stem: str) -> str:
    """Browsers save a repeated download as "name (1).csv"."""
    return re.sub(r"\s+\(\d+\)$", "", stem)


def normalise(stem: str) -> str:
    return re.sub(r"[\s_]+", "_", stem.strip()).casefold()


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
    def __init__(self, library: Library, backup_root: Path) -> None:
        self.library = library
        self.backup_root = backup_root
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
            held = HeldFile(stem, data, parse_csv(data), from_zip)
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

    def _members(self, path: Path) -> Dict[str, Row]:
        """The playlist's songs now, without the ones already removed from it."""
        return {row[ROW_KEY_COLUMN]: row for row in self.library.rows(path) if not is_removed(row)}

    def _match(self, held: HeldFile) -> Optional[str]:
        files = self.library.csv_files()
        for wanted in (normalise(held.stem), normalise(without_copy_number(held.stem))):
            named = [pid for pid, path in files.items() if normalise(playlist_stem(path)) == wanted]
            if len(named) == 1:
                return named[0]
            if named:
                files = {pid: files[pid] for pid in named}
                break

        # Renamed on Spotify, or the same name in two folders: go by the songs.
        # Both sides must mostly agree, or a small playlist would match any big one containing it.
        best: Optional[str] = None
        best_shared = 0
        for pid, path in files.items():
            try:
                members = set(self._members(path))
            except (OSError, RuntimeError, UnicodeDecodeError):
                continue
            shared = len(members & held.keys)
            if shared > best_shared and shared * 2 >= max(len(members), len(held.keys)):
                best, best_shared = pid, shared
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
        members = self._members(self.library.csv_path(playlist_id))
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
        """Apply each item on its own: one that fails is put back and doesn't stop the others."""
        targets = [item["playlistId"] for item in items if item["playlistId"]]
        if len(targets) != len(set(targets)):
            raise LibraryError(400, "Two files are set to update the same playlist. Untick one of them.")
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_dir = self.backup_root / f"csv_backup_{stamp}"
        results = []
        for item in items:
            label = item["name"]
            try:
                held = self._get(item["id"])
                if item["playlistId"]:
                    current = self.library.csv_path(item["playlistId"])
                    source = current.with_name(playlist_stem(current) + current.suffix)
                else:
                    source = self._new_source_path(item["folder"], item["name"])
                label = playlist_stem(source).replace("_", " ")
                preview = self.preview(item["id"], item["playlistId"])
                self._write(source, held.data, backup_dir)
                playlist_id = next(pid for pid, path in self.library.csv_files().items() if path == source)
            except (LibraryError, OSError, RuntimeError) as exc:
                results.append({"id": item["id"], "name": label, "ok": False, "error": str(exc)})
                continue
            with self._lock:
                self._held.pop(item["id"], None)
            results.append(
                {
                    "id": item["id"],
                    "name": label,
                    "ok": True,
                    "playlistId": playlist_id,
                    "isNew": not item["playlistId"],
                    "added": len(preview["added"]),
                    "removed": len(preview["removed"]),
                }
            )
        return results

    def _new_source_path(self, folder: str, name: str) -> Path:
        root = self.library.playlists_dir
        parent = root
        if folder.strip():
            folder_name = clean_name(folder, "folder")
            if folder_name.startswith("_"):
                raise LibraryError(400, "Folder names can't start with an underscore; the app ignores those folders.")
            parent = root / folder_name
        stem = re.sub(r"\s+", "_", clean_name(name, "playlist"))
        if stem.lower().endswith("_work"):
            raise LibraryError(400, "Playlist names can't end with 'work'; the app uses that for its own files.")
        source = parent / f"{stem}.csv"
        if not source.resolve().is_relative_to(root):
            raise LibraryError(400, "That folder is outside the playlists folder.")
        if source.exists() or work_csv_path_for(source).exists():
            raise LibraryError(409, "A playlist with this name already exists in that folder.")
        return source

    def _write(self, source: Path, data: bytes, backup_dir: Path) -> None:
        work = work_csv_path_for(source)
        before = {path: path.read_bytes() if path.exists() else None for path in (source, work)}
        for path, content in before.items():
            if content is not None:
                target = backup_dir / path.relative_to(self.library.playlists_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            self._replace(source, data)
            prepare_work_csv(source)
        except Exception:
            for path, content in before.items():
                if content is None:
                    path.unlink(missing_ok=True)
                elif path.read_bytes() != content:
                    self._replace(path, content)
            raise

    @staticmethod
    def _replace(path: Path, data: bytes) -> None:
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_bytes(data)
        replace_with_retry(temp_path, path)
