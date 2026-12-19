"""Library backups: make, check, list, clean up and restore.

Backups go in the project's `backups` folder, so OneDrive keeps a copy of them. They are ordinary
`pg_dump` files, which any PostgreSQL of the same or a newer version can read.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import psycopg

from .csv_work_state import replace_with_retry
from .library_db import DATABASE, PROJECT_ROOT, LibraryDB, library_lock
from .postgres import LibraryProblem

DAILY = "daily"
KEEP_DAILY = 30
KEEP_OTHER = 20
NAME_PATTERN = re.compile(r"library_(\d{8}_\d{6})_([a-z-]+)(?:_\d+)?\.dump")


def backup_dir(root: Path = PROJECT_ROOT) -> Path:
    return root / "backups"


def list_backups(folder: Path) -> List[Dict[str, Any]]:
    """Newest first."""
    found = []
    for path in folder.glob("library_*.dump") if folder.is_dir() else ():
        match = NAME_PATTERN.fullmatch(path.name)
        if match:
            try:
                made = dt.datetime.strptime(match.group(1), "%Y%m%d_%H%M%S")
                size = path.stat().st_size
            except (ValueError, OSError):
                continue
            found.append({"name": path.name, "madeAt": made.isoformat(), "reason": match.group(2), "size": size})
    return sorted(found, key=lambda item: (item["madeAt"], item["name"]), reverse=True)


def _check_copy(db: LibraryDB, name: str) -> None:
    copy = LibraryDB(db.root, name, db.server)
    try:
        copy.check()
    finally:
        copy.close()


def make_backup(db: LibraryDB, reason: str) -> Path:
    """Back up the library, and prove the backup works by restoring it into a temporary database."""
    folder = backup_dir(db.root)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"library_{dt.datetime.now():%Y%m%d_%H%M%S}_{reason}"
    target = folder / f"{name}.dump"
    number = 2
    while target.exists():
        target = folder / f"{name}_{number}.dump"
        number += 1

    db.check()
    # Build and check it outside OneDrive, so only finished files are synced.
    with tempfile.TemporaryDirectory(prefix="exportify_") as temp:
        built = Path(temp) / target.name
        db.server.dump(db.database, built)
        with db.server.scratch() as scratch:
            db.server.load(built, scratch)
            _check_copy(db, scratch)
        partial = target.with_suffix(".part")
        shutil.copyfile(built, partial)
        replace_with_retry(partial, target)
    _clean_up(folder)
    return target


def daily_backup(db: LibraryDB) -> Optional[Path]:
    """Today's backup, if there isn't one yet."""
    today = dt.date.today().isoformat()
    if any(b["reason"] == DAILY and b["madeAt"].startswith(today) for b in list_backups(backup_dir(db.root))):
        return None
    return make_backup(db, DAILY)


def try_daily_backup(db: LibraryDB) -> None:
    """A full disk or a locked folder shouldn't stop a download, but it should be said."""
    try:
        daily_backup(db)
    except (OSError, psycopg.Error, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"Warning: today's library backup could not be made: {exc}", flush=True)


def _clean_up(folder: Path) -> None:
    backups = list_backups(folder)
    daily = [b for b in backups if b["reason"] == DAILY]
    other = [b for b in backups if b["reason"] != DAILY]
    for old in daily[KEEP_DAILY:] + other[KEEP_OTHER:]:
        try:
            (folder / old["name"]).unlink()
        except OSError:
            pass  # in use or still syncing; the next backup tries again


def restore_backup(db: LibraryDB, name: str) -> None:
    """Replace the library with a backup. The current library is kept, whatever state it's in."""
    source = backup_dir(db.root) / name
    if not NAME_PATTERN.fullmatch(name) or not source.is_file():
        raise RuntimeError("That backup no longer exists.")
    with library_lock(exclusive=True), tempfile.TemporaryDirectory(prefix="exportify_") as temp:
        # Work on a copy: making the backup below could clean up the original.
        fresh = Path(temp) / name
        shutil.copyfile(source, fresh)
        try:
            db.server.run("pg_restore", "--list", str(fresh))
        except LibraryProblem:
            raise
        except RuntimeError as exc:
            raise RuntimeError("That backup can't be used. The file is damaged.") from exc

        state = "ok"
        try:
            db.check()
        except LibraryProblem as exc:
            state = exc.kind
        if state == "ok":
            make_backup(db, "before-restore")
        db.close()
        if state == "damaged":
            _set_aside(db)
        db.server.create_cluster()

        replaced = None
        with db.server.scratch() as scratch:
            try:
                db.server.load(fresh, scratch)
                _check_copy(db, scratch)
            except LibraryProblem as exc:
                raise RuntimeError(f"That backup can't be used. {exc}") from exc
            if DATABASE in db.server.databases():
                replaced = f"replaced_{dt.datetime.now():%Y%m%d_%H%M%S}"
                db.server.rename(DATABASE, replaced)
            try:
                db.server.rename(scratch, DATABASE)
            except psycopg.Error:
                if replaced:
                    db.server.rename(replaced, DATABASE)
                raise
        if replaced:
            db.server.drop(replaced)


def _set_aside(db: LibraryDB) -> None:
    """Keep a damaged library instead of deleting it: just the database if possible, else the whole server."""
    try:
        if DATABASE in db.server.databases():
            db.server.rename(DATABASE, f"damaged_{dt.datetime.now():%Y%m%d_%H%M%S}")
    except (LibraryProblem, psycopg.Error):
        db.server.set_aside()
