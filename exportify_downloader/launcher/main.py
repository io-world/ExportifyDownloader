#!/usr/bin/env python3
"""Packaged launcher for playlist downloads."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.backup import try_daily_backup
from ..core.downloader import EXIT_STOPPED_EARLY
from ..core.library_db import LibraryDB, LibraryProblem, open_library
from .config import (
    DEFAULT_CONFIG_PATH,
    apply_default_cookies,
    build_parser,
    load_config,
    merged_settings,
    resolve_cookies_file,
    resolve_input_path,
    setup_ffmpeg,
)
from .runner import invoke_download

RESTORE_HINT = (
    "Open the app with start_app.bat to restore a backup. If you still have playlist CSV files from before the\n"
    "library database, run: python -m exportify_downloader.scripts.migrate_to_db --dry-run"
)


def choose_playlists(db: LibraryDB, names: List[str]) -> List[Any]:
    """The named playlists, or all of them when there are no names. Raises RuntimeError for an unknown name."""
    if not names:
        return list(db.playlists())
    chosen = {}
    for name in names:
        playlist = db.find_playlist(name)
        chosen[playlist["id"]] = playlist
    return list(chosen.values())


def open_library_or_explain() -> Optional[LibraryDB]:
    try:
        return open_library()
    except LibraryProblem as exc:
        print(f"{exc}\n{RESTORE_HINT}", file=sys.stderr)
        return None


def wanted_names(playlist_args: Optional[List[str]], use_all: bool, settings: Dict[str, Any]) -> List[str]:
    configured = str(settings.get("Playlist") or "").strip()
    return playlist_args or ([configured] if configured and not use_all else [])


def run_playlists(
    script_dir: Path, playlists: List[Any], settings: Dict[str, Any], retry_errors: bool = False
) -> int:
    if not playlists:
        print("There are no playlists in the library yet. Add one in the app (start_app.bat).")
        return 0

    succeeded = 0
    failed = 0
    stopped_early = False
    for index, playlist in enumerate(playlists, start=1):
        code = invoke_download(script_dir, playlist, settings, index, len(playlists), retry_errors)
        if len(playlists) == 1:
            return code
        if code == 0:
            succeeded += 1
        elif code == EXIT_STOPPED_EARLY:
            stopped_early = True
            print("Stopping batch: YouTube rate limit or network failure. Rerun later to continue.")
            break
        else:
            failed += 1

    print("")
    print("Batch complete")
    print(f"  playlists: {succeeded + failed + (1 if stopped_early else 0)}/{len(playlists)}")
    print(f"  succeeded: {succeeded}")
    print(f"  failed:    {failed}")
    if stopped_early:
        print("  stopped:   early (rate limit / network)")
        return EXIT_STOPPED_EARLY

    return 1 if failed > 0 else 0


def main() -> int:
    args = build_parser().parse_args()

    script_dir = Path(__file__).resolve().parents[2]
    config_path = resolve_input_path(script_dir, args.config_path or DEFAULT_CONFIG_PATH)

    try:
        settings = merged_settings(args, load_config(config_path))
        apply_default_cookies(settings, script_dir)
        resolve_cookies_file(script_dir, settings)
        if settings["DownloadEnabled"]:
            setup_ffmpeg(script_dir, settings)
        db = open_library_or_explain()
        if db is None:
            return 1
        playlists = choose_playlists(db, wanted_names(args.playlist, args.all, settings))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    try_daily_backup(db)
    return run_playlists(script_dir, playlists, settings, args.retry_errors)


if __name__ == "__main__":
    raise SystemExit(main())
