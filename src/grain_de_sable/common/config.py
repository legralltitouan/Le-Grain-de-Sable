"""Chargement unique de config/channel.json avec validation JSON Schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

from .paths import repo_root


class ConfigError(ValueError):
    """Configuration de chaine invalide ou introuvable."""


def validate_config(cfg: dict[str, Any], schema_path: Path) -> None:
    if not schema_path.is_file():
        raise ConfigError(f"schema introuvable : {schema_path}")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(cfg), key=lambda e: list(e.absolute_path))
    if errors:
        details = "; ".join(
            f"{'/'.join(str(p) for p in e.absolute_path) or '<racine>'}: {e.message}" for e in errors[:10]
        )
        raise ConfigError(f"config/channel.json invalide ({len(errors)} erreur(s)) : {details}")


def load_config(root: Path | str | None = None) -> dict[str, Any]:
    """Charge config/channel.json (racine du depot par defaut) et valide son schema."""
    base = Path(root) if root else repo_root()
    cfg_path = base / "config" / "channel.json"
    if not cfg_path.is_file():
        raise ConfigError(f"configuration introuvable : {cfg_path}")
    cfg: dict[str, Any] = json.loads(cfg_path.read_text(encoding="utf-8"))
    validate_config(cfg, base / "config" / "channel.schema.json")
    return cfg
