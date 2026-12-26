#!/usr/bin/env python3
"""Shim de compatibilite temporaire : scripts/qwen_tts.py -> grain_de_sable.voice.tts."""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from grain_de_sable.voice.tts import main  # noqa: E402

if __name__ == "__main__":
    warnings.warn(
        "scripts/qwen_tts.py est un shim temporaire ; utilisez `gds` ou `python -m grain_de_sable.voice.tts`.",
        DeprecationWarning,
        stacklevel=1,
    )
    raise SystemExit(main())
