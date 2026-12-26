#!/usr/bin/env python3
"""Shim de compatibilite temporaire : scripts/upload_youtube.py -> grain_de_sable.publish.youtube_client."""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.publish.youtube_client import main  # noqa: E402

if __name__ == "__main__":
    warnings.warn(
        "scripts/upload_youtube.py est un shim temporaire ; utilisez `gds` ou `python -m grain_de_sable.publish.youtube_client`.",
        DeprecationWarning,
        stacklevel=1,
    )
    raise SystemExit(main())
