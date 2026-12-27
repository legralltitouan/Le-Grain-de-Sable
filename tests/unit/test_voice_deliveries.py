"""Verrouillage showroom : presets valides par voix, vitesses, artefacts ASR en fin de phrase."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from grain_de_sable.voice import deliveries, tts
from grain_de_sable.voice import text_norm_fr as tnf

# Echantillons retenus du showroom #02, #04, #05, #07, #08, #12, #15, #16, #23 :
# (preset, vitesse, instruct anglais exact).
SHOWROOM_LOCK: dict[str, list[tuple[str, float, str]]] = {
    "ryan": [
        (
            "doc_dynamique",
            1.12,
            "Dynamic documentary narration: energetic, clear and forward-moving, with confident emphasis.",
        ),
        (
            "hook_choc",
            1.15,
            "Punchy opening hook: strong emphasis, arresting, urgent and captivating, grabbing attention at once.",
        ),
        (
            "conteur_captivant",
            1.10,
            "Engaging storyteller: warm, vivid and expressive, drawing the listener into the tale.",
        ),
        (
            "tension_propre",
            1.10,
            "Clean and taut tense narration: restrained intensity, serious, focused and controlled.",
        ),
        (
            "curieux",
            1.10,
            "Curious and intrigued tone: lightly puzzled, questioning, inviting the listener to wonder.",
        ),
        (
            "sceptique",
            1.10,
            "Skeptical and doubtful tone: probing, measured, with a clear hint of disbelief.",
        ),
        (
            "cri_bref",
            1.12,
            "Short loud shout: alarmed, at full voice, raw intensity and sudden impact.",
        ),
    ],
    "vivian": [
        (
            "hook_choc",
            1.15,
            "Punchy opening hook: strong emphasis, arresting, urgent and captivating, grabbing attention at once.",
        ),
        (
            "doc_dynamique",
            1.12,
            "Dynamic documentary narration: energetic, clear and forward-moving, with confident emphasis.",
        ),
    ],
}

BANNED = (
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


def test_showroom_lock_exact_instruct_and_speeds() -> None:
    assert set(deliveries.ALLOWED_BY_VOICE) == {"ryan", "vivian"}
    for voice, rows in SHOWROOM_LOCK.items():
        assert deliveries.ALLOWED_BY_VOICE[voice] == tuple(name for name, _, _ in rows)
        for name, speed, instruct in rows:
            assert deliveries.DELIVERIES[name] == (instruct, speed)
    assert set(deliveries.DELIVERIES) == {name for rows in SHOWROOM_LOCK.values() for name, _, _ in rows}
    assert all(speed >= 1.05 for _, speed in deliveries.DELIVERIES.values())


def test_allowed_pairs_accepted_and_all_other_pairs_refused() -> None:
    for voice, rows in SHOWROOM_LOCK.items():
        for name, _, _ in rows:
            assert deliveries.delivery_problem(voice, name) is None
    for voice in ("ryan", "vivian"):
        for name in (*deliveries.DELIVERIES, *BANNED):
            allowed = name in deliveries.ALLOWED_BY_VOICE[voice]
            assert (deliveries.delivery_problem(voice, name) is None) is allowed, (voice, name)
    assert set(deliveries.BANNED_DELIVERIES) == set(BANNED)
    assert not (set(deliveries.BANNED_DELIVERIES) & set(deliveries.DELIVERIES))


@pytest.mark.parametrize("voice", ["aiden", "serena", "sohee", "eric", "dylan", "ono_anna", "uncle_fu"])
def test_voices_outside_showroom_are_refused(voice: str) -> None:
    assert deliveries.delivery_problem(voice, "doc_dynamique") is not None
    assert deliveries.delivery_problem(voice, "hook_choc") is not None


def test_default_delivery_and_normalization() -> None:
    assert deliveries.DEFAULT_DELIVERY == "doc_dynamique"
    assert deliveries.normalize_delivery(None) == "doc_dynamique"
    assert deliveries.normalize_delivery("hook_choc") == "hook_choc"
    with pytest.raises(deliveries.DeliveryError):
        deliveries.normalize_delivery("murmure")


def test_speed_default_and_preset_scaling() -> None:
    assert deliveries.DEFAULT_SPEED >= 1.08
    assert deliveries.SPEED_MIN == 1.05
    for name, (_, speed) in deliveries.DELIVERIES.items():
        assert deliveries.preset_speed(name) == speed, name
    assert deliveries.preset_speed("hook_choc", 1.16) == pytest.approx(1.15 * 1.16 / 1.10, abs=1e-3)
    assert deliveries.speed_problem(1.0) is not None
    assert deliveries.speed_problem(1.05) is None


def test_requested_speed_uses_exact_preset_at_default() -> None:
    assert tts.requested_speed({}, "hook_choc", deliveries.DEFAULT_SPEED) == 1.15
    assert tts.requested_speed({}, "doc_dynamique", deliveries.DEFAULT_SPEED) == 1.12
    assert tts.requested_speed({"speed": 1.20}, "hook_choc", deliveries.DEFAULT_SPEED) == 1.20


@pytest.mark.parametrize(
    "heard",
    [
        "Il saute de l'avion. ha ha",
        "Il saute de l'avion. Haha !",
        "Il saute de l'avion, ha ha ha.",
        "Il saute de l'avion. (rire)",
        "Il saute de l'avion. rire",
        "Le dossier reste ouvert. Rires.",
    ],
)
def test_trailing_asr_laugh_or_noise_detected(heard: str) -> None:
    assert tnf.trailing_asr_artifact(heard) is not None
    assert "artefact" in (tts.asr_take_problem(heard, 0.99, 0.93) or "")


@pytest.mark.parametrize(
    "heard",
    [
        "Le voleur demande à atterrir à Siateul, puis il saute de l'avion.",
        "Le FBI a clos l'enquête en 2016. Mais le dossier n'a jamais livré son nom.",
        "Il part en riant sous la pluie.",
        "",
    ],
)
def test_clean_asr_ending_accepted(heard: str) -> None:
    assert tnf.trailing_asr_artifact(heard) is None
    assert tts.asr_take_problem(heard, 0.99, 0.93) is None


def test_take_score_penalizes_artifact_and_low_similarity() -> None:
    clean = tts.take_score(pause_bad=False, artifact=None, total_speed=1.12, sim=0.97, max_pause=0.4)
    dirty = tts.take_score(pause_bad=False, artifact="ha ha", total_speed=1.12, sim=0.99, max_pause=0.4)
    assert clean > dirty
    problem = tts.asr_take_problem("Bonjour.", 0.80, 0.93)
    assert problem is not None and "similarite" in problem


def test_tts_refuses_banned_delivery_before_synthesis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = tmp_path / "lines.json"
    lines.write_text(
        json.dumps([{"id": "l01", "text": "Bonjour.", "voice": "ryan", "delivery": "murmure"}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["gds voice", "--lines", str(lines), "--out", str(tmp_path / "voice")])
    with pytest.raises(SystemExit) as excinfo:
        tts.main()
    assert "murmure" in str(excinfo.value)
    assert "banni" in str(excinfo.value) or "interdit" in str(excinfo.value)
