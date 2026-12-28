"""Normalisation francaise unifiee (Lot 5) : nombres, symboles, abreviations, ponctuation."""

from __future__ import annotations

import pytest

from grain_de_sable.common.text import normalize, number_to_french
from grain_de_sable.voice import deliveries
from grain_de_sable.voice import text_norm_fr as tnf


def test_pronunciation_config_is_loaded() -> None:
    rules = tnf.load_pronunciation_rules()
    assert rules["symbols"] and rules["abbreviations"] and rules["proper_names"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1000000", "un million"),
        ("1 250 000", "un million deux cent cinquante mille"),
        ("2 000 000", "deux millions"),
        ("1000000000", "un milliard"),
        ("007", "zero zero sept"),
        ("0", "zero"),
    ],
)
def test_number_to_french_large_and_padded(text: str, expected: str) -> None:
    assert tnf.tts_text(text) == expected + "." or expected in tnf.tts_text(text)


def test_number_to_french_direct() -> None:
    assert number_to_french(1_000_000) == "un million"
    assert number_to_french(1_250_000) == "un million deux cent cinquante mille"


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("50 km/h", "cinquante kilomètres heure"),
        ("12,5 %", "douze virgule cinq pour cent"),
        ("12,5%", "douze virgule cinq pour cent"),
        ("20 €", "vingt euros"),
        ("3 $", "trois dollars"),
        ("37 °C", "trente sept degrés"),
        ("5 km", "cinq kilomètres"),
        ("M. Dupont", "Monsieur Dupont"),
        ("Mme Dupont", "Madame Dupont"),
        ("Dr Dupont", "Docteur Dupont"),
        ("1er janvier", "premier janvier"),
        ("1ère fois", "première fois"),
        ("Pierre & Paul", "Pierre et Paul"),
        ("Mary Celeste", "Mari Celeste"),
        ("Dei Gratia", "Deï Gratia"),
        ("Seattle", "Siateul"),
        ("New York", "Niou York"),
        ("Portland", "Portlande"),
        ("Reno", "Rino"),
        ("Yale", "Yeïl"),
        ("D. B. Cooper", "Dé Bé Couper"),
        ("Carl Webb", "Karl Oueb"),
    ],
)
def test_tts_text_rules(text: str, fragment: str) -> None:
    assert fragment in tnf.tts_text(text)


def test_dei_gratia_pronunciation_is_coherent() -> None:
    assert tnf.tts_text("Dei Gratia") == "Deï Gratia."
    assert tnf.asr_expected("Dei Gratia") == "dei gratia"
    assert tnf.similarity("Dei Gratia", "Deï Gratia") == 1.0


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("Seattle", "Siateul"),
        ("New York", "Niou York"),
        ("Portland", "Portlande"),
        ("Reno", "Rino"),
        ("Yale", "Yeïl"),
        ("D. B. Cooper", "Dé Bé Couper"),
        ("Carl Webb", "Karl Oueb"),
        ("Dei Gratia", "Deï Gratia"),
    ],
)
def test_anglophone_names_are_coherent_for_tts_and_asr(written: str, spoken: str) -> None:
    assert tnf.tts_text(written) == spoken + "."
    assert tnf.tts_text(spoken) == spoken + "."
    assert tnf.similarity(written, spoken) == 1.0


def test_no_split_of_large_numbers_bug() -> None:
    out = tnf.tts_text("1000000")
    assert "cent mille zero" not in out
    assert "un million" in out


def test_commas_and_periods_preserved() -> None:
    text = "Il entre, regarde, et part. Puis il revient ?"
    out = tnf.tts_text(text)
    assert out.count(",") == 2
    assert "." in out
    assert out.endswith("?")


def test_decimals_and_punctuation_spacing() -> None:
    out = tnf.tts_text("12,5% des gens, vraiment.")
    assert "douze virgule cinq pour cent" in out
    assert "," in out


@pytest.mark.parametrize(
    "text",
    [
        "12,5 %",
        "50 km/h",
        "M. Dupont et Mme Martin",
        "Dr Watson, 1er janvier",
        "1000000 euros",
        "1 250 000 personnes",
        "Mary Celeste & Dei Gratia",
        "Il entre, regarde, et part.",
    ],
)
def test_tts_text_and_asr_expected_are_coherent(text: str) -> None:
    assert normalize(tnf.tts_text(text)) == tnf.asr_expected(text)
    assert tnf.similarity(text, tnf.tts_text(text)) >= 0.99


def test_similarity_handles_symbols_on_both_sides() -> None:
    # Le texte attendu contient "km/h", l'ASR recopie "50 kilomètres heure" : plus de faux echec.
    assert tnf.similarity("50 km/h", "cinquante kilomètres heure") >= 0.99


def test_deliveries_single_source_and_speed_ranges() -> None:
    assert deliveries.delivery_problem("ryan", "doc_dynamique") is None
    assert deliveries.delivery_problem("ryan", "hook_choc") is None
    assert deliveries.delivery_problem("vivian", "doc_dynamique") is None
    assert deliveries.delivery_problem("vivian", "cri_bref") is not None
    for banned in ("grave", "murmure", "peur", "urgence", "suspense", "triste", "narration", "normal"):
        assert deliveries.delivery_problem("ryan", banned) is not None
    assert deliveries.delivery_problem("serena", "doc_dynamique") is not None
    assert deliveries.SPEED_MIN == 1.05
    assert deliveries.SPEED_MAX == 1.25
    assert deliveries.DEFAULT_SPEED == 1.10
    assert deliveries.SPEED_MIN <= deliveries.DEFAULT_SPEED <= deliveries.SPEED_MAX
    assert deliveries.speed_problem(1.25) is None
    assert deliveries.speed_problem(1.0) is not None
    assert deliveries.speed_problem(1.33) is not None
    assert deliveries.speed_warning(1.27) is not None
    assert deliveries.speed_warning(1.2) is None
