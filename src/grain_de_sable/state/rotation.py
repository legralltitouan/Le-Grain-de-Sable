"""Rotation des styles (state/rotation.json).

Le curseur n'avance **qu'apres un succes de publication** (upload YouTube + registre), ou
en dry-run uniquement avec l'opt-in explicite ``--advance-rotation``. Un echec d'upload ou
un dry-run par defaut ne modifie jamais ``state/rotation.json``.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from ..common.fs import atomic_write_text
from ..common.paths import repo_root


class RotationError(ValueError):
    """Rotation impossible (style absent, configuration invalide)."""


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _root(root: Path | str | None) -> Path:
    return Path(root) if root else repo_root()


def style_rotation(cfg: dict[str, Any]) -> list[str]:
    rot = [str(s).strip() for s in (cfg.get("style_rotation") or []) if str(s).strip()]
    if not rot:
        one = str(cfg.get("style", "")).strip()
        rot = [one] if one and one != "auto" else []
    return rot


def load_rotation(root: Path | str | None = None) -> dict[str, Any]:
    """Curseur de la rotation des styles (state/rotation.json)."""
    path = _root(root) / "state" / "rotation.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def save_rotation(data: dict[str, Any], root: Path | str | None = None) -> None:
    path = _root(root) / "state" / "rotation.json"
    data["updated_at"] = now_utc()
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def choose_style(
    cfg: dict[str, Any],
    state: dict[str, Any],
    explicit: str | None = None,
    rotation: dict[str, Any] | None = None,
    root: Path | str | None = None,
) -> tuple[str, int | None, str]:
    """Style du prochain short : explicite, sinon suivant de la rotation.

    La rotation suit le curseur ``state/rotation.json`` ; sans fichier de rotation, elle
    retombe sur le nombre de videos publiees. Retourne (style, index dans la rotation, source).
    """
    rot = style_rotation(cfg)
    if explicit and explicit != "auto":
        return explicit, (rot.index(explicit) if explicit in rot else None), "explicit"
    if not rot:
        sys.exit(
            "prepare: aucun style defini. Passe --style <slug> ou renseigne style_rotation dans config/channel.json."
        )
    cur = rotation if rotation is not None else load_rotation(root)
    cursor = cur.get("cursor")
    if not isinstance(cursor, int):
        cursor = len(state.get("videos", []))
    idx = cursor % len(rot)
    return rot[idx], idx, "rotation"


def record_rotation(
    run_info: dict[str, Any],
    root: Path | str,
    cfg: dict[str, Any],
    *,
    dry_run: bool = False,
    advance: bool = False,
) -> dict[str, Any]:
    """Avance le curseur de rotation apres un succes de publication.

    - ``root`` et ``cfg`` sont explicites (pas de relecture implicite de la config).
    - En ``dry_run``, rien n'est ecrit sauf si ``advance=True`` (flag ``--advance-rotation``).
    - Idempotent : un ``run_id`` deja present dans l'historique ne modifie rien.
    """
    root_path = Path(root)
    data = load_rotation(root_path)
    if dry_run and not advance:
        return data

    rot = style_rotation(cfg)
    style = str(run_info.get("style") or "")
    run_id = str(run_info.get("run_id") or "")
    raw_hist = data.get("history")
    hist: list[Any] = raw_hist if isinstance(raw_hist, list) else []
    if run_id and any(isinstance(h, dict) and h.get("run_id") == run_id for h in hist):
        return data

    cursor = data.get("cursor")
    if not isinstance(cursor, int):
        cursor = 0
    if rot and style in rot:
        cursor = (rot.index(style) + 1) % len(rot)
    data["cursor"] = cursor
    hist.append(
        {
            "run_id": run_id,
            "style": style,
            "mode": run_info.get("mode"),
            "result": "dry-run" if dry_run else "published",
            "at": now_utc(),
        }
    )
    data["history"] = hist[-40:]
    save_rotation(data, root_path)
    if rot:
        print(f"ROTATION: prochain style = {rot[cursor]} (position {cursor + 1}/{len(rot)})")
    return data
