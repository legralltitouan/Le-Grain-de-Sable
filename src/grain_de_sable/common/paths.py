"""Resolution des binaires, de la racine du depot et de la bibliotheque Lemo-Opuscar."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from pathlib import Path


class MissingBinaryError(RuntimeError):
    """Binaire requis introuvable."""


def repo_root(start: Path | str | None = None) -> Path:
    """Racine du depot : dossier contenant config/channel.json."""
    candidates: list[Path] = []
    env = os.environ.get("GRAIN_DE_SABLE_ROOT", "").strip()
    if env:
        candidates.append(Path(env))
    if start:
        candidates.append(Path(start))
    here = Path(__file__).resolve()
    candidates.extend([Path.cwd(), *here.parents])
    for cand in candidates:
        base = cand.resolve()
        for parent in (base, *base.parents):
            if (parent / "config" / "channel.json").is_file():
                return parent
    return here.parents[3]


def find_bin(
    *names: str,
    env_var: str | None = None,
    extra_candidates: Iterable[str | Path] | None = None,
    fallback_candidates: Iterable[str | Path] | None = None,
) -> str:
    """Trouve un binaire par nom ou chemin explicite ; leve MissingBinaryError si absent."""
    cands: list[Path] = []
    for item in extra_candidates or ():
        if item and str(item).strip():
            cands.append(Path(item).expanduser())
    if env_var:
        raw = os.environ.get(env_var, "").strip()
        if raw:
            p = Path(raw).expanduser()
            if p.is_dir():
                cands.extend(p / n for n in names)
            else:
                cands.append(p)
    for name in names:
        variants = (name,) if name.endswith(".exe") else (name, f"{name}.exe")
        for variant in variants:
            found = shutil.which(variant)
            if found:
                cands.append(Path(found))
    for item in fallback_candidates or ():
        if item and str(item).strip():
            cands.append(Path(item).expanduser())
    for cand in cands:
        if cand.is_file():
            return str(cand)
    raise MissingBinaryError(f"outil introuvable : {' / '.join(names)}")


def find_lemo_lib(lib: str | Path | None = None) -> Path | None:
    """Bibliotheque Lemo-Opuscar (core/render/still.mjs present) ou None."""
    candidates: list[str | Path] = []
    if lib:
        candidates.append(lib)
    env = os.environ.get("LEMO_LIB", "").strip()
    if env:
        candidates.append(env)
    candidates.append(Path.home() / "lemo-opuscar")
    for cand in candidates:
        p = Path(cand).expanduser()
        if (p / "core" / "render" / "still.mjs").is_file():
            return p
    return None
