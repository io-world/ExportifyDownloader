"""File and folder settings: a Windows Browse dialog, and the full path each setting points at."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from ..launcher.config import DEFAULT_COOKIES_FILENAME, resolve_input_path

# The dialog runs in its own Python, because Tk must own its thread and the server's threads come and go.
_DIALOG = r"""
import sys
import tkinter as tk
from tkinter import filedialog

kind, start, title = sys.argv[1:4]
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)  # open in front of the browser
root.update()
if kind == "file":
    path = filedialog.askopenfilename(
        parent=root, title=title, initialdir=start or None,
        filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
    )
else:
    path = filedialog.askdirectory(parent=root, title=title, initialdir=start or None, mustexist=True)
sys.stdout.write(path or "")
"""

_one_dialog = threading.Lock()


class BrowseBusy(RuntimeError):
    pass


def browse(kind: Literal["file", "folder"], title: str, start: Optional[Path]) -> Optional[str]:
    """Show a Windows Open dialog on this PC. The chosen full path, or None when cancelled."""
    if not _one_dialog.acquire(blocking=False):
        raise BrowseBusy("A Browse window is already open. It may be behind the browser.")
    try:
        start_dir = ""
        if start is not None:
            folder = start if start.is_dir() else start.parent
            if folder.is_dir():
                start_dir = str(folder)
        result = subprocess.run(
            [sys.executable, "-c", _DIALOG, kind, start_dir, title],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            last = (result.stderr.strip().splitlines() or [""])[-1]
            raise RuntimeError(f"The Browse window couldn't open. {last}".strip())
        chosen = result.stdout.strip()
        return str(Path(chosen)) if chosen else None
    finally:
        _one_dialog.release()


def start_folder(root: Path, value: str) -> Path:
    """Where Browse opens: next to the current value, or the project folder."""
    return resolve_input_path(root, value) if value.strip() else root


def describe_cookies(root: Path, value: str, from_browser: str) -> Dict[str, Any]:
    value = value.strip()
    if value:
        path = resolve_input_path(root, value)
        if path.is_file():
            return {"path": str(path), "ok": True, "note": ""}
        return {"path": str(path), "ok": False, "note": "This file doesn't exist."}
    if from_browser.strip():
        return {"path": "", "ok": True, "note": f"Not used: cookies come from {from_browser.strip()}."}
    default = (root / DEFAULT_COOKIES_FILENAME).resolve()
    if default.is_file():
        return {"path": str(default), "ok": True, "note": "Empty, so the project's cookies file is used."}
    return {"path": "", "ok": True, "note": "No cookies are used."}


def describe_ffmpeg(root: Path, value: str) -> Dict[str, Any]:
    value = value.strip()
    if value:
        folder = resolve_input_path(root, value)
        if folder.is_file():
            folder = folder.parent
        if not folder.is_dir():
            return {"path": str(folder), "ok": False, "note": "This folder doesn't exist."}
        missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name, path=str(folder)) is None]
        if missing:
            verb = "isn't" if len(missing) == 1 else "aren't"
            return {"path": str(folder), "ok": False, "note": f"{' and '.join(missing)} {verb} in this folder."}
        return {"path": str(folder), "ok": True, "note": ""}
    found = shutil.which("ffmpeg")
    if found:
        return {"path": str(Path(found).resolve().parent), "ok": True, "note": "Empty, so the FFmpeg Windows finds is used."}
    return {"path": "", "ok": False, "note": "FFmpeg isn't installed where Windows can find it. Choose its folder."}
