#!/usr/bin/env python3
"""Find MP3s that were moved or renamed and reconnect them to the library."""

from __future__ import annotations

import argparse
import sys

from ..core.backup import make_backup
from ..core.file_scan import review_list, scan_files
from ..core.library_db import LibraryBusy, library_lock
from ..launcher.main import open_library_or_explain


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    db = open_library_or_explain()
    if db is None:
        return 1
    try:
        with library_lock():
            make_backup(db, "before-scan")
            result = scan_files(db, db.root / "playlists")
    except (LibraryBusy, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Reconnected:   {result.reconnected}")
    print(f"Still missing: {result.still_missing}")
    print(f"To review:     {result.to_review}")
    for item in review_list(db):
        print(f"  - {item['path']}  (could be for {item['playlist']})")
    print(f"Not connected to any song that needs a file: {len(result.unknown)}")
    for path in result.unknown:
        print(f"  - {path}")
    if result.to_review:
        print('Decide about these in the app, under "Needs attention".')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
