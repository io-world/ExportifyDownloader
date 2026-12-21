#!/usr/bin/env python3
"""Utility helpers for the downloader."""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from yt_dlp.utils import parse_bytes


def log(message: str) -> None:
    print(message, flush=True)


def shorten_error_message(value: str, limit: int = 180) -> str:
    compact = re.sub(r"\s+", " ", value).strip()
    return compact if len(compact) <= limit else compact[: limit - 3].rstrip() + "..."


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def normalize_text(value: str) -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def first_artist(artists: str) -> str:
    if not artists:
        return ""
    return artists.split(",", 1)[0].strip()


def stable_base_name(artist: str, track: str) -> str:
    merged = f"{artist} - {track}".strip(" -")
    merged = re.sub(r"[\\/:*?\"<>|]", "_", merged)
    merged = re.sub(r"\s+", " ", merged).strip()
    return merged[:160] if merged else "track"


def parse_rate_limit(value: str, option_name: str) -> Optional[int]:
    if not value:
        return None
    parsed = parse_bytes(value)
    if parsed is None or parsed <= 0:
        raise ValueError(f"Invalid {option_name} value: {value}")
    return int(parsed)


RATE_LIMIT_PATTERNS = (
    "rate-limited by youtube",
    "the current session has been rate-limited",
    "try again later",
    "too many requests",
    "http error 429",
    "status code 429",
    "retry after",
)

# Network/server failures that say nothing about the track itself and are worth retrying.
TRANSIENT_PATTERNS = (
    "unable to download webpage",
    "unable to download api page",
    "getaddrinfo failed",
    "name or service not known",
    "temporary failure in name resolution",
    "failed to resolve",
    "connection reset",
    "connection refused",
    "connection aborted",
    "remote end closed connection",
    "network is unreachable",
    "timed out",
    "read timeout",
    "http error 500",
    "http error 502",
    "http error 503",
    "http error 504",
)


def classify_download_error(message: str) -> str:
    """Return "rate_limit", "transient", or "" (permanent) for a yt-dlp error message."""
    lowered = message.lower()
    if any(pattern in lowered for pattern in RATE_LIMIT_PATTERNS):
        return "rate_limit"
    if any(pattern in lowered for pattern in TRANSIENT_PATTERNS):
        return "transient"
    return ""


def clean_meta_value(value: str) -> str:
    return value.replace("\x00", "").strip()


WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}


def clean_name(value: str, what: str) -> str:
    """A name Windows accepts for a file or folder. Raises ValueError with a message for the user."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", value).strip(" .")[:100].strip(" .")
    if not cleaned:
        raise ValueError(f"Enter a name for the {what}.")
    if cleaned.split(".")[0].strip().casefold() in WINDOWS_RESERVED:
        raise ValueError(f"Windows doesn't allow the name {cleaned}.")
    return cleaned


def clean_folder_name(value: str) -> str:
    """A playlist folder name, or "" for no folder. Raises ValueError with a message for the user."""
    if not value.strip():
        return ""
    folder = clean_name(value, "folder")
    if folder.startswith("_"):
        raise ValueError("Folder names can't start with an underscore; the app ignores those folders.")
    return folder


def extract_spotify_track_id(track_uri: str) -> str:
    value = clean_meta_value(track_uri)
    if not value:
        return ""
    match = re.search(r"track[:/](?P<id>[A-Za-z0-9]+)", value)
    return match.group("id") if match else ""
