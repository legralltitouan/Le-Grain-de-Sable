"""Lot 11 : analytics lecture seule, workflow shorts.yml, apercus ranges, retrait des shims."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from grain_de_sable.publish import analytics

ROOT = Path(__file__).resolve().parents[2]
STYLES = [
    "urban-sketch",
    "impasto",
    "halftone-dossier",
    "flat-space-explainer",
    "crayon-book",
    "paper-lantern",
    "silkscreen-poster",
    "vintage-collage",
    "spy-titles",
    "assembly-line-diagram",
    "rubber-hose",
]


def _published() -> dict:
    return {
        "version": 2,
        "videos": [
            {
                "run_id": "r1",
                "youtube_video_id": "a",
                "style": "impasto",
                "voice": {"engine": "qwen", "voice": "ryan"},
                "duration_s": 48.2,
            },
            {
                "run_id": "r2",
                "youtube_video_id": "b",
                "style": "impasto",
                "voice": {"engine": "qwen", "voice": "ryan"},
                "duration_s": 38.0,
            },
            {
                "run_id": "r3",
                "youtube_video_id": "c",
                "style": "spy-titles",
                "voice": {"engine": "qwen", "voice": "vivian"},
                "duration_s": 60.0,
            },
        ],
    }


def test_duration_bucket_boundaries() -> None:
    assert analytics.duration_bucket(39.9, 40, 55) == "court"
    assert analytics.duration_bucket(40, 40, 55) == "cible"
    assert analytics.duration_bucket(55, 40, 55) == "cible"
    assert analytics.duration_bucket(55.1, 40, 55) == "long"
    assert analytics.duration_bucket(None) == "inconnu"
    assert analytics.duration_bucket("abc") == "inconnu"


def test_voice_label_variants() -> None:
    assert analytics.voice_label({"voice": {"voice": "ryan"}}) == "ryan"
    assert analytics.voice_label({"voice": "vivian"}) == "vivian"
    assert analytics.voice_label({}) == "inconnu"


def test_aggregate_by_style_voice_and_duration_bucket() -> None:
    rows = [
        {
            "video": "a",
            "views": 100,
            "estimatedMinutesWatched": 50.0,
            "averageViewDuration": 30.0,
            "averageViewPercentage": 50.0,
        },
        {
            "video": "b",
            "views": 300,
            "estimatedMinutesWatched": 60.0,
            "averageViewDuration": 12.0,
            "averageViewPercentage": 20.0,
        },
        {
            "video": "c",
            "views": 200,
            "estimatedMinutesWatched": 20.0,
            "averageViewDuration": 6.0,
            "averageViewPercentage": 10.0,
        },
    ]
    agg = analytics.aggregate(rows, _published())
    assert agg["published_videos"] == 3
    assert agg["matched_videos"] == 3
    total = agg["totals"]
    assert total["views"] == 600
    assert total["minutes_watched"] == 130.0
    assert total["avg_view_duration_s"] == 13.0
    assert total["avg_view_percentage"] == 21.7
    groups = {(g["style"], g["voice"], g["duration_bucket"]): g for g in agg["groups"]}
    assert set(groups) == {
        ("impasto", "ryan", "cible"),
        ("impasto", "ryan", "court"),
        ("spy-titles", "vivian", "long"),
    }
    assert groups[("impasto", "ryan", "cible")]["views"] == 100
    assert groups[("impasto", "ryan", "court")]["avg_view_duration_s"] == 12.0
    assert groups[("spy-titles", "vivian", "long")]["avg_view_percentage"] == 10.0
    assert agg["by_style"]["impasto"]["views"] == 400
    assert agg["by_voice"]["vivian"]["views"] == 200
    assert agg["by_duration_bucket"]["cible"]["videos"] == 1
    md = analytics.summary_markdown({"status": "ok", "window": {"days": 7}, **agg})
    assert "`impasto / ryan / cible`" in md
    assert "### Par style" in md and "### Par voix" in md and "### Par duree" in md


def test_collect_window_scope_missing_is_non_blocking() -> None:
    def boom(_start: str, _end: str, _ids: list[str]) -> list[dict]:
        raise analytics.ScopeMissingError("scope yt-analytics.readonly absent")

    payload = analytics.collect_window(
        analytics.dt.date(2026, 12, 20), analytics.dt.date(2026, 12, 26), _published(), fetch=boom
    )
    assert payload["status"] == "scope_missing"
    assert payload["scope"] == "https://www.googleapis.com/auth/yt-analytics.readonly"
    assert payload["totals"]["views"] == 0
    assert len(payload["groups"]) == 3
    md = analytics.summary_markdown(payload)
    assert "`scope_missing`" in md
    assert "yt-analytics.readonly" in md


def test_analytics_main_without_credentials_returns_zero_and_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for key in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    pub = tmp_path / "published.json"
    pub.write_text(json.dumps(_published()), encoding="utf-8")
    out = tmp_path / "latest.json"
    md_out = tmp_path / "latest.md"
    rc = analytics.main(
        [
            "--days",
            "7",
            "--end",
            "2026-12-26",
            "--out",
            str(out),
            "--summary-out",
            str(md_out),
            "--published",
            str(pub),
        ]
    )
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["status"] == "no_credentials"
    assert data["window"] == {"start_date": "2026-12-20", "end_date": "2026-12-26", "days": 7}
    assert "no_credentials" in md_out.read_text(encoding="utf-8")
    captured = capsys.readouterr()
    assert "ANALYTICS" in captured.err


def test_analytics_workflow_is_read_only_on_youtube_and_publishes_public_artifact() -> None:
    yml = (ROOT / ".github" / "workflows" / "analytics.yml").read_text(encoding="utf-8")
    assert "contents: read" in yml
    assert "actions: write" in yml
    assert "pages: write" not in yml
    assert "issues:" not in yml
    assert "git push" not in yml and "git commit" not in yml
    assert "continue-on-error: true" in yml
    assert "GITHUB_STEP_SUMMARY" in yml
    assert "state/analytics/latest.json" in yml
    assert "name: analytics-latest" in yml
    assert "gh workflow run pages.yml" in yml
    assert "analytics_run_id" in yml
    assert "youtube/v3" not in yml and "youtube.upload" not in yml
    assert 'cron: "27 6 * * 1"' in yml
    assert 'cron: "0 6 * * 1"' not in yml
    # Scope unique cote code : aucune ecriture YouTube (upload / force-ssl).
    assert analytics.ANALYTICS_SCOPE == "https://www.googleapis.com/auth/yt-analytics.readonly"
    assert "youtube.upload" not in analytics.__doc__ or "aucune ecriture" in analytics.__doc__


def test_shorts_workflow_uses_gds_and_distinguishes_exit_codes() -> None:
    yml = (ROOT / ".github" / "workflows" / "shorts.yml").read_text(encoding="utf-8")
    assert "gds prepare" in yml
    assert "gds produce --run-dir" in yml
    assert "gds publish" in yml
    assert "python3 -m grain_de_sable.orchestration.schedule" in yml
    assert "python3 -m grain_de_sable.agents.freebuff_creds seed" in yml
    assert "python3 -m pip install --quiet --no-deps -e ." in yml
    for dead in (
        "scripts/pipeline.py",
        "scripts/agent_run.sh",
        "scripts/schedule_helper.py",
        "scripts/seed_freebuff_ci.py",
    ):
        assert dead not in yml, dead
    # Codes 42 (quota) / 43 (timeout) explicites dans le resume et l'issue pipeline-alert.
    assert re.search(r"42\).*QUOTA", yml)
    assert re.search(r"43\).*TIMEOUT", yml)
    assert "steps.produce.outputs.exit_code" in yml
    assert "needs.produce.outputs.produce_rc" in yml
    assert "quota Freebuff epuise** (code 42" in yml
    assert "timeout agent** (code 43" in yml
    assert "id: produce" in yml
    # Crons quotidiens actifs dans on:, decales hors de la minute :00 (06:17 / 10:23 / 13:19 UTC).
    assert re.search(r"(?m)^  schedule:", yml) is not None
    assert 'cron: "17 6 * * *"' in yml
    assert 'cron: "23 10 * * *"' in yml
    assert 'cron: "19 13 * * *"' in yml
    for old in ('cron: "0 6 * * *"', 'cron: "0 10 * * *"', 'cron: "0 13 * * *"'):
        assert old not in yml
    assert "crons SUSPENDUS" not in yml
    # Warning explicite si vars.SHORTS_DRY_RUN=1 force la simulation hors input dry_run.
    assert "vars.SHORTS_DRY_RUN == '1' && inputs.dry_run != true" in yml
    assert "::warning::DRY_RUN force par vars.SHORTS_DRY_RUN=1" in yml


def test_style_previews_reorganized_with_index() -> None:
    base = ROOT / "docs" / "style-previews"
    current = base / "current"
    archive = base / "archive"
    for style in STYLES:
        assert (current / f"style-{style}.jpg").is_file(), style
        assert not (base / f"style-{style}.jpg").exists()
    assert len(list(current.glob("style-*.jpg"))) == 11
    assert (archive / "pilote-impasto.jpg").is_file()
    assert (archive / "pilote-impasto-thumbnail.jpg").is_file()
    assert (archive / "demo-crayon-book.jpg").is_file()
    assert (archive / "09-quick-picks.jpg").is_file()
    assert (archive / "polar-enquete.jpg").is_file()
    idx = (base / "INDEX.md").read_text(encoding="utf-8")
    for style in STYLES:
        assert style in idx, style
    for token in ("assets/kits/impasto/", "SSIM", "crayon-book", "rubber-hose", "médiane", "current/", "archive/"):
        assert token in idx, token


def test_shims_removed_and_retained_scripts_present() -> None:
    removed = [
        "audio_qc.py",
        "export_freebuff_creds.py",
        "freebuff_ci.py",
        "make_thumbnail.py",
        "pipeline.py",
        "qwen_tts.py",
        "registry.py",
        "render_budget.py",
        "review_sheets.py",
        "schedule_helper.py",
        "seed_freebuff_ci.py",
        "upload_youtube.py",
        "validate_deliverable.py",
        "video_qc.py",
        "voice_check.py",
        "youtube_oauth.py",
    ]
    for name in removed:
        assert not (ROOT / "scripts" / name).exists(), name
    assert not (ROOT / "scripts" / "agent_run.sh").exists()
    assert not (ROOT / "requirements.txt").exists()
    for kept in (
        "scripts/install_speechcpp.sh",
        "scripts/setup_lemo_ci.sh",
        "scripts/cli/youtube_oauth.py",
        "scripts/cli/export_freebuff_creds.py",
    ):
        assert (ROOT / kept).is_file(), kept
