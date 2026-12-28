#!/usr/bin/env python3
"""Registre anti-doublon des videos publiees (schema v2, source unique state/published.json).

``state/published.json`` est l'unique source de verite. La version lisible par l'agent est
generee par run dans ``work/<run_id>/published_summary.txt`` (voir orchestration/task_builder.py).

Idempotence : un meme ``run_id`` ou un meme ``youtube_video_id`` met a jour l'entree existante
au lieu d'en ajouter une seconde. Le format v1 (sans ``version`` ou ``version: 1``) reste lisible
et est migre en v2 a la premiere ecriture.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..common.fs import atomic_write_text
from ..common.paths import repo_root
from ..common.text import slugify
from . import dedup

SCHEMA_VERSION = 2
ROOT = repo_root()
STATE_JSON = ROOT / "state" / "published.json"

SUMMARY_HEADER = (
    "REGISTRE DES VIDEOS PUBLIEES — ne jamais refaire un sujet deja liste ici.\n"
    "Genere depuis state/published.json. Format : date | topic_key | sujet | titre YouTube | URL\n"
)

# Alias de compatibilite pour les imports existants.
TXT_HEADER = SUMMARY_HEADER
content_tokens = dedup.content_tokens
similarity = dedup.similarity
key_overlap = dedup.key_overlap


def _root(root: Path | str | None) -> Path:
    return Path(root) if root else ROOT


def load_state(root: Path | str | None = None) -> dict[str, Any]:
    path = _root(root) / "state" / "published.json"
    if not path.exists():
        return {"version": SCHEMA_VERSION, "updated_at": None, "videos": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {"videos": []}
    data.setdefault("version", 1)
    if not isinstance(data.get("videos"), list):
        data["videos"] = []
    return data


def render_summary(state: Mapping[str, Any]) -> str:
    """Version texte du registre (injectee dans work/<run_id>/published_summary.txt)."""
    lines = [SUMMARY_HEADER.rstrip("\n")]
    videos = sorted(
        (v for v in state.get("videos", []) if isinstance(v, Mapping)),
        key=lambda v: str(v.get("published_at") or ""),
    )
    if not videos:
        lines.append("(aucune video publiee pour le moment)")
    for video in videos:
        date = str(video.get("published_at") or "")[:10]
        url = video.get("youtube_url") or (
            f"https://youtu.be/{video['youtube_video_id']}" if video.get("youtube_video_id") else "(non publie)"
        )
        lines.append(
            f"{date} | {video.get('topic_key', '')} | {video.get('topic_title', '')} | {video.get('title', '')} | {url}"
        )
    return "\n".join(lines) + "\n"


# Nom historique conserve pour compatibilite.
render_txt = render_summary


def save_state(state: dict[str, Any], root: Path | str | None = None) -> None:
    """Ecrit state/published.json (schema v2) atomiquement — une seule ecriture."""
    state["version"] = SCHEMA_VERSION
    state["updated_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = _root(root)
    atomic_write_text(
        base / "state" / "published.json",
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
    )


def find_duplicate(
    state: Mapping[str, Any],
    *,
    topic_key: str | None = None,
    topic_title: str | None = None,
    title: str | None = None,
    sha256: str | None = None,
    topic_threshold: float = 0.72,
    title_threshold: float = 0.80,
    entities: Iterable[str] | None = None,
    place: str | None = None,
    year: str | int | None = None,
    sources: Iterable[str] | None = None,
    source_domains: Iterable[str] | None = None,
) -> dict[str, Any] | None:
    return dedup.find_duplicate(
        state,
        topic_key=topic_key,
        topic_title=topic_title,
        title=title,
        sha256=sha256,
        topic_threshold=topic_threshold,
        title_threshold=title_threshold,
        entities=entities,
        place=place,
        year=year,
        sources=sources,
        source_domains=source_domains,
    )


def record_published(entry: Mapping[str, Any], root: Path | str | None = None) -> dict[str, Any]:
    """Enregistre une video publiee (idempotent sur run_id et youtube_video_id)."""
    base = _root(root)
    state = load_state(base)
    new_entry = dict(entry)
    new_entry.setdefault("published_at", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    new_entry["topic_key"] = slugify(str(new_entry.get("topic_key", ""))) or new_entry.get("topic_key", "")
    run_id = str(new_entry.get("run_id") or "").strip()
    video_id = str(new_entry.get("youtube_video_id") or "").strip()

    videos: list[Any] = state["videos"]
    match_idx: int | None = None
    for idx, existing in enumerate(videos):
        if not isinstance(existing, Mapping):
            continue
        if run_id and str(existing.get("run_id") or "").strip() == run_id:
            match_idx = idx
            break
        if video_id and str(existing.get("youtube_video_id") or "").strip() == video_id:
            match_idx = idx
            break

    if match_idx is not None:
        merged = dict(videos[match_idx])
        merged.update(new_entry)
        videos[match_idx] = merged
    else:
        videos.append(new_entry)
    save_state(state, base)
    return state


def registry_excerpt(root: Path | str | None = None) -> str:
    """Resume texte du registre lu depuis state/published.json (jamais depuis un .txt)."""
    return render_summary(load_state(root))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    state = load_state()
    if args and args[0] == "list":
        print(render_summary(state), end="")
    else:
        print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
