"""Presets de jeu de la voix : source unique (voix, tons, plages de vitesse).

Regles (Lot 5) :
  - voix autorisees : ryan (narrateur, personnages masculins) et vivian (femme) ; jamais aiden ;
  - tons retires : grave, urgence ; murmure et peur reserves a vivian ;
  - vitesse demandee : [0.9, 1.25] ; vitesse par defaut recommandee : 1.10 (rythme Short dense) ;
    avertissement au-dela de 1.26, refus au-dela de 1.32.
"""

from __future__ import annotations

from ..common.text import strip_accents

QWEN_VOICES = ("aiden", "dylan", "eric", "ono_anna", "ryan", "serena", "sohee", "uncle_fu", "vivian")
DEFAULT_VOICE = "ryan"

# Preset de jeu : nom -> (direction de jeu ajoutee a l'instruction de base, vitesse par defaut).
DELIVERIES: dict[str, tuple[str, float]] = {
    "narration": ("Natural, engaging storytelling delivery, steady, vivid and clear.", 1.0),
    "normal": ("Natural conversational delivery, clear and relaxed.", 1.0),
    "murmure": ("Whispered softly, breathy, secretive and intimate. Dramatic pauses between sentences.", 0.96),
    "cri": ("Shout this line loud and alarmed, at full voice, with raw urgency.", 1.04),
    "peur": ("Frightened and breathless, the voice trembling with fear, steady and continuous.", 1.04),
    "suspense": ("Low, hushed and tense, dark and mysterious, dramatic weight.", 0.96),
    "doux": ("Soft, warm and gentle, tender and intimate.", 0.96),
    "triste": ("Sad and heavy-hearted, subdued and mournful.", 0.95),
    "colere": ("Angry and forceful, sharp and intense, barely contained fury.", 1.05),
    "moqueur": ("Smug and mocking, light and teasing, with a sly smile in the voice.", 1.02),
}

# Tons retires (25/12) : juges trop lents et robotiques ; murmure/peur reserves a vivian.
RETIRED_DELIVERIES: tuple[str, ...] = ("grave", "urgence")
FORBIDDEN_BY_VOICE: dict[str, tuple[str, ...]] = {"ryan": ("murmure", "peur")}

DELIVERY_ALIASES: dict[str, str] = {
    "neutre": "normal",
    "calme": "normal",
    "chuchote": "murmure",
    "chuchoter": "murmure",
    "chuchotement": "murmure",
    "whisper": "murmure",
    "crie": "cri",
    "crier": "cri",
    "shout": "cri",
    "tendre": "doux",
    "effroi": "peur",
    "ironique": "moqueur",
    "sarcastique": "moqueur",
}

# Plages de vitesse unifiees (voix demandee / vitesse effective).
DEFAULT_SPEED = 1.10  # vitesse par defaut recommandee (dans [SPEED_MIN, SPEED_MAX])
SPEED_MIN = 0.9
SPEED_MAX = 1.25
SPEED_WARN = 1.26  # au-dela : avertissement
SPEED_HARD_MAX = 1.28  # plafond par defaut de gds voice (--max-speed)
SPEED_FAIL = 1.32  # au-dela : refus (voix robotique)


class DeliveryError(ValueError):
    """Ton de voix inconnu ou interdit."""


def normalize_delivery(value: object) -> str:
    raw = strip_accents(str(value or "narration").strip().lower())
    raw = DELIVERY_ALIASES.get(raw, raw)
    if raw not in DELIVERIES:
        raise DeliveryError(f"delivery '{value}' inconnu (connus : {', '.join(DELIVERIES)})")
    return raw


def delivery_problem(voice: object, delivery: object) -> str | None:
    """Raison du refus d'un couple voix/delivery (ton retire ou interdit), sinon None."""
    v = str(voice or DEFAULT_VOICE).strip().lower()
    raw = strip_accents(str(delivery or "narration").strip().lower())
    d = DELIVERY_ALIASES.get(raw, raw)
    if d in RETIRED_DELIVERIES:
        return (
            f"delivery '{delivery}' retire (juge trop lent et robotique ; jamais utilise) — "
            f"tons valides : {', '.join(DELIVERIES)}"
        )
    if d not in DELIVERIES:
        return f"delivery '{delivery}' inconnu (connus : {', '.join(DELIVERIES)})"
    if d in FORBIDDEN_BY_VOICE.get(v, ()):
        allowed = ", ".join(k for k in DELIVERIES if k not in FORBIDDEN_BY_VOICE.get(v, ()))
        return (
            f"delivery '{d}' interdit avec la voix '{v}' (juge trop lent et robotique ; reserve a vivian) — "
            f"tons de {v} : {allowed}"
        )
    return None


def speed_problem(value: float, *, explicit: bool = True) -> str | None:
    """Probleme de vitesse demandee : refus hors plage/haute (l'avertissement passe par speed_warning)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return f"speed '{value}' non numerique"
    if v < SPEED_MIN:
        return f"speed {v} trop lente (< {SPEED_MIN})"
    if v > SPEED_FAIL:
        return f"speed {v} refusee (> {SPEED_FAIL} : voix robotique acceleree)"
    return None


def speed_warning(value: float) -> str | None:
    """Avertissement non bloquant (> 1.26)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if SPEED_WARN < v <= SPEED_FAIL:
        return f"speed {v} > {SPEED_WARN} : voix legerement acceleree, preferer une phrase plus courte"
    return None
