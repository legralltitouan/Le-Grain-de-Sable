#!/usr/bin/env python3
"""Wrapper fin : scripts/cli/youtube_oauth.py -> grain_de_sable.publish.oauth."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.publish.oauth import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
