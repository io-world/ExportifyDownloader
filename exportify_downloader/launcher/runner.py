#!/usr/bin/env python3
"""Downloader process invocation helpers."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from ..core.downloader import EXIT_STOPPED_EARLY
from ..core.library_db import playlist_label
from .config import resolve_cookies_file


def invoke_download(
    script_dir: Path, playlist: Any, settings: Dict[str, Any], current: int, total: int, retry_errors: bool = False
) -> int:
    arguments: List[str] = [
        "-m",
        "exportify_downloader.core.downloader",
        str(playlist["id"]),
        "--duration-tolerance",
        str(settings["DurationTolerance"]),
        "--search-results",
        str(settings["SearchResults"]),
        "--limit",
        str(settings["Limit"]),
        "--sleep-requests",
        str(settings["SleepRequests"]),
        "--sleep-interval",
        str(settings["SleepInterval"]),
        "--max-sleep-interval",
        str(settings["MaxSleepInterval"]),
        "--id-order",
        str(settings["IdOrder"]),
    ]

    if not settings["DownloadEnabled"]:
        arguments.append("--resolve-only")

    if settings["LimitRate"]:
        arguments.extend(["--limit-rate", str(settings["LimitRate"])])

    if settings["ThrottledRate"]:
        arguments.extend(["--throttled-rate", str(settings["ThrottledRate"])])

    if settings["ForceRedownload"]:
        arguments.append("--force-redownload")

    if retry_errors:
        arguments.append("--retry-errors")

    if settings["CookiesFromBrowser"]:
        arguments.extend(["--cookies-from-browser", str(settings["CookiesFromBrowser"])])

    cookies_file_path = resolve_cookies_file(script_dir, settings)
    if cookies_file_path is not None:
        arguments.extend(["--cookies-file", str(cookies_file_path)])

    name = playlist_label(playlist)
    print(f"\n[{current}/{total}] Starting: {name}")
    print(
        "  Settings: "
        f"tolerance={settings['DurationTolerance']} "
        f"searchResults={settings['SearchResults']} "
        f"downloadEnabled={settings['DownloadEnabled']} "
        f"limit={settings['Limit']} "
        f"sleepRequests={settings['SleepRequests']} "
        f"sleepInterval={settings['SleepInterval']} "
        f"maxSleepInterval={settings['MaxSleepInterval']} "
        f"limitRate={settings['LimitRate']} "
        f"throttledRate={settings['ThrottledRate']} "
        f"idOrder={settings['IdOrder']} "
        f"forceRedownload={settings['ForceRedownload']}"
    )

    proc = subprocess.run([sys.executable, "-u", *arguments], check=False, cwd=script_dir)
    if proc.returncode == 0:
        print(f"Completed: {name}")
        return 0

    if proc.returncode == EXIT_STOPPED_EARLY:
        print(f"Stopped early: {name} (rate limit or network failure)")
    else:
        print(f"Failed: {name} (exit code {proc.returncode})")
    return int(proc.returncode)
