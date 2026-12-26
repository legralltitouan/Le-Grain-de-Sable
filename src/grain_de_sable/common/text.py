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


_SCALES: tuple[tuple[int, str], ...] = (
    (10**15, "billiard"),
    (10**12, "billion"),
    (10**9, "milliard"),
    (10**6, "million"),
)


def number_to_french(n: int) -> str:
    """Nombre entier en francais (jusqu'aux billiards ; au-dela, chiffre par chiffre).

    Corrige le bug historique des nombres >= 7 chiffres (1000000 -> "cent mille zero") :
    la conversion porte sur le nombre entier, jamais sur des blocs de 6 chiffres.
    """
    if n < 0:
        return "moins " + number_to_french(-n)
    if n < 1000:
        return _below_1000(n)
    if n < 1_000_000:
        thousands, rest = divmod(n, 1000)
        head = "mille" if thousands == 1 else _below_1000(thousands) + " mille"
        return head + (" " + _below_1000(rest) if rest else "")
    if n >= 1000 * 10**15:
        return " ".join(_UNITS[int(c)] for c in str(n))
    parts: list[str] = []
    remaining = n
    for scale, name in _SCALES:
        if remaining >= scale:
            count, remaining = divmod(remaining, scale)
            if count == 1:
                parts.append("un " + name)
            else:
                parts.append(number_to_french(count) + " " + name + "s")
    if remaining:
        parts.append(number_to_french(remaining))
    return " ".join(parts)


def _decimal_to_words(whole: str, frac: str) -> str:
    head = _digits_chunk_to_words(whole)
    tail = " ".join(_UNITS[int(c)] for c in frac)
    return f"{head} virgule {tail}"


def _digits_chunk_to_words(raw: str) -> str:
    if len(raw) > 1 and raw.startswith("0"):
        return " ".join(_UNITS[int(c)] for c in raw)
    return number_to_french(int(raw))


def digits_to_words(text: str) -> str:
    """Chiffres -> toutes lettres (nombres entiers de toute taille, milliers espaces, decimaux)."""

    # Milliers groupes par espace : 1 250 000 (espaces normales, insecables, fines).
    def repl_grouped(m: re.Match[str]) -> str:
        return number_to_french(int(re.sub(r"\D", "", m.group(0))))

    text = re.sub(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?![\d.,])", repl_grouped, text)

    # Decimaux : 12,5 ou 3.14 (virgule lue puis chiffres un a un).
    def repl_decimal(m: re.Match[str]) -> str:
        return _decimal_to_words(m.group(1), m.group(2))

    text = re.sub(r"(?<![\d.,])(\d+)[.,](\d+)(?![\d.,])", repl_decimal, text)

    # Entiers de toute longueur (plus de decoupage en blocs de 6 chiffres).
    def repl_int(m: re.Match[str]) -> str:
        return _digits_chunk_to_words(m.group(0))

    return re.sub(r"\d+", repl_int, text)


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
