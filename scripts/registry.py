#!/usr/bin/env python3
"""Registre anti-doublon des videos publiees.

Deux fichiers synchronises :
  - state/published.json : source de verite (sha256, youtube_video_id, metadonnees...)
  - state/published.txt  : version lisible par l'agent et par l'humain

Le pipeline refuse une video dont le topic_key, le sujet, le titre ou l'empreinte
SHA-256 ressemble a une video deja publiee.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
STATE_JSON = STATE_DIR / "published.json"
STATE_TXT = STATE_DIR / "published.txt"

TXT_HEADER = (
    "REGISTRE DES VIDEOS PUBLIEES — ne jamais refaire un sujet deja liste ici.\n"
    "Format : date | topic_key | sujet | titre YouTube | URL\n"
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def slugify(text: str, max_len: int = 60) -> str:
    slug = normalize(text).replace(" ", "-").strip("-")
    return slug[:max_len].strip("-")


STOP_WORDS = {
    "le", "la", "les", "un", "une", "des", "de", "du", "d", "l", "et", "ou", "en", "au", "aux",
    "sur", "sous", "dans", "pour", "par", "sans", "avec", "est", "sont", "qui", "que", "ce",
    "cette", "ces", "son", "sa", "ses", "mystere", "affaire", "histoire", "vraie", "enquete",
    "disparition", "secret", "enigme", "verite", "cas", "mort", "vol", "evasion", "homme",
    "femme", "nuit", "jour", "ans", "short", "shorts", "documentee", "classee",
}


def content_tokens(text: str) -> set[str]:
    norm = normalize(text)
    toks = [t for t in norm.split() if len(t) >= 3 and t not in STOP_WORDS]
    return set(toks)


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / max(1, len(ta | tb))
    return max(seq, 0.5 * seq + 0.5 * jac)


def key_overlap(a: str, b: str) -> float:
    """Recouvrement sur les mots porteurs de sens (evite les doublons reformules)."""
    ca, cb = content_tokens(a), content_tokens(b)
    if not ca or not cb:
        return 0.0
    inter = len(ca & cb)
    return inter / max(1, min(len(ca), len(cb)))


def load_state(root: Path | None = None) -> dict:
    root = Path(root) if root else ROOT
    path = root / "state" / "published.json"
    if not path.exists():
        return {"version": 1, "updated_at": None, "videos": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("version", 1)
    data.setdefault("videos", [])
    return data


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def render_txt(state: dict) -> str:
    lines = [TXT_HEADER.rstrip("\n")]
    videos = sorted(state.get("videos", []), key=lambda v: v.get("published_at") or "")
    if not videos:
        lines.append("(aucune video publiee pour le moment)")
    for v in videos:
        date = (v.get("published_at") or "")[:10]
        url = v.get("youtube_url") or (
            f"https://youtu.be/{v['youtube_video_id']}" if v.get("youtube_video_id") else "(non publie)"
        )
        lines.append(
            f"{date} | {v.get('topic_key', '')} | {v.get('topic_title', '')} | {v.get('title', '')} | {url}"
        )
    return "\n".join(lines) + "\n"


def save_state(state: dict, root: Path | None = None) -> None:
    root = Path(root) if root else ROOT
    state["updated_at"] = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _atomic_write(root / "state" / "published.json", json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    _atomic_write(root / "state" / "published.txt", render_txt(state))


def find_duplicate(
    state: dict,
    *,
    topic_key: str | None = None,
    topic_title: str | None = None,
    title: str | None = None,
    sha256: str | None = None,
    topic_threshold: float = 0.72,
    title_threshold: float = 0.80,
) -> dict | None:
    """Retourne {'reason':..., 'video':...} si la nouvelle video ressemble a une video publiee."""
    key = slugify(topic_key or "")
    for v in state.get("videos", []):
        if sha256 and v.get("sha256") and v["sha256"] == sha256:
            return {"reason": "same_video_sha256", "video": v}
        vkey = slugify(v.get("topic_key") or "")
        if key and vkey and key == vkey:
            return {"reason": "same_topic_key", "video": v}
        if key and vkey and (len(key) >= 6 and (key in vkey or vkey in key)):
            return {"reason": "topic_key_substring", "video": v}
        if key and vkey:
            k_sim = similarity(key.replace("-", " "), vkey.replace("-", " "))
            k_ov = key_overlap(key.replace("-", " "), vkey.replace("-", " "))
            if k_sim >= 0.78 or (len(content_tokens(key.replace("-", " "))) >= 2 and k_ov >= 0.75):
                return {"reason": f"topic_key_overlap={k_ov:.2f}", "video": v}
        if topic_title:
            vt = v.get("topic_title", "")
            sim = similarity(topic_title, vt)
            ov = key_overlap(topic_title, vt)
            if sim >= topic_threshold:
                return {"reason": f"topic_similarity={sim:.2f}", "video": v}
            if len(content_tokens(topic_title)) >= 2 and ov >= 0.75:
                return {"reason": f"topic_keyword_overlap={ov:.2f}", "video": v}
        if title:
            vt = v.get("title", "")
            sim = similarity(title, vt)
            ov = key_overlap(title, vt)
            if sim >= title_threshold:
                return {"reason": f"title_similarity={sim:.2f}", "video": v}
            if len(content_tokens(title)) >= 2 and ov >= 0.80:
                return {"reason": f"title_keyword_overlap={ov:.2f}", "video": v}
    return None


def record_published(entry: dict, root: Path | None = None) -> dict:
    root = Path(root) if root else ROOT
    state = load_state(root)
    entry = dict(entry)
    entry.setdefault(
        "published_at", _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    entry["topic_key"] = slugify(entry.get("topic_key", "")) or entry["topic_key"]
    state["videos"].append(entry)
    save_state(state, root)
    return state


def registry_excerpt(root: Path | None = None) -> str:
    root = Path(root) if root else ROOT
    path = root / "state" / "published.txt"
    return path.read_text(encoding="utf-8") if path.exists() else TXT_HEADER


if __name__ == "__main__":
    import sys

    st = load_state()
    if len(sys.argv) > 1 and sys.argv[1] == "list":
        print(render_txt(st))
    else:
        print(json.dumps(st, ensure_ascii=False, indent=2))
