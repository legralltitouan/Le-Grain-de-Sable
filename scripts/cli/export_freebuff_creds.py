#!/usr/bin/env python3
"""Wrapper fin : scripts/cli/export_freebuff_creds.py -> grain_de_sable.agents.freebuff_creds."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.agents.freebuff_creds import export_main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(export_main())
