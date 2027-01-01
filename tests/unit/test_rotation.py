"""Rotation des styles (Lot 4) : dry_run et echec d'upload ne modifient jamais rotation.json."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from grain_de_sable.orchestration import pipeline
from grain_de_sable.publish import youtube_client
from grain_de_sable.state import rotation

REPO_ROOT = Path(__file__).resolve().parents[2]
CFG = {"style_rotation": ["style-a", "style-b", "style-c"]}


def _write_rotation(root: Path, data: dict) -> Path:
    path = root / "state" / "rotation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _run_info(run_id: str = "run-1", style: str = "style-a") -> dict:
    return {"run_id": run_id, "style": style, "mode": "ci"}


def test_dry_run_never_mutates_rotation(tmp_path: Path) -> None:
    path = _write_rotation(tmp_path, {"cursor": 0, "history": []})
    before = path.read_text(encoding="utf-8")
    rotation.record_rotation(_run_info(), tmp_path, CFG, dry_run=True)
    assert path.read_text(encoding="utf-8") == before


def test_dry_run_with_explicit_advance_mutates_rotation(tmp_path: Path) -> None:
    _write_rotation(tmp_path, {"cursor": 0, "history": []})
    data = rotation.record_rotation(_run_info(), tmp_path, CFG, dry_run=True, advance=True)
    assert data["cursor"] == 1
    saved = json.loads((tmp_path / "state" / "rotation.json").read_text(encoding="utf-8"))
    assert saved["cursor"] == 1
    assert saved["history"][-1]["result"] == "dry-run"


def test_published_success_advances_rotation(tmp_path: Path) -> None:
    _write_rotation(tmp_path, {"cursor": 0, "history": []})
    data = rotation.record_rotation(_run_info(run_id="run-ok"), tmp_path, CFG, dry_run=False)
    assert data["cursor"] == 1
    assert data["history"][-1]["result"] == "published"
    # Idempotent : meme run_id ne modifie rien.
    again = rotation.record_rotation(_run_info(run_id="run-ok"), tmp_path, CFG, dry_run=False)
    assert len(again["history"]) == 1
    assert again["cursor"] == 1


def _make_run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "work" / "run-test"
    deliver = run_dir / "deliverable"
    deliver.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps({"run_id": "run-test", "style": "style-a", "mode": "ci"}), encoding="utf-8"
    )
    (deliver / "meta.json").write_text(json.dumps({"title": "Titre test", "topic_key": "titre-test"}), encoding="utf-8")
    return run_dir


def _publish_args(run_dir: Path, *, dry_run: bool = False, advance: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        run_dir=str(run_dir),
        privacy="",
        publish_at="",
        dry_run=dry_run,
        require_thumbnail=False,
        advance_rotation=advance,
    )


@pytest.fixture
def publish_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Prepare un faux depot avec state/ + run valide (validation et YouTube mockes)."""
    _write_rotation(tmp_path, {"cursor": 0, "history": []})
    state_dir = tmp_path / "state"
    state_dir.joinpath("published.json").write_text(json.dumps({"version": 2, "videos": []}) + "\n", encoding="utf-8")
    run_dir = _make_run_dir(tmp_path)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(
        pipeline, "load_config", lambda root=None: {"style_rotation": ["style-a", "style-b", "style-c"], "youtube": {}}
    )

    def fake_validate(run_dir: Path, root: Path | None = None, **kw: object) -> dict:
        info = {"sha256": "deadbeef", "duration_s": 55.0}
        validation = {
            "ok": True,
            "errors": [],
            "warnings": [],
            "info": {
                **info,
                "lufs": -14.1,
                "true_peak_dbfs": -1.2,
                "voice_asr": {"ok": True, "lines": 8, "min_similarity": 0.951, "threshold": 0.86},
            },
        }
        deliver = Path(run_dir) / "deliverable"
        deliver.mkdir(parents=True, exist_ok=True)
        (deliver / "validation.json").write_text(json.dumps(validation), encoding="utf-8")
        return {"ok": True, "errors": [], "info": info}

    monkeypatch.setattr(pipeline, "validate", fake_validate)
    return run_dir


def test_upload_failure_never_mutates_rotation(publish_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = publish_env.parents[1]
    path = root / "state" / "rotation.json"
    before = path.read_text(encoding="utf-8")

    def boom(*args, **kwargs):
        raise RuntimeError("upload YouTube en echec")

    monkeypatch.setattr(youtube_client, "upload_video", boom)
    with pytest.raises(RuntimeError):
        pipeline.cmd_publish(_publish_args(publish_env, dry_run=False))

    assert path.read_text(encoding="utf-8") == before
    published = json.loads((root / "state" / "published.json").read_text(encoding="utf-8"))
    assert published["videos"] == []


def test_publish_dry_run_never_mutates_rotation_without_flag(
    publish_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = publish_env.parents[1]
    path = root / "state" / "rotation.json"
    before = path.read_text(encoding="utf-8")
    monkeypatch.setattr(youtube_client, "dry_run", lambda *a, **k: {"ok": True})

    assert pipeline.cmd_publish(_publish_args(publish_env, dry_run=True, advance=False)) == 0
    assert path.read_text(encoding="utf-8") == before

    assert pipeline.cmd_publish(_publish_args(publish_env, dry_run=True, advance=True)) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["cursor"] == 1


def test_publish_records_metrics_from_validation_json(publish_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = publish_env.parents[1]
    (publish_env / "deliverable" / "thumbnail.jpg").write_bytes(b"fake-thumb")

    def fake_upload(*args: object, **kwargs: object) -> dict:
        return {
            "video_id": "vid-metrics",
            "url": "https://youtu.be/vid-metrics",
            "uploaded_at": "2027-01-01T15:00:00Z",
            "privacy": "private",
            "publish_at": "2027-01-02T15:00:00Z",
            "thumbnail_set": True,
            "thumbnail_mode": "9:16",
        }

    monkeypatch.setattr(youtube_client, "upload_video", fake_upload)
    assert pipeline.cmd_publish(_publish_args(publish_env, dry_run=False)) == 0
    published = json.loads((root / "state" / "published.json").read_text(encoding="utf-8"))
    entry = published["videos"][0]
    assert entry["asr_score"] == pytest.approx(0.951)
    assert entry["loudness_lufs"] == pytest.approx(-14.1)
    assert entry["true_peak_dbfs"] == pytest.approx(-1.2)
