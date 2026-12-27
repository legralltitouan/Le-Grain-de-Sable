"""Normalisation francaise unifiee pour TTS et controle ASR (Lot 5).

Problemes corriges :
  - B5 : les nombres >= 7 chiffres ne sont plus decoupes en blocs (1000000 -> "un million") ;
  - B6 : ``tts_text()`` et ``asr_expected()`` appliquent EXACTEMENT les memes regles
    (config/pronunciation_fr.json : abreviations, symboles, noms propres, ordinaux) ;
  - les virgules, points et points d'interrogation sont conserves dans le texte parle
    (pauses naturelles du modele), mais retires dans la comparaison ASR.
"""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..common.paths import repo_root
from ..common.text import digits_to_words, normalize, strip_accents

DEFAULT_RULES_PATH = Path("config") / "pronunciation_fr.json"

# Regles de repli si le fichier de configuration est absent (meme contenu que le JSON livre).
_FALLBACK_RULES: dict[str, list[dict[str, str]]] = {
    "abbreviations": [
        {"pattern": r"(?i)\bMme\.?\s+", "replacement": "Madame "},
        {"pattern": r"(?i)\bM\.\s+", "replacement": "Monsieur "},
        {"pattern": r"(?i)\bMr\.?\s+", "replacement": "Monsieur "},
        {"pattern": r"(?i)\bDr\.?\s+", "replacement": "Docteur "},
    ],
    "symbols": [
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*%", "replacement": r"\1 pour cent"},
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*€", "replacement": r"\1 euros"},
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*\$", "replacement": r"\1 dollars"},
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*°\s*C\b", "replacement": r"\1 degrés"},
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*km/h\b", "replacement": r"\1 kilomètres heure"},
        {"pattern": r"(\d+(?:[.,]\d+)?)\s*km\b", "replacement": r"\1 kilomètres"},
        {"pattern": r"(?i)\b1er\b", "replacement": "premier"},
        {"pattern": r"(?i)\b1ère\b", "replacement": "première"},
        {"pattern": r"\s*&\s*", "replacement": " et "},
    ],
    "proper_names": [
        {"pattern": r"(?i)\bMary Celeste\b", "replacement": "Mari Celeste"},
        {"pattern": r"(?i)\bDei Gratia\b", "replacement": "Deï Gratia"},
        {"pattern": r"(?i)\bNew\s+York\b", "replacement": "Niou York"},
        {"pattern": r"(?i)\bD\.\s*B\.\s*Cooper\b", "replacement": "Dé Bé Couper"},
        {"pattern": r"(?i)\bPortland\b", "replacement": "Portlande"},
        {"pattern": r"(?i)\bReno\b", "replacement": "Rino"},
        {"pattern": r"(?i)\bSeattle\b", "replacement": "Siateul"},
    ],
}

# Rire ou bruit parasite evident en fin de transcription ASR (prise a ecarter).
_TRAILING_ASR_ARTIFACT_RE = re.compile(
    r"(?:^|[\s,.;:!?()\[\]\"'\-–—])"
    r"((?:ha\s*){2,}h?|(?:h[aeiou]\s*){2,}h?|rires?|fou\s+rire|lol|mdr)"
    r"\s*[.!?…]*[)\]\"']*$",
    re.IGNORECASE,
)


@lru_cache(maxsize=8)
def load_pronunciation_rules(path: str | None = None) -> dict[str, list[dict[str, str]]]:
    rules_path = Path(path) if path else repo_root() / DEFAULT_RULES_PATH
    if rules_path.is_file():
        try:
            data: Any = json.loads(rules_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out: dict[str, list[dict[str, str]]] = {}
                for section in ("abbreviations", "symbols", "proper_names"):
                    items = data.get(section)
                    if isinstance(items, list):
                        out[section] = [
                            {"pattern": str(r["pattern"]), "replacement": str(r.get("replacement", ""))}
                            for r in items
                            if isinstance(r, dict) and r.get("pattern")
                        ]
                    else:
                        out[section] = list(_FALLBACK_RULES[section])
                return out
        except Exception:  # noqa: BLE001
            pass
    return {k: list(v) for k, v in _FALLBACK_RULES.items()}


def apply_pronunciation_rules(text: str, rules_path: str | None = None) -> str:
    """Applique les regles francaises (abreviations, symboles, ordinaux, noms propres)."""
    out = str(text or "")
    rules = load_pronunciation_rules(rules_path)
    for section in ("abbreviations", "symbols", "proper_names"):
        for rule in rules.get(section, []):
            try:
                out = re.sub(rule["pattern"], rule["replacement"], out)
            except re.error:
                continue
    return out


def tts_text(text: str, rules_path: str | None = None) -> str:
    """Texte a prononcer par Qwen3-TTS (ex-``prepare_french_tts_text``)."""
    t = str(text or "").strip()
    if not t:
        return t
    t = apply_pronunciation_rules(t, rules_path)
    # Retire seulement guillemets, parentheses et tirets ; virgules, points et deux-points restent.
    t = re.sub(r"[—–]+", " ", t)
    t = re.sub(r"…+", ".", t)
    t = re.sub(r"[()\[\]«»\"]", " ", t)
    t = digits_to_words(t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r"([,.;:!?])(?=\S)", r"\1 ", t)
    t = t.strip()
    if t and t[-1] not in ".!?":
        t += "."
    return t


def normalize_for_asr(text: str, rules_path: str | None = None) -> str:
    """Forme comparee attendue/entendue : memes regles que le TTS puis minuscules sans accents."""
    t = apply_pronunciation_rules(str(text or ""), rules_path)
    t = digits_to_words(t)
    return normalize(t)


def asr_expected(text: str, rules_path: str | None = None) -> str:
    """Transcription normalisee attendue pour une ligne (coherente avec tts_text)."""
    return normalize_for_asr(text, rules_path)


def trailing_asr_artifact(heard: str) -> str | None:
    """Rire ou bruit parasite evident en fin de transcription (`ha ha`, `haha`, `rire`), sinon None."""
    text = str(heard or "").strip()
    if not text:
        return None
    m = _TRAILING_ASR_ARTIFACT_RE.search(text)
    if not m:
        return None
    return m.group(1).strip(" .,!?;:()[]\"'-") or m.group(1).strip()


def similarity(expected: str, heard: str, rules_path: str | None = None) -> float:
    """Similarite 0..1 entre texte attendu et texte entendu (normalises pareil)."""
    ne = normalize_for_asr(expected, rules_path)
    nh = normalize_for_asr(heard, rules_path)
    if not ne and not nh:
        return 0.0
    if not ne or not nh:
        return 0.0
    return SequenceMatcher(None, ne, nh).ratio()


def srt_ready_text(text: str) -> str:
    """Texte stable pour sous-titres (sans accents perdus : strip_accents conserve)."""
    return strip_accents(str(text or ""))


# Alias historique conserve.
prepare_french_tts_text = tts_text
