#!/usr/bin/env python3
"""Root entrypoint wrapper for rewriting tags and artwork of downloaded MP3s."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from exportify_downloader.scripts.reconcile_metadata import main


if __name__ == "__main__":
    raise SystemExit(main())
