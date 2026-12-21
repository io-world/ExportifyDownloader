#!/usr/bin/env python3
"""CLI and configuration helpers for the launcher."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from ..core.csv_work_state import replace_with_retry

DEFAULT_CONFIG_PATH = "./downloader.config.json"
DEFAULT_COOKIES_FILENAME = "music youtube cookies.txt"

DEFAULTS: Dict[str, Any] = {
    "Playlist": "",
    "DurationTolerance": 10,
    "SearchResults": 6,
    "DownloadEnabled": True,
    "ForceRedownload": False,
    "Limit": 0,
    "SleepRequests": 1.0,
    "LimitRate": "",
    "ThrottledRate": "",
    "SleepInterval": 0.0,
    "MaxSleepInterval": 0.0,
    "IdOrder": "priority",
    "CookiesFromBrowser": "",
    "CookiesFile": "",
    "FfmpegPath": "",
    # How long the app keeps its logs in run_logs. 0 keeps them for good.
    "KeepLogsDays": 30,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Download the playlists in the library.")
    parser.add_argument("--config-path", "--ConfigPath", default=None, help="Path to config JSON.")
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "--playlist", action="append", default=None, help='Playlist name, or "folder/name". Can be given more than once.'
    )
    which.add_argument("--all", action="store_true", help="Every playlist, even if the config names one.")
    parser.add_argument("--retry-errors", action="store_true", help="Also try tracks that failed for good before.")
    parser.add_argument("--duration-tolerance", "--DurationTolerance", type=int, default=None)
    parser.add_argument("--search-results", "--SearchResults", type=int, default=None)
    parser.add_argument("--download-enabled", "--DownloadEnabled", action="store_true", default=None, dest="download_enabled")
    parser.add_argument("--resolve-only", action="store_false", dest="download_enabled")
    parser.add_argument("--force-redownload", "--ForceRedownload", action="store_true", default=None)
    parser.add_argument("--limit", "--Limit", type=int, default=None)
    parser.add_argument("--sleep-requests", "--SleepRequests", type=float, default=None)
    parser.add_argument("--limit-rate", "--LimitRate", default=None)
    parser.add_argument("--throttled-rate", "--ThrottledRate", default=None)
    parser.add_argument("--sleep-interval", "--SleepInterval", type=float, default=None)
    parser.add_argument("--max-sleep-interval", "--MaxSleepInterval", type=float, default=None)
    parser.add_argument(
        "--id-order",
        "--IdOrder",
        choices=["default", "priority", "ascending", "descending"],
        default=None,
        dest="id_order",
    )
    parser.add_argument("--cookies-from-browser", "--CookiesFromBrowser", default=None)
    parser.add_argument("--cookies-file", "--CookiesFile", default=None)
    parser.add_argument("--ffmpeg-path", "--FfmpegPath", default=None, help="Folder containing ffmpeg and ffprobe.")
    return parser


def load_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.exists():
        return {}
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid config JSON at {config_path}. {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"Invalid config JSON at {config_path}. Expected top-level object.")
    return payload


def carry_over_playlist(config: Dict[str, Any]) -> Dict[str, Any]:
    """Configs from before the library database named a CSV file; use its playlist instead."""
    if "Playlist" in config:
        return config
    csv_path = str(config.get("CsvPath") or "").strip().replace("\\", "/")
    parts = [part for part in csv_path.split("/") if part not in {"", "."}]
    name = re.sub(r"(_work)?\.csv$", "", parts[-1], flags=re.IGNORECASE) if parts else ""
    return {"Playlist": name, **config}


def upgrade_config(config_path: Path) -> None:
    """Replace the old CSV settings in the config file with the playlist name."""
    config = load_config(config_path)
    if not config or not ({"CsvPath", "CsvFolder"} & config.keys()):
        return
    upgraded = {k: v for k, v in carry_over_playlist(config).items() if k not in {"CsvPath", "CsvFolder"}}
    save_config(config_path, upgraded)


def save_config(config_path: Path, config: Dict[str, Any]) -> None:
    temp_path = config_path.with_suffix(".json.tmp")
    temp_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    replace_with_retry(temp_path, config_path)


def settings_from_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """DEFAULTS overlaid with any known keys from the config file.

    DownloadEnabled isn't read from the file: downloading is always on unless a job asks for
    --resolve-only (the app's Find matches), so an old config can't quietly stop downloads.
    """
    config = carry_over_playlist(config)
    settings: Dict[str, Any] = dict(DEFAULTS)
    for key in settings:
        if key in config and key != "DownloadEnabled":
            settings[key] = config[key]
    return settings


def apply_default_cookies(settings: Dict[str, Any], script_dir: Path) -> None:
    """Use the repo's cookies file when no cookie source is configured."""
    if str(settings.get("CookiesFromBrowser") or "").strip() or str(settings.get("CookiesFile") or "").strip():
        return
    default_cookies_path = (script_dir / DEFAULT_COOKIES_FILENAME).resolve()
    if default_cookies_path.exists():
        settings["CookiesFile"] = str(default_cookies_path)


def resolve_cookies_file(script_dir: Path, settings: Dict[str, Any]) -> Optional[Path]:
    """Resolved CookiesFile path, or None when unset. Raises RuntimeError if it doesn't exist."""
    value = str(settings.get("CookiesFile") or "").strip()
    if not value:
        return None
    path = resolve_input_path(script_dir, value)
    if not path.exists():
        raise RuntimeError(f"Cookies file not found: {path}")
    return path


def setup_ffmpeg(script_dir: Path, settings: Dict[str, Any]) -> None:
    """Put FfmpegPath (if set) first on PATH, then check ffmpeg and ffprobe are findable. Raises RuntimeError."""
    value = str(settings.get("FfmpegPath") or "").strip()
    if value:
        folder = resolve_input_path(script_dir, value)
        if folder.is_file():
            folder = folder.parent
        if not folder.is_dir():
            raise RuntimeError(f"FfmpegPath folder not found: {folder}")
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")

    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if missing:
        where = f"in FfmpegPath ({folder}) or on PATH" if value else "on PATH"
        raise RuntimeError(
            f"{' and '.join(missing)} not found {where}. Install ffmpeg (https://www.gyan.dev/ffmpeg/builds/) "
            'and add its bin folder to PATH, or set "FfmpegPath" in downloader.config.json.'
        )


def _setting_float(settings: Dict[str, Any], key: str) -> float:
    value = settings.get(key)
    if value is None or str(value).strip() == "":
        return float(DEFAULTS[key])
    return float(value)


def ydl_kwargs_from_settings(script_dir: Path, settings: Dict[str, Any]) -> Dict[str, Any]:
    """Keyword arguments for the yt_dlp_interface helpers. Raises RuntimeError for a missing cookies file."""
    return {
        "cookies_from_browser": str(settings.get("CookiesFromBrowser") or "").strip(),
        "cookies_file": resolve_cookies_file(script_dir, settings),
        "sleep_requests": _setting_float(settings, "SleepRequests"),
        "limit_rate": str(settings.get("LimitRate") or "").strip(),
        "throttled_rate": str(settings.get("ThrottledRate") or "").strip(),
        "sleep_interval": _setting_float(settings, "SleepInterval"),
        "max_sleep_interval": _setting_float(settings, "MaxSleepInterval"),
    }


def load_settings(script_dir: Path, config_path_value: str) -> Dict[str, Any]:
    """Load the config file into settings, apply the default cookies file and set up ffmpeg. Raises RuntimeError."""
    config = load_config(resolve_input_path(script_dir, config_path_value))
    settings = settings_from_config(config)
    apply_default_cookies(settings, script_dir)
    setup_ffmpeg(script_dir, settings)
    return settings


def merged_settings(args: argparse.Namespace, config: Dict[str, Any]) -> Dict[str, Any]:
    settings = settings_from_config(config)

    arg_map = {
        "DurationTolerance": args.duration_tolerance,
        "SearchResults": args.search_results,
        "DownloadEnabled": args.download_enabled,
        "ForceRedownload": args.force_redownload,
        "Limit": args.limit,
        "SleepRequests": args.sleep_requests,
        "LimitRate": args.limit_rate,
        "ThrottledRate": args.throttled_rate,
        "SleepInterval": args.sleep_interval,
        "MaxSleepInterval": args.max_sleep_interval,
        "IdOrder": args.id_order,
        "CookiesFromBrowser": args.cookies_from_browser,
        "CookiesFile": args.cookies_file,
        "FfmpegPath": args.ffmpeg_path,
    }

    for key, value in arg_map.items():
        if value is not None:
            settings[key] = value

    return settings


def resolve_input_path(script_dir: Path, value: str) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = script_dir / candidate
    return candidate.resolve()
