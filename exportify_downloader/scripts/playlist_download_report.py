#!/usr/bin/env python3
"""Report playlist download state and export the tracks whose audio is missing."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Counter as CounterType, Dict, List

from ..core.csv_work_state import (
    OUTPUT_FOLDER_COLUMN,
    STATUS_DOWNLOADED,
    STATUS_ERROR,
    STATUS_RESOLVED,
    STATUS_RETRY,
    STATUS_UNRESOLVED,
    is_removed,
    write_csv,
)
from ..core.library_db import PROJECT_ROOT, playlist_label
from ..launcher.main import choose_playlists, open_library_or_explain

BLANK_STATUS = "blank"
KNOWN_STATUS_ORDER = [
    BLANK_STATUS,
    STATUS_RESOLVED,
    STATUS_DOWNLOADED,
    STATUS_UNRESOLVED,
    STATUS_ERROR,
    STATUS_RETRY,
]


@dataclass
class PlaylistReport:
    name: str
    total: int
    completed: int
    downloaded: int
    status_counts: CounterType[str]

    @property
    def percent(self) -> float:
        return self.completed / self.total * 100.0 if self.total else 0.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playlist", action="append", default=[], help="Playlist name; can be repeated (default: all).")
    parser.add_argument(
        "--csv-out",
        type=Path,
        default=None,
        help="Output CSV path (default: run_logs/playlist_download_report_<timestamp>.csv).",
    )
    parser.add_argument("--include-empty", action="store_true", help="Include playlists with no tracks.")
    return parser.parse_args()


def has_downloaded_file(row: Dict[str, str]) -> bool:
    return row["download_status"] == STATUS_DOWNLOADED and bool(row["output_file"]) and Path(row["output_file"]).exists()


def format_status_counts(status_counts: CounterType[str]) -> str:
    return " ".join(f"{name}={status_counts.get(name, 0)}" for name in KNOWN_STATUS_ORDER)


def main() -> int:
    args = parse_args()
    db = open_library_or_explain()
    if db is None:
        return 1
    try:
        playlists = choose_playlists(db, args.playlist)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    reports: List[PlaylistReport] = []
    columns: List[str] = []
    missing: List[Dict[str, str]] = []
    for playlist in playlists:
        playlist_columns, rows = db.export_rows(playlist["id"])
        rows = [row for row in rows if not is_removed(row)]
        if not rows and not args.include_empty:
            continue
        columns += [column for column in playlist_columns if column not in columns]
        without_file = [row for row in rows if not has_downloaded_file(row)]
        for row in without_file:
            missing.append({**row, OUTPUT_FOLDER_COLUMN: str(db.output_dir(playlist))})
        counts = Counter(row["download_status"] or BLANK_STATUS for row in rows)
        reports.append(
            PlaylistReport(
                playlist_label(playlist), len(rows), len(rows) - len(without_file), counts[STATUS_DOWNLOADED], counts
            )
        )
    if not reports:
        print("There are no playlists with tracks in the library.")
        return 0

    total = sum(report.total for report in reports)
    completed = sum(report.completed for report in reports)
    downloaded = sum(report.downloaded for report in reports)
    print(
        f"Summary: playlists={len(reports)} "
        f"fully_complete={sum(report.total > 0 and report.completed == report.total for report in reports)} "
        f"completed={completed}/{total} "
        f"missing_files={downloaded - completed}"
    )
    print(f"Statuses: {format_status_counts(sum((report.status_counts for report in reports), Counter()))}\n")
    for report in reports:
        print(
            f"{report.name}: completed={report.completed}/{report.total} "
            f"pending={report.total - report.completed} "
            f"missing_files={report.downloaded - report.completed} "
            f"percent={report.percent:.1f}%"
        )
        print(f"  statuses: {format_status_counts(report.status_counts)}")

    csv_out = args.csv_out or (
        PROJECT_ROOT / "run_logs" / f"playlist_download_report_{datetime.now():%Y%m%d_%H%M%S}.csv"
    )
    try:
        csv_out.parent.mkdir(parents=True, exist_ok=True)
        for row in missing:
            for column in columns:
                row.setdefault(column, "")
        write_csv(csv_out, [*columns, OUTPUT_FOLDER_COLUMN], missing)
    except OSError as exc:
        print(f"Could not write the report CSV: {exc}", file=sys.stderr)
        return 1
    print(f"\nTracks needing download: {len(missing)}")
    print(f"Playlist download report CSV: {csv_out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
