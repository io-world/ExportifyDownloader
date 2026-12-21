"""Tidy up after jobs: old log files, and the empty folders downloads leave behind."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from .library_db import LibraryBusy, library_lock

# Only the logs the app and the downloader write. Anything else in run_logs is left alone.
LOG_PATTERNS = ("app_*.txt", "run_*.txt")
STAGING_FOLDER = "_downloading"


def clean_logs(run_logs: Path, days: int, now: dt.datetime | None = None) -> int:
    """Delete logs last changed more than `days` days ago. 0 days keeps them all. Returns how many went."""
    if days <= 0 or not run_logs.is_dir():
        return 0
    now = now or dt.datetime.now()
    # Never today's files, so the log of a job that's running is safe whatever `days` is.
    cutoff = min(now - dt.timedelta(days=days), now.replace(hour=0, minute=0, second=0, microsecond=0)).timestamp()
    deleted = 0
    for pattern in LOG_PATTERNS:
        for path in run_logs.glob(pattern):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    deleted += 1
            except OSError:
                pass  # open in an editor, or held by OneDrive; try again next time
    return deleted


def clean_staging(playlists_dir: Path) -> int:
    """Remove the empty folders downloads leave in playlists/_downloading. Returns how many went.

    Skipped (returns 0) while any download holds the library, since it may be about to use a folder.
    """
    staging = playlists_dir / STAGING_FOLDER
    if not staging.is_dir():
        return 0
    try:
        with library_lock(exclusive=True):
            removed = 0
            for folder in sorted(staging.iterdir()):
                if folder.is_dir():
                    try:
                        folder.rmdir()  # only succeeds when it's empty
                        removed += 1
                    except OSError:
                        pass
            try:
                staging.rmdir()
            except OSError:
                pass
            return removed
    except LibraryBusy:
        return 0
