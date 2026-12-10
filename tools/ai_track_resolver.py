#!/usr/bin/env python3
"""Root entrypoint wrapper for the AI track resolver (second pass on unresolved rows)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from exportify_downloader.scripts.ai_track_resolver import main


if __name__ == "__main__":
    raise SystemExit(main())
