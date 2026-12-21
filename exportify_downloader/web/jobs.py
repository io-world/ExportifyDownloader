"""Run downloads, matching and tag refreshes one at a time, each in its own process, and keep a live log."""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
import threading
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Deque, Dict, Iterator, List, Optional

from ..core.downloader import EXIT_STOPPED_EARLY

RESOLVER_STOPPED = 2
# Kept in the log file but too noisy for the live log.
HIDDEN_LINES = re.compile(r"\[\d+\] skip: (?:already downloaded|already has a match|no longer in playlist)|\[download\]\s+[\d.]+% of .* ETA ")
JOB_LABELS = {
    "download": "Download",
    "find": "Find matches",
    "retry_failed": "Retry failed songs",
    "match": "Search again",
    "match_ai": "Search again with AI",
    "tags": "Refresh tags",
}
# Jobs that run the downloader, and so share its progress lines and exit codes.
# "find" runs it in match-only mode: it saves matches and downloads nothing.
DOWNLOADS = {"download", "find", "retry_failed"}
RATE_LIMIT_NOTE = "Stopped early: YouTube is limiting requests or the network is down. Try again later."


class JobsBusy(Exception):
    pass


class JobManager:
    def __init__(self, root: Path, config_path: Path, log_dir: Path) -> None:
        self.root = root
        self.config_path = config_path
        self.log_dir = log_dir
        self._lock = threading.RLock()
        self._queue: List[Dict[str, Any]] = []
        self._active: Optional[Dict[str, Any]] = None
        self._process: Optional["subprocess.Popen[str]"] = None
        self._stopping = False
        self._finished: Deque[Dict[str, Any]] = deque(maxlen=20)
        self._lines: Deque[Dict[str, Any]] = deque(maxlen=2000)
        self._line_number = 0
        self._next_id = 1
        self._held = False
        self.version = 0

    @property
    def busy(self) -> bool:
        return self._active is not None or bool(self._queue)

    @contextmanager
    def idle(self) -> Iterator[None]:
        """Hold off new jobs while the library is imported into, scanned or restored. Raises JobsBusy if one is running."""
        with self._lock:
            if self.busy:
                raise JobsBusy()
            yield

    @contextmanager
    def hold(self) -> Iterator[None]:
        """Keep jobs from starting, such as while yt-dlp updates. New ones wait in the queue and start
        afterwards. Unlike idle(), the rest of the app keeps working. Raises JobsBusy if one is running."""
        with self._lock:
            if self.busy:
                raise JobsBusy()
            self._held = True
        try:
            yield
        finally:
            with self._lock:
                self._held = False
                if self._active is None and self._queue:
                    self._start_next()

    def add(self, kind: str, playlist_id: str, name: str, limit: int = 0, scheduled: bool = False) -> None:
        """Queue a job, unless the same job for the same playlist is already waiting or running."""
        with self._lock:
            waiting = [self._active, *self._queue]
            if any(j and j["kind"] == kind and j["playlistId"] == playlist_id for j in waiting):
                return
            self._queue.append(
                {
                    "id": self._next_id,
                    "kind": kind,
                    "label": JOB_LABELS[kind] + (" (scheduled)" if scheduled else ""),
                    "playlistId": playlist_id,
                    "name": name,
                    "limit": limit,
                    "current": "",
                    "done": 0,
                    "problems": 0,
                }
            )
            self._next_id += 1
            self.version += 1
            if self._active is None and not self._held:
                self._start_next()

    def stop(self) -> None:
        with self._lock:
            self._queue.clear()
            self.version += 1
            if self._active is None:
                return
            self._stopping = True
            process = self._process
        if process is not None:
            self._kill(process)
        # Otherwise the job is still starting; _run sees _stopping and ends it.

    @staticmethod
    def _kill(process: "subprocess.Popen[str]") -> None:
        # A download starts a child process, so end the whole tree.
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        else:
            process.terminate()

    def snapshot(self, after_line: int) -> Dict[str, Any]:
        with self._lock:
            return {
                "active": self._public(self._active),
                "queue": [self._public(job) for job in self._queue],
                "finished": list(self._finished)[::-1],
                "lines": [line for line in self._lines if line["n"] > after_line],
                "stopping": self._stopping,
            }

    @staticmethod
    def _public(job: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return None if job is None else {k: v for k, v in job.items() if k != "limit"}

    def _command(self, job: Dict[str, Any]) -> List[str]:
        kind, playlist = job["kind"], f"id:{job['playlistId']}"
        config = ["--config-path", str(self.config_path)]
        if kind == "tags":
            return [sys.executable, "-u", "-m", "exportify_downloader.scripts.refresh_tags", playlist, *config]
        module = "exportify_downloader.launcher.main" if kind in DOWNLOADS else "exportify_downloader.scripts.ai_track_resolver"
        command = [sys.executable, "-u", "-m", module, *config, "--playlist", playlist]
        if kind == "find":
            command.append("--resolve-only")
        if kind == "retry_failed":
            command.append("--retry-errors")
        if kind == "match":
            command.append("--no-ai")
        if job["limit"]:
            command += ["--limit", str(job["limit"])]
        return command

    def _start_next(self) -> None:
        """Caller holds the lock."""
        if not self._queue:
            return
        job = self._active = self._queue.pop(0)
        self._stopping = False
        threading.Thread(target=self._run, args=(job,), daemon=True).start()

    def _run(self, job: Dict[str, Any]) -> None:
        code = 1
        self._log(f"--- {job['label']}: {job['name']} ---")
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            with (self.log_dir / f"app_{stamp}_{job['id']}.txt").open("w", encoding="utf-8") as log_file:
                with self._lock:
                    if self._stopping:
                        return
                    process = self._process = subprocess.Popen(
                        self._command(job),
                        cwd=self.root,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                assert process.stdout is not None
                for raw in process.stdout:
                    log_file.write(raw)
                    log_file.flush()
                    self._handle_line(job, raw.rstrip())
                code = process.wait()
        except Exception as exc:  # noqa: BLE001 - a failed job must not block the queue
            self._log(f"Could not run this job: {exc}")
        finally:
            self._finish(job, code)

    def _finish(self, job: Dict[str, Any], code: int) -> None:
        if job["kind"] == "tags":
            limited = False
        else:
            limited = code == (EXIT_STOPPED_EARLY if job["kind"] in DOWNLOADS else RESOLVER_STOPPED)
        with self._lock:
            if self._stopping:
                result, note = "stopped", "Stopped by you."
            elif code == 0:
                result, note = "finished", ""
            elif limited:
                result, note = "limited", RATE_LIMIT_NOTE
                self._queue.clear()
            else:
                result, note = "failed", "This job failed. The log has the details."
            self._log(note or "Finished.")
            self._finished.append({**(self._public(job) or {}), "result": result, "note": note})
            self._active = None
            self._process = None
            self._stopping = False
            self.version += 1
            self._start_next()

    def _handle_line(self, job: Dict[str, Any], line: str) -> None:
        if not line.strip() or HIDDEN_LINES.match(line):
            return
        body = re.sub(r"^\[\d+\]\s*", "", line)
        with self._lock:
            if job["kind"] == "tags":
                tagged = re.match(r"tagged: (.+)$", body)
                if tagged:
                    job["current"] = tagged.group(1)
                    job["done"] += 1
                elif body.startswith("error: "):
                    job["problems"] += 1
            elif job["kind"] in DOWNLOADS:
                current = re.match(
                    r"(?:checking|downloading|using saved resolution|retrying saved resolution): (.+?)(?: <- .*)?$",
                    body,
                )
                if current:
                    job["current"] = current.group(1)
                elif body.startswith("downloaded: ") or body.startswith("resolved: "):
                    job["done"] += 1
                elif re.match(r"(unresolved|error|rate-limited|network error): ", body):
                    job["problems"] += 1
            elif re.match(r"\[\d+\] ", line):
                job["current"] = body
            elif line.startswith("    resolved ["):
                job["done"] += 1
            elif line.startswith("    still unresolved"):
                job["problems"] += 1
            self._log(line)

    def _log(self, line: str) -> None:
        with self._lock:
            self._line_number += 1
            self._lines.append({"n": self._line_number, "text": line})
            self.version += 1
