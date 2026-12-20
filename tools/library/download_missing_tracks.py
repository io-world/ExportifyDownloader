#!/usr/bin/env python3
"""Root entrypoint wrapper for downloading every track that has no MP3 yet."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from exportify_downloader.scripts.download_missing_tracks import main


if __name__ == "__main__":
    raise SystemExit(main())
