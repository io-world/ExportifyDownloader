"""What version each part of the app is on, which are out of date, and updating yt-dlp."""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.postgres import HIDDEN, Server

# Python packages the app uses, grouped as the Versions page shows them.
DOWNLOADER_PACKAGES = [
    ("yt-dlp", "Finds and downloads the songs from YouTube."),
    ("yt-dlp-ejs", "Lets yt-dlp answer YouTube's checks when you use cookies."),
    ("deno", "Runs those checks for yt-dlp-ejs."),
    ("mutagen", "Writes the tags and artwork into the MP3s."),
]
APP_PACKAGES = [
    ("fastapi", "The app's server."),
    ("uvicorn", "Runs the server."),
    ("psycopg", "Talks to the library database."),
    ("anthropic", "Search again with AI. Optional."),
]
YT_DLP_GIT = "git+https://github.com/yt-dlp/yt-dlp.git"
LATEST_FOR = 6 * 60 * 60  # how long a "latest version" lookup is kept, in seconds
LOOKUP_TIMEOUT = 6
UPDATE_TIMEOUT = 600


class UpdateBusy(RuntimeError):
    """An update is already running."""


def _newer(latest: str, installed: str) -> bool:
    """Whether `latest` is a newer version than `installed`."""
    try:
        from pip._vendor.packaging.version import Version  # pip is always in the venv

        return Version(latest) > Version(installed)
    except Exception:
        def parts(text: str) -> Tuple[int, ...]:
            return tuple(int(n) for n in re.findall(r"\d+", text))

        return parts(latest) > parts(installed)


def _fetch_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "playlist-downloader", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=LOOKUP_TIMEOUT) as response:
        return json.load(response)


def _pypi_latest(name: str) -> str:
    return str(_fetch_json(f"https://pypi.org/pypi/{name}/json")["info"]["version"])


def _npm_latest(name: str) -> str:
    return str(_fetch_json(f"https://registry.npmjs.org/{name}/latest")["version"])


def _run(args: List[str], timeout: int = 15) -> str:
    """A program's output, or "" if it can't run."""
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, creationflags=HIDDEN, check=False,
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (result.stdout or result.stderr).strip() if result.returncode == 0 else ""


def _installed(name: str) -> Optional[str]:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


class Versions:
    def __init__(self, root: Path, ffmpeg_folder: Callable[[], str], jobs: Any) -> None:
        self.root = root
        self.ffmpeg_folder = ffmpeg_folder
        self.jobs = jobs
        self._latest: Dict[str, Tuple[float, Optional[str]]] = {}
        self._cache_lock = threading.Lock()
        self._update_lock = threading.Lock()

    # ---------- latest versions, looked up online and kept a few hours ----------

    def _lookup(self, keys: List[str], refresh: bool) -> Dict[str, Optional[str]]:
        """Latest versions for keys such as "pypi:yt-dlp" or "npm:react". None when it couldn't be checked."""
        now = time.time()
        with self._cache_lock:
            wanted = [k for k in keys if refresh or k not in self._latest or now - self._latest[k][0] > LATEST_FOR]

        def fetch(key: str) -> Tuple[str, Optional[str]]:
            source, name = key.split(":", 1)
            try:
                return key, (_pypi_latest(name) if source == "pypi" else _npm_latest(name))
            except Exception:
                return key, None

        if wanted:
            with ThreadPoolExecutor(max_workers=8) as pool:
                found = list(pool.map(fetch, wanted))
            with self._cache_lock:
                for key, version in found:
                    # A failed lookup is tried again next time instead of being kept.
                    if version is not None:
                        self._latest[key] = (now, version)
                    else:
                        self._latest.pop(key, None)
        with self._cache_lock:
            return {k: (self._latest[k][1] if k in self._latest else None) for k in keys}

    # ---------- what's installed ----------

    def _app(self) -> Dict[str, Any]:
        commit = _run(["git", "-C", str(self.root), "log", "-1", "--format=%h %cs"])
        version = ""
        if commit:
            short, date = commit.split(" ", 1)
            version = f"{date} ({short})"
        return {
            "name": "Playlist Downloader",
            "about": "This app. The date and code of its latest change.",
            "installed": version or "Unknown",
            "latest": None,
        }

    def _ffmpeg(self) -> Dict[str, Any]:
        folder = self.ffmpeg_folder()
        program = shutil.which("ffmpeg", path=folder) if folder else shutil.which("ffmpeg")
        first = _run([program, "-version"]).splitlines()[:1] if program else []
        match = re.search(r"ffmpeg version (\S+)", first[0]) if first else None
        # Builds add their name, as in 9.0.2-full_build-www.gyan.dev: show the number.
        number = re.match(r"n?(\d+(?:\.\d+)+)", match.group(1)) if match else None
        return {
            "name": "FFmpeg",
            "about": "Turns the downloads into MP3s.",
            "installed": (number.group(1) if number else match.group(1)) if match else "Not found",
            "latest": None,
            "problem": not match,
        }

    def _postgres(self) -> Dict[str, Any]:
        server = Server()
        text = _run([str(server.programs / "postgres.exe"), "--version"]) if server.installed else ""
        match = re.search(r"(\d+(?:\.\d+)*)", text)
        return {
            "name": "PostgreSQL",
            "about": "The library database.",
            "installed": match.group(1) if match else "Not found",
            "latest": None,
            "problem": not match,
        }

    def _frontend_packages(self) -> List[Tuple[str, Optional[str]]]:
        """The front end's packages and the version in node_modules (None when it isn't installed)."""
        folder = self.root / "frontend"
        try:
            package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        names = sorted({**package.get("dependencies", {}), **package.get("devDependencies", {})})
        found = []
        for name in names:
            try:
                installed = json.loads((folder / "node_modules" / name / "package.json").read_text(encoding="utf-8"))
                found.append((name, str(installed.get("version") or "") or None))
            except (OSError, ValueError):
                found.append((name, None))
        return found

    def describe(self, refresh: bool = False) -> Dict[str, Any]:
        frontend = self._frontend_packages()
        python_names = [name for name, _ in DOWNLOADER_PACKAGES + APP_PACKAGES]
        latest = self._lookup(
            [f"pypi:{name}" for name in python_names] + [f"npm:{name}" for name, _ in frontend], refresh
        )

        def package(name: str, about: str) -> Dict[str, Any]:
            installed = _installed(name)
            newest = latest[f"pypi:{name}"]
            return {
                "name": name,
                "about": about,
                "installed": installed or "Not installed",
                "latest": newest,
                "outdated": bool(installed and newest and _newer(newest, installed)),
                "problem": installed is None and name != "anthropic",
            }

        downloader = [package(name, about) for name, about in DOWNLOADER_PACKAGES]
        downloader[0]["update"] = True  # yt-dlp: the one the Versions page can update
        downloader.append(self._ffmpeg())
        sections = [
            {"title": "Downloading", "items": downloader},
            {
                "title": "App",
                "items": [
                    self._app(),
                    {"name": "Python", "about": "Runs the app.", "installed": platform.python_version(), "latest": None},
                    *[package(name, about) for name, about in APP_PACKAGES],
                    self._postgres(),
                ],
            },
            {
                "title": "App screen",
                "note": "Built into the app's pages. Updating these is a job for whoever maintains the code.",
                "items": [
                    {
                        "name": name,
                        "about": "",
                        "installed": installed or "Not installed",
                        "latest": latest[f"npm:{name}"],
                        "outdated": bool(installed and latest[f"npm:{name}"] and _newer(latest[f"npm:{name}"], installed)),
                    }
                    for name, installed in frontend
                ],
            },
        ]
        checked = any(v is not None for v in latest.values())
        return {"sections": sections, "checked": checked, "updating": self._update_lock.locked()}

    # ---------- updating yt-dlp ----------

    def update_yt_dlp(self) -> Dict[str, Any]:
        """Install the newest yt-dlp. Raises JobsBusy while a job runs, UpdateBusy if an update already is."""
        if not self._update_lock.acquire(blocking=False):
            raise UpdateBusy()
        try:
            before = _installed("yt-dlp")
            # The same source as requirements.txt: GitHub gets YouTube fixes days before a release.
            source = [YT_DLP_GIT, "--force-reinstall", "--no-deps"] if shutil.which("git") else ["yt-dlp"]
            with self.jobs.hold():  # no download starts while its files are replaced
                try:
                    result = subprocess.run(
                        [sys.executable, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", *source],
                        capture_output=True, text=True, timeout=UPDATE_TIMEOUT, creationflags=HIDDEN, check=False,
                        encoding="utf-8", errors="replace",
                    )
                    ok, output = result.returncode == 0, (result.stdout + result.stderr).strip()
                except subprocess.TimeoutExpired:
                    ok, output = False, "The update took more than 10 minutes and was stopped."
            after = _installed("yt-dlp")
            with self._cache_lock:
                self._latest.pop("pypi:yt-dlp", None)
            return {
                "ok": ok,
                "before": before,
                "after": after,
                # The last lines say what went wrong, if anything.
                "output": "\n".join(output.splitlines()[-15:]),
            }
        finally:
            self._update_lock.release()
