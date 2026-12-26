"""Resume GitHub Actions robuste et expurgation des journaux."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path

_SECRET_KEY = (
    r"(?:api[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|token|secret|password)"
)
_SECRET_ASSIGN_RE = re.compile(
    rf"(?i)([\"']?{_SECRET_KEY}[\"']?\s*[:=]\s*)"
    r"(?:(?P<quote>[\"'])(?P<qval>[A-Za-z0-9._~+/=-]{8,})(?P=quote)|(?P<val>[A-Za-z0-9._~+/=-]{8,}))"
)
_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    _SECRET_ASSIGN_RE,
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
)


def _mask_match(m: re.Match[str]) -> str:
    prefix = m.group(1) if m.lastindex and m.group(1) else ""
    quote = m.groupdict().get("quote") or ""
    return f"{prefix}{quote}***{quote}"


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Masque jetons, mots de passe (y compris cles JSON entre guillemets) et emails."""
    out = text or ""
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "***")
    for rx in _SECRET_PATTERNS:
        out = rx.sub(_mask_match, out)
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
