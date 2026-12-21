"""Scheduled jobs: stored in schedules.json, run by a background thread while the app is open.

A run that's missed because the app was closed is skipped, not caught up later. Times are local.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

KINDS = ("download", "find", "retry_failed", "match", "match_ai", "tags")
# How late the app may notice a run and still start it. Later than this, the run counts as missed.
GRACE = dt.timedelta(minutes=2)
TICK_SECONDS = 30
HOUSEKEEPING_EVERY = dt.timedelta(days=1)
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _parse(value: Optional[str]) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _stamp(value: dt.datetime) -> str:
    return value.replace(microsecond=0).isoformat()


# ---------- timing ----------


def clean_timing(timing: Any) -> Dict[str, Any]:
    """A checked copy of a timing. Raises ValueError with a message for the app."""
    if not isinstance(timing, dict):
        raise ValueError("Choose when the schedule runs.")
    every = timing.get("every")
    if every == "hours":
        hours = timing.get("hours")
        if not isinstance(hours, int) or isinstance(hours, bool) or not 1 <= hours <= 168:
            raise ValueError("Every how many hours must be a whole number from 1 to 168.")
        return {"every": "hours", "hours": hours}
    if every not in ("day", "week"):
        raise ValueError("Choose every few hours, daily or weekly.")
    time = str(timing.get("time") or "")
    if not TIME.match(time):
        raise ValueError("Enter the time as hours and minutes, such as 03:00.")
    if every == "day":
        return {"every": "day", "time": time}
    days = timing.get("days")
    if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
        raise ValueError("Choose at least one day of the week.")
    return {"every": "week", "days": sorted(set(days)), "time": time}


def slot_after(timing: Dict[str, Any], after: dt.datetime) -> dt.datetime:
    """The first time the schedule runs strictly after `after`."""
    if timing["every"] == "hours":
        return after + dt.timedelta(hours=timing["hours"])
    hour, minute = (int(part) for part in timing["time"].split(":"))
    candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= after:
        candidate += dt.timedelta(days=1)
    if timing["every"] == "week":
        while candidate.weekday() not in timing["days"]:
            candidate += dt.timedelta(days=1)
    return candidate


def next_slot(schedule: Dict[str, Any], now: dt.datetime) -> dt.datetime:
    """The schedule's next run: the first slot after it was saved or last ran, skipping missed ones.

    It may be up to GRACE in the past, which means it's due now.
    """
    since = _parse(schedule.get("since")) or now
    ran = _parse(schedule.get("scheduledAt"))
    reference = max(since, ran) if ran else since
    slot = slot_after(schedule["timing"], reference)
    while slot + GRACE < now:
        slot = slot_after(schedule["timing"], slot)
    return slot


# ---------- storage ----------


class ScheduleStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def load(self) -> List[Dict[str, Any]]:
        with self.lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return []
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"{self.path.name} couldn't be read ({exc}).") from exc
            return data if isinstance(data, list) else []

    def save(self, schedules: List[Dict[str, Any]]) -> None:
        with self.lock:
            temp = self.path.with_name(self.path.name + ".tmp")
            temp.write_text(json.dumps(schedules, indent=2), encoding="utf-8")
            os.replace(temp, self.path)

    def get(self, schedule_id: str) -> Optional[Dict[str, Any]]:
        return next((s for s in self.load() if s["id"] == schedule_id), None)

    def put(self, schedule: Dict[str, Any]) -> None:
        with self.lock:
            schedules = self.load()
            for index, existing in enumerate(schedules):
                if existing["id"] == schedule["id"]:
                    schedules[index] = schedule
                    break
            else:
                schedules.append(schedule)
            self.save(schedules)

    def delete(self, schedule_id: str) -> bool:
        with self.lock:
            schedules = self.load()
            kept = [s for s in schedules if s["id"] != schedule_id]
            self.save(kept)
            return len(kept) != len(schedules)


def clean_schedule(data: Dict[str, Any], playlist_ids: set[str]) -> Dict[str, Any]:
    """The editable fields of a schedule, checked. Raises ValueError with a message for the app."""
    name = str(data.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("Give the schedule a name of up to 80 characters.")
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError("Choose which job the schedule runs.")
    every_playlist = bool(data.get("all"))
    ids: List[str] = []
    if not every_playlist:
        raw = data.get("playlistIds")
        if not isinstance(raw, list) or not raw:
            raise ValueError("Choose at least one playlist, or All playlists.")
        ids = list(dict.fromkeys(str(value) for value in raw))
        unknown = [value for value in ids if value not in playlist_ids]
        if unknown:
            raise ValueError("One of the chosen playlists isn't in the library any more.")
    return {
        "name": name,
        "kind": kind,
        "all": every_playlist,
        "playlistIds": ids,
        "timing": clean_timing(data.get("timing")),
        "paused": bool(data.get("paused")),
    }


# ---------- running ----------

# (kind, playlist id, playlist name, scheduled) -> queued
AddJob = Callable[[str, str, str, bool], None]


class Scheduler:
    def __init__(
        self,
        store: ScheduleStore,
        playlists: Callable[[], List[Tuple[str, str]]],
        add_job: AddJob,
        housekeeping: Callable[[], None],
    ) -> None:
        self.store = store
        self.playlists = playlists
        self.add_job = add_job
        self.housekeeping = housekeeping
        self._stop = threading.Event()
        self._last_housekeeping: Optional[dt.datetime] = None
        self._thread: Optional[threading.Thread] = None

    # -- editing --

    def create(self, data: Dict[str, Any], now: Optional[dt.datetime] = None) -> Dict[str, Any]:
        fields = clean_schedule(data, self._ids())
        now = now or dt.datetime.now()
        schedule = {"id": uuid.uuid4().hex[:12], **fields, "since": _stamp(now), "scheduledAt": None, "lastRun": None}
        self.store.put(schedule)
        return schedule

    def update(self, schedule_id: str, data: Dict[str, Any], now: Optional[dt.datetime] = None) -> Dict[str, Any]:
        with self.store.lock:
            old = self.store.get(schedule_id)
            if old is None:
                raise KeyError(schedule_id)
            fields = clean_schedule(data, self._ids())
            schedule = {**old, **fields}
            now = now or dt.datetime.now()
            # A new timetable, or picking up again after a pause, counts from now.
            if fields["timing"] != old["timing"] or (old.get("paused") and not fields["paused"]):
                schedule["since"] = _stamp(now)
                schedule["scheduledAt"] = None
            self.store.put(schedule)
            return schedule

    def describe(self, now: Optional[dt.datetime] = None) -> List[Dict[str, Any]]:
        """Every schedule with when it runs next (None while paused)."""
        now = now or dt.datetime.now()
        result = []
        for schedule in self.store.load():
            upcoming = None if schedule.get("paused") else _stamp(max(next_slot(schedule, now), now))
            result.append({**schedule, "nextRun": upcoming})
        return result

    # -- running --

    def run(self, schedule: Dict[str, Any], now: dt.datetime, manual: bool) -> Dict[str, Any]:
        """Queue the schedule's jobs. Playlists that are gone are skipped."""
        names = dict(self.playlists())
        wanted = list(names) if schedule.get("all") else schedule.get("playlistIds", [])
        queued = 0
        for playlist_id in wanted:
            if playlist_id in names:
                self.add_job(schedule["kind"], playlist_id, names[playlist_id], True)
                queued += 1
        last = {"at": _stamp(now), "queued": queued, "skipped": len(wanted) - queued, "manual": manual}
        with self.store.lock:
            current = self.store.get(schedule["id"])
            if current is not None:
                current["lastRun"] = last
                self.store.put(current)
        return last

    def tick(self, now: Optional[dt.datetime] = None) -> int:
        """Start every schedule that's due. Returns how many started."""
        now = now or dt.datetime.now()
        started = 0
        for schedule in self.store.load():
            if schedule.get("paused"):
                continue
            slot = next_slot(schedule, now)
            if slot > now:
                continue
            with self.store.lock:
                current = self.store.get(schedule["id"])
                if current is None:
                    continue
                current["scheduledAt"] = _stamp(slot)  # the slot, so "every N hours" doesn't drift
                self.store.put(current)
            self.run(current, now, manual=False)
            started += 1
        return started

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = dt.datetime.now()
            try:
                self.tick(now)
            except Exception as exc:  # noqa: BLE001 - a bad schedule must not stop the others for good
                print(f"Schedules: {exc}", flush=True)
            if self._last_housekeeping is None or now - self._last_housekeeping >= HOUSEKEEPING_EVERY:
                self._last_housekeeping = now
                try:
                    self.housekeeping()
                except Exception as exc:  # noqa: BLE001
                    print(f"Cleanup: {exc}", flush=True)
            self._stop.wait(TICK_SECONDS)

    def _ids(self) -> set[str]:
        return {playlist_id for playlist_id, _ in self.playlists()}
