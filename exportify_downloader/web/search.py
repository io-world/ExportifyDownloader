"""YouTube search for the web app: playable tracks only, with channel and length."""

from __future__ import annotations

from typing import Any, Dict, List
from urllib.parse import quote_plus

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from ..core.yt_dlp_interface import build_ydl_options, raise_download_error

MUSIC_RESULTS = 4
YOUTUBE_RESULTS = 8


def search_tracks(query: str, ydl_settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    base = {**build_ydl_options(**ydl_settings), "skip_download": True}
    searches = [
        # Songs tab. Its flat results have no length, so these are looked up one by one.
        (f"https://music.youtube.com/search?q={quote_plus(query)}#songs", {"playlistend": MUSIC_RESULTS, "ignoreerrors": True}),
        (f"ytsearch{YOUTUBE_RESULTS}:{query}", {"extract_flat": True}),
    ]
    found: Dict[str, Dict[str, Any]] = {}
    for url, extra in searches:
        try:
            with YoutubeDL({**base, **extra}) as ydl:
                info = ydl.extract_info(url, download=False) or {}
        except DownloadError as exc:
            raise_download_error(exc, "YouTube search failed")
        for entry in info.get("entries") or []:
            video_id = (entry or {}).get("id") or ""
            if len(video_id) != 11 or video_id in found:
                continue
            duration = entry.get("duration")
            found[video_id] = {
                "title": entry.get("title") or "",
                "channel": entry.get("channel") or entry.get("uploader") or "",
                "duration": int(duration) if isinstance(duration, (int, float)) else None,
                "url": f"https://www.youtube.com/watch?v={video_id}",
            }
    return list(found.values())
