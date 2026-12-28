"""Controle des sources citees dans meta.json / FACTS.md (Lot 6).

Regles :
  - URLs HTTPS obligatoires (http:// refuse) ;
  - URLs uniques (pas de doublon) ;
  - au moins ``min_sources`` URLs valides et ``min_domains`` domaines distincts (>= 2) ;
  - recoupement optionnel avec FACTS.md : chaque URL absente de FACTS.md est signalee.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
MIN_DOMAINS = 2  # domaines distincts minimum (sources independantes)


def normalize_url(url: str) -> str:
    return str(url or "").strip().rstrip(".,;:)")


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def check_sources(
    sources: Iterable[object],
    *,
    facts_path: Path | str | None = None,
    min_sources: int = 2,
    min_domains: int = MIN_DOMAINS,
) -> dict[str, Any]:
    """Retourne ``{'ok', 'errors', 'warnings', 'urls', 'domains'}``."""
    errors: list[str] = []
    warnings: list[str] = []
    urls: list[str] = []
    seen: set[str] = set()
    for raw in sources or []:
        if not isinstance(raw, str):
            continue
        url = normalize_url(raw)
        if not url:
            continue
        if not url.lower().startswith("https://"):
            errors.append(f"source non HTTPS : {url[:80]}")
            continue
        key = url.lower().rstrip("/")
        if key in seen:
            errors.append(f"source en double : {url[:80]}")
            continue
        seen.add(key)
        urls.append(url)
    domains = sorted({domain_of(u) for u in urls if domain_of(u)})
    if len(urls) < min_sources:
        errors.append(f"meta.sources : {len(urls)} URL(s) HTTPS valide(s), {min_sources} minimum")
    if len(domains) < min_domains:
        errors.append(
            f"meta.sources : {len(domains)} domaine(s) distinct(s) ({', '.join(domains) or 'aucun'}), "
            f"{min_domains} minimum attends (sources independantes)"
        )
    if facts_path is not None:
        fp = Path(facts_path)
        if fp.is_file():
            facts = fp.read_text(encoding="utf-8", errors="replace")
            facts_lower = facts.lower()
            for url in urls:
                if url.lower() not in facts_lower and url.lower().rstrip("/") not in facts_lower:
                    warnings.append(f"source absente de FACTS.md : {url[:80]}")
        else:
            warnings.append(f"FACTS.md introuvable ({fp}) : recoupement des sources non verifie")
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "urls": urls,
        "domains": domains,
    }
