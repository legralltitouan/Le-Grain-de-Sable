#!/usr/bin/env python3
"""Publication YouTube (Data API v3) : video verticale + miniature + metadonnees.

Usage :
  python3 -m grain_de_sable.publish.youtube_client --file short.mp4 --thumbnail thumbnail.jpg --meta meta.json \
      [--privacy public|unlisted|private] [--publish-at 2026-12-25T17:00:00Z] [--dry-run]
  (en pratique : gds publish --run-dir work/<run_id> [--dry-run])

Secrets attendus (variables d'environnement) :
  YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN

Garanties (Lot 8) :
  - journal idempotent `work/<run_id>/publish_journal.json` : une relance apres
    VIDEO_UPLOADED n'appelle jamais `videos.insert` une seconde fois ;
  - retry avec backoff exponentiel + jitter sur les coupures reseau (OSError,
    TimeoutError, IncompleteRead, BrokenPipeError) et les HTTP 429/5xx, dans
    `next_chunk()` comme dans `thumbnails().set()` ;
  - fallback 16:9 cree puis supprime via `tempfile.TemporaryDirectory()` ;
  - verification pre-upload optionnelle (`youtube.readonly`) des videos recentes de
    meme titre dans les dernieres 48 h (`youtube.precheck_duplicates`) ;
  - troncature propre de `description` (jamais un mot, une URL ou un hashtag coupe) ;
  - `publishAt` aligne sur la constante partagee `PUBLISH_AT_MIN_LEAD_MINUTES` (+20 min) ;
  - `containsSyntheticMedia` parametrable via `config/channel.json`.

Remarque : les miniatures personnalisees exigent une chaine verifiee. Si l'API refuse la
miniature (403), l'upload continue et un avertissement est ecrit dans le resultat.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import tempfile
import time
from collections.abc import Callable
from http.client import IncompleteRead
from pathlib import Path
from typing import Any

from ..common.config import load_config
from ..common.fs import sha256_file
from ..orchestration.schedule import PUBLISH_AT_MIN_LEAD_MINUTES
from .journal import PublishJournal

UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
SCOPES = [UPLOAD_SCOPE]
SCOPES_READONLY = [UPLOAD_SCOPE, READONLY_SCOPE]
TOKEN_URI = "https://oauth2.googleapis.com/token"
DESCRIPTION_LIMIT = 4900
PRECHECK_HOURS = 48
THUMBNAIL_DELAY_DEFAULT_S = 90.0
PROCESSING_POLL_S = 10.0
PROCESSING_MAX_WAIT_S = 300.0


class YouTubeError(RuntimeError):
    """Echec de publication YouTube."""


class DuplicateUploadError(YouTubeError):
    """Une video recente de meme titre existe deja sur la chaine (< 48 h)."""


def tags_length(tags: list[str]) -> int:
    """Longueur exacte de la liste de tags telle qu'envoyee par YouTube : `",".join(tags)`."""
    return len(",".join(tags))


_HASHTAG_BLOCK_RE = re.compile(r"(?<!\S)(?:#[^\s#]+\s*)+$")


def _cut_description(text: str, limit: int) -> str:
    """Coupe proprement sur frontiere de ligne/mot, sans casser URL ni hashtag."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # Ne jamais couper au milieu d'un token (mot, URL, hashtag) : reculer jusqu'au blanc precedent.
    if not text[limit].isspace() and not text[limit - 1].isspace():
        candidates = [pos for pos in (cut.rfind(" "), cut.rfind("\n"), cut.rfind("\t")) if pos > 0]
        if candidates:
            cut = cut[: max(candidates)]
    # Preferer une fin de ligne si elle est proche de la limite (structure du description).
    nl = cut.rfind("\n")
    if nl >= int(limit * 0.6):
        cut = cut[:nl]
    return cut.rstrip()


def truncate_description(text: str, limit: int = DESCRIPTION_LIMIT) -> str:
    """Tronque proprement en preservant le bloc final de hashtags (#Shorts inclus) s'il tient."""
    text = str(text or "")
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    match = _HASHTAG_BLOCK_RE.search(text)
    if match:
        block = match.group(0).strip()
        prefix = text[: match.start()]
        body = prefix.rstrip()
        sep = "\n" if "\n" in prefix[len(body) :] else " "
        if body and len(block) <= limit:
            budget = limit - len(block) - len(sep)
            cut = _cut_description(body, budget) if budget > 0 else ""
            if cut:
                return cut + sep + block
            return block
    return _cut_description(text, limit)


def scopes_for(cfg: dict) -> list[str]:
    yt = cfg.get("youtube", {}) if isinstance(cfg, dict) else {}
    return SCOPES_READONLY if yt.get("precheck_duplicates") else SCOPES


def precheck_enabled(cfg: dict) -> bool:
    yt = cfg.get("youtube", {}) if isinstance(cfg, dict) else {}
    return bool(yt.get("precheck_duplicates"))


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

    synthetic_raw = yt.get("contains_synthetic_media", yt.get("containsSyntheticMedia", True))
    status = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": bool(yt.get("made_for_kids", False)),
        "license": yt.get("license", "youtube"),
        "embeddable": True,
        "containsSyntheticMedia": bool(synthetic_raw),
    }
    if publish_at:
        if privacy != "private":
            raise ValueError("--publish-at exige privacy=private")
        # normalise l'ISO 8601 en UTC 'Z' et verifie qu'il est dans le futur
        parsed = dt.datetime.fromisoformat(str(publish_at).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        parsed_utc = parsed.astimezone(dt.timezone.utc)
        min_lead = dt.timedelta(minutes=PUBLISH_AT_MIN_LEAD_MINUTES)
        if parsed_utc <= dt.datetime.now(dt.timezone.utc) + min_lead:
            raise ValueError(
                f"publishAt doit etre dans le futur (+{PUBLISH_AT_MIN_LEAD_MINUTES} min min) : {publish_at}"
            )
        status["privacyStatus"] = "private"
        status["publishAt"] = parsed_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    snippet = {
        "title": title,
        "description": truncate_description(desc, DESCRIPTION_LIMIT),
        "tags": tags,
        "categoryId": str(yt.get("category_id", "24")),
        "defaultLanguage": str(meta.get("language") or "fr")[:2],
        "defaultAudioLanguage": str(meta.get("language") or "fr")[:2],
    }
    return {"snippet": snippet, "status": status}


def dry_run(
    video: Path, thumbnail: Path, meta: dict, cfg: dict, privacy: str = "public", publish_at: str | None = None
) -> dict:
    payload = build_payload(meta, cfg, privacy, publish_at)
    preview = {
        "mode": "dry-run",
        "video": str(video),
        "video_bytes": video.stat().st_size,
        "video_sha256": sha256_file(video),
        "thumbnail": str(thumbnail),
        "thumbnail_bytes": thumbnail.stat().st_size,
        "payload": payload,
        "checks": {
            "title_length": len(payload["snippet"]["title"]),
            "description_length": len(payload["snippet"]["description"]),
            "tags_chars": tags_length(payload["snippet"]["tags"]),
            "hashtags_in_description": payload["snippet"]["description"].count("#"),
        },
        "prepared_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    print("=== DRY-RUN YouTube (aucune requete envoyee) ===")
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    return preview


def get_service(scopes: list[str] | None = None):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    missing = [
        n
        for n, v in (("YOUTUBE_CLIENT_ID", cid), ("YOUTUBE_CLIENT_SECRET", csec), ("YOUTUBE_REFRESH_TOKEN", rtok))
        if not v
    ]
    if missing:
        raise RuntimeError("secrets YouTube manquants : " + ", ".join(missing))
    creds = Credentials(
        token=None,
        client_id=cid,
        client_secret=csec,
        refresh_token=rtok,
        token_uri=TOKEN_URI,
        scopes=scopes or SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _http_status(exc: BaseException) -> int | None:
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None) if resp is not None else None
    if status is None:
        status = getattr(exc, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _is_retryable(exc: BaseException) -> bool:
    status = _http_status(exc)
    if status is not None:
        return status in (429, 500, 502, 503, 504)
    if isinstance(exc, (OSError, TimeoutError, IncompleteRead)):
        return True
    return type(exc).__name__ in ("IncompleteRead", "ProtocolError", "TransportError")


def _error_detail(exc: BaseException) -> str:
    content = getattr(exc, "content", None)
    if isinstance(content, bytes):
        try:
            return content.decode("utf-8", "replace")[:600]
        except Exception:  # noqa: BLE001
            return ""
    if isinstance(content, str):
        return content[:600]
    return ""


def backoff_delay(attempt: int, rng: random.Random | None = None, *, base: float = 2.0, cap: float = 60.0) -> float:
    """Backoff exponentiel plafonne + jitter (secondes) pour l'essai `attempt` (>= 1)."""
    jitter = (rng or random).uniform(0.0, 1.0)
    return min(cap, float(base) ** max(1, attempt)) + jitter


def _execute_with_retry(
    fn: Callable[[], Any], *, max_retries: int = 5, sleep: Callable[[float], None] = time.sleep
) -> Any:
    attempts = 0
    while True:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if not _is_retryable(exc):
                raise
            attempts += 1
            if attempts > max_retries:
                raise YouTubeError(f"appel YouTube interrompu apres {attempts} tentatives : {exc}") from exc
            sleep(backoff_delay(attempts))


def _upload_loop(request: Any, *, max_retries: int = 5, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    response = None
    attempts = 0
    while response is None:
        try:
            progress, response = request.next_chunk()
            if progress:
                pct = int(progress.progress() * 100) if hasattr(progress, "progress") else 0
                print(f"upload video : {pct}%", flush=True)
        except Exception as exc:  # noqa: BLE001
            if not _is_retryable(exc):
                status = _http_status(exc)
                if status is not None or hasattr(exc, "resp"):
                    detail = _error_detail(exc)
                    raise YouTubeError(f"YouTube a refuse l'upload (HTTP {status or '?'}) : {detail or exc}") from exc
                raise
            attempts += 1
            if attempts > max_retries:
                raise YouTubeError(f"upload video interrompu apres {attempts} tentatives : {exc}") from exc
            delay = backoff_delay(attempts)
            print(
                f"upload video : erreur passagere ({type(exc).__name__}) — essai {attempts}/{max_retries} "
                f"dans {delay:.1f}s",
                flush=True,
            )
            sleep(delay)
    return response


def resolve_thumbnail_delay(value: float | None = None) -> float:
    """Attente avant thumbnails.set : --thumbnail-delay-s, YOUTUBE_THUMB_DELAY_S, defaut 90 s."""
    if value is not None:
        return max(0.0, float(value))
    raw = os.environ.get("YOUTUBE_THUMB_DELAY_S", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            print(
                f"ATTENTION: YOUTUBE_THUMB_DELAY_S invalide ({raw!r}) : defaut {THUMBNAIL_DELAY_DEFAULT_S:.0f} s",
                file=sys.stderr,
            )
    return THUMBNAIL_DELAY_DEFAULT_S


def _fetch_processing_status(service: Any, video_id: str) -> str | None:
    """Retourne processingStatus (queued/processing/succeeded/failed/terminated) ou None si indisponible."""
    try:
        request = service.videos().list(part="processingDetails,status", id=video_id)
    except AttributeError:
        return None
    try:
        resp = _execute_with_retry(request.execute)
    except Exception as exc:  # noqa: BLE001
        status = _http_status(exc)
        if status == 403:
            print("scope youtube.readonly absent (HTTP 403) : verification du traitement indisponible.", flush=True)
        else:
            print(
                f"ATTENTION: verification du traitement YouTube impossible ({exc}) : repli sur l'attente.",
                file=sys.stderr,
            )
        return None
    items = resp.get("items", []) if isinstance(resp, dict) else []
    first = items[0] if items and isinstance(items[0], dict) else {}
    details = first.get("processingDetails")
    if isinstance(details, dict) and details.get("processingStatus"):
        return str(details["processingStatus"])
    return None


def wait_for_processing(
    service: Any,
    video_id: str,
    *,
    sleep: Callable[[float], None] = time.sleep,
    poll_s: float = PROCESSING_POLL_S,
    max_wait_s: float = PROCESSING_MAX_WAIT_S,
) -> str | None:
    """Poll videos().list jusqu'a processingStatus == 'succeeded' (max 300 s).

    Retourne le dernier processingStatus observe, ou None si l'etat n'est pas disponible
    (scope youtube.readonly absent : l'appelant applique alors l'attente de securite).
    """
    status = _fetch_processing_status(service, video_id)
    if status is None:
        return None
    waited = 0.0
    while status != "succeeded":
        if status in ("failed", "terminated"):
            print(f"ATTENTION: traitement YouTube en echec (processingStatus={status}).", flush=True)
            return status
        if waited >= max_wait_s:
            print(
                f"ATTENTION: traitement YouTube non confirme apres {int(max_wait_s)} s "
                f"(processingStatus={status}) : miniature tentee.",
                flush=True,
            )
            return status
        print(
            f"attente traitement YouTube : processingStatus={status} ({int(waited)}/{int(max_wait_s)} s)",
            flush=True,
        )
        sleep(poll_s)
        waited += poll_s
        nxt = _fetch_processing_status(service, video_id)
        if nxt is None:
            return None
        status = nxt
    print("traitement YouTube termine (processingStatus=succeeded).", flush=True)
    return status


def find_recent_same_title(
    service: Any, title: str, *, hours: int = PRECHECK_HOURS, now: dt.datetime | None = None
) -> dict[str, Any] | None:
    """Cherche via youtube.readonly une video de la chaine avec le meme titre dans les dernieres 48 h."""
    current = now or dt.datetime.now(dt.timezone.utc)
    published_after = current - dt.timedelta(hours=hours)
    resp = (
        service.search()
        .list(
            part="snippet",
            forMine=True,
            type="video",
            order="date",
            maxResults=10,
            q=title,
            publishedAfter=published_after.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        .execute()
    )
    target = " ".join(str(title).split()).lower()
    for item in resp.get("items", []) if isinstance(resp, dict) else []:
        if not isinstance(item, dict):
            continue
        raw_snippet = item.get("snippet")
        snippet: dict[str, Any] = raw_snippet if isinstance(raw_snippet, dict) else {}
        item_title = " ".join(str(snippet.get("title") or "").split()).lower()
        if item_title != target:
            continue
        raw_id = item.get("id")
        vid = raw_id.get("videoId") if isinstance(raw_id, dict) else raw_id
        return {
            "video_id": vid,
            "title": snippet.get("title"),
            "published_at": snippet.get("publishedAt"),
        }
    return None


def _media_file(path: Path, mimetype: str, *, resumable: bool = False) -> Any:
    from googleapiclient.http import MediaFileUpload

    if resumable:
        return MediaFileUpload(str(path), mimetype=mimetype, chunksize=8 * 1024 * 1024, resumable=True)
    return MediaFileUpload(str(path), mimetype=mimetype)


def _make_16x9_fallback(thumbnail: Path, workdir: Path) -> Path:
    """Miniature 1280x720 (fond flou + miniature verticale centree) dans `workdir` (temporaire)."""
    from PIL import Image, ImageFilter

    with Image.open(thumbnail) as opened:
        img = opened.convert("RGB")
    w, h = 1280, 720
    out = img.resize((int(w * 1.05), int(w * 1.05 * img.size[1] / img.size[0])), Image.Resampling.LANCZOS)
    top = max(0, (out.size[1] - h) // 2)
    left = max(0, (out.size[0] - w) // 2)
    out = out.crop((left, top, left + w, top + h)).filter(ImageFilter.GaussianBlur(24))
    card_h = h
    card_w = max(1, int(card_h * img.size[0] / img.size[1]))
    card = img.resize((card_w, card_h), Image.Resampling.LANCZOS)
    out.paste(card, ((w - card_w) // 2, 0))
    workdir.mkdir(parents=True, exist_ok=True)
    tmp = workdir / f"thumb_16x9_{thumbnail.stem}.jpg"
    out.save(tmp, "JPEG", quality=90, optimize=True)
    return tmp


def _set_thumbnail(
    service: Any,
    video_id: str,
    thumbnail: Path,
    *,
    require_thumbnail: bool,
    warnings: list[str],
    sleep: Callable[[float], None],
) -> tuple[bool, str]:
    try:
        _execute_with_retry(
            lambda: (
                service.thumbnails().set(videoId=video_id, media_body=_media_file(thumbnail, "image/jpeg")).execute()
            ),
            sleep=sleep,
        )
        print("miniature personnalisee appliquee (9:16).")
        return True, "9:16"
    except Exception as exc:  # noqa: BLE001
        status = _http_status(exc)
        msg = f"miniature refusee par YouTube (HTTP {status}) : {str(exc)[:200]}"
        if status == 400 and thumbnail.is_file():
            # L'API n'accepte parfois que le 16:9 : on retente avec une version 1280x720 derivee,
            # dans un dossier temporaire supprime automatiquement (TemporaryDirectory).
            try:
                with tempfile.TemporaryDirectory(prefix="yt_thumb_") as td:
                    alt = _make_16x9_fallback(thumbnail, Path(td))
                    _execute_with_retry(
                        lambda: (
                            service.thumbnails()
                            .set(videoId=video_id, media_body=_media_file(alt, "image/jpeg"))
                            .execute()
                        ),
                        sleep=sleep,
                    )
                print("miniature appliquee en 16:9 (fallback depuis la miniature 9:16).")
                warnings.append("miniature 9:16 refusee par l'API : version 16:9 appliquee en secours.")
                return True, "16:9 (fallback)"
            except Exception as exc2:  # noqa: BLE001
                msg += f" ; fallback 16:9 en echec : {str(exc2)[:160]}"
        if not require_thumbnail:
            warnings.append(msg)
            print("ATTENTION: " + msg, file=sys.stderr)
            return False, "9:16"
        raise YouTubeError(
            msg + " — la video est en ligne, applique la miniature a la main ou verifie la chaine."
        ) from exc


def upload_video(
    video: Path,
    thumbnail: Path,
    meta: dict,
    cfg: dict,
    privacy: str = "public",
    publish_at: str | None = None,
    require_thumbnail: bool = False,
    *,
    journal: PublishJournal | None = None,
    service: Any | None = None,
    sleep: Callable[[float], None] | None = None,
    thumbnail_delay_s: float | None = None,
) -> dict:
    video, thumbnail = Path(video), Path(thumbnail)
    payload = build_payload(meta, cfg, privacy, publish_at)
    sleep_fn = sleep or time.sleep
    warnings: list[str] = []
    service_obj = service

    def svc() -> Any:
        nonlocal service_obj
        if service_obj is None:
            service_obj = get_service(scopes=scopes_for(cfg))
        return service_obj

    resumed_upload = False
    if journal is not None and journal.video_id:
        video_id = journal.video_id
        response: dict[str, Any] = {"id": video_id, "status": {"privacyStatus": payload["status"]["privacyStatus"]}}
        resumed_upload = True
        print(f"journal : reprise sur video_id={video_id} (aucun nouvel appel videos.insert)", flush=True)
    else:
        if journal is not None:
            journal.begin()
        if precheck_enabled(cfg):
            existing = find_recent_same_title(svc(), payload["snippet"]["title"])
            if existing:
                raise DuplicateUploadError(
                    f"video recente de meme titre deja publiee (< {PRECHECK_HOURS} h) : "
                    f"https://youtu.be/{existing.get('video_id')} ({existing.get('title')!r}) — "
                    "upload annule pour eviter un doublon"
                )
        media = _media_file(video, "video/mp4", resumable=True)
        request = svc().videos().insert(part="snippet,status", body=payload, media_body=media)
        response = _upload_loop(request, sleep=sleep_fn)
        raw_id = response.get("id") if isinstance(response, dict) else None
        if not str(raw_id).strip():
            raise YouTubeError("video_id vide retourne par videos.insert")
        video_id = str(raw_id).strip()
        print(
            f"video publiee : https://youtu.be/{video_id} (statut {response.get('status', {}).get('privacyStatus')})",
            flush=True,
        )
        if journal is not None:
            journal.mark_video_uploaded(
                str(video_id),
                title=payload["snippet"]["title"],
                sha256=sha256_file(video),
                privacy=payload["status"]["privacyStatus"],
                publish_at=payload["status"].get("publishAt"),
            )

    thumbnail_set = False
    thumbnail_mode = "9:16"
    processing_status: str | None = None
    if journal is not None and journal.thumbnail_set:
        thumbnail_set = True
        thumbnail_mode = str(journal.data.get("thumbnail_mode") or "9:16")
    else:
        # Regle YouTube Shorts du 3 nov. 2026 : miniature appliquee apres traitement de la video.
        processing_status = wait_for_processing(svc(), str(video_id), sleep=sleep_fn)
        if processing_status is None:
            delay = resolve_thumbnail_delay(thumbnail_delay_s)
            if delay > 0:
                print(
                    f"scope youtube.readonly inactif : attente de {delay:.0f} s avant la miniature "
                    "(traitement YouTube).",
                    flush=True,
                )
                sleep_fn(delay)
        thumbnail_set, thumbnail_mode = _set_thumbnail(
            svc(),
            str(video_id),
            thumbnail,
            require_thumbnail=require_thumbnail,
            warnings=warnings,
            sleep=sleep_fn,
        )
        if thumbnail_set and journal is not None:
            journal.mark_thumbnail_set(thumbnail_mode)

    return {
        "video_id": video_id,
        "url": f"https://youtu.be/{video_id}",
        "uploaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "privacy": payload["status"]["privacyStatus"],
        "publish_at": payload["status"].get("publishAt"),
        "title": payload["snippet"]["title"],
        "thumbnail_set": thumbnail_set,
        "thumbnail_verified": bool(thumbnail_set and processing_status == "succeeded"),
        "thumbnail_mode": thumbnail_mode,
        "processing_status": processing_status,
        "warnings": warnings,
        "sha256": sha256_file(video),
        "resumed_upload": resumed_upload,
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
    ap.add_argument(
        "--thumbnail-delay-s",
        type=float,
        default=None,
        help="attente en secondes avant thumbnails.set si youtube.readonly est absent "
        "(defaut 90, variable YOUTUBE_THUMB_DELAY_S)",
    )
    ap.add_argument("--result", default="")
    args = ap.parse_args()

    cfg = load_config()
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    privacy = args.privacy or cfg.get("youtube", {}).get("privacy", "public")
    publish_at = args.publish_at or None
    if publish_at:
        privacy = "private"
    video, thumb = Path(args.file), Path(args.thumbnail)
    if args.dry_run:
        dry_run(video, thumb, meta, cfg, privacy, publish_at)
        return 0
    result = upload_video(
        video,
        thumb,
        meta,
        cfg,
        privacy,
        publish_at,
        args.require_thumbnail,
        thumbnail_delay_s=args.thumbnail_delay_s,
    )
    if args.result:
        Path(args.result).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
