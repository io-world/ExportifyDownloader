#!/usr/bin/env python3
"""Download one playlist from the library with yt-dlp, saving progress after every track."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .matcher import choose_candidate
from .csv_work_state import (
    ID_COLUMN,
    STATUS_DOWNLOADED,
    STATUS_ERROR,
    STATUS_RESOLVED,
    STATUS_RETRY,
    STATUS_UNRESOLVED,
    is_removed,
    replace_with_retry,
)
from .library_db import LibraryBusy, LibraryDB, LibraryProblem, RowChanged, library_lock, open_library
from .utils import (
    classify_download_error,
    first_artist,
    log,
    parse_rate_limit,
    shorten_error_message,
    stable_base_name,
    utc_now,
)
from .metadata import (
    build_audio_metadata,
    embed_audio_metadata,
    embed_cover_art,
    embed_cover_art_from_url,
    metadata_row_id,
)
from .yt_dlp_interface import (
    RateLimitError,
    TransientError,
    best_thumbnail_url,
    download_audio,
    resolve_downloaded_file,
    resolve_thumbnail_file,
    run_yt_dlp_json,
)

# Exit code when the run stopped early because YouTube (or the network) is unavailable.
# The launcher uses it to stop a batch instead of hammering the next playlist. (BSD EX_TEMPFAIL)
EXIT_STOPPED_EARLY = 75

# Stop after this many back-to-back network failures; the connection is probably down.
MAX_CONSECUTIVE_TRANSIENT_ERRORS = 3


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download one playlist from the library. Started by the app's download jobs."
    )
    parser.add_argument("playlist_id", type=int, help="Playlist number in the library.")
    parser.add_argument(
        "--duration-tolerance",
        type=int,
        default=10,
        help="Maximum allowed duration difference in seconds for a match (default: 10).",
    )
    parser.add_argument(
        "--search-results",
        type=int,
        default=6,
        help="Number of YouTube candidates to inspect for each track (default: 6).",
    )
    parser.add_argument(
        "--resolve-only",
        action="store_false",
        dest="download_enabled",
        help="Save YouTube Music matches without downloading audio.",
    )
    parser.add_argument(
        "--force-redownload",
        action="store_true",
        help="Retry rows already marked downloaded.",
    )
    parser.add_argument("--retry-errors", action="store_true", help="Also try rows that failed for good before.")
    parser.add_argument(
        "--cookies-from-browser",
        default="",
        help=(
            "Optional browser name for yt-dlp cookies (for example: chrome, edge, firefox). "
            "Useful when YouTube returns HTTP 403 without cookies."
        ),
    )
    parser.add_argument(
        "--cookies-file",
        type=Path,
        default=None,
        help="Optional path to a Netscape cookies.txt file for yt-dlp.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Process only the first N rows that need work (0 means all).",
    )
    parser.add_argument(
        "--sleep-requests",
        type=float,
        default=1.0,
        help="Delay in seconds between yt-dlp requests to reduce rate-limit issues (default: 1.0).",
    )
    parser.add_argument(
        "--limit-rate",
        default="",
        help="yt-dlp download limit rate (for example: 4M).",
    )
    parser.add_argument(
        "--throttled-rate",
        default="",
        help="yt-dlp throttled rate fallback (for example: 50K).",
    )
    parser.add_argument(
        "--sleep-interval",
        type=float,
        default=0.0,
        help="yt-dlp minimum random sleep interval between requests in seconds.",
    )
    parser.add_argument(
        "--max-sleep-interval",
        type=float,
        default=0.0,
        help="yt-dlp maximum random sleep interval between requests in seconds.",
    )
    parser.add_argument(
        "--id-order",
        choices=["default", "priority", "ascending", "descending"],
        default="default",
        help="Process rows by their number in the playlist.",
        dest="id_order",
    )
    return parser.parse_args()


def should_skip_row(row: Dict[str, str], force_redownload: bool) -> bool:
    if force_redownload:
        return False

    status = (row.get("download_status") or "").strip().lower()
    output_file = (row.get("output_file") or "").strip()
    return status == STATUS_DOWNLOADED and bool(output_file) and Path(output_file).exists()


def has_saved_resolution(row: Dict[str, str]) -> bool:
    return bool((row.get("youtube_url") or "").strip())


def row_id_value(row: Dict[str, str]) -> Optional[int]:
    value = (row.get(ID_COLUMN) or "").strip()
    if value.isdigit():
        return int(value)
    return None


def row_priority_bucket(row: Dict[str, str]) -> int:
    status = (row.get("download_status") or "").strip().lower()
    if not status:
        return 0
    if status == STATUS_RETRY:
        return 2
    return 1


def get_row_processing_order(rows: List[Dict[str, str]], id_order: str) -> List[int]:
    order = list(range(len(rows)))
    if id_order == "default":
        return order

    sign = -1 if id_order == "descending" else 1

    def id_key(i: int) -> Tuple[bool, int, int]:
        # Rows without an id always sort last, in file order.
        row_id = row_id_value(rows[i])
        return (row_id is None, sign * (row_id or 0), i)

    if id_order == "priority":
        return sorted(order, key=lambda i: (row_priority_bucket(rows[i]), *id_key(i)))
    return sorted(order, key=id_key)


# Two entries with the same artist and title share an MP3 if their lengths are this close.
SAME_SONG_MAX_DELTA_MS = 3000


def free_path(folder: Path, base_name: str, suffix: str) -> Path:
    """A name nothing uses yet. Existing MP3s are never overwritten; they may hold DJ cue points."""
    path = folder / f"{base_name}{suffix}"
    number = 2
    while path.exists():
        path = folder / f"{base_name} ({number}){suffix}"
        number += 1
    return path


def place_file(staged: Path, folder: Path, base_name: str) -> Path:
    """Move a finished file into the playlist folder. rename() fails rather than overwriting on Windows."""
    folder.mkdir(parents=True, exist_ok=True)
    target = free_path(folder, base_name, staged.suffix)
    staged.rename(target)
    return target


def shared_file(db: LibraryDB, row: Dict[str, Any], output_dir: Path, base_name: str) -> Optional[Path]:
    """An MP3 another entry of this playlist already uses for the same song."""
    for playlist_id, _, path in db.copies(row):
        if playlist_id == row["_playlist"]:
            return path
    path = output_dir / f"{base_name}.mp3"
    for other in db.entries_using(path) if path.is_file() else []:
        lengths = [(r.get("Track Duration (ms)") or "").strip() for r in (row, other)]
        if other["_playlist"] != row["_playlist"] or not all(length.isdigit() for length in lengths):
            continue
        if abs(int(lengths[0]) - int(lengths[1])) <= SAME_SONG_MAX_DELTA_MS:
            return path
    return None


def copy_from_other_playlist(
    db: LibraryDB, row: Dict[str, Any], output_dir: Path, base_name: str, staging: Path
) -> Optional[Tuple[Path, str]]:
    """Copy the song from another playlist and tag the copy for this one. Returns (copy, other playlist's name)."""
    for playlist_id, name, source in db.copies(row):
        if playlist_id == row["_playlist"]:
            continue
        staging.mkdir(parents=True, exist_ok=True)
        staged = staging / f"{base_name}{source.suffix}"
        shutil.copy2(source, staged)
        embed_audio_metadata(staged, build_audio_metadata(row, metadata_row_id(row, 0)))
        row["artwork_status"] = next((r["artwork_status"] for r in db.entries_using(source)), "")
        return place_file(staged, output_dir, base_name), name
    return None


def record_download(db: LibraryDB, row: Dict[str, Any], path: Path, created: bool) -> None:
    """Connect a finished MP3 to its row. A new file is removed again if the song was changed meanwhile."""
    row["download_status"] = STATUS_DOWNLOADED
    row["output_file"] = str(path.resolve())
    row["attempted_at"] = utc_now()
    row["error_message"] = ""
    try:
        db.save_row(row)
    except RowChanged:
        if created:
            path.unlink(missing_ok=True)
        raise


def record_problem(db: LibraryDB, idx: int, row: Dict[str, Any], status: str, message: str) -> None:
    row["download_status"] = status
    row["attempted_at"] = utc_now()
    row["error_message"] = message.strip()[:400]
    try:
        db.save_row(row)
    except RowChanged:
        log(f"[{idx}] note: this track was changed while it was being worked on, so your change was kept")


def tag_downloaded_file(
    idx: int,
    row: Dict[str, str],
    saved_file: Path,
    info: Dict[str, Any],
) -> None:
    """Write metadata and cover art. Failures are warnings; the audio is already saved."""
    try:
        embed_audio_metadata(saved_file, build_audio_metadata(row, metadata_row_id(row, idx)))
    except Exception as exc:  # noqa: BLE001
        log(f"[{idx}] warning: metadata embed failed :: {shorten_error_message(str(exc))}")

    cover_image = resolve_thumbnail_file(saved_file.parent, saved_file.stem)
    thumbnail_url = "" if cover_image is not None else best_thumbnail_url(info)
    if cover_image is None and not thumbnail_url:
        return
    try:
        if cover_image is not None:
            embed_cover_art(saved_file, cover_image)
        else:
            embed_cover_art_from_url(saved_file, thumbnail_url)
        row["artwork_status"] = "embedded"
    except Exception as exc:  # noqa: BLE001
        row["artwork_status"] = "failed"
        log(f"[{idx}] warning: artwork embed failed :: {shorten_error_message(str(exc))}")


def main() -> int:
    args = parse_args()
    try:
        db = open_library()
        with library_lock():
            return run(args, db)
    except (LibraryProblem, LibraryBusy) as exc:
        print(str(exc), file=sys.stderr)
        return 1


def run(args: argparse.Namespace, db: LibraryDB) -> int:
    playlist = db.playlist(args.playlist_id)
    if playlist is None:
        print(f"There is no playlist number {args.playlist_id} in the library.", file=sys.stderr)
        return 1

    cookies_file: Optional[Path] = None
    if args.cookies_file is not None:
        cookies_file = args.cookies_file.resolve()
        if not cookies_file.exists():
            print(f"Cookies file not found: {cookies_file}", file=sys.stderr)
            return 1

    # Validate once up front; otherwise a typo would fail (and mark) every row.
    try:
        parse_rate_limit(args.limit_rate.strip(), "--limit-rate")
        parse_rate_limit(args.throttled_rate.strip(), "--throttled-rate")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    ydl_settings: Dict[str, Any] = {
        "cookies_from_browser": args.cookies_from_browser.strip(),
        "cookies_file": cookies_file,
        "sleep_requests": args.sleep_requests,
        "limit_rate": args.limit_rate.strip(),
        "throttled_rate": args.throttled_rate.strip(),
        "sleep_interval": args.sleep_interval,
        "max_sleep_interval": args.max_sleep_interval,
    }

    rows = db.load_rows(args.playlist_id)
    output_dir = db.output_dir(playlist)
    # Files are finished here and then moved, so a stopped run can't leave half an MP3 in a playlist folder.
    staging_root = db.root / "playlists" / "_downloading"

    processed = 0
    downloaded = 0
    resolved = 0
    skipped = 0
    unresolved = 0
    failed = 0
    rate_limited = 0
    retry_later = 0
    consecutive_transient = 0
    stop_reason = ""
    row_order = get_row_processing_order(rows, args.id_order)
    log(f"Processing order: id {args.id_order}")
    log(f"Download enabled: {args.download_enabled}")

    for row_index in row_order:
        idx = row_index + 1
        if args.limit and processed >= args.limit:
            break
        # Read it again: the app may have changed it since this run started.
        row = db.load_row(rows[row_index]["_entry"])
        if row is None:
            continue

        if is_removed(row):
            skipped += 1
            log(f"[{idx}] skip: no longer in playlist")
            continue

        if should_skip_row(row, args.force_redownload):
            skipped += 1
            log(f"[{idx}] skip: already downloaded")
            continue

        track = (row.get("Track Name") or "").strip()
        artists = (row.get("Artist Name(s)") or "").strip()
        artist = first_artist(artists)
        duration_ms_raw = (row.get("Track Duration (ms)") or "").strip()
        base_name = stable_base_name(artist, track)
        staging = staging_root / str(row["_entry"])

        if not args.force_redownload:
            try:
                existing = shared_file(db, row, output_dir, base_name)
                other_copies = [] if existing else db.copies(row)
                if (existing or other_copies) and not args.download_enabled:
                    skipped += 1
                    log(f"[{idx}] skip: already downloaded for another entry")
                    continue
                if existing:
                    record_download(db, row, existing, created=False)
                    log(f"[{idx}] downloaded: {artist} - {track} (same file as another entry in this playlist)")
                elif other_copies:
                    copied = copy_from_other_playlist(db, row, output_dir, base_name, staging)
                    if copied is None:
                        raise RuntimeError("The other playlist's file is gone")
                    record_download(db, row, copied[0], created=True)
                    log(f"[{idx}] downloaded: {artist} - {track} (copied from {copied[1]})")
                if existing or other_copies:
                    downloaded += 1
                    processed += 1
                    continue
            except RowChanged:
                skipped += 1
                log(f"[{idx}] skip: changed while it was being worked on")
                continue
            except (OSError, RuntimeError) as exc:
                log(f"[{idx}] warning: could not copy from another playlist, so downloading :: {shorten_error_message(str(exc))}")
            finally:
                shutil.rmtree(staging, ignore_errors=True)

        status = (row.get("download_status") or "").strip().lower()
        saved_resolution = has_saved_resolution(row)
        error_message = (row.get("error_message") or "").strip()

        # Older runs marked rate-limit/network failures as permanent errors; give them another go.
        if status == STATUS_ERROR and error_message and classify_download_error(error_message):
            status = STATUS_RETRY
        if status == STATUS_RETRY and not error_message:
            status = ""
        if status == STATUS_ERROR and args.retry_errors:
            status = ""

        if status == STATUS_ERROR and not args.force_redownload:
            skipped += 1
            log(f"[{idx}] skip: previous permanent error ({shorten_error_message(error_message)})")
            continue

        if not track or not artist or not duration_ms_raw.isdigit():
            record_problem(db, idx, row, STATUS_ERROR, "Missing track, artist, or valid duration")
            failed += 1
            processed += 1
            log(f"[{idx}] error: invalid row metadata")
            continue

        expected_duration_s = round(int(duration_ms_raw) / 1000)
        query = f"{artist} {track}"

        try:
            if saved_resolution and status in {STATUS_RESOLVED, STATUS_RETRY, STATUS_DOWNLOADED} and not args.force_redownload:
                url = str(row.get("youtube_url") or "").strip()
                title = str(row.get("selected_title") or "").strip()
                if not args.download_enabled:
                    skipped += 1
                    log(f"[{idx}] skip: already has a match")
                    continue
                if status == STATUS_RETRY:
                    log(f"[{idx}] retrying saved resolution: {artist} - {track} <- {title or url}")
                else:
                    log(f"[{idx}] using saved resolution: {artist} - {track} <- {title or url}")
            else:
                log(f"[{idx}] checking: {artist} - {track}")
                candidates = run_yt_dlp_json(query, args.search_results, **ydl_settings)
                picked = choose_candidate(
                    candidates,
                    expected_duration_s,
                    artist,
                    track,
                    args.duration_tolerance,
                )
                if picked is None:
                    # An earlier link is kept: a search that finds nothing is no reason to forget it.
                    record_problem(db, idx, row, STATUS_UNRESOLVED, f"No match within {args.duration_tolerance}s")
                    unresolved += 1
                    processed += 1
                    consecutive_transient = 0
                    log(f"[{idx}] unresolved: {artist} - {track}")
                    continue

                candidate, delta = picked
                url = str(candidate.get("webpage_url") or "").strip()
                title = str(candidate.get("title") or "").strip()
                candidate_duration = candidate.get("duration")

                if not url:
                    record_problem(db, idx, row, STATUS_ERROR, "Matched candidate missing URL")
                    failed += 1
                    processed += 1
                    log(f"[{idx}] error: match missing URL")
                    continue

                row["download_status"] = STATUS_RESOLVED
                row["youtube_url"] = url
                row["selected_title"] = title
                row["selected_duration_s"] = str(candidate_duration if isinstance(candidate_duration, int) else "")
                row["duration_delta_s"] = str(delta)
                row["attempted_at"] = utc_now()
                row["error_message"] = ""
                db.save_row(row)
                resolved += 1
                consecutive_transient = 0

                if not args.download_enabled:
                    processed += 1
                    log(f"[{idx}] resolved: {artist} - {track} <- {title}")
                    continue

            log(f"[{idx}] downloading: {artist} - {track} <- {title}")
            staging.mkdir(parents=True, exist_ok=True)
            staged_file, info = download_audio(url, str(staging / f"{base_name}.%(ext)s"), **ydl_settings)
            if staged_file is None:
                staged_file = resolve_downloaded_file(staging, base_name)
            if staged_file is None:
                raise RuntimeError("Download finished but no audio file was found")

            own_file = Path(row["output_file"]) if row["output_file"] else None
            redo = args.force_redownload and own_file is not None and own_file.is_file()
            if redo and own_file is not None and own_file.suffix.lower() == staged_file.suffix.lower():
                replace_with_retry(staged_file, own_file)
                saved_file, created = own_file, False
            else:
                saved_file, created = place_file(staged_file, output_dir, base_name), True

            # Record the download before tagging so a tagging failure can't orphan the file.
            record_download(db, row, saved_file, created)
            tag_downloaded_file(idx, row, saved_file, info)
            try:
                db.save_row(row)
            except RowChanged:
                pass  # the download itself is already saved; only the artwork note is lost
            downloaded += 1
            processed += 1
            consecutive_transient = 0
            log(f"[{idx}] downloaded: {artist} - {track}")

        except RowChanged:
            skipped += 1
            log(f"[{idx}] skip: changed while it was being worked on, so your change was kept")
        except RateLimitError as exc:
            record_problem(db, idx, row, STATUS_RETRY, str(exc))
            rate_limited += 1
            processed += 1
            stop_reason = "session rate-limited; rerun later to retry"
            log(f"[{idx}] rate-limited: marked for retry :: {shorten_error_message(str(exc))}")
            log("Stopping run early because the current YouTube session is rate-limited.")
            break
        except TransientError as exc:
            record_problem(db, idx, row, STATUS_RETRY, str(exc))
            retry_later += 1
            processed += 1
            consecutive_transient += 1
            log(f"[{idx}] network error: marked for retry :: {shorten_error_message(str(exc))}")
            if consecutive_transient >= MAX_CONSECUTIVE_TRANSIENT_ERRORS:
                stop_reason = "repeated network errors; check the connection and rerun"
                log(f"Stopping run early after {consecutive_transient} network errors in a row.")
                break
        except Exception as exc:  # noqa: BLE001
            record_problem(db, idx, row, STATUS_ERROR, str(exc))
            failed += 1
            processed += 1
            consecutive_transient = 0
            log(f"[{idx}] error: {artist} - {track} :: {shorten_error_message(str(exc))}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    try:
        staging_root.rmdir()
    except OSError:
        pass  # missing, still in use by another run, or held by OneDrive; harmless to leave

    log("\nRun complete")
    log(f"  resolved:   {resolved}")
    log(f"  downloaded: {downloaded}")
    log(f"  skipped:    {skipped}")
    log(f"  unresolved: {unresolved}")
    log(f"  errors:     {failed}")
    log(f"  rate-limit: {rate_limited}")
    log(f"  retry:      {retry_later}")
    if stop_reason:
        log(f"  stopped:    {stop_reason}")
    log(f"  out dir:    {output_dir}")
    return EXIT_STOPPED_EARLY if stop_reason else 0


if __name__ == "__main__":
    raise SystemExit(main())
