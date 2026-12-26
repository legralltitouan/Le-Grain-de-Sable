"""Anti-doublon des sujets publies (source unique de verite : state/published.json).

Regles de detection :
  - meme empreinte video (sha256) ou meme ``topic_key`` normalise => doublon ;
  - similarite de ``topic_key`` / sujet / titre, avec recouvrement de mots porteurs
    uniquement quand **les deux cotes** ont au moins 2 mots porteurs (evite les faux
    positifs sur des slugs courts ``vol-19`` / ``vol-191`` ou un ancien titre a 1 token) ;
  - plus aucune regle de sous-chaine (``key in vkey`` retiree) ;
  - comparaison de nombres : deux sujets dont les nombres different (annees, numeros)
    ne sont jamais rapproches par simple similarite de chaine ;
  - recoupement structure : annee + lieu, annee + >= 2 entites communes, >= 2 domaines
    de sources communs + >= 1 entite commune.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlparse

from ..common.text import normalize, slugify

STOP_WORDS = {
    "le",
    "la",
    "les",
    "un",
    "une",
    "des",
    "de",
    "du",
    "d",
    "l",
    "et",
    "ou",
    "en",
    "au",
    "aux",
    "sur",
    "sous",
    "dans",
    "pour",
    "par",
    "sans",
    "avec",
    "est",
    "sont",
    "qui",
    "que",
    "ce",
    "cette",
    "ces",
    "son",
    "sa",
    "ses",
    "mystere",
    "affaire",
    "histoire",
    "vraie",
    "enquete",
    "disparition",
    "secret",
    "enigme",
    "verite",
    "cas",
    "mort",
    "vol",
    "evasion",
    "homme",
    "femme",
    "nuit",
    "jour",
    "ans",
    "short",
    "shorts",
    "documentee",
    "classee",
}

YEAR_RE = re.compile(r"\b(1[0-9]{3}|20[0-2][0-9])\b")
NUMBER_RE = re.compile(r"\d+")


def content_tokens(text: str) -> set[str]:
    """Mots porteurs de sens (>= 3 caracteres, hors mots vides)."""
    norm = normalize(text)
    return {t for t in norm.split() if len(t) >= 3 and t not in STOP_WORDS}


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / max(1, len(ta | tb))
    return max(seq, 0.5 * seq + 0.5 * jac)


def _numbers(text: str) -> set[str]:
    return set(NUMBER_RE.findall(normalize(text)))


def guarded_similarity(a: str, b: str) -> float:
    """Similarite qui ne rapproche pas deux textes dont les nombres different."""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    nums_a, nums_b = _numbers(na), _numbers(nb)
    if (nums_a or nums_b) and nums_a != nums_b:
        # Des nombres differents (annees, numeros de vol) = sujets distincts : jamais
        # rapproches par similarite de chaine (vol-19 vs vol-191, 1962 vs 1963...).
        return 0.0
    return similarity(a, b)


def key_overlap(a: str, b: str) -> float:
    """Recouvrement sur les mots porteurs de sens (evite les doublons reformules)."""
    ca, cb = content_tokens(a), content_tokens(b)
    if not ca or not cb:
        return 0.0
    inter = len(ca & cb)
    return inter / max(1, min(len(ca), len(cb)))


def overlap_duplicate(a: str, b: str, threshold: float) -> float | None:
    """Recouvrement retenu seulement si les deux cotes ont >= 2 mots porteurs."""
    ca, cb = content_tokens(a), content_tokens(b)
    if len(ca) < 2 or len(cb) < 2:
        return None
    ov = len(ca & cb) / max(1, min(len(ca), len(cb)))
    return ov if ov >= threshold else None


def extract_years(*texts: object) -> set[str]:
    years: set[str] = set()
    for text in texts:
        for match in YEAR_RE.finditer(str(text or "")):
            years.add(match.group(1))
    return years


def domain_of(url: str) -> str:
    """Domaine simplifie d'une URL (sans www. ni port)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def domains_from_urls(sources: Iterable[str] | None) -> set[str]:
    out: set[str] = set()
    for url in sources or ():
        dom = domain_of(str(url))
        if dom:
            out.add(dom)
    return out


def _normalized_set(values: Iterable[object] | None) -> set[str]:
    out: set[str] = set()
    for value in values or ():
        norm = normalize(str(value))
        if norm:
            out.add(norm)
    return out


def _entry_years(video: Mapping[str, Any]) -> set[str]:
    years: set[str] = set()
    raw_years = video.get("years")
    if isinstance(raw_years, (list, tuple, set)):
        years |= {str(y) for y in raw_years if str(y).strip()}
    if video.get("year"):
        years.add(str(video["year"]))
    years |= extract_years(video.get("topic_title"), video.get("topic_key"), video.get("title"))
    return years


def _entry_entities(video: Mapping[str, Any]) -> set[str]:
    raw = video.get("entities")
    if isinstance(raw, (list, tuple, set)) and raw:
        return _normalized_set(raw)
    return content_tokens(str(video.get("topic_title") or "")) | content_tokens(str(video.get("topic_key") or ""))


def _entry_place(video: Mapping[str, Any]) -> str:
    return normalize(str(video.get("place") or ""))


def find_duplicate(
    state: Mapping[str, Any],
    *,
    topic_key: str | None = None,
    topic_title: str | None = None,
    title: str | None = None,
    sha256: str | None = None,
    topic_threshold: float = 0.72,
    title_threshold: float = 0.80,
    entities: Iterable[str] | None = None,
    place: str | None = None,
    year: str | int | None = None,
    sources: Iterable[str] | None = None,
    source_domains: Iterable[str] | None = None,
) -> dict[str, Any] | None:
    """Retourne ``{'reason': ..., 'video': ...}`` si la nouvelle video ressemble a une publiee."""
    key = slugify(topic_key or "")
    key_words = key.replace("-", " ")
    new_entities = (
        _normalized_set(entities)
        if entities is not None
        else (content_tokens(topic_title or "") | content_tokens(topic_key or ""))
    )
    new_place = normalize(place or "")
    new_years = {str(year)} if year not in (None, "") else set()
    if not new_years:
        new_years = extract_years(topic_title, topic_key, title)
    new_domains = _normalized_set(source_domains) | domains_from_urls(sources)

    for video in state.get("videos", []):
        if not isinstance(video, Mapping):
            continue
        if sha256 and video.get("sha256") and video["sha256"] == sha256:
            return {"reason": "same_video_sha256", "video": dict(video)}
        vkey = slugify(str(video.get("topic_key") or ""))
        if key and vkey and key == vkey:
            return {"reason": "same_topic_key", "video": dict(video)}
        if key and vkey:
            vkey_words = vkey.replace("-", " ")
            k_sim = guarded_similarity(key_words, vkey_words)
            k_ov = overlap_duplicate(key_words, vkey_words, 0.75)
            if k_sim >= 0.78:
                return {"reason": f"topic_key_similarity={k_sim:.2f}", "video": dict(video)}
            if k_ov is not None:
                return {"reason": f"topic_key_overlap={k_ov:.2f}", "video": dict(video)}
        if topic_title:
            vtitle = str(video.get("topic_title") or "")
            if vtitle:
                sim = guarded_similarity(topic_title, vtitle)
                if sim >= topic_threshold:
                    return {"reason": f"topic_similarity={sim:.2f}", "video": dict(video)}
                ov = overlap_duplicate(topic_title, vtitle, 0.75)
                if ov is not None:
                    return {"reason": f"topic_keyword_overlap={ov:.2f}", "video": dict(video)}
        if title:
            vtitle = str(video.get("title") or "")
            if vtitle:
                sim = guarded_similarity(title, vtitle)
                if sim >= title_threshold:
                    return {"reason": f"title_similarity={sim:.2f}", "video": dict(video)}
                ov = overlap_duplicate(title, vtitle, 0.80)
                if ov is not None:
                    return {"reason": f"title_keyword_overlap={ov:.2f}", "video": dict(video)}

        # --- recoupement structure : annee / lieu / entites / domaines de sources ---
        v_years = _entry_years(video)
        if new_years and v_years and (new_years & v_years):
            shared_year = sorted(new_years & v_years)[0]
            v_place = _entry_place(video)
            if new_place and v_place and new_place == v_place:
                return {"reason": f"same_year_place={shared_year}/{new_place}", "video": dict(video)}
            v_entities = _entry_entities(video)
            shared_entities = new_entities & v_entities
            if len(shared_entities) >= 2:
                detail = "+".join(sorted(shared_entities)[:4])
                return {
                    "reason": f"same_year_entities={shared_year}/{detail}",
                    "video": dict(video),
                }
        if new_domains and new_entities:
            v_domains = _normalized_set(video.get("source_domains")) | domains_from_urls(video.get("sources") or [])
            shared_domains = new_domains & v_domains
            shared_entities = new_entities & _entry_entities(video)
            if len(shared_domains) >= 2 and shared_entities:
                detail = "+".join(sorted(shared_entities)[:4])
                return {
                    "reason": f"shared_sources_entity={len(shared_domains)}/{detail}",
                    "video": dict(video),
                }
    return None
