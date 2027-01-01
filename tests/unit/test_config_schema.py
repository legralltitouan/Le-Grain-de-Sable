"""Validation du schéma strict de config/channel.json (Lot 1)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "channel.json"
SCHEMA_PATH = ROOT / "config" / "channel.schema.json"


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(data)
    return data


@pytest.fixture(scope="module")
def config() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return data


def _errors(schema: dict[str, Any], instance: dict[str, Any]) -> list[Any]:
    validator = jsonschema.Draft202012Validator(schema)
    return list(validator.iter_errors(instance))


def test_channel_json_matches_schema(schema: dict[str, Any], config: dict[str, Any]) -> None:
    errors = _errors(schema, config)
    assert errors == [], "\n".join(e.message for e in errors)


def test_schema_is_draft_2020_12(schema: dict[str, Any]) -> None:
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_channel_name_harmonised(config: dict[str, Any]) -> None:
    assert config["channel"]["name"] == "Le Grain de Sable"


def test_style_rotation_is_consistent(config: dict[str, Any]) -> None:
    rotation = config["style_rotation"]
    assert isinstance(rotation, list)
    assert len(rotation) == 11
    assert len(set(rotation)) == len(rotation)
    assert config["style"] in rotation


def test_kits_match_schema_rotation_and_kit_directories(schema: dict[str, Any], config: dict[str, Any]) -> None:
    kits = config["kits"]
    assert set(kits) >= {"impasto", "crayon-book", "rubber-hose"}
    assert schema["properties"]["kits"]["propertyNames"]["enum"] == config["style_rotation"]
    for style, rel in kits.items():
        assert rel == f"assets/kits/{style}"
        assert (ROOT / rel / "KIT.md").is_file()
    broken = copy.deepcopy(config)
    broken["kits"]["crayon-book"] = "assets/kits/crayon_book"
    assert _errors(schema, broken)
    broken = copy.deepcopy(config)
    broken["kits"]["rubber-hose"] = "C:/tmp/kit"
    assert _errors(schema, broken)


def test_duration_bounds_are_ordered(config: dict[str, Any]) -> None:
    fmt = config["format"]
    assert fmt["duration_min_s"] < fmt["duration_target_s"] < fmt["duration_max_s"]
    assert (fmt["duration_min_s"], fmt["duration_target_s"], fmt["duration_max_s"]) == (40, 48, 55)


def test_default_voice_speed_is_dense(config: dict[str, Any]) -> None:
    assert config["voice"]["speed"] == 1.1


def test_channel_schema_keeps_additional_properties_false(schema: dict[str, Any]) -> None:
    voice_schema = schema["properties"]["voice"]
    assert schema["additionalProperties"] is False
    assert voice_schema["additionalProperties"] is False
    assert voice_schema["properties"]["cast"]["additionalProperties"] is False


def test_voice_schema_restricts_voices_and_speed(schema: dict[str, Any], config: dict[str, Any]) -> None:
    voice_schema = schema["properties"]["voice"]
    assert set(voice_schema["properties"]["voice"]["enum"]) == {"ryan", "vivian"}
    assert set(voice_schema["properties"]["cast"]["properties"]["narrateur"]["enum"]) == {"ryan", "vivian"}
    assert set(voice_schema["properties"]["cast"]["properties"]["femme"]["enum"]) == {"ryan", "vivian"}
    assert voice_schema["properties"]["speed"]["minimum"] >= 1.05
    assert config["voice"]["voice"] in {"ryan", "vivian"}
    assert config["voice"]["cast"] == {"narrateur": "ryan", "femme": "vivian"}


@pytest.mark.parametrize("bad_voice", ["aiden", "serena", "sohee", "eric", "dylan"])
def test_unlisted_voice_is_rejected(schema: dict[str, Any], config: dict[str, Any], bad_voice: str) -> None:
    broken = copy.deepcopy(config)
    broken["voice"]["voice"] = bad_voice
    assert _errors(schema, broken), f"voice.voice={bad_voice} devrait etre refuse"
    broken_cast = copy.deepcopy(config)
    broken_cast["voice"]["cast"]["femme"] = bad_voice
    assert _errors(schema, broken_cast), f"voice.cast.femme={bad_voice} devrait etre refuse"


def test_slow_voice_speed_is_rejected(schema: dict[str, Any], config: dict[str, Any]) -> None:
    broken = copy.deepcopy(config)
    broken["voice"]["speed"] = 1.0
    assert _errors(schema, broken), "voice.speed=1.0 (< 1.05) devrait etre refuse"
    broken["voice"]["speed"] = 1.05
    assert _errors(schema, broken) == []


@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("channel", "name"),
        ("channel", "language"),
        ("format", "width"),
        ("format", "height"),
        ("format", "duration_min_s"),
        ("format", "duration_max_s"),
        ("style_rotation", None),
        ("voice", "voice"),
        ("voice", "cast"),
        ("thumbnail", "width"),
        ("thumbnail", "height"),
        ("youtube", "privacy"),
        ("limits", "agent_timeout_minutes"),
        ("limits", "min_sources"),
    ],
)
def test_missing_required_field_is_rejected(
    schema: dict[str, Any], config: dict[str, Any], section: str, key: str | None
) -> None:
    broken = copy.deepcopy(config)
    if key is None:
        del broken[section]
    else:
        del broken[section][key]
    assert _errors(schema, broken), f"le champ {section}.{key} devrait être obligatoire"


@pytest.mark.parametrize(
    "obsolete_key",
    [
        "kicker",
        "accent",
        "ink",
        "shade",
        "font_title",
        "font_kicker",
        "font_foot",
        "title",
        "layout",
        "shade_color",
    ],
)
def test_obsolete_thumbnail_key_is_rejected(schema: dict[str, Any], config: dict[str, Any], obsolete_key: str) -> None:
    broken = copy.deepcopy(config)
    broken["thumbnail"][obsolete_key] = "x"
    assert _errors(schema, broken), f"la clé obsolète thumbnail.{obsolete_key} devrait être refusée"


@pytest.mark.parametrize("duplicate_key", ["duration_min_s", "duration_max_s"])
def test_duplicate_duration_key_in_limits_is_rejected(
    schema: dict[str, Any], config: dict[str, Any], duplicate_key: str
) -> None:
    broken = copy.deepcopy(config)
    broken["limits"][duplicate_key] = 48
    assert _errors(schema, broken), f"limits.{duplicate_key} duplique format.{duplicate_key}"


def test_top_level_unknown_key_is_rejected(schema: dict[str, Any], config: dict[str, Any]) -> None:
    broken = copy.deepcopy(config)
    broken["unexpected"] = True
    assert _errors(schema, broken)


def test_state_json_files_are_readable() -> None:
    published = json.loads((ROOT / "state" / "published.json").read_text(encoding="utf-8"))
    assert isinstance(published.get("version"), int)
    assert isinstance(published.get("videos"), list)

    rotation = json.loads((ROOT / "state" / "rotation.json").read_text(encoding="utf-8"))
    assert isinstance(rotation.get("cursor"), int)
    assert isinstance(rotation.get("history"), list)
    for item in rotation["history"]:
        assert isinstance(item, dict)
        assert {"run_id", "style", "result", "at"} <= set(item)
