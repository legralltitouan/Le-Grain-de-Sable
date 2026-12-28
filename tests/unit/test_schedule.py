"""Planification quotidienne (Lot 4) : hiver/ete, transitions DST, champs dates, dry-run."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from grain_de_sable.orchestration import schedule


def _utc(year: int, month: int, day: int, hour: int = 10, minute: int = 0) -> dt.datetime:
    return dt.datetime(year, month, day, hour, minute, tzinfo=dt.timezone.utc)


def test_winter_paris_is_utc_plus_1() -> None:
    iso, local = schedule.compute_publish_at(16, 0, 1, "Europe/Paris", now=_utc(2026, 1, 15))
    assert iso == "2026-01-16T15:00:00Z"
    assert "2026-01-16 16:00" in local
    assert "CET" in local


def test_summer_paris_is_utc_plus_2() -> None:
    iso, local = schedule.compute_publish_at(16, 0, 1, "Europe/Paris", now=_utc(2026, 7, 15))
    assert iso == "2026-07-16T14:00:00Z"
    assert "2026-07-16 16:00" in local
    assert "CEST" in local


def test_spring_dst_transition_day_target_uses_summer_offset() -> None:
    # 29/03/2026 : passage a l'heure d'ete (CEST). Le lendemain 16:00 est deja en UTC+2.
    iso, local = schedule.compute_publish_at(16, 0, 1, "Europe/Paris", now=_utc(2026, 3, 28))
    assert iso == "2026-03-29T14:00:00Z"
    assert "CEST" in local

    iso2, _ = schedule.compute_publish_at(16, 0, 1, "Europe/Paris", now=_utc(2026, 3, 29, 5))
    assert iso2 == "2026-03-30T14:00:00Z"


def test_autumn_dst_transition_day_target_uses_winter_offset() -> None:
    # 25/10/2026 : retour a l'heure d'hiver (CET). Le lendemain 16:00 est en UTC+1.
    iso, local = schedule.compute_publish_at(16, 0, 1, "Europe/Paris", now=_utc(2026, 10, 24))
    assert iso == "2026-10-25T15:00:00Z"
    assert "CET" in local


def test_publish_at_guard_adds_a_day_when_too_close() -> None:
    # 15/01 15:50 Paris (14:50 UTC), creneau du jour 16:00 Paris = 15:00Z < now + 20 min.
    iso, _ = schedule.compute_publish_at(16, 0, 0, "Europe/Paris", now=_utc(2026, 1, 15, 14, 50))
    assert iso == "2026-01-16T15:00:00Z"


def test_unknown_timezone_raises_without_cet_fallback() -> None:
    with pytest.raises(schedule.TimezoneDataError):
        schedule.get_zone("Invalid/Zone")


def _today_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _old_iso() -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("field", ["published_at", "scheduled_at", "uploaded_at"])
def test_check_today_counts_each_date_field(tmp_path: Path, field: str) -> None:
    state = tmp_path / "state"
    state.mkdir()
    video = {
        "topic_key": "sujet-test",
        "youtube_url": "https://youtu.be/abc",
        field: _today_iso(),
    }
    state.joinpath("published.json").write_text(json.dumps({"version": 2, "videos": [video]}), encoding="utf-8")
    done, reason = schedule.check_already_done_today(root=tmp_path)
    assert done is True
    assert field in reason


def test_check_today_ignores_old_entries(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    video = {
        "topic_key": "sujet-ancien",
        "published_at": _old_iso(),
        "scheduled_at": _old_iso(),
        "uploaded_at": _old_iso(),
    }
    state.joinpath("published.json").write_text(json.dumps({"version": 2, "videos": [video]}), encoding="utf-8")
    done, reason = schedule.check_already_done_today(root=tmp_path)
    assert done is False
    assert "aucune publication" in reason


def test_check_today_count_dry_run(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    state.joinpath("published.json").write_text(json.dumps({"version": 2, "videos": []}), encoding="utf-8")
    state.joinpath("rotation.json").write_text(
        json.dumps(
            {
                "cursor": 0,
                "history": [
                    {
                        "run_id": "run-today",
                        "style": "impasto",
                        "mode": "ci",
                        "result": "dry-run",
                        "at": _today_iso(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    done, _ = schedule.check_already_done_today(root=tmp_path)
    assert done is False
    done, reason = schedule.check_already_done_today(root=tmp_path, count_dry_run=True)
    assert done is True
    assert "dry-run" in reason
    done, _ = schedule.check_already_done_today(root=tmp_path, require_published=True, count_dry_run=True)
    assert done is False
