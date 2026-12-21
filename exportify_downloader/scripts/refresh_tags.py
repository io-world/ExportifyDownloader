#!/usr/bin/env python3
"""Refresh the tags and cover art of MP3s that are already downloaded, without downloading anything.

The app runs this as its Refresh tags job, one playlist at a time.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict

from ..core.csv_work_state import STATUS_DOWNLOADED
from ..core.library_db import LibraryBusy, LibraryDB, LibraryProblem, RowChanged, library_lock
from ..core.metadata import (
    build_audio_metadata,
    embed_audio_metadata,
    embed_cover_art,
    embed_cover_art_from_url,
    has_embedded_art,
    metadata_row_id,
)
from ..core.utils import shorten_error_message
from ..core.yt_dlp_interface import RateLimitError, get_thumbnail_url, resolve_thumbnail_file
from ..launcher.config import DEFAULT_CONFIG_PATH, load_settings, ydl_kwargs_from_settings
from ..launcher.main import choose_playlists, open_library_or_explain


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("playlist", help='Playlist name, or "folder/name".')
    parser.add_argument(
        "--refresh-art",
        action="store_true",
        help="Re-embed artwork even for files that already have it (default: only fill in missing art).",
    )
    parser.add_argument(
        "--config-path",
        default=DEFAULT_CONFIG_PATH,
        help="Downloader JSON config used for cookies and request pacing (default: ./downloader.config.json).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    db = open_library_or_explain()
    if db is None:
        return 1
    try:
        with library_lock():
            return run(args, db)
    except (LibraryBusy, LibraryProblem) as exc:
        print(str(exc), file=sys.stderr)
        return 1


def run(args: argparse.Namespace, db: LibraryDB) -> int:
    script_dir = Path(__file__).resolve().parents[2]
    try:
        ydl_kwargs: Dict[str, Any] = ydl_kwargs_from_settings(
            script_dir, load_settings(script_dir, args.config_path)
        )
        playlist = choose_playlists(db, [args.playlist])[0]
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    missing = 0
    retagged = 0
    shared = 0
    errors = 0
    artwork_embedded = 0
    artwork_kept = 0
    artwork_missing_source = 0
    artwork_warnings = 0
    art_fetch_disabled = False

    done = set()
    for row in db.load_rows(playlist["id"]):
        if row["download_status"] != STATUS_DOWNLOADED:
            continue
        idx = metadata_row_id(row, 0)
        match = Path(row["output_file"])
        if not match.is_file():
            missing += 1
            continue
        if match in done:
            shared += 1  # two entries use this file; it keeps the first one's tags
            continue
        done.add(match)
        try:
            embed_audio_metadata(match, build_audio_metadata(row, idx))
        except Exception as exc:  # noqa: BLE001
            print(f"[{idx}] error: metadata write failed :: {shorten_error_message(str(exc))}", flush=True)
            errors += 1
            continue
        retagged += 1
        print(f"[{idx}] tagged: {match.name}", flush=True)

        art_before = artwork_embedded
        try:
            cover_image = resolve_thumbnail_file(match.parent, match.stem)
            youtube_url = (row.get("youtube_url") or "").strip()
            if cover_image is not None:
                embed_cover_art(match, cover_image)
                artwork_embedded += 1
            elif not args.refresh_art and has_embedded_art(match):
                artwork_kept += 1
            elif youtube_url and not art_fetch_disabled:
                thumbnail_url = get_thumbnail_url(youtube_url, **ydl_kwargs)
                if thumbnail_url:
                    embed_cover_art_from_url(match, thumbnail_url)
                    artwork_embedded += 1
                else:
                    artwork_missing_source += 1
            else:
                artwork_missing_source += 1
        except RateLimitError as exc:
            artwork_warnings += 1
            art_fetch_disabled = True
            print(
                f"[{idx}] rate-limited fetching artwork; skipping YouTube art for the rest of this run :: "
                f"{shorten_error_message(str(exc))}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            artwork_warnings += 1
            print(
                f"[{idx}] warning: artwork fetch/embed failed :: {shorten_error_message(str(exc))}",
                flush=True,
            )

        if artwork_embedded > art_before and row["artwork_status"] != "embedded":
            row["artwork_status"] = "embedded"
            try:
                db.save_row(row)
            except RowChanged:
                pass

    print(
        f"retagged={retagged} shared={shared} missing_files={missing} "
        f"artwork_embedded={artwork_embedded} "
        f"artwork_kept={artwork_kept} "
        f"artwork_missing_source={artwork_missing_source} "
        f"artwork_warnings={artwork_warnings} errors={errors}"
    )
    # Problems with single files are counted in the log; the job itself still finished.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
