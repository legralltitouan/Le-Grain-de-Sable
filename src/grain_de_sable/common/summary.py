"""Resume GitHub Actions robuste et expurgation des journaux."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path

_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(
        r"(?i)((?:api[_-]?key|token|secret|password|refresh_token)\s*[:=]\s*)[\"']?[A-Za-z0-9._~+/=-]{8,}[\"']?"
    ),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
)


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Masque jetons, mots de passe et emails dans un texte de journal."""
    out = text or ""
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "***")
    for rx in _SECRET_PATTERNS:
        out = rx.sub(lambda m: (m.group(1) if m.lastindex else "") + "***", out)
    return out


def append_step_summary(text: str, path: str | Path | None = None) -> bool:
    """Ajoute un bloc au resume d'etape GitHub ($GITHUB_STEP_SUMMARY) ; False hors Actions."""
    target = str(path) if path else os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not target:
        return False
    p = Path(target)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    return True
