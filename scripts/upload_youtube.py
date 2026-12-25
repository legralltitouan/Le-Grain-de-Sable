#!/usr/bin/env python3
"""Publication YouTube (Data API v3) : video verticale + miniature + metadonnees.

Usage :
  python3 scripts/upload_youtube.py --file short.mp4 --thumbnail thumbnail.jpg --meta meta.json \
      [--privacy public|unlisted|private] [--publish-at 2026-12-25T17:00:00Z] [--dry-run]

Secrets attendus (variables d'environnement) :
  YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN

Remarque : les miniatures personnalisees exigent une chaine verifiee. Si l'API refuse la
miniature (403), l'upload continue et un avertissement est ecrit dans le resultat.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_cfg() -> dict:
    return json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))


def build_payload(meta: dict, cfg: dict, privacy: str = "public", publish_at: str | None = None) -> dict:
    yt = cfg.get("youtube", {})
    title = str(meta.get("title") or "").strip()[:100]
    desc = str(meta.get("description") or "").strip()
    hashtags = [str(h).strip() for h in (meta.get("hashtags") or []) if str(h).strip()]
    if not any(h.lower() == "#shorts" for h in hashtags):
        hashtags.insert(0, yt.get("shorts_hashtag", "#Shorts"))
    if "#shorts" not in desc.lower():
        desc = (desc + "\n\n" + " ".join(hashtags)).strip()
    elif hashtags:
        missing = [h for h in hashtags if h.lower() not in desc.lower()]
        if missing:
            desc = desc + "\n" + " ".join(missing)

    tags: list[str] = []
    seen = set()
    for t in list(meta.get("tags") or []) + list(yt.get("default_tags") or []):
        t = str(t).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    # limite YouTube : 500 caracteres au total, virgules comprises
    trimmed: list[str] = []
    total = 0
    for t in tags:
        cost = len(t) + (1 if trimmed else 0)
        if total + cost > 500:
            break
        trimmed.append(t)
        total += cost
    tags = trimmed

    status = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": bool(yt.get("made_for_kids", False)),
        "license": yt.get("license", "youtube"),
        "embeddable": True,
    }
    if publish_at:
        if privacy != "private":
            raise ValueError("--publish-at exige privacy=private")
        # normalise l'ISO 8601 en UTC 'Z' et verifie qu'il est dans le futur
        parsed = dt.datetime.fromisoformat(str(publish_at).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        parsed_utc = parsed.astimezone(dt.timezone.utc)
        if parsed_utc <= dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5):
            raise ValueError(f"publishAt doit etre dans le futur (+5 min min) : {publish_at}")
        status["privacyStatus"] = "private"
        status["publishAt"] = parsed_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    snippet = {
        "title": title,
        "description": desc[:4900],
        "tags": tags,
        "categoryId": str(yt.get("category_id", "24")),
        "defaultLanguage": str(meta.get("language") or "fr")[:2],
        "defaultAudioLanguage": str(meta.get("language") or "fr")[:2],
    }
    return {"snippet": snippet, "status": status}


def dry_run(video: Path, thumbnail: Path, meta: dict, cfg: dict, privacy: str = "public",
            publish_at: str | None = None) -> dict:
    payload = build_payload(meta, cfg, privacy, publish_at)
    preview = {
        "mode": "dry-run",
        "video": str(video), "video_bytes": video.stat().st_size, "video_sha256": sha256_file(video),
        "thumbnail": str(thumbnail), "thumbnail_bytes": thumbnail.stat().st_size,
        "payload": payload,
        "checks": {
            "title_length": len(payload["snippet"]["title"]),
            "description_length": len(payload["snippet"]["description"]),
            "tags_chars": sum(len(t) + 1 for t in payload["snippet"]["tags"]),
            "hashtags_in_description": payload["snippet"]["description"].count("#"),
        },
        "prepared_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    print("=== DRY-RUN YouTube (aucune requete envoyee) ===")
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    return preview


def get_service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    missing = [n for n, v in (("YOUTUBE_CLIENT_ID", cid), ("YOUTUBE_CLIENT_SECRET", csec), ("YOUTUBE_REFRESH_TOKEN", rtok)) if not v]
    if missing:
        raise RuntimeError("secrets YouTube manquants : " + ", ".join(missing))
    creds = Credentials(token=None, client_id=cid, client_secret=csec, refresh_token=rtok, token_uri=TOKEN_URI, scopes=SCOPES)
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _is_retryable(exc: Exception) -> bool:
    status = getattr(getattr(exc, "resp", None), "status", None)
    return status in (429, 500, 502, 503, 504)


def _make_16x9_fallback(thumbnail: Path) -> Path:
    """La miniature livree est verticale 9:16. Si l'API YouTube refuse ce format, on fabrique
    une version 1280x720 (fond flou + miniature verticale centree) dans le dossier temporaire."""
    import tempfile
    from PIL import Image, ImageFilter

    img = Image.open(thumbnail).convert("RGB")
    w, h = 1280, 720
    out = img.resize((int(w * 1.05), int(w * 1.05 * img.size[1] / img.size[0])), Image.Resampling.LANCZOS)
    top = max(0, (out.size[1] - h) // 2)
    out = out.crop((0, top, out.size[0], top + h)).filter(ImageFilter.GaussianBlur(24))
    card_h = h
    card_w = max(1, int(card_h * img.size[0] / img.size[1]))
    card = img.resize((card_w, card_h), Image.Resampling.LANCZOS)
    out.paste(card, ((w - card_w) // 2, 0))
    tmp = Path(tempfile.gettempdir()) / f"thumb_16x9_{thumbnail.stem}.jpg"
    out.save(tmp, "JPEG", quality=90, optimize=True)
    return tmp


def upload_video(video: Path, thumbnail: Path, meta: dict, cfg: dict, privacy: str = "public",
                 publish_at: str | None = None, require_thumbnail: bool = False) -> dict:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    payload = build_payload(meta, cfg, privacy, publish_at)
    service = get_service()
    warnings: list[str] = []

    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = service.videos().insert(part="snippet,status", body=payload, media_body=media)
    response = None
    attempts = 0
    while response is None:
        try:
            progress, response = request.next_chunk()
            if progress:
                print(f"upload video : {int(progress.progress() * 100)}%", flush=True)
            attempts = 0
        except HttpError as exc:
            attempts += 1
            if _is_retryable(exc) and attempts <= 5:
                time.sleep(min(60, 2 ** attempts * 2))
                continue
            detail = ""
            try:
                detail = exc.content.decode("utf-8", "replace")[:600]
            except Exception:
                pass
            raise RuntimeError(f"YouTube a refuse l'upload (HTTP {getattr(exc.resp, 'status', '?')}) : {detail or exc}") from exc

    video_id = response["id"]
    print(f"video publiee : https://youtu.be/{video_id} (statut {response.get('status', {}).get('privacyStatus')})", flush=True)

    thumbnail_set = False
    thumbnail_mode = "9:16"
    try:
        service.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumbnail), mimetype="image/jpeg")).execute()
        thumbnail_set = True
        print("miniature personnalisee appliquee (9:16).")
    except HttpError as exc:
        status = getattr(exc.resp, "status", None)
        msg = f"miniature refusee par YouTube (HTTP {status}) : {str(exc)[:200]}"
        if status == 400 and thumbnail.is_file():
            # L'API n'accepte parfois que le 16:9 : on retente avec une version 1280x720 derivee.
            try:
                alt = _make_16x9_fallback(thumbnail)
                service.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(alt), mimetype="image/jpeg")).execute()
                thumbnail_set = True
                thumbnail_mode = "16:9 (fallback)"
                print("miniature appliquee en 16:9 (fallback depuis la miniature 9:16).")
                warnings.append("miniature 9:16 refusee par l'API : version 16:9 appliquee en secours.")
            except Exception as exc2:  # noqa: BLE001
                msg += f" ; fallback 16:9 en echec : {str(exc2)[:160]}"
        if not thumbnail_set:
            if require_thumbnail:
                raise RuntimeError(msg + " — la video est en ligne, applique la miniature a la main ou verifie la chaine.") from exc
            warnings.append(msg)
            print("ATTENTION: " + msg, file=sys.stderr)

    return {
        "video_id": video_id,
        "url": f"https://youtu.be/{video_id}",
        "uploaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "privacy": payload["status"]["privacyStatus"],
        "publish_at": payload["status"].get("publishAt"),
        "title": payload["snippet"]["title"],
        "thumbnail_set": thumbnail_set,
        "thumbnail_mode": thumbnail_mode,
        "warnings": warnings,
        "sha256": sha256_file(video),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True)
    ap.add_argument("--thumbnail", required=True)
    ap.add_argument("--meta", required=True)
    ap.add_argument("--privacy", choices=["public", "unlisted", "private"], default="")
    ap.add_argument("--publish-at", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--require-thumbnail", action="store_true")
    ap.add_argument("--result", default="")
    args = ap.parse_args()

    cfg = load_cfg()
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    privacy = args.privacy or cfg.get("youtube", {}).get("privacy", "public")
    publish_at = args.publish_at or None
    if publish_at:
        privacy = "private"
    video, thumb = Path(args.file), Path(args.thumbnail)
    if args.dry_run:
        dry_run(video, thumb, meta, cfg, privacy, publish_at)
        return 0
    result = upload_video(video, thumb, meta, cfg, privacy, publish_at, args.require_thumbnail)
    if args.result:
        Path(args.result).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
