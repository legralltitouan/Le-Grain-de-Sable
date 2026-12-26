"""Normalisation de texte francaise unique (accents, slugs, nombres)."""

from __future__ import annotations

import re
import unicodedata

_UNITS = [
    "zero",
    "un",
    "deux",
    "trois",
    "quatre",
    "cinq",
    "six",
    "sept",
    "huit",
    "neuf",
    "dix",
    "onze",
    "douze",
    "treize",
    "quatorze",
    "quinze",
    "seize",
    "dix-sept",
    "dix-huit",
    "dix-neuf",
]
_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante", 80: "quatre-vingt"}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def normalize(text: str) -> str:
    """Minuscules, sans accents ni ponctuation : mots separes par un espace."""
    text = strip_accents(text or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def slugify(text: str, max_len: int = 60) -> str:
    slug = normalize(text).replace(" ", "-").strip("-")
    return slug[:max_len].strip("-")


def _below_100(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    if n < 70:
        t, u = (n // 10) * 10, n % 10
        return _TENS[t] + (" et un" if u == 1 else (" " + _UNITS[u] if u else ""))
    if n < 80:
        return "soixante" + (" et onze" if n == 71 else " " + _below_100(n - 60))
    rest = n - 80
    if rest == 0:
        return "quatre-vingts"
    return "quatre-vingt " + _below_100(rest)


def _below_1000(n: int) -> str:
    if n < 100:
        return _below_100(n)
    h, rest = n // 100, n % 100
    head = "cent" if h == 1 else _UNITS[h] + " cent"
    if rest == 0:
        return head + ("s" if h > 1 else "")
    return head + " " + _below_100(rest)


def number_to_french(n: int) -> str:
    if n < 0:
        return "moins " + number_to_french(-n)
    if n < 1000:
        return _below_1000(n)
    if n < 1_000_000:
        thousands, rest = n // 1000, n % 1000
        head = "mille" if thousands == 1 else _below_1000(thousands) + " mille"
        return head + (" " + _below_1000(rest) if rest else "")
    return str(n)  # au-dela, on laisse les chiffres


def digits_to_words(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        raw = m.group(0)
        if len(raw) > 1 and raw.startswith("0"):
            return " ".join(_UNITS[int(c)] for c in raw)
        return number_to_french(int(raw))

    return re.sub(r"\d{1,6}", repl, text)


def normalize_for_asr(text: str) -> str:
    """Normalisation pour comparer texte attendu et transcription ASR (nombres en lettres)."""
    text = strip_accents(text or "").lower()
    text = re.sub(r"\bmme\b\.?", "madame", text)
    text = re.sub(r"\bmr\b\.?", "monsieur", text)
    text = re.sub(r"\bm\.", " monsieur ", text)
    text = re.sub(r"\bdr\b\.?", "docteur", text)
    text = digits_to_words(text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())
