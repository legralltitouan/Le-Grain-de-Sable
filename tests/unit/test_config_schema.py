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
    assert config["channel"]["name"] == "Chroniques du Mystère"


def test_style_rotation_is_consistent(config: dict[str, Any]) -> None:
    rotation = config["style_rotation"]
    assert isinstance(rotation, list)
    assert len(rotation) == 11
    assert len(set(rotation)) == len(rotation)
    assert config["style"] in rotation


def test_duration_bounds_are_ordered(config: dict[str, Any]) -> None:
    fmt = config["format"]
    assert fmt["duration_min_s"] < fmt["duration_target_s"] < fmt["duration_max_s"]
    assert (fmt["duration_min_s"], fmt["duration_target_s"], fmt["duration_max_s"]) == (40, 48, 55)


def test_default_voice_speed_is_dense(config: dict[str, Any]) -> None:
    assert config["voice"]["speed"] == 1.1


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
