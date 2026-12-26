#!/usr/bin/env python3
"""Helper de planification quotidienne (Europe/Paris) pour Shorts Factory.

Calcule :
  - le prochain creneau de publication YouTube (par defaut : lendemain 16:00 Europe/Paris, en ISO 8601 UTC) ;
  - si un short a deja ete produit/programme aujourd'hui (filet de securite des crons 8h / 12h / 15h).

Fuseaux : ``ZoneInfo`` exige la base tzdata (dependance declaree dans pyproject.toml). Il n'y a
plus de fallback CET fige en dur (il decalait d'une heure en ete). Les transitions DST sont
gerees par ZoneInfo : les creneaux a 16:00 locales ne tombent jamais dans l'heure ambigue
(02:00–03:00) ; ``fold`` reste donc a 0 (valeur par defaut documentee ici).

Usage :
  python3 -m grain_de_sable.orchestration.schedule publish-at [--hour 16] [--minute 0] [--days 1] [--tz Europe/Paris]
  python3 -m grain_de_sable.orchestration.schedule check-today [--tz Europe/Paris] [--require-published]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from ..common.fs import gh_output
from ..common.paths import repo_root

ROOT = repo_root()
# Delai minimum entre maintenant et publishAt (constante partagee avec publish/youtube_client.py).
PUBLISH_AT_MIN_LEAD_MINUTES = 20


class TimezoneDataError(RuntimeError):
    """Base de fuseaux horaires (tzdata) absente ou fuseau inconnu."""


def get_zone(tz_name: str) -> dt.tzinfo:
    try:
        return ZoneInfo(tz_name)
    except Exception as exc:  # noqa: BLE001
        raise TimezoneDataError(
            f"fuseau '{tz_name}' introuvable : installez tzdata (pip install tzdata) ; "
            "aucun fallback CET en dur (il decalait la programmation d'une heure en ete)"
        ) from exc


def compute_publish_at(
    hour: int = 16, minute: int = 0, days: int = 1, tz_name: str = "Europe/Paris", now: dt.datetime | None = None
) -> tuple[str, str]:
    tz = get_zone(tz_name)
    cur = (now or dt.datetime.now(dt.timezone.utc)).astimezone(tz)
    target_date = cur.date() + dt.timedelta(days=days)
    # fold=0 : en cas d'heure ambigue (changement d'heure), on choisit la premiere occurrence.
    # Les creneaux de publication (16:00) ne tombent jamais dans l'heure ambigue (02:00–03:00).
    target_local = dt.datetime(target_date.year, target_date.month, target_date.day, hour, minute, 0, tzinfo=tz, fold=0)
    # Garde-fou : YouTube exige un publishAt dans le futur (au moins +20 min)
    if target_local <= cur + dt.timedelta(minutes=PUBLISH_AT_MIN_LEAD_MINUTES):
        target_local += dt.timedelta(days=1)
    target_utc = target_local.astimezone(dt.timezone.utc)
    return target_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), target_local.strftime("%Y-%m-%d %H:%M %Z")


def _parse_date(raw: object, tz: dt.tzinfo) -> dt.date | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(tz).date()
    except ValueError:
        return None


def check_already_done_today(
    tz_name: str = "Europe/Paris",
    require_published: bool = False,
    count_dry_run: bool = False,
    root: Path | str | None = None,
) -> tuple[bool, str]:
    tz = get_zone(tz_name)
    today_local = dt.datetime.now(dt.timezone.utc).astimezone(tz).date()
    base = Path(root) if root else ROOT

    pub_path = base / "state" / "published.json"
    if pub_path.is_file():
        try:
            data = json.loads(pub_path.read_text(encoding="utf-8"))
            for video in data.get("videos", []):
                if not isinstance(video, dict):
                    continue
                # Verifie la date de publication, de programmation et d'upload (chaque champ compte)
                for field in ("published_at", "scheduled_at", "uploaded_at"):
                    when = _parse_date(video.get(field), tz)
                    if when == today_local:
                        return True, (
                            f"deja publie/programme aujourd'hui via {field} "
                            f"({video.get('topic_key')}, {video.get('youtube_url')})"
                        )
        except Exception as exc:  # noqa: BLE001
            print(f"schedule: lecture published.json ignoree ({exc})", file=sys.stderr)

    if not require_published:
        rot_path = base / "state" / "rotation.json"
        if rot_path.is_file():
            try:
                rot = json.loads(rot_path.read_text(encoding="utf-8"))
                for item in rot.get("history", []):
                    if not isinstance(item, dict):
                        continue
                    when = _parse_date(item.get("at"), tz)
                    if when is None:
                        continue
                    result = item.get("result")
                    if when == today_local and (result == "published" or (count_dry_run and result == "dry-run")):
                        return True, f"run {result} aujourd'hui ({item.get('run_id')} / {item.get('style')})"
            except Exception as exc:  # noqa: BLE001
                print(f"schedule: lecture rotation.json ignoree ({exc})", file=sys.stderr)

    return False, f"aucune publication enregistree le {today_local.isoformat()} ({tz_name})"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("publish-at")
    p.add_argument("--hour", type=int, default=16)
    p.add_argument("--minute", type=int, default=0)
    p.add_argument("--days", type=int, default=1)
    p.add_argument("--tz", default="Europe/Paris")

    c = sub.add_parser("check-today")
    c.add_argument("--tz", default="Europe/Paris")
    c.add_argument("--require-published", action="store_true")
    c.add_argument(
        "--count-dry-run",
        action="store_true",
        help="compter aussi un run dry-run du jour (filets cron en mode simulation)",
    )

    args = ap.parse_args()
    try:
        if args.cmd == "publish-at":
            iso_utc, local_str = compute_publish_at(args.hour, args.minute, args.days, args.tz)
            print(f"PUBLISH_AT_UTC={iso_utc}")
            print(f"PUBLISH_AT_LOCAL={local_str}")
            gh_output(publish_at=iso_utc, publish_at_local=local_str)
            return 0

        done, reason = check_already_done_today(args.tz, args.require_published, args.count_dry_run)
    except TimezoneDataError as exc:
        print(f"schedule: {exc}", file=sys.stderr)
        return 1
    print(f"ALREADY_DONE={'true' if done else 'false'}")
    print(f"REASON={reason}")
    gh_output(already_done="true" if done else "false", reason=reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
