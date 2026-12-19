#!/usr/bin/env python3
"""Download every track that has no MP3 yet, including ones that failed for good before."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..core.backup import try_daily_backup
from ..launcher.config import DEFAULT_CONFIG_PATH, load_settings
from ..launcher.main import choose_playlists, open_library_or_explain, run_playlists


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playlist", action="append", default=[], help="Playlist name; can be repeated (default: all).")
    parser.add_argument("--config-path", default=DEFAULT_CONFIG_PATH, help="Path to downloader JSON config.")
    args = parser.parse_args()
    script_dir = Path(__file__).resolve().parents[2]

    db = open_library_or_explain()
    if db is None:
        return 1
    try:
        settings = load_settings(script_dir, args.config_path)
        playlists = choose_playlists(db, args.playlist)
        try_daily_backup(db)
        return run_playlists(script_dir, playlists, settings, retry_errors=True)
    except (OSError, RuntimeError) as exc:
        print(f"Could not start missing-track downloads: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
