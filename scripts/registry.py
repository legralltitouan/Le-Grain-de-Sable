#!/usr/bin/env python3
"""Shim de compatibilite temporaire : scripts/registry.py -> grain_de_sable.state.registry."""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.state.registry import main  # noqa: E402

if __name__ == "__main__":
    warnings.warn(
        "scripts/registry.py est un shim temporaire ; utilisez `gds` ou `python -m grain_de_sable.state.registry`.",
        DeprecationWarning,
        stacklevel=1,
    )
    raise SystemExit(main())
