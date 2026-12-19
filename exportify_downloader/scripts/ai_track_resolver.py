#!/usr/bin/env python3
"""Second-pass search for rows the downloader left `unresolved`.

For each unresolved row: search YouTube and YouTube Music more widely than the
downloader does, confirm the artist from the video's own metadata ("Provided to
YouTube by ... / Track · Artist"), and fall back to Claude (with web search) only
when code can't settle it. Matches are saved as `resolved` with a `youtube_url`;
the next normal downloader run downloads them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from ..core.csv_work_state import (
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    is_removed,
    prepare_work_csv,
    read_csv,
    write_csv,
)
from ..core.env_file import load_env_file
from ..core.utils import classify_download_error, first_artist, log, shorten_error_message, utc_now
from ..core.yt_dlp_interface import RateLimitError, build_ydl_options
from ..launcher.config import (
    DEFAULT_CONFIG_PATH,
    apply_default_cookies,
    load_config,
    resolve_input_path,
    settings_from_config,
    ydl_kwargs_from_settings,
)

LLM_MODEL = "claude-opus-5-5"
AI_MIN_CONFIDENCE = 0.8
VERIFY_TOP_N = 3
SEARCH_RESULTS_PER_QUERY = 10
NO_MATCH_MESSAGE = "ai_track_resolver: no match"
VERSION_SUFFIX = re.compile(r"\s+-\s+.*$")  # "Promise - Saturna Remix" -> "Promise"


class StopRun(RuntimeError):
    """YouTube rate limit: stop the whole run, keep what was written."""


# ---------- text helpers ----------

def norm(value: str) -> str:
    """Lowercase, accents folded, only letters and digits kept (Unicode-aware: keeps 'Ø')."""
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()
    return "".join(ch for ch in value if ch.isalnum())


def split_artists(artists: str) -> List[str]:
    return [a.strip() for a in (artists or "").split(",") if a.strip()]


def base_title(track: str) -> str:
    return VERSION_SUFFIX.sub("", track).strip() or track


# ---------- yt-dlp ----------

def _ydl_opts(ydl_kwargs: Dict[str, Any], flat: bool) -> Dict[str, Any]:
    opts = build_ydl_options(
        ydl_kwargs.get("cookies_from_browser", ""),
        ydl_kwargs.get("cookies_file"),
        ydl_kwargs.get("sleep_requests", 0.0),
    )
    opts["skip_download"] = True
    if flat:
        opts["extract_flat"] = True
        # YouTube Music search pages scroll forever (hundreds of loosely related hits);
        # the useful ones are at the top.
        opts["playlistend"] = SEARCH_RESULTS_PER_QUERY
    return opts


def _extract(url: str, opts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        with YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)
    except DownloadError as exc:
        message = str(exc)
        if classify_download_error(message) == "rate_limit":
            raise StopRun(message) from exc
        log(f"    yt-dlp: {shorten_error_message(message, 120)}")
        return None


def gather_candidates(row: Dict[str, str], ydl_kwargs: Dict[str, Any]) -> List[Dict[str, Any]]:
    track = row.get("Track Name", "").strip()
    artists = split_artists(row.get("Artist Name(s)", ""))
    lead = artists[0] if artists else ""
    base = base_title(track)

    searches = [
        f"https://music.youtube.com/search?q={quote_plus(f'{lead} {track}')}#songs",
        f"ytsearch10:{lead} {track}",
        f"ytsearch10:{' '.join(artists)} {base}",
        f"ytsearch10:{base} {lead} official audio",
    ]
    opts = _ydl_opts(ydl_kwargs, flat=True)
    seen: Dict[str, Dict[str, Any]] = {}
    for url in searches:
        info = _extract(url, opts)
        for entry in (info or {}).get("entries") or []:
            vid = entry.get("id")
            if not vid or len(vid) != 11:
                continue  # skip albums/playlists/channels
            fresh = {
                "id": vid,
                "title": entry.get("title") or "",
                "channel": entry.get("channel") or entry.get("uploader") or "",
                "duration": entry.get("duration"),
            }
            known = seen.get(vid)
            if known is None:
                seen[vid] = fresh
            else:
                # YouTube Music flat results carry no channel/duration; a later plain
                # YouTube hit for the same video does, so fill the gaps instead of dropping it.
                for key, value in fresh.items():
                    if value and not known.get(key):
                        known[key] = value
    return list(seen.values())


def fetch_details(video_id: str, ydl_kwargs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    info = _extract(f"https://music.youtube.com/watch?v={video_id}", _ydl_opts(ydl_kwargs, flat=False))
    if not info:
        return None
    found = info.get("artists") or ([info["artist"]] if info.get("artist") else [])
    return {
        "id": video_id,
        "title": info.get("track") or info.get("title") or "",
        "channel": info.get("channel") or info.get("uploader") or "",
        "duration": info.get("duration"),
        "artists": [str(a) for a in found],
        "description": (info.get("description") or "")[:600],
    }


# ---------- code check ----------

def artist_confirmed(details: Dict[str, Any], row_artists: List[str], track: str) -> bool:
    wanted = {norm(a) for a in row_artists if norm(a)}
    if any(norm(a) in wanted for a in details.get("artists", [])):
        return True
    # Auto-generated description: "Provided to YouTube by X\n\nTrack · Artist · Artist\n..."
    desc = details.get("description", "")
    if "provided to youtube by" not in desc.lower():
        return False
    for line in desc.splitlines():
        if "·" not in line:
            continue
        parts = [norm(p) for p in line.split("·")]
        if norm(base_title(track)) in parts[0] and any(p in wanted for p in parts[1:]):
            return True
    return False


VARIANT_WORDS = (
    "remix", "live", "cover", "nightcore", "sped", "slowed", "reverb", "edit", "vip",
    "bootleg", "flip", "mix", "set", "instrumental", "acapella", "karaoke", "8d", "extended",
)
TITLE_MATCH_MAX_DELTA_S = 3


def title_confirmed(cand: Dict[str, Any], row_artists: List[str], track: str, expected_s: int) -> bool:
    """Label/fan uploads with no artist metadata ("Truth & Dub Princess - DRIFT" on UKF Dubstep).
    Accept only if the title names the lead artist and the track, the duration is within a few
    seconds, and the title has no version words the Spotify track name doesn't."""
    if not row_artists or not duration_ok(cand.get("duration"), expected_s, TITLE_MATCH_MAX_DELTA_S):
        return False
    title = cand.get("title") or ""
    flat = norm(title)
    if norm(row_artists[0]) not in flat or norm(base_title(track)) not in flat:
        return False
    title_words = set(re.findall(r"[a-z0-9]+", title.casefold()))
    track_words = set(re.findall(r"[a-z0-9]+", track.casefold()))
    return not any(w in title_words and w not in track_words for w in VARIANT_WORDS)


def duration_ok(duration: Any, expected_s: int, tolerance: int) -> bool:
    return isinstance(duration, (int, float)) and abs(duration - expected_s) <= tolerance


def shortlist(cands: List[Dict[str, Any]], track: str, expected_s: int, tolerance: int) -> List[Dict[str, Any]]:
    """Title matches whose duration fits or is unknown (flat YouTube Music results have none;
    fetch_details fills it in). Known-good durations first, then search order."""
    want = norm(base_title(track))
    if not want:
        return []
    picks = [
        c for c in cands
        if want in norm(c["title"])
        and (c.get("duration") is None or duration_ok(c["duration"], expected_s, tolerance))
    ]
    return sorted(picks, key=lambda c: abs(c["duration"] - expected_s) if c.get("duration") is not None else tolerance + 1)


# ---------- Claude fallback ----------

_llm_client = None


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    for match in reversed(list(re.finditer(r"\{[^{}]*\}", text))):
        try:
            value = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def ask_claude(row: Dict[str, str], expected_s: int, cands: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
    """Returns (parsed reply or None, note)."""
    global _llm_client
    try:
        import anthropic
    except ImportError:
        return None, "anthropic not installed"
    if _llm_client is None:
        _llm_client = anthropic.Anthropic()

    track_info = {
        "title": row.get("Track Name", ""),
        "artists": row.get("Artist Name(s)", ""),
        "album": row.get("Album Name", ""),
        "release_date": row.get("Album Release Date", ""),
        "duration_s": expected_s,
        "isrc": row.get("ISRC", ""),
    }
    prompt = (
        "I need the YouTube video that is this exact studio recording (from Spotify), to download as audio.\n"
        f"Track: {json.dumps(track_info, ensure_ascii=False)}\n\n"
        "Candidates from YouTube searches (id, title, channel, duration; some have artists/description):\n"
        f"{json.dumps(cands[:25], ensure_ascii=False)}\n\n"
        "Pick the candidate that is this recording (same artist, same version, duration within ~10 s). "
        "If none fits, you may search the web for an 11-character YouTube video id of it. "
        "Do not pick live sets, remixes of a different version, covers, nightcore, or a different artist's song. "
        "If unsure, return null.\n"
        "End your reply with one JSON object on its own line: "
        '{"video_id": "<id or null>", "confidence": <0.0-1.0>, "reason": "<short>"}'
    )
    messages: List[Dict[str, Any]] = [{"role": "user", "content": prompt}]
    try:
        response = None
        for _ in range(3):  # resume server-side web search turns that pause
            response = _llm_client.beta.messages.create(
                model=LLM_MODEL,
                max_tokens=8000,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}],
                messages=messages,
            )
            if response.stop_reason != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": response.content}]
    except anthropic.RateLimitError:
        return None, "llm rate limited"
    except anthropic.APIStatusError as exc:
        return None, f"llm HTTP {exc.status_code}"
    except anthropic.APIConnectionError as exc:
        return None, f"llm connection failed ({exc})"

    if response is None or response.stop_reason == "refusal":
        return None, "llm declined"
    text = "\n".join(b.text for b in response.content if b.type == "text")
    parsed = _extract_json_object(text)
    return (parsed, "") if parsed else (None, "llm gave no JSON")


# ---------- per row ----------

def resolve_row(
    row: Dict[str, str], tolerance: int, ydl_kwargs: Dict[str, Any], use_ai: bool
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Returns (match details, how) where how is 'code', 'ai: <reason>' or a no-match note."""
    track = row.get("Track Name", "").strip()
    artists = split_artists(row.get("Artist Name(s)", ""))
    duration_ms = (row.get("Track Duration (ms)") or "").strip()
    if not track or not artists or not duration_ms.isdigit():
        return None, "missing track, artist or duration"
    expected_s = round(int(duration_ms) / 1000)

    cands = gather_candidates(row, ydl_kwargs)
    fetched: Dict[str, Dict[str, Any]] = {}
    for cand in shortlist(cands, track, expected_s, tolerance)[:VERIFY_TOP_N]:
        details = fetch_details(cand["id"], ydl_kwargs)
        if not details:
            continue
        fetched[cand["id"]] = details
        if duration_ok(details.get("duration"), expected_s, tolerance) and artist_confirmed(details, artists, track):
            return details, "code"

    # No official/Topic upload confirmed: take an "Artist - Title" upload with a near-exact duration.
    for cand in shortlist(cands, track, expected_s, tolerance):
        cand = fetched.get(cand["id"], cand)
        if title_confirmed(cand, artists, track, expected_s):
            return cand, "code (title)"

    if not use_ai:
        return None, f"no verified match ({len(cands)} candidates)"

    # Claude sees only the first 25: lead with verified details, then hits that show channel/duration.
    enriched = sorted(
        (fetched.get(c["id"], c) for c in cands),
        key=lambda c: (c["id"] not in fetched, c.get("duration") is None),
    )
    reply, note = ask_claude(row, expected_s, enriched)
    if reply is None:
        return None, note
    vid = str(reply.get("video_id") or "").strip()
    try:
        confidence = float(reply.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    reason = str(reply.get("reason") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return None, f"ai: no match ({reason})"
    if confidence < AI_MIN_CONFIDENCE:
        return None, f"ai: low confidence {confidence:.2f} for {vid} ({reason})"
    details = fetched.get(vid) or fetch_details(vid, ydl_kwargs)
    if not details or not isinstance(details.get("duration"), (int, float)):
        return None, f"ai picked {vid} but it could not be checked"
    if abs(details["duration"] - expected_s) > tolerance * 2:
        return None, f"ai picked {vid} but duration {details['duration']}s is off (expected {expected_s}s)"
    return details, f"ai ({confidence:.2f}): {reason}"


# ---------- CSV selection ----------

def is_work_csv(path: Path) -> bool:
    return path.stem.lower().endswith("_work")


def target_csvs(script_dir: Path, settings: Dict[str, Any]) -> List[Path]:
    csv_path_value = str(settings.get("CsvPath") or "").strip()
    if csv_path_value:
        files = [resolve_input_path(script_dir, csv_path_value)]
    else:
        folder = resolve_input_path(script_dir, str(settings.get("CsvFolder") or "").strip() or "./playlists")
        if folder.is_file():
            files = [folder]
        elif folder.is_dir():
            all_csvs = sorted((p for p in folder.glob("*.csv") if p.is_file()), key=lambda p: p.name.lower())
            files = [p for p in all_csvs if not is_work_csv(p)] or [p for p in all_csvs if is_work_csv(p)]
        else:
            raise RuntimeError(f"CSV folder not found: {folder}")
    for f in files:
        if not f.exists():
            raise RuntimeError(f"CSV not found: {f}")
    return [f if is_work_csv(f) else prepare_work_csv(f) for f in files]


# ---------- main ----------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Find YouTube matches for rows the downloader left unresolved.")
    p.add_argument("--config-path", default=DEFAULT_CONFIG_PATH, help="Downloader JSON config (default: ./downloader.config.json).")
    p.add_argument("--csv-path", default=None, help="One playlist CSV (source or _work); overrides the config.")
    p.add_argument("--csv-folder", default=None, help="Folder of playlist CSVs; overrides the config.")
    p.add_argument("--dry-run", action="store_true", help="Show matches without writing the CSV.")
    p.add_argument("--no-ai", action="store_true", help="Code checks only; never call Claude.")
    p.add_argument("--limit", type=int, default=0, help="Stop after this many unresolved rows (0 = all).")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    script_dir = Path(__file__).resolve().parents[2]
    load_env_file(script_dir / ".env")

    try:
        settings = settings_from_config(load_config(resolve_input_path(script_dir, args.config_path)))
        if args.csv_path:
            settings["CsvPath"] = args.csv_path
        if args.csv_folder:
            settings["CsvPath"] = ""
            settings["CsvFolder"] = args.csv_folder
        apply_default_cookies(settings, script_dir)
        ydl_kwargs = ydl_kwargs_from_settings(script_dir, settings)
        csvs = target_csvs(script_dir, settings)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    tolerance = int(settings.get("DurationTolerance") or 10)
    use_ai = not args.no_ai
    if use_ai and not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        log("Note: no ANTHROPIC_API_KEY set; Claude fallback may fail (an `ant auth login` profile also works).")
    if args.dry_run:
        log("Dry run: nothing will be written.")

    counts = {"code": 0, "ai": 0, "unresolved": 0}
    processed = 0
    stopped = False
    for csv_file in csvs:
        fieldnames, rows = read_csv(csv_file)
        pending = [
            r for r in rows
            if (r.get("download_status") or "").strip().lower() == STATUS_UNRESOLVED and not is_removed(r)
        ]
        log(f"\n== {csv_file.name}: {len(pending)} unresolved")
        for row in pending:
            if args.limit and processed >= args.limit:
                break
            processed += 1
            label = f"[{row.get('id', '?')}] {row.get('Artist Name(s)', '')} - {row.get('Track Name', '')}"
            try:
                match, how = resolve_row(row, tolerance, ydl_kwargs, use_ai)
            except (StopRun, RateLimitError) as exc:
                log(f"{label}\n    STOP: YouTube rate limit ({shorten_error_message(str(exc), 120)}). Rerun later.")
                stopped = True
                break

            if match:
                counts["ai" if how.startswith("ai") else "code"] += 1
                expected_s = round(int(row["Track Duration (ms)"]) / 1000)
                url = f"https://www.youtube.com/watch?v={match['id']}"
                log(f"{label}\n    resolved [{how}] -> {match['title']} | {match['channel']} | {match['duration']}s | {url}")
                if not args.dry_run:
                    row.update(
                        download_status=STATUS_RESOLVED,
                        youtube_url=url,
                        selected_title=match["title"],
                        selected_duration_s=str(int(match["duration"])),
                        duration_delta_s=str(abs(int(match["duration"]) - expected_s)),
                        attempted_at=utc_now(),
                        error_message="",
                    )
            else:
                counts["unresolved"] += 1
                log(f"{label}\n    still unresolved: {how}")
                if not args.dry_run:
                    row["attempted_at"] = utc_now()
                    row["error_message"] = f"{NO_MATCH_MESSAGE} ({how})"[:300]
            if not args.dry_run:
                write_csv(csv_file, fieldnames, rows)
            time.sleep(1.0)
        if stopped or (args.limit and processed >= args.limit):
            break

    log(
        f"\nSummary: {counts['code']} matched by code, {counts['ai']} matched by AI, "
        f"{counts['unresolved']} still unresolved."
    )
    if counts["code"] + counts["ai"] and not args.dry_run:
        log("Run the downloader (run.bat) to download the newly resolved tracks.")
    return 2 if stopped else 0
