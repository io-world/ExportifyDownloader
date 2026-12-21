"""Find MP3s that were moved or renamed, and MP3s the library doesn't know about.

A file is reconnected without asking only when the library says the song is downloaded, its
recorded location is empty, and exactly one file on disk fits. Everything else that fits a song
goes on the "Files to review" list. No audio file is ever moved or changed.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Counter as CounterType, Dict, List, Optional

from .library_db import LibraryDB, track_key
from .utils import first_artist, stable_base_name
from .yt_dlp_interface import AUDIO_EXTENSIONS

# Left behind when tagging or copying is interrupted.
LEFTOVER_MARKS = (".tagtmp", ".covertmp", ".copytmp")


@dataclass
class ScanResult:
    reconnected: int = 0
    still_missing: int = 0
    to_review: int = 0
    unknown: List[str] = field(default_factory=list)

    def as_json(self) -> Dict[str, Any]:
        return {
            "reconnected": self.reconnected,
            "stillMissing": self.still_missing,
            "toReview": self.to_review,
            "unknown": self.unknown,
        }


def audio_files(folder: Path) -> List[Path]:
    """Audio under folder, skipping leftovers and folders that start with an underscore."""
    found = []
    for path in folder.rglob("*"):
        if path.suffix.lower() not in AUDIO_EXTENSIONS or path.stem.lower().endswith(LEFTOVER_MARKS):
            continue
        if any(part.startswith("_") for part in path.relative_to(folder).parts[:-1]) or not path.is_file():
            continue
        found.append(path)
    return found


def song_key_in_file(path: Path) -> Optional[str]:
    """The song key the downloader wrote into the file's tags, if any."""
    from mutagen import File as open_audio

    try:
        tags = open_audio(path).tags
    except Exception:  # noqa: BLE001 - an unreadable file simply has no known song
        return None
    if tags is None:
        return None
    values: Dict[str, str] = {}
    for name, value in tags.items():
        # MP3: "TXXX:row_key". M4A: "----:com.apple.iTunes:row_key". Others: "row_key".
        short = str(name).rsplit(":", 1)[-1].lower()
        if short in {"row_key", "spotify_track_id"}:
            first = value[0] if isinstance(value, list) and value else value
            values[short] = first.decode("utf-8", "replace") if isinstance(first, bytes) else str(first)
    if values.get("row_key"):
        return track_key(values["row_key"])
    return f"sp:{values['spotify_track_id']}" if values.get("spotify_track_id") else None


def scan_files(db: LibraryDB, playlists_dir: Path) -> ScanResult:
    with db.read() as con:
        entries = con.execute(
            """SELECT e.id, e.playlist_id, e.downloaded, e.file_id, e.details, e.in_playlist, t.key, f.path
               FROM playlist_tracks e JOIN tracks t ON t.id = e.track_id LEFT JOIN files f ON f.id = e.file_id"""
        ).fetchall()
        playlists = con.execute("SELECT * FROM playlists").fetchall()
        ignored = {r["path"].casefold() for r in con.execute("SELECT path FROM files WHERE ignored = 1")}

    result = ScanResult()
    connected = {e["path"].casefold() for e in entries if e["downloaded"] and e["path"]}
    loose = [p for p in audio_files(playlists_dir) if db.stored_path(p).casefold() not in connected]
    keys = {path: song_key_in_file(path) for path in loose}
    home = {db.output_dir(p): p["id"] for p in playlists}

    # ---------- files that moved ----------
    # One missing file can serve several entries, so work through files rather than entries.
    missing: Dict[int, Any] = {}
    for entry in entries:
        if entry["downloaded"] and entry["path"] and not db.full_path(entry["path"]).is_file():
            missing.setdefault(entry["file_id"], entry)

    by_name = defaultdict(list)
    for path in loose:
        by_name[path.name.casefold()].append(path)
    # If a folder was renamed, most of its files turn up together in one other folder.
    moved_to: Dict[Path, CounterType[Path]] = defaultdict(Counter)
    for entry in missing.values():
        old = db.full_path(entry["path"])
        for path in by_name[old.name.casefold()]:
            moved_to[old.parent][path.parent] += 1

    def fits(entry: Any, path: Path) -> bool:
        if keys[path] is not None:
            return keys[path] == entry["key"]
        return path.name.casefold() == Path(entry["path"]).name.casefold()

    choices: Dict[int, Path] = {}
    for file_id, entry in missing.items():
        old = db.full_path(entry["path"])
        found = [path for path in loose if fits(entry, path)]
        if len(found) > 1 and moved_to[old.parent]:
            likely = moved_to[old.parent].most_common(1)[0][0]
            found = [path for path in found if path.parent == likely] or found
        if len(found) > 1:
            found = [path for path in found if path.name.casefold() == old.name.casefold()] or found
        # A lone copy in another playlist's own folder may belong to that playlist instead.
        if len(found) == 1 and home.get(found[0].parent, entry["playlist_id"]) == entry["playlist_id"]:
            choices[file_id] = found[0]
    claims = Counter(choices.values())
    choices = {file_id: path for file_id, path in choices.items() if claims[path] == 1}

    # ---------- files nothing points to ----------
    reconnected = set(choices.values())
    reviews: Dict[Path, int] = {}
    for path in loose:
        if path in reconnected or db.stored_path(path).casefold() in ignored:
            continue
        entry_id = _entry_for(path, keys[path], entries, missing, choices, home)
        if entry_id is not None:
            reviews[path] = entry_id
        else:
            result.unknown.append(db.stored_path(path))

    with db.write() as con:
        con.execute("UPDATE files SET review_entry_id = NULL")
        for file_id, path in choices.items():
            stored = db.stored_path(path)
            con.execute("DELETE FROM files WHERE lower(path) = lower(%s) AND id != %s", (stored, file_id))
            con.execute("UPDATE files SET path = %s, ignored = 0 WHERE id = %s", (stored, file_id))
        for path, entry_id in reviews.items():
            con.execute(
                """INSERT INTO files (path, review_entry_id) VALUES (%s, %s)
                   ON CONFLICT (lower(path)) DO UPDATE SET review_entry_id = excluded.review_entry_id""",
                (db.stored_path(path), entry_id),
            )
        _follow_moved_folders(db, con, playlists)

    result.reconnected = len(choices)
    result.still_missing = len(missing) - len(choices)
    result.to_review = len(reviews)
    return result


def _entry_for(
    path: Path, key: Optional[str], entries: List[Any], missing: Dict[int, Any], choices: Dict[int, Path], home: Dict[Path, int]
) -> Optional[int]:
    """The entry without a usable MP3 that this file could be for; its own folder's playlist first."""
    best: Optional[int] = None
    for entry in entries:
        has_file = entry["downloaded"] and (entry["file_id"] not in missing or entry["file_id"] in choices)
        if has_file or not entry["in_playlist"]:
            continue
        same_folder = home.get(path.parent) == entry["playlist_id"]
        if key is not None:
            match = key == entry["key"]
        else:
            # Without tags only the name is left, which is too weak a hint outside the playlist's own folder.
            details = json.loads(entry["details"])
            artists = details.get("Artist Name(s)", "").replace("\\,", ",")
            title = details.get("Track Name", "").replace("\\,", ",")
            names = {stable_base_name(artist, title).casefold() for artist in (first_artist(artists), artists)}
            match = same_folder and path.stem.casefold() in names
        if match and same_folder:
            return int(entry["id"])
        if match and best is None:
            best = int(entry["id"])
    return best


def _follow_moved_folders(db: LibraryDB, con: Any, playlists: List[Any]) -> None:
    """When a playlist's folder is gone and most of its MP3s are together elsewhere, use that folder."""
    for playlist in playlists:
        if db.output_dir(playlist).is_dir():
            continue
        folders: CounterType[Path] = Counter()
        total = 0
        for record in con.execute(
            """SELECT f.path FROM playlist_tracks e JOIN files f ON f.id = e.file_id
               WHERE e.playlist_id = %s AND e.downloaded = 1""",
            (playlist["id"],),
        ):
            total += 1
            path = db.full_path(record["path"])
            if path.is_file():
                folders[path.parent] += 1
        if folders:
            folder, count = folders.most_common(1)[0]
            if count * 2 > total:
                con.execute("UPDATE playlists SET directory = %s WHERE id = %s", (db.stored_path(folder), playlist["id"]))
                # Moved into another folder in Explorer: show it in that folder in the app too.
                group = db.folder_of(folder)
                taken = con.execute(
                    "SELECT 1 FROM playlists WHERE lower(folder) = lower(%s) AND lower(name) = lower(%s) AND id != %s",
                    (group, playlist["name"], playlist["id"]),
                ).fetchone()
                if group is not None and group != playlist["folder"] and not taken:
                    con.execute("UPDATE playlists SET folder = %s WHERE id = %s", (group, playlist["id"]))


def review_list(db: LibraryDB) -> List[Dict[str, Any]]:
    """Files waiting for a decision, leaving out any that were deleted or whose song has an MP3 by now."""
    with db.read() as con:
        records = con.execute(
            """SELECT f.id, f.path, e.id AS entry_id, e.row_key, e.details, e.downloaded, p.id AS playlist_id,
                      p.name, cur.path AS current
               FROM files f JOIN playlist_tracks e ON e.id = f.review_entry_id
               JOIN playlists p ON p.id = e.playlist_id LEFT JOIN files cur ON cur.id = e.file_id
               WHERE f.ignored = 0 AND NOT EXISTS
                   (SELECT 1 FROM playlist_tracks u WHERE u.file_id = f.id AND u.downloaded = 1)
               ORDER BY p.folder, p.name, f.path"""
        ).fetchall()
    found = []
    for record in records:
        path = db.full_path(record["path"])
        has_file = record["downloaded"] and record["current"] and db.full_path(record["current"]).is_file()
        if path.is_file() and not has_file:
            found.append(
                {
                    "id": record["id"],
                    "entry": record["entry_id"],
                    "path": path,
                    "playlistId": str(record["playlist_id"]),
                    "playlist": record["name"].replace("_", " ").strip(),
                    "details": json.loads(record["details"]),
                }
            )
    return found
