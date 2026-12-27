"""Presets de jeu de la voix : source unique (voix, presets, plages de vitesse).

Regles (verrouillees au showroom du 2026-12-27) :
  - voix autorisees : ryan (narrateur, personnages masculins) et vivian (femme) ;
  - liste blanche explicite par voix : seuls les couples (voice, delivery) valides au showroom
    sont acceptes (ryan : doc_dynamique, hook_choc, conteur_captivant, tension_propre, curieux,
    sceptique, cri_bref ; vivian : hook_choc, doc_dynamique) ;
  - presets bannis : grave, murmure, peur, urgence, suspense, triste, anciens tons et presets
    du showroom non retenus ;
  - vitesses des presets : 1.10 a 1.15 (aucun multiplicateur < 1.05) ; vitesse par defaut 1.10 ;
    avertissement au-dela de 1.26, refus au-dela de 1.32.
"""

from __future__ import annotations

from ..common.text import strip_accents

QWEN_VOICES = ("aiden", "dylan", "eric", "ono_anna", "ryan", "serena", "sohee", "uncle_fu", "vivian")
DEFAULT_VOICE = "ryan"
DEFAULT_DELIVERY = "doc_dynamique"

# Preset de jeu : nom -> (direction de jeu anglaise exacte du showroom, vitesse par defaut).
DELIVERIES: dict[str, tuple[str, float]] = {
    "doc_dynamique": (
        "Dynamic documentary narration: energetic, clear and forward-moving, with confident emphasis.",
        1.12,
    ),
    "hook_choc": (
        "Punchy opening hook: strong emphasis, arresting, urgent and captivating, grabbing attention at once.",
        1.15,
    ),
    "conteur_captivant": (
        "Engaging storyteller: warm, vivid and expressive, drawing the listener into the tale.",
        1.10,
    ),
    "tension_propre": (
        "Clean and taut tense narration: restrained intensity, serious, focused and controlled.",
        1.10,
    ),
    "curieux": (
        "Curious and intrigued tone: lightly puzzled, questioning, inviting the listener to wonder.",
        1.10,
    ),
    "sceptique": (
        "Skeptical and doubtful tone: probing, measured, with a clear hint of disbelief.",
        1.10,
    ),
    "cri_bref": (
        "Short loud shout: alarmed, at full voice, raw intensity and sudden impact.",
        1.12,
    ),
}

# Liste blanche explicite par voix (showroom #02, #04, #05, #07, #08, #12, #15, #16, #23).
ALLOWED_BY_VOICE: dict[str, tuple[str, ...]] = {
    "ryan": (
        "doc_dynamique",
        "hook_choc",
        "conteur_captivant",
        "tension_propre",
        "curieux",
        "sceptique",
        "cri_bref",
    ),
    "vivian": ("hook_choc", "doc_dynamique"),
}
AUTHORIZED_VOICES: tuple[str, ...] = tuple(ALLOWED_BY_VOICE)

# Presets retires/interdits definitivement (anciens tons + presets showroom non retenus).
BANNED_DELIVERIES: tuple[str, ...] = (
    "grave",
    "murmure",
    "peur",
    "urgence",
    "suspense",
    "triste",
    "narration",
    "normal",
    "cri",
    "doux",
    "colere",
    "moqueur",
    "journal_tv",
    "twist_sec",
    "indigne",
    "boucle_finale",
    "confident_calme",
)

DELIVERY_ALIASES: dict[str, str] = {
    "documentaire": "doc_dynamique",
    "accroche": "hook_choc",
    "conteur": "conteur_captivant",
    "tension": "tension_propre",
}

# Plages de vitesse unifiees (voix demandee / vitesse effective).
DEFAULT_SPEED = 1.10  # vitesse par defaut recommandee (dans [SPEED_MIN, SPEED_MAX])
SPEED_MIN = 1.05  # aucun multiplicateur plus lent (presets valides : 1.10 a 1.15)
SPEED_MAX = 1.25
SPEED_WARN = 1.26  # au-dela : avertissement
SPEED_HARD_MAX = 1.28  # plafond par defaut de gds voice (--max-speed)
SPEED_FAIL = 1.32  # au-dela : refus (voix robotique)


class DeliveryError(ValueError):
    """Ton de voix inconnu ou interdit."""


def allowed_text(voice: str | None = None) -> str:
    """Couples autorises lisibles : presets d'une voix, ou toutes les voix si voice est None."""
    if voice is not None:
        return ", ".join(ALLOWED_BY_VOICE.get(str(voice).strip().lower(), ()))
    return " ; ".join(f"{v} : {', '.join(ds)}" for v, ds in ALLOWED_BY_VOICE.items())


def presets_detail() -> str:
    """Presets valides avec leur vitesse par defaut, par voix (prompt et messages QC)."""
    return " ; ".join(
        f"`{v}` : " + ", ".join(f"`{d}` (x{DELIVERIES[d][1]:g})" for d in ds) for v, ds in ALLOWED_BY_VOICE.items()
    )


def preset_speed(delivery: str, global_speed: float = DEFAULT_SPEED) -> float:
    """Vitesse effective d'un preset : exacte a DEFAULT_SPEED, proportionnelle a la vitesse globale."""
    base = DELIVERIES[delivery][1]
    return round(base * (float(global_speed) / DEFAULT_SPEED), 3)


def normalize_delivery(value: object) -> str:
    raw = strip_accents(str(value or DEFAULT_DELIVERY).strip().lower())
    raw = DELIVERY_ALIASES.get(raw, raw)
    if raw not in DELIVERIES:
        raise DeliveryError(
            f"delivery '{value}' inconnu ou banni (presets valides : {', '.join(DELIVERIES)} ; "
            f"bannis : {', '.join(BANNED_DELIVERIES)})"
        )
    return raw


def delivery_problem(voice: object, delivery: object) -> str | None:
    """Raison du refus d'un couple voix/delivery (hors liste blanche), sinon None."""
    v = str(voice or DEFAULT_VOICE).strip().lower()
    raw = strip_accents(str(delivery or DEFAULT_DELIVERY).strip().lower())
    d = DELIVERY_ALIASES.get(raw, raw)
    allowed = ALLOWED_BY_VOICE.get(v)
    if not allowed:
        return (
            f"voix '{voice}' non autorisee (voix validees au showroom : {', '.join(AUTHORIZED_VOICES)}) — "
            f"presets : {allowed_text()}"
        )
    if d in BANNED_DELIVERIES:
        return (
            f"delivery '{delivery}' banni (showroom : {', '.join(BANNED_DELIVERIES)}) — "
            f"presets de {v} : {', '.join(allowed)}"
        )
    if d not in DELIVERIES:
        return f"delivery '{delivery}' inconnu (presets valides : {', '.join(DELIVERIES)})"
    if d not in allowed:
        return f"delivery '{d}' interdit avec la voix '{v}' — presets de {v} : {', '.join(allowed)}"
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
