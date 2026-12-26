#!/usr/bin/env python3
"""Shim de compatibilite temporaire : scripts/review_sheets.py -> grain_de_sable.qc.review_sheets."""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.qc.review_sheets import main  # noqa: E402

if __name__ == "__main__":
    warnings.warn(
        "scripts/review_sheets.py est un shim temporaire ; utilisez `gds` ou `python -m grain_de_sable.qc.review_sheets`.",
        DeprecationWarning,
        stacklevel=1,
    )
    raise SystemExit(main())
