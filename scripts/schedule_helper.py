#!/usr/bin/env python3
"""Helper de planification quotidienne (Europe/Paris) pour Shorts Factory.

Calcule :
  - le prochain creneau de publication YouTube (par defaut : lendemain 16:00 Europe/Paris, en ISO 8601 UTC) ;
  - si un short a deja ete produit/programme aujourd'hui (filet de securite des crons 8h / 12h / 15h).

Usage :
  python3 scripts/schedule_helper.py publish-at [--hour 16] [--minute 0] [--days 1] [--tz Europe/Paris]
  python3 scripts/schedule_helper.py check-today [--tz Europe/Paris] [--require-published]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


def gh_output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        for k, v in kv.items():
            fh.write(f"{k}={v}\n")


def get_zone(tz_name: str):
    try:
        return ZoneInfo(tz_name)
    except Exception:
        # Fallback propre sous Windows si tzdata n'est pas installe
        if tz_name == "Europe/Paris":
            return dt.timezone(dt.timedelta(hours=1), name="CET")
        return dt.timezone.utc


def compute_publish_at(hour: int = 16, minute: int = 0, days: int = 1, tz_name: str = "Europe/Paris",
                       now: dt.datetime | None = None) -> tuple[str, str]:
    tz = get_zone(tz_name)
    cur = (now or dt.datetime.now(dt.timezone.utc)).astimezone(tz)
    target_date = cur.date() + dt.timedelta(days=days)
    target_local = dt.datetime(target_date.year, target_date.month, target_date.day, hour, minute, 0, tzinfo=tz)
    # Garde-fou : YouTube exige un publishAt dans le futur (au moins +20 min)
    if target_local <= cur + dt.timedelta(minutes=20):
        target_local += dt.timedelta(days=1)
    target_utc = target_local.astimezone(dt.timezone.utc)
    return target_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), target_local.strftime("%Y-%m-%d %H:%M %Z")


def check_already_done_today(tz_name: str = "Europe/Paris", require_published: bool = False,
                           count_dry_run: bool = False) -> tuple[bool, str]:
    tz = get_zone(tz_name)
    today_local = dt.datetime.now(dt.timezone.utc).astimezone(tz).date()

    pub_path = ROOT / "state" / "published.json"
    if pub_path.is_file():
        try:
            data = json.loads(pub_path.read_text(encoding="utf-8"))
            for v in data.get("videos", []):
                # Verifie la date de production OU de programmation
                for field in ("published_at", "scheduled_at", "uploaded_at"):
                    raw = v.get(field)
                    if not raw:
                        continue
                    d = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(tz).date()
                    if field == "published_at" and d == today_local:
                        return True, f"deja publie aujourd'hui ({v.get('topic_key')}, {v.get('youtube_url')})"
        except Exception as exc:
            print(f"schedule_helper: lecture published.json ignoree ({exc})", file=sys.stderr)

    if not require_published:
        rot_path = ROOT / "state" / "rotation.json"
        if rot_path.is_file():
            try:
                rot = json.loads(rot_path.read_text(encoding="utf-8"))
                for h in rot.get("history", []):
                    if not isinstance(h, dict):
                        continue
                    raw = h.get("at")
                    if not raw:
                        continue
                    d = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(tz).date()
                    res = h.get("result")
                    if d == today_local and (res == "published" or (count_dry_run and res == "dry-run")):
                        return True, f"run {res} aujourd'hui ({h.get('run_id')} / {h.get('style')})"
            except Exception as exc:
                print(f"schedule_helper: lecture rotation.json ignoree ({exc})", file=sys.stderr)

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
    c.add_argument("--count-dry-run", action="store_true",
                   help="compter aussi un run dry-run du jour (filets cron en mode simulation)")

    args = ap.parse_args()
    if args.cmd == "publish-at":
        iso_utc, local_str = compute_publish_at(args.hour, args.minute, args.days, args.tz)
        print(f"PUBLISH_AT_UTC={iso_utc}")
        print(f"PUBLISH_AT_LOCAL={local_str}")
        gh_output(publish_at=iso_utc, publish_at_local=local_str)
        return 0

    done, reason = check_already_done_today(args.tz, args.require_published, args.count_dry_run)
    print(f"ALREADY_DONE={'true' if done else 'false'}")
    print(f"REASON={reason}")
    gh_output(already_done="true" if done else "false", reason=reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
