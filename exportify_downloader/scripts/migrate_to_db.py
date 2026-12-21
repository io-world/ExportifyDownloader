#!/usr/bin/env python3
"""Move playlists from source/`_work.csv` files into the library database (a one-time step).

The new database is built to one side and compared with the CSV files row by row. Only if
everything matches is it put in place, and then the CSV files are moved to an archive folder.
Audio files are never touched. With --dry-run the same checks run and nothing is kept.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.backup import make_backup
from ..core.csv_work_state import (
    ID_COLUMN,
    IN_PLAYLIST_COLUMN,
    ROW_KEY_COLUMN,
    STATUS_DOWNLOADED,
    STATUS_RESOLVED,
    derive_row_keys,
    ensure_row_ids,
    ensure_row_keys,
    read_csv,
    replace_with_retry,
)
from ..core.file_scan import scan_files
from ..core.library_db import (
    DATABASE,
    OWN_COLUMNS,
    PROJECT_ROOT,
    LibraryBusy,
    LibraryDB,
    library_lock,
    playlist_label,
    track_key,
)
from ..core.utils import utc_now
from ..launcher.config import DEFAULT_CONFIG_PATH, load_config, resolve_input_path, save_config, upgrade_config

SONG_COLUMNS = ["youtube_url", "selected_title", "selected_duration_s", "duration_delta_s"]

Row = Dict[str, str]


@dataclass
class OldPlaylist:
    name: str
    folder: str
    directory: Path
    columns: List[str]
    rows: List[Row]
    source: Optional[Path]
    files: List[Path]


def is_work_csv(path: Path) -> bool:
    return path.stem.lower().endswith("_work")


def read_playlists(playlists_dir: Path) -> List[OldPlaylist]:
    found = []
    for path in sorted(playlists_dir.rglob("*.csv"), key=lambda p: [part.lower() for part in p.parts]):
        relative = path.relative_to(playlists_dir)
        if any(part.startswith("_") for part in relative.parts[:-1]):
            continue
        source: Optional[Path] = None
        work: Optional[Path] = path
        if is_work_csv(path):
            if path.with_name(path.stem[:-5] + path.suffix).exists():
                continue  # handled together with its source
        else:
            source = path
            work = path.with_name(f"{path.stem}_work{path.suffix}")
            work = work if work.exists() else None

        columns, rows = read_csv(work) if work else ([], [])
        ensure_row_keys(rows)
        if source:
            source_columns, source_rows = read_csv(source)
            if "Track Name" not in source_columns:
                print(f"Not a playlist, left alone: {relative}")
                continue
            derive_row_keys(source_rows)
            listed = {row[ROW_KEY_COLUMN] for row in source_rows}
            known = {row[ROW_KEY_COLUMN] for row in rows}
            for row in rows:
                row[IN_PLAYLIST_COLUMN] = "" if row[ROW_KEY_COLUMN] in listed else "no"
            rows += [row for row in source_rows if row[ROW_KEY_COLUMN] not in known]
            columns += [column for column in source_columns if column not in columns]
        ensure_row_ids(rows)
        for row in rows:
            for column in (*columns, *OWN_COLUMNS):
                row[column] = row.get(column) or ""

        # A column with no name is left over from an old hand edit; keep it only if it holds something.
        details = [c for c in columns if c not in OWN_COLUMNS and (c or any(row[c] for row in rows))]
        stem = path.stem[:-5] if is_work_csv(path) else path.stem
        folder = relative.parent.as_posix()
        found.append(
            OldPlaylist(
                name=stem,
                folder="" if folder == "." else folder,
                directory=path.parent / stem,
                columns=details,
                rows=rows,
                source=source,
                files=[p for p in (source, work) if p],
            )
        )
    return found


def choose_song(rows: List[Tuple[str, Row]], db: LibraryDB) -> Row:
    """One set of song details from every playlist the song is in."""

    def rank(item: Tuple[str, Row]) -> Tuple[bool, bool, bool, str]:
        row = item[1]
        downloaded = row["download_status"] == STATUS_DOWNLOADED
        has_file = downloaded and bool(row["output_file"]) and db.full_path(row["output_file"]).is_file()
        return (bool(row["youtube_url"]), has_file, downloaded, row["attempted_at"])

    best = max(rows, key=rank)[1]
    song = {column: best[column] for column in SONG_COLUMNS}
    if any(row["download_status"] == STATUS_DOWNLOADED for _, row in rows):
        song["status"], song["error_message"] = (STATUS_RESOLVED if best["youtube_url"] else ""), ""
    else:
        song["status"], song["error_message"] = best["download_status"], best["error_message"]
    return song


def build(db: LibraryDB, playlists: List[OldPlaylist]) -> Tuple[Dict[str, Row], List[str]]:
    """Fill an empty database. Returns the chosen song details and notes for the report."""
    notes = []
    by_song: Dict[str, List[Tuple[str, Row]]] = defaultdict(list)
    for playlist in playlists:
        for row in playlist.rows:
            by_song[track_key(row[ROW_KEY_COLUMN])].append((playlist.name, row))
    songs = {key: choose_song(rows, db) for key, rows in by_song.items()}

    with db.write() as con:
        for playlist in playlists:
            directory = playlist.directory
            if not directory.is_dir():
                parents = Counter(
                    db.full_path(row["output_file"]).parent
                    for row in playlist.rows
                    if row["download_status"] == STATUS_DOWNLOADED and db.full_path(row["output_file"]).is_file()
                )
                if parents:
                    directory = parents.most_common(1)[0][0]
                    note = f"{playlist.name}: MP3s are in {db.stored_path(directory)}, so new ones will go there too"
                    # Show it in the folder its MP3s are in, not the one its CSV was in.
                    group = db.folder_of(directory)
                    taken = any(p is not playlist and (p.folder, p.name) == (group, playlist.name) for p in playlists)
                    if group is not None and group != playlist.folder and not taken:
                        playlist.folder = group
                        note += f", and it's in the {group or 'top'} folder"
                    notes.append(note)
            stored = db.stored_path(directory)
            playlist_id = db.add_playlist(con, playlist.name, playlist.folder, stored, playlist.columns)
            for position, row in enumerate(playlist.rows, start=1):
                song = songs[track_key(row[ROW_KEY_COLUMN])]
                track_id = db.add_track(con, row)
                con.execute(
                    """UPDATE tracks SET status = %s, youtube_url = %s, selected_title = %s, selected_duration_s = %s,
                       duration_delta_s = %s, error_message = %s WHERE id = %s""",
                    (song["status"], *(song[column] for column in SONG_COLUMNS), song["error_message"], track_id),
                )
                file_id = db.add_file(con, row["output_file"], row["artwork_status"]) if row["output_file"] else None
                con.execute(
                    """INSERT INTO playlist_tracks (playlist_id, track_id, row_key, row_id, position, in_playlist,
                       details, downloaded, file_id, attempted_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        playlist_id,
                        track_id,
                        row[ROW_KEY_COLUMN],
                        int(row[ID_COLUMN]),
                        position,
                        int(row[IN_PLAYLIST_COLUMN] != "no"),
                        json.dumps({column: row[column] for column in playlist.columns}, ensure_ascii=False),
                        int(row["download_status"] == STATUS_DOWNLOADED),
                        file_id,
                        row["attempted_at"],
                    ),
                )
            if playlist.source:
                con.execute(
                    "INSERT INTO imports (playlist_id, filename, imported_at, content) VALUES (%s, %s, %s, %s)",
                    (playlist_id, playlist.source.name, utc_now(), playlist.source.read_bytes()),
                )
    return songs, notes


def compare(db: LibraryDB, playlists: List[OldPlaylist]) -> Tuple[List[str], List[str]]:
    """Compare the database with the CSV rows. Returns (expected differences, problems)."""
    shared = Counter(key for p in playlists for key in {track_key(r[ROW_KEY_COLUMN]) for r in p.rows})
    repeated = Counter(track_key(r[ROW_KEY_COLUMN]) for p in playlists for r in p.rows)
    expected: List[str] = []
    problems: List[str] = []
    stored = {(p["folder"], p["name"]): p["id"] for p in db.playlists()}
    if len(stored) != len(playlists):
        problems.append(f"{len(playlists)} playlists in the CSV files, {len(stored)} in the database")
    for playlist in playlists:
        _, rows = db.export_rows(stored[(playlist.folder, playlist.name)])
        if len(rows) != len(playlist.rows):
            problems.append(f"{playlist.name}: {len(playlist.rows)} rows in the CSV, {len(rows)} in the database")
            continue
        for old, new in zip(playlist.rows, rows):
            label = f"{playlist.name} / {old.get('Artist Name(s)', '')} - {old.get('Track Name', '')}"
            changes = []
            for column in (*playlist.columns, *OWN_COLUMNS):
                before, after = old[column], new[column]
                if column == "output_file" and before and after:
                    before, after = db.stored_path(before).casefold(), db.stored_path(after).casefold()
                if before != after:
                    changes.append((column, before, after))
            if not changes:
                continue
            text = label + "".join(f"\n      {c}: {b or '(empty)'}  ->  {a or '(empty)'}" for c, b, a in changes)
            key = track_key(old[ROW_KEY_COLUMN])
            song_only = all(c in {*SONG_COLUMNS, "download_status", "error_message"} for c, _, _ in changes)
            (expected if song_only and max(shared[key], repeated[key]) > 1 else problems).append(text)
    return expected, problems


def audio_fingerprint(playlists_dir: Path) -> Dict[str, Tuple[int, int]]:
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in playlists_dir.rglob("*.mp3")}


def main() -> int:
    parser = argparse.ArgumentParser(description="Move playlists from CSV files into the library database.")
    parser.add_argument("--dry-run", action="store_true", help="Check everything and report, without changing anything.")
    parser.add_argument("--config-path", default=DEFAULT_CONFIG_PATH)
    args = parser.parse_args()

    root = PROJECT_ROOT
    playlists_dir = root / "playlists"
    live = LibraryDB(root)
    try:
        live.server.create_cluster()
        if DATABASE in live.server.databases():
            print("There is already a library database, so this step was already done.", file=sys.stderr)
            return 1
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    playlists = read_playlists(playlists_dir)
    if not playlists:
        print(f"No playlist CSV files found in {playlists_dir}", file=sys.stderr)
        return 1
    before = audio_fingerprint(playlists_dir)

    with live.server.scratch() as building:
        db = LibraryDB(root, building, live.server)
        db.create_tables()
        _, notes = build(db, playlists)
        expected, problems = compare(db, playlists)
        with db.read() as con:
            songs = con.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()["n"]
            files = con.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]

        entries = [row for p in playlists for row in p.rows]
        statuses = Counter(row["download_status"] or "new" for row in entries)
        gone = [
            row["output_file"]
            for row in entries
            if row["download_status"] == STATUS_DOWNLOADED and not db.full_path(row["output_file"]).is_file()
        ]
        print(f"Playlists: {len(playlists)}   Entries: {len(entries)}   Songs: {songs}   Known MP3s: {files}")
        print("In the CSV files: " + ", ".join(f"{count} {name}" for name, count in statuses.most_common()))
        for note in notes:
            print(f"Note: {note}")
        for path in gone:
            print(f"Note: marked downloaded but the file is missing: {path}")
        print(f"\nSongs listed in several places with different details, now made the same ({len(expected)} rows):")
        for text in expected:
            print(f"  - {text}")
        if problems:
            print(f"\nPROBLEMS ({len(problems)}). Nothing was changed.", file=sys.stderr)
            for text in problems:
                print(f"  - {text}", file=sys.stderr)
            return 1
        print("\nEvery other value in the database matches the CSV files.")
        if args.dry_run:
            print("Dry run: nothing was changed.")
            return 0

        try:
            with library_lock(exclusive=True):
                db.close()
                live.server.rename(building, DATABASE)
        except LibraryBusy as exc:
            print(str(exc), file=sys.stderr)
            return 1

    backup = make_backup(live, "after-move")
    config_path = resolve_input_path(root, args.config_path)
    upgrade_config(config_path)
    _use_full_name(live, config_path)

    archive = playlists_dir / f"_csv_archive_{dt.datetime.now():%Y%m%d_%H%M%S}"
    left = []
    for path in (path for p in playlists for path in p.files):
        target = archive / path.relative_to(playlists_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            replace_with_retry(path, target)
        except OSError as exc:
            left.append(f"{path}: {exc}")
    review = scan_files(live, playlists_dir).to_review
    unchanged = audio_fingerprint(playlists_dir) == before
    print(f"\nDatabase:     {live.server.cluster}\nFirst backup: {backup}\nCSV archive:  {archive}")
    print("MP3 files:    unchanged" if unchanged else "WARNING: MP3 files changed while this ran")
    if review:
        print(f"{review} MP3s may belong to songs without one. Decide about them in the app, under Needs attention.")
    for item in left:
        print(f"Could not archive (no longer used, safe to move yourself): {item}")
    return 0


def _use_full_name(db: LibraryDB, config_path: Path) -> None:
    """Write run.bat's playlist as "folder/name", the way the app's settings list it."""
    config = load_config(config_path)
    if not config.get("Playlist"):
        return
    try:
        config["Playlist"] = playlist_label(db.find_playlist(config["Playlist"]))
    except RuntimeError as exc:
        print(f"Note: check the playlist in the settings for run.bat. {exc}")
        return
    save_config(config_path, config)


if __name__ == "__main__":
    raise SystemExit(main())
