#!/usr/bin/env python3
"""Collecte hebdomadaire YouTube Analytics (lecture seule) agregee par style, voix et duree.

Le module n'utilise que le scope ``yt-analytics.readonly`` : aucune ecriture sur YouTube, aucun
commit. Il lit les videos publiees dans ``state/published.json`` (style, voix, duree) et interroge
l'API YouTube Analytics sur une fenetre glissante (7 jours par defaut). Le resultat est ecrit dans
``state/analytics/latest.json`` avec un tableau Markdown (``--summary-out`` ou stdout) pour
``$GITHUB_STEP_SUMMARY``.

Non bloquant : si le refresh token n'a pas encore le scope ``yt-analytics.readonly`` (erreur 403
ou ``invalid_scope``), ou si les identifiants manquent, le module ecrit ``status: "scope_missing"``
(ou ``"no_credentials"``) et renvoie le code 0. Le workflow ``analytics.yml`` reste vert et le
tableau de bord indique simplement que le scope doit etre active.

Usage :
  python -m grain_de_sable.publish.analytics [--days 7] [--end AAAA-MM-JJ]
      [--out state/analytics/latest.json] [--summary-out state/analytics/latest.md]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from ..common.config import load_config
from ..common.fs import atomic_write_text
from ..common.paths import repo_root

ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REPORT_METRICS = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage"
REPORT_DIMENSIONS = "video"
FETCH_CHUNK = 50
DEFAULT_DAYS = 7
DEFAULT_DURATION_MIN_S = 40.0
DEFAULT_DURATION_MAX_S = 55.0
BUCKET_SHORT = "court"
BUCKET_TARGET = "cible"
BUCKET_LONG = "long"


class AnalyticsError(RuntimeError):
    """Erreur de collecte YouTube Analytics."""


class ScopeMissingError(AnalyticsError):
    """Le refresh token ne porte pas (encore) le scope yt-analytics.readonly."""


class CredentialsMissingError(AnalyticsError):
    """Identifiants OAuth absents de l'environnement."""


def duration_bucket(
    duration_s: object, dmin: float = DEFAULT_DURATION_MIN_S, dmax: float = DEFAULT_DURATION_MAX_S
) -> str:
    """Classe une duree en ``court`` (< min), ``cible`` (min..max) ou ``long`` (> max)."""
    try:
        value = float(duration_s)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "inconnu"
    if value <= 0:
        return "inconnu"
    if value < dmin:
        return BUCKET_SHORT
    if value > dmax:
        return BUCKET_LONG
    return BUCKET_TARGET


def voice_label(entry: dict[str, Any]) -> str:
    """Voix principale d'une entree publiee (``voice`` est un dict dans published.json v2)."""
    raw = entry.get("voice")
    if isinstance(raw, dict):
        name = str(raw.get("voice") or "").strip()
        if name:
            return name
        model = str(raw.get("model") or "").strip()
        return model or "inconnu"
    text = str(raw or "").strip()
    return text or "inconnu"


def _new_bucket() -> dict[str, float]:
    return {"videos": 0, "matched": 0, "views": 0, "minutes_watched": 0.0, "weighted_seconds": 0.0, "weighted_pct": 0.0}


def _add_to_bucket(bucket: dict[str, float], row: dict[str, Any] | None) -> None:
    bucket["videos"] += 1
    if not row:
        return
    views = max(0, int(row.get("views") or 0))
    bucket["matched"] += 1
    bucket["views"] += views
    bucket["minutes_watched"] += max(0.0, float(row.get("estimatedMinutesWatched") or 0.0))
    bucket["weighted_seconds"] += max(0.0, float(row.get("averageViewDuration") or 0.0)) * views
    bucket["weighted_pct"] += max(0.0, float(row.get("averageViewPercentage") or 0.0)) * views


def _finalize_bucket(bucket: dict[str, float]) -> dict[str, Any]:
    views = int(bucket["views"])
    return {
        "videos": int(bucket["videos"]),
        "matched_videos": int(bucket["matched"]),
        "views": views,
        "minutes_watched": round(bucket["minutes_watched"], 1),
        "avg_view_duration_s": round(bucket["weighted_seconds"] / views, 1) if views else None,
        "avg_view_percentage": round(bucket["weighted_pct"] / views, 1) if views else None,
    }


def aggregate(
    rows: list[dict[str, Any]],
    published: dict[str, Any],
    *,
    dmin: float = DEFAULT_DURATION_MIN_S,
    dmax: float = DEFAULT_DURATION_MAX_S,
) -> dict[str, Any]:
    """Agrege les lignes Analytics (par video) avec le registre ``state/published.json``.

    Regroupe par cle ``(style, voice, duration_bucket)`` et fournit aussi les marges par style,
    par voix et par tranche de duree. Les moyennes sont ponderees par le nombre de vues.
    """
    entries = [v for v in published.get("videos", []) if isinstance(v, dict)]
    by_video: dict[str, dict[str, Any]] = {}
    for item in rows:
        if isinstance(item, dict) and item.get("video"):
            by_video[str(item["video"])] = item

    groups: dict[tuple[str, str, str], dict[str, float]] = defaultdict(_new_bucket)
    by_style: dict[str, dict[str, float]] = defaultdict(_new_bucket)
    by_voice: dict[str, dict[str, float]] = defaultdict(_new_bucket)
    by_bucket: dict[str, dict[str, float]] = defaultdict(_new_bucket)
    total = _new_bucket()
    matched_ids: set[str] = set()

    for entry in entries:
        vid = str(entry.get("youtube_video_id") or "").strip()
        row = by_video.get(vid) if vid else None
        if row is not None and vid:
            matched_ids.add(vid)
        style = str(entry.get("style") or "inconnu")
        voice = voice_label(entry)
        bucket = duration_bucket(entry.get("duration_s"), dmin, dmax)
        _add_to_bucket(groups[(style, voice, bucket)], row)
        _add_to_bucket(by_style[style], row)
        _add_to_bucket(by_voice[voice], row)
        _add_to_bucket(by_bucket[bucket], row)
        _add_to_bucket(total, row)

    group_list = [
        {"style": style, "voice": voice, "duration_bucket": bucket, **_finalize_bucket(vals)}
        for (style, voice, bucket), vals in groups.items()
    ]
    group_list.sort(key=lambda g: (-int(g["views"]), str(g["style"]), str(g["voice"]), str(g["duration_bucket"])))
    return {
        "published_videos": len(entries),
        "matched_videos": len(matched_ids),
        "totals": _finalize_bucket(total),
        "by_style": {k: _finalize_bucket(v) for k, v in sorted(by_style.items())},
        "by_voice": {k: _finalize_bucket(v) for k, v in sorted(by_voice.items())},
        "by_duration_bucket": {k: _finalize_bucket(v) for k, v in sorted(by_bucket.items())},
        "groups": group_list,
    }


def _load_credentials() -> Any:
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (cid and secret and refresh):
        raise CredentialsMissingError("YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN absents")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:  # pragma: no cover - dependances installees en CI
        raise AnalyticsError(f"dependances Google absentes : {exc}") from exc
    creds = Credentials(
        token=None,
        refresh_token=refresh,
        token_uri=TOKEN_URI,
        client_id=cid,
        client_secret=secret,
        scopes=[ANALYTICS_SCOPE],
    )
    try:
        creds.refresh(Request())
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "invalid_scope" in msg or "insufficient" in msg or "scope" in msg:
            raise ScopeMissingError(f"scope {ANALYTICS_SCOPE} absent du refresh token ({exc})") from exc
        raise AnalyticsError(f"rafraichissement OAuth impossible : {exc}") from exc
    return creds


def fetch_rows(creds: Any, start_date: str, end_date: str, video_ids: list[str]) -> list[dict[str, Any]]:
    """Interroge l'API YouTube Analytics (lecture seule) par lots de videos."""
    try:
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except ImportError as exc:  # pragma: no cover
        raise AnalyticsError(f"dependances Google absentes : {exc}") from exc
    api = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    out: list[dict[str, Any]] = []
    for i in range(0, len(video_ids), FETCH_CHUNK):
        chunk = video_ids[i : i + FETCH_CHUNK]
        try:
            resp = (
                api.reports()
                .query(
                    ids="channel==MINE",
                    startDate=start_date,
                    endDate=end_date,
                    metrics=REPORT_METRICS,
                    dimensions=REPORT_DIMENSIONS,
                    filters="video==" + ",".join(chunk),
                    maxResults=200,
                )
                .execute()
            )
        except HttpError as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            text = str(exc).lower()
            if status == 403 and ("insufficient" in text or "scope" in text or "permission" in text):
                raise ScopeMissingError(f"scope {ANALYTICS_SCOPE} refuse par l'API ({exc})") from exc
            raise AnalyticsError(f"erreur YouTube Analytics : {exc}") from exc
        headers = [str(h.get("name")) for h in resp.get("columnHeaders", []) if isinstance(h, dict)]
        for values in resp.get("rows", []) or []:
            data = dict(zip(headers, values))
            out.append(
                {
                    "video": str(data.get("video") or ""),
                    "views": int(data.get("views") or 0),
                    "estimatedMinutesWatched": float(data.get("estimatedMinutesWatched") or 0.0),
                    "averageViewDuration": float(data.get("averageViewDuration") or 0.0),
                    "averageViewPercentage": float(data.get("averageViewPercentage") or 0.0),
                }
            )
    return out


def collect_window(
    start: dt.date,
    end: dt.date,
    published: dict[str, Any],
    *,
    dmin: float = DEFAULT_DURATION_MIN_S,
    dmax: float = DEFAULT_DURATION_MAX_S,
    fetch: Callable[[str, str, list[str]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Collecte non bloquante sur une fenetre : n'echoue jamais, le statut est dans le JSON."""
    status = "ok"
    message = ""
    rows: list[dict[str, Any]] = []
    ids = [str(v.get("youtube_video_id")) for v in published.get("videos", []) if isinstance(v, dict)]
    ids = [vid for vid in ids if vid]
    if ids:
        try:
            if fetch is None:
                creds = _load_credentials()
                rows = fetch_rows(creds, start.isoformat(), end.isoformat(), ids)
            else:
                rows = fetch(start.isoformat(), end.isoformat(), ids)
        except ScopeMissingError as exc:
            status, message = "scope_missing", str(exc)
        except CredentialsMissingError as exc:
            status, message = "no_credentials", str(exc)
        except Exception as exc:  # noqa: BLE001 - workflow de suivi non bloquant
            status, message = "error", str(exc)
    else:
        message = "aucune video publiee dans le registre"
    agg = aggregate(rows, published, dmin=dmin, dmax=dmax)
    return {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status,
        "message": message,
        "scope": ANALYTICS_SCOPE,
        "window": {"start_date": start.isoformat(), "end_date": end.isoformat(), "days": (end - start).days + 1},
        "duration_buckets": {"min_s": dmin, "max_s": dmax},
        **agg,
    }


PUBLIC_KEYS = (
    "schema",
    "generated_at",
    "status",
    "scope",
    "window",
    "duration_buckets",
    "published_videos",
    "matched_videos",
    "totals",
    "by_style",
    "by_voice",
    "by_duration_bucket",
    "groups",
)


def public_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Projection agregee/publiable de ``latest.json`` : jamais le message brut ni un secret."""
    clean = {key: payload[key] for key in PUBLIC_KEYS if key in payload}
    clean["message"] = ""
    return clean


def summary_markdown(payload: dict[str, Any]) -> str:
    """Tableau Markdown pour $GITHUB_STEP_SUMMARY (statut explicite si scope absent)."""
    window = payload.get("window", {})
    lines = [
        f"## Analytics YouTube — {window.get('days', '?')} jours "
        f"({window.get('start_date', '?')} → {window.get('end_date', '?')})",
        "",
    ]
    status = str(payload.get("status") or "?")
    if status != "ok":
        lines.append(f"- **Statut** : `{status}` — collecte non bloquante, aucune donnee collectee.")
        if payload.get("message"):
            lines.append(f"- **Detail** : {payload['message']}")
        lines.append(f"- **Scope requis** : `{ANALYTICS_SCOPE}` (regenerer le refresh token avec `--with-readonly`).")
        return "\n".join(lines) + "\n"
    totals = payload.get("totals", {})
    lines.append(
        f"- **Statut** : `ok` — {payload.get('matched_videos', 0)}/{payload.get('published_videos', 0)} video(s) suivie(s), "
        f"{totals.get('views', 0)} vues, {totals.get('minutes_watched', 0)} min regardees."
    )
    lines.append("")

    def table(title: str, rows: list[tuple[str, dict[str, Any]]]) -> None:
        if not rows:
            return
        lines.append(f"### {title}")
        lines.append("")
        lines.append("| Cle | Videos | Vues | Minutes vues | Duree vue moy. (s) | Retention moy. (%) |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label, data in rows:
            lines.append(
                f"| `{label}` | {data.get('videos', 0)} | {data.get('views', 0)} | {data.get('minutes_watched', 0)} "
                f"| {data.get('avg_view_duration_s') if data.get('avg_view_duration_s') is not None else '—'} "
                f"| {data.get('avg_view_percentage') if data.get('avg_view_percentage') is not None else '—'} |"
            )
        lines.append("")

    table(
        "Par combinaison style + voix + duree",
        [
            (f"{g.get('style')} / {g.get('voice')} / {g.get('duration_bucket')}", g)
            for g in payload.get("groups", [])
            if isinstance(g, dict)
        ],
    )
    table("Par style", [(str(k), v) for k, v in payload.get("by_style", {}).items() if isinstance(v, dict)])
    table("Par voix", [(str(k), v) for k, v in payload.get("by_voice", {}).items() if isinstance(v, dict)])
    table("Par duree", [(str(k), v) for k, v in payload.get("by_duration_bucket", {}).items() if isinstance(v, dict)])
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS, help="taille de la fenetre en jours (defaut 7)")
    ap.add_argument("--end", default="", help="dernier jour AAAA-MM-JJ (defaut aujourd'hui UTC)")
    ap.add_argument("--out", default="state/analytics/latest.json")
    ap.add_argument("--summary-out", default="", help="fichier Markdown pour $GITHUB_STEP_SUMMARY")
    ap.add_argument("--published", default="state/published.json")
    ap.add_argument("--config", default="config/channel.json")
    args = ap.parse_args(argv)

    root = repo_root()
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out
    pub_path = Path(args.published)
    if not pub_path.is_absolute():
        pub_path = root / pub_path
    published: dict[str, Any] = {"version": 2, "videos": []}
    if pub_path.is_file():
        try:
            data = json.loads(pub_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("videos"), list):
                published = data
        except (OSError, json.JSONDecodeError) as exc:
            print(f"analytics: state/published.json illisible ({exc})", file=sys.stderr)
    dmin, dmax = DEFAULT_DURATION_MIN_S, DEFAULT_DURATION_MAX_S
    try:
        cfg_path = Path(args.config)
        if not cfg_path.is_absolute():
            cfg_path = root / cfg_path
        if cfg_path.resolve() == (root / "config" / "channel.json").resolve():
            cfg = load_config(root)
        else:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg_obj = cfg if isinstance(cfg, dict) else {}
        fmt_cfg = cfg_obj.get("format", {}) if isinstance(cfg_obj.get("format"), dict) else {}
        limits = cfg_obj.get("limits", {}) if isinstance(cfg_obj.get("limits"), dict) else {}
        # Duree cible : format.duration_min_s/max_s, sinon limits, sinon 40/55.
        dmin = DEFAULT_DURATION_MIN_S
        dmax = DEFAULT_DURATION_MAX_S
        for key, default_ref in (("duration_min_s", "dmin"), ("duration_max_s", "dmax")):
            value = fmt_cfg.get(key)
            if value is None:
                value = limits.get(key)
            if value is not None:
                if default_ref == "dmin":
                    dmin = float(value)
                else:
                    dmax = float(value)
    except Exception as exc:  # noqa: BLE001
        print(f"analytics: config ignoree ({exc})", file=sys.stderr)

    end = dt.date.fromisoformat(args.end) if args.end else dt.datetime.now(dt.timezone.utc).date()
    days = max(1, int(args.days))
    start = end - dt.timedelta(days=days - 1)
    payload = collect_window(start, end, published, dmin=dmin, dmax=dmax)
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(out, json.dumps(public_payload(payload), ensure_ascii=False, indent=2) + "\n")
    md = summary_markdown(payload)
    if args.summary_out:
        summary_path = Path(args.summary_out)
        if not summary_path.is_absolute():
            summary_path = root / summary_path
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(summary_path, md)
    print(md, end="")
    if payload["status"] == "ok":
        print(f"ANALYTICS: OK ({payload['matched_videos']} video(s)) -> {out}")
    else:
        print(f"ANALYTICS: {payload['status'].upper()} (non bloquant) -> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
