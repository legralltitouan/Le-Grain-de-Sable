#!/usr/bin/env python3
"""Generateur du dashboard statique GitHub Pages (`gds site`).

Construit ``<out>/data/dashboard.json`` (ou ``dashboard.enc.json`` si
``DASHBOARD_PASSWORD`` est defini) a partir de sources whitelistees :

  - ``state/published.json`` (registre des videos, champs limites) ;
  - ``state/rotation.json`` (curseur + historique recent) ;
  - ``config/channel.json`` (identite, format, voix, contraintes) ;
  - ``docs/style-previews/current/style-<slug>.jpg`` (apercus copies dans
    ``<out>/assets/styles/`` uniquement pour les styles de la rotation) ;
  - ``state/analytics/latest.json`` si present (metriques agregees uniquement).

Liste blanche stricte : aucun secret, token, email, chemin machine local, log brut
ni transcript n'est copie. Un nettoyage final supprime toute cle interdite et masque
les emails/chemins locaux residuels.

Chiffrement optionnel : si ``DASHBOARD_PASSWORD`` est fourni (secret GitHub), le JSON
est chiffre en AES-256-GCM avec une cle derivee par PBKDF2-HMAC-SHA256 (sel 16 octets
et IV 12 octets aleatoires). Le format est compatible Web Crypto natif (navigateur) ;
le mot de passe n'est jamais ecrit dans un fichier ni affiche.

Usage :
  gds site [--out site] [--repo owner/name]
  DASHBOARD_PASSWORD=... gds site --out site
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..common.fs import atomic_write_text
from ..common.paths import repo_root

DEFAULT_REPO = "legralltitouan/Le-Grain-de-Sable"
DEFAULT_WORKFLOW_FILE = "shorts.yml"
DEFAULT_WORKFLOW_NAME = "Shorts Factory"
PBKDF2_ITERATIONS = 200_000
SALT_BYTES = 16
IV_BYTES = 12
KEY_BYTES = 32
STATIC_FILES = ("index.html", "styles.css", "app.js")
MAX_SOURCES = 20
MAX_HISTORY = 16

STYLE_LABELS: dict[str, str] = {
    "urban-sketch": "Urban Sketch — encre & lavis",
    "impasto": "Impasto — huile épaisse",
    "halftone-dossier": "Halftone Dossier — trame d'enquête",
    "flat-space-explainer": "Flat Space Explainer — schéma clair",
    "crayon-book": "Crayon Book — carnet de croquis",
    "paper-lantern": "Paper Lantern — lumière de papier",
    "silkscreen-poster": "Sérigraphie — affiche en aplats",
    "vintage-collage": "Collage vintage — papiers découpés",
    "spy-titles": "Spy Titles — générique espion",
    "assembly-line-diagram": "Chaîne de montage — diagramme",
    "rubber-hose": "Rubber Hose — cartoon 1930",
}

CRONS = [
    {"id": "principal", "role": "principal", "cron": "17 6 * * *", "label": "Lancement principal"},
    {"id": "filet1", "role": "filet1", "cron": "23 10 * * *", "label": "Filet de sécurité n°1"},
    {"id": "filet2", "role": "filet2", "cron": "19 13 * * *", "label": "Filet de sécurité n°2"},
]
SECURITE = [
    {"id": "filet1", "cron": "23 10 * * *", "label": "Filet n°1", "heure_utc": "10:23"},
    {"id": "filet2", "cron": "19 13 * * *", "label": "Filet n°2", "heure_utc": "13:19"},
]

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LOCAL_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|(?:^|\s)/(?:home|Users)/[^\s\"']+)")
FORBIDDEN_KEY_RE = re.compile(
    r"(token|secret|passw|email|credential|api[_-]?key|private[_-]?key|cookie|session|transcript|local[_-]?path|auth[_-]?token)",
    re.IGNORECASE,
)
SENSITIVE_VALUE_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}|GOCSPX-[A-Za-z0-9_-]+|1//0[A-Za-z0-9_-]{10,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+)",
)


# --- netteyage / liste blanche -------------------------------------------------


def _clean_str(value: Any, *, max_len: int = 4000) -> str:
    text = "" if value is None else str(value)
    text = SENSITIVE_VALUE_RE.sub("[masque]", text)
    text = EMAIL_RE.sub("[email masque]", text)
    text = LOCAL_PATH_RE.sub("[chemin masque]", text)
    text = text.strip()
    if len(text) > max_len:
        text = text[:max_len]
    return text


def _str_or_none(value: Any, *, max_len: int = 4000) -> str | None:
    if value is None:
        return None
    text = _clean_str(value, max_len=max_len)
    return text or None


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        out = float(value)
    elif isinstance(value, str):
        try:
            out = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def _int(value: Any, default: int = 0) -> int:
    num = _num(value)
    return int(num) if num is not None else default


def _iso_now(now: dt.datetime | None = None) -> str:
    moment = now or dt.datetime.now(dt.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def scrub(obj: Any) -> Any:
    """Nettoyage final : supprime toute cle interdite et masque emails/chemins/secrets."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            name = str(key)
            if FORBIDDEN_KEY_RE.search(name):
                continue
            out[name] = scrub(value)
        return out
    if isinstance(obj, list):
        return [scrub(item) for item in obj]
    if isinstance(obj, str):
        return _clean_str(obj)
    if isinstance(obj, (int, float, bool)) or obj is None:
        return obj
    return _clean_str(obj)


def load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


# --- extraction whitelistee -----------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _extract_voice(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        cast_raw = _as_dict(raw.get("cast"))
        return {
            "voice": _str_or_none(raw.get("voice"), max_len=40),
            "engine": _str_or_none(raw.get("engine"), max_len=40),
            "model": _str_or_none(raw.get("model"), max_len=80),
            "language": _str_or_none(raw.get("language"), max_len=16),
            "speed": _num(raw.get("speed")),
            "rate": _num(raw.get("rate")),
            "gap_s": _num(raw.get("gap_s")),
            "cast": {
                "narrateur": _str_or_none(cast_raw.get("narrateur"), max_len=40),
                "femme": _str_or_none(cast_raw.get("femme"), max_len=40),
            },
        }
    if isinstance(raw, str) and raw.strip():
        return {"voice": _clean_str(raw, max_len=40), "engine": None, "model": None, "language": None}
    return {"voice": None, "engine": None, "model": None, "language": None}


def _first_num(raw: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key in raw:
            val = _num(raw.get(key))
            if val is not None:
                return val
    return None


def _extract_video(raw: Any, now: dt.datetime) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    vid = _str_or_none(raw.get("youtube_video_id"), max_len=32)
    if vid and not VIDEO_ID_RE.match(vid):
        vid = None
    privacy = _str_or_none(raw.get("privacy"), max_len=16)
    if privacy not in ("public", "unlisted", "private"):
        privacy = "private"
    publish_at = _str_or_none(raw.get("publish_at"), max_len=40)
    published_at = _str_or_none(raw.get("published_at"), max_len=40)
    status = "privee" if privacy == "private" else "publiee"
    if publish_at:
        try:
            parsed = dt.datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            parsed = None
        if parsed is not None:
            # Date passee : YouTube a publie automatiquement la video programmee.
            status = "programmee" if parsed > now else "publiee"
    sources: list[str] = []
    raw_sources = raw.get("sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            if isinstance(item, str):
                url = _clean_str(item, max_len=500)
                if url.startswith("https://") and url not in sources:
                    sources.append(url)
            if len(sources) >= MAX_SOURCES:
                break
    style = _str_or_none(raw.get("style"), max_len=60)
    if style and not SLUG_RE.match(style):
        style = None
    voice = _extract_voice(raw.get("voice"))
    asr = _first_num(raw, ("asr_score", "asr_min_similarity", "asr_similarity"))
    loudness = _first_num(raw, ("loudness_lufs", "lufs"))
    peak = _first_num(raw, ("true_peak_dbfs", "peak_dbfs", "peak"))
    yt_url = f"https://youtu.be/{vid}" if vid else _str_or_none(raw.get("youtube_url"), max_len=200)
    if yt_url and not yt_url.startswith("https://"):
        yt_url = None
    return {
        "run_id": _str_or_none(raw.get("run_id"), max_len=80),
        "topic_key": _str_or_none(raw.get("topic_key"), max_len=120),
        "topic_title": _str_or_none(raw.get("topic_title"), max_len=300),
        "title": _str_or_none(raw.get("title"), max_len=300) or "(sans titre)",
        "youtube_video_id": vid,
        "youtube_url": yt_url,
        "thumbnail_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else None,
        "privacy": privacy,
        "status": status,
        "publish_at": publish_at,
        "published_at": published_at,
        "thumbnail_set": bool(raw.get("thumbnail_set")),
        "thumbnail_mode": _str_or_none(raw.get("thumbnail_mode"), max_len=16),
        "duration_s": _num(raw.get("duration_s")),
        "style": style,
        "voice": voice,
        "asr_score": asr,
        "loudness_lufs": loudness,
        "true_peak_dbfs": peak,
        "sources": sources,
        "sources_count": len(sources),
    }


def extract_videos(published: Any, now: dt.datetime) -> list[dict[str, Any]]:
    raw_videos = published.get("videos") if isinstance(published, dict) else None
    if not isinstance(raw_videos, list):
        return []
    videos = [v for item in raw_videos if (v := _extract_video(item, now)) is not None]
    videos.sort(key=lambda v: str(v.get("published_at") or v.get("publish_at") or ""), reverse=True)
    return videos


def _extract_styles_and_rotation(
    cfg: Any, rotation: Any, preview_paths: dict[str, str], videos: list[dict[str, Any]]
) -> dict[str, Any]:
    cfg_obj = cfg if isinstance(cfg, dict) else {}
    raw_rot = cfg_obj.get("style_rotation")
    rotation_list: list[str] = []
    if isinstance(raw_rot, list):
        for item in raw_rot:
            if isinstance(item, str) and SLUG_RE.match(item) and item not in rotation_list:
                rotation_list.append(item)
    rot_obj = rotation if isinstance(rotation, dict) else {}
    cursor_raw = rot_obj.get("cursor")
    cursor = int(cursor_raw) if isinstance(cursor_raw, int) and not isinstance(cursor_raw, bool) else len(videos)
    next_index = cursor % len(rotation_list) if rotation_list else 0
    next_style = rotation_list[next_index] if rotation_list else None
    styles = [
        {
            "slug": slug,
            "label": STYLE_LABELS.get(slug, slug.replace("-", " ").capitalize()),
            "preview": preview_paths.get(slug),
            "position": idx + 1,
            "is_next": slug == next_style,
        }
        for idx, slug in enumerate(rotation_list)
    ]
    history: list[dict[str, Any]] = []
    raw_hist = rot_obj.get("history")
    if isinstance(raw_hist, list):
        for item in raw_hist[-MAX_HISTORY:]:
            if not isinstance(item, dict):
                continue
            res = _str_or_none(item.get("result"), max_len=24)
            if res not in ("published", "dry-run"):
                res = "autre"
            history.append(
                {
                    "run_id": _str_or_none(item.get("run_id"), max_len=80),
                    "style": _str_or_none(item.get("style"), max_len=60),
                    "mode": _str_or_none(item.get("mode"), max_len=24),
                    "result": res,
                    "at": _str_or_none(item.get("at"), max_len=40),
                }
            )
    return {
        "cursor": cursor,
        "next_index": next_index,
        "next_style": next_style,
        "next_label": STYLE_LABELS.get(next_style, next_style) if next_style else None,
        "styles": styles,
        "history": list(reversed(history)),
        "updated_at": _str_or_none(rot_obj.get("updated_at"), max_len=40),
        "rotation": rotation_list,
    }


def _extract_config(cfg: Any) -> dict[str, Any]:
    cfg_obj = _as_dict(cfg)
    channel_raw = _as_dict(cfg_obj.get("channel"))
    channel = {
        key: _str_or_none(channel_raw.get(key), max_len=500)
        for key in ("name", "language", "genre", "audience", "tone")
    }
    fmt_raw = _as_dict(cfg_obj.get("format"))
    fmt = {
        "width": _int(fmt_raw.get("width"), 1080),
        "height": _int(fmt_raw.get("height"), 1920),
        "fps": _int(fmt_raw.get("fps"), 24),
        "duration_target_s": _num(fmt_raw.get("duration_target_s")),
        "duration_min_s": _num(fmt_raw.get("duration_min_s")),
        "duration_max_s": _num(fmt_raw.get("duration_max_s")),
    }
    voice = _extract_voice(cfg_obj.get("voice"))
    yt_raw = _as_dict(cfg_obj.get("youtube"))
    youtube = {
        "privacy": _str_or_none(yt_raw.get("privacy"), max_len=16),
        "category_id": _str_or_none(yt_raw.get("category_id"), max_len=8),
        "license": _str_or_none(yt_raw.get("license"), max_len=32),
        "shorts_hashtag": _str_or_none(yt_raw.get("shorts_hashtag"), max_len=32),
    }
    limits_raw = _as_dict(cfg_obj.get("limits"))
    limits = {
        "agent_timeout_minutes": _int(limits_raw.get("agent_timeout_minutes"), 300),
        "min_sources": _int(limits_raw.get("min_sources"), 2),
    }
    style = _str_or_none(cfg_obj.get("style"), max_len=60)
    if style and not SLUG_RE.match(style):
        style = None
    return {
        "channel": {k: v for k, v in channel.items() if v},
        "format": fmt,
        "voice": voice,
        "youtube": youtube,
        "limits": limits,
        "style": style,
    }


def _bucket(raw: Any) -> dict[str, Any]:
    obj = _as_dict(raw)
    return {
        "videos": _int(obj.get("videos"), 0),
        "matched_videos": _int(obj.get("matched_videos"), 0),
        "views": _int(obj.get("views"), 0),
        "minutes_watched": _num(obj.get("minutes_watched")) or 0.0,
        "avg_view_duration_s": _num(obj.get("avg_view_duration_s")),
        "avg_view_percentage": _num(obj.get("avg_view_percentage")),
    }


def extract_analytics(raw: Any) -> dict[str, Any]:
    """Metriques Analytics agregees uniquement ; jamais le message brut ni les logs."""
    if not isinstance(raw, dict):
        return {"available": False, "status": "absent"}
    status = _str_or_none(raw.get("status"), max_len=32) or "unknown"
    window_raw = _as_dict(raw.get("window"))
    window = {
        "start_date": _str_or_none(window_raw.get("start_date"), max_len=16),
        "end_date": _str_or_none(window_raw.get("end_date"), max_len=16),
        "days": _int(window_raw.get("days"), 0),
    }
    buckets_raw = _as_dict(raw.get("duration_buckets"))
    duration_buckets = {
        "min_s": _num(buckets_raw.get("min_s")),
        "max_s": _num(buckets_raw.get("max_s")),
    }

    def _dict_of_buckets(key: str) -> dict[str, dict[str, Any]]:
        src = raw.get(key)
        if not isinstance(src, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for name, val in src.items():
            clean_name = _clean_str(name, max_len=80)
            if clean_name and not FORBIDDEN_KEY_RE.search(clean_name):
                out[clean_name] = _bucket(val)
        return out

    return {
        "available": True,
        "status": status,
        "generated_at": _str_or_none(raw.get("generated_at"), max_len=40),
        "window": window,
        "duration_buckets": duration_buckets,
        "published_videos": _int(raw.get("published_videos"), 0),
        "matched_videos": _int(raw.get("matched_videos"), 0),
        "totals": _bucket(raw.get("totals")),
        "by_style": _dict_of_buckets("by_style"),
        "by_voice": _dict_of_buckets("by_voice"),
        "by_duration_bucket": _dict_of_buckets("by_duration_bucket"),
    }


def copy_previews(root: Path, out: Path, slugs: list[str]) -> dict[str, str]:
    """Copie uniquement les apercus des styles de la rotation dans assets/styles/."""
    src_dir = root / "docs" / "style-previews" / "current"
    dst_dir = out / "assets" / "styles"
    copied: dict[str, str] = {}
    for slug in slugs:
        if not SLUG_RE.match(slug):
            continue
        src = src_dir / f"style-{slug}.jpg"
        if not src.is_file():
            continue
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / f"style-{slug}.jpg"
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
        copied[slug] = f"assets/styles/style-{slug}.jpg"
    return copied


def copy_static(root: Path, out: Path) -> list[str]:
    """Copie la coque statique (index.html, styles.css, app.js) si out != site source."""
    src_dir = root / "site"
    copied: list[str] = []
    for name in STATIC_FILES:
        src = src_dir / name
        if not src.is_file():
            continue
        dst = out / name
        if src.resolve() == dst.resolve():
            copied.append(name)
            continue
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(name)
    return copied


def build_dashboard(
    root: Path | str,
    *,
    now: dt.datetime | None = None,
    preview_paths: dict[str, str] | None = None,
    repo: str | None = None,
) -> dict[str, Any]:
    """Construit le dashboard whitelistee (sans ecrire de fichier)."""
    root_path = Path(root)
    moment = now or dt.datetime.now(dt.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    published = load_json(root_path / "state" / "published.json")
    rotation = load_json(root_path / "state" / "rotation.json")
    cfg = load_json(root_path / "config" / "channel.json")
    analytics_path = root_path / "state" / "analytics" / "latest.json"
    analytics_raw = load_json(analytics_path)
    videos = extract_videos(published, moment)
    rotation_data = _extract_styles_and_rotation(cfg, rotation, preview_paths or {}, videos)
    config_data = _extract_config(cfg)
    repo_slug = (repo or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO).strip()
    if not REPO_RE.match(repo_slug):
        repo_slug = DEFAULT_REPO
    dashboard: dict[str, Any] = {
        "schema": 1,
        "generated_at": _iso_now(moment),
        "channel": config_data["channel"],
        "format": config_data["format"],
        "voice": config_data["voice"],
        "youtube": config_data["youtube"],
        "limits": config_data["limits"],
        "default_style": config_data["style"],
        "rotation": rotation_data,
        "videos": videos,
        "analytics": extract_analytics(analytics_raw),
        "repo": {
            "full_name": repo_slug,
            "workflow_file": DEFAULT_WORKFLOW_FILE,
            "workflow_name": DEFAULT_WORKFLOW_NAME,
        },
        "crons": CRONS,
        "securite": SECURITE,
    }
    return scrub(dashboard)


# --- chiffrement AES-256-GCM + PBKDF2 -------------------------------------------


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def encrypt_dashboard(payload: dict[str, Any], password: str) -> dict[str, Any]:
    """Chiffre le dashboard en AES-256-GCM (cle PBKDF2-HMAC-SHA256, sel + IV aleatoires)."""
    if not password:
        raise ValueError("mot de passe vide")
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    salt = secrets.token_bytes(SALT_BYTES)
    iv = secrets.token_bytes(IV_BYTES)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=KEY_BYTES)
    ciphertext = AESGCM(key).encrypt(iv, plaintext, None)
    return {
        "version": 1,
        "alg": "AES-256-GCM",
        "kdf": {
            "name": "PBKDF2",
            "hash": "SHA-256",
            "iterations": PBKDF2_ITERATIONS,
            "key_length": 256,
            "salt": _b64e(salt),
        },
        "iv": _b64e(iv),
        "ciphertext": _b64e(ciphertext),
    }


def decrypt_dashboard(blob: dict[str, Any], password: str) -> dict[str, Any]:
    """Dechiffre un blob produit par ``encrypt_dashboard`` (usage tests/verification)."""
    try:
        kdf = blob["kdf"]
        salt = _b64d(str(kdf["salt"]))
        iv = _b64d(str(blob["iv"]))
        ciphertext = _b64d(str(blob["ciphertext"]))
        iterations = int(kdf.get("iterations", PBKDF2_ITERATIONS))
        key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=KEY_BYTES)
        plain = AESGCM(key).decrypt(iv, ciphertext, None)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("dechiffrement impossible (mot de passe ou format invalide)") from exc
    data = json.loads(plain.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("contenu dechiffre invalide")
    return data


# --- build complet ---------------------------------------------------------------


def build_site(
    out_dir: Path | str,
    *,
    root: Path | str | None = None,
    password: str | None = None,
    repo: str | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Genere le site complet dans ``out_dir`` (statique + data + apercus)."""
    root_path = Path(root) if root else repo_root()
    raw_out = Path(out_dir)
    out = raw_out if raw_out.is_absolute() else root_path / raw_out
    out.mkdir(parents=True, exist_ok=True)
    cfg = _as_dict(load_json(root_path / "config" / "channel.json"))
    slugs: list[str] = []
    if isinstance(cfg.get("style_rotation"), list):
        slugs = [s for s in cfg["style_rotation"] if isinstance(s, str) and SLUG_RE.match(s)]
    preview_paths = copy_previews(root_path, out, slugs)
    static_files = copy_static(root_path, out)
    dashboard = build_dashboard(root_path, now=now, preview_paths=preview_paths, repo=repo)
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    plain_path = data_dir / "dashboard.json"
    enc_path = data_dir / "dashboard.enc.json"
    encrypted = bool(password)
    if encrypted:
        blob = encrypt_dashboard(dashboard, str(password))
        atomic_write_text(enc_path, json.dumps(blob, ensure_ascii=False, indent=2) + "\n")
        if plain_path.exists():
            plain_path.unlink()
    else:
        atomic_write_text(plain_path, json.dumps(dashboard, ensure_ascii=False, indent=2) + "\n")
        if enc_path.exists():
            enc_path.unlink()
    return {
        "out": str(out),
        "mode": "encrypted" if encrypted else "public",
        "encrypted": encrypted,
        "videos": len(dashboard["videos"]),
        "styles": len(dashboard["rotation"]["styles"]),
        "previews": len(preview_paths),
        "static": len(static_files),
        "analytics_available": bool(dashboard["analytics"].get("available")),
        "next_style": dashboard["rotation"].get("next_style"),
        "data_file": str(enc_path if encrypted else plain_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="site", help="dossier de sortie du site (defaut site)")
    ap.add_argument("--repo", default="", help="slug owner/name du depot (defaut GITHUB_REPOSITORY)")
    args = ap.parse_args(argv)
    password = os.environ.get("DASHBOARD_PASSWORD", "")
    res = build_site(args.out, password=password, repo=args.repo or None)
    an = "disponible" if res["analytics_available"] else "absent"
    print(
        f"[site] {res['videos']} video(s), {res['styles']} style(s), {res['previews']} apercu(s), "
        f"analytics: {an}, prochain style: {res['next_style'] or '-'} -> {res['out']}"
    )
    if res["encrypted"]:
        print(f"DASHBOARD: chiffre (AES-256-GCM + PBKDF2-SHA256, {PBKDF2_ITERATIONS} iterations) -> {res['data_file']}")
    else:
        print(
            "DASHBOARD: public (DASHBOARD_PASSWORD non defini — donnees lisibles sans mot de passe) "
            f"-> {res['data_file']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
