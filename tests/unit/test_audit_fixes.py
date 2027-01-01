"""Corrections d'audit vague 3 : deliverable, voice, expurgation, petits correctifs."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from grain_de_sable.common.fs import sha256_file
from grain_de_sable.common.summary import redact_secrets
from grain_de_sable.publish import analytics
from grain_de_sable.qc import audio_qc, deliverable, media_context, video_qc
from grain_de_sable.voice import tts, vad

ROOT = Path(__file__).resolve().parents[2]


def _write_voice(tmp_path: Path, ids: tuple[str, ...] = ("l01", "l02")) -> Path:
    voice = tmp_path / "voice"
    voice.mkdir()
    lines = [{"id": lid, "text": "bonjour", "voice": "ryan", "delivery": "doc_dynamique"} for lid in ids]
    (voice / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
    for lid in ids:
        (voice / f"{lid}.wav").write_bytes(b"wav-" + lid.encode())
    return voice


# --- Point 2 : deliverable ----------------------------------------------------


def _minimal_run(tmp_path: Path, *, short_bytes: bytes, final_bytes: bytes) -> Path:
    run = tmp_path / "work" / "run1"
    deliver = run / "deliverable"
    film = deliver / "film"
    film.mkdir(parents=True)
    (deliver / "short.mp4").write_bytes(short_bytes)
    (deliver / "thumbnail.jpg").write_bytes(b"thumb")
    (deliver / "meta.json").write_text(
        json.dumps({"title": "Un titre de test assez long", "description": "x" * 60, "style": "impasto"}),
        encoding="utf-8",
    )
    for name in ("index.html", "TREATMENT.md", "CREDITS", "FACTS.md", "build.sh", "events.json"):
        (film / name).write_text("x", encoding="utf-8")
    (film / "subtitles_fr.srt").write_text("x", encoding="utf-8")
    (film / "final.mp4").write_bytes(final_bytes)
    return run


def test_validate_compares_short_with_final_mp4(tmp_path: Path) -> None:
    run = _minimal_run(tmp_path, short_bytes=b"short-content", final_bytes=b"final-content")
    res = deliverable.validate(run, root=ROOT, check_registry_flag=False, skip_conformance_flag=True)
    assert any("copie exacte" in e for e in res["errors"])

    run2 = _minimal_run(tmp_path / "ok", short_bytes=b"same-content", final_bytes=b"same-content")
    res2 = deliverable.validate(run2, root=ROOT, check_registry_flag=False, skip_conformance_flag=True)
    assert not any("copie exacte" in e for e in res2["errors"])


def test_asr_report_duplicate_ids_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    records = [
        {"id": "l01", "ok": True, "similarity": 0.98, "wav_sha256": sha256_file(voice / "l01.wav")},
        {"id": "l01", "ok": True, "similarity": 0.97, "wav_sha256": sha256_file(voice / "l01.wav")},
        {"id": "l02", "ok": True, "similarity": 0.97, "wav_sha256": sha256_file(voice / "l02.wav")},
    ]
    asr = voice / "asr_report.json"
    asr.write_text(json.dumps({"ok": True, "lines": records}), encoding="utf-8")
    res = deliverable.check_asr_report(asr, voice / "lines.json", voice)
    assert any("ids en double" in e and "l01" in e for e in res["errors"])


def test_pause_report_duplicate_ids_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    rep = {
        "threshold_s": 1.5,
        "deliveries_used": ["doc_dynamique", "hook_choc", "cri_bref"],
        "lines": [
            {"id": "l01", "choppy": False, "max_pause_s": 0.2, "speed": 1.12},
            {"id": "l02", "choppy": False, "max_pause_s": 0.2, "speed": 1.12},
            {"id": "l01", "choppy": False, "max_pause_s": 0.2, "speed": 1.12},
        ],
    }
    pr = voice / "pause_report.json"
    pr.write_text(json.dumps(rep), encoding="utf-8")
    res = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    assert any("ids en double" in e and "l01" in e for e in res["errors"])


def test_qc_ffmpeg_uses_ffmpeg_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "mon-ffmpeg"
    fake.write_bytes(b"")
    monkeypatch.setenv("FFMPEG", str(fake))

    seen: list[list[str]] = []

    def fake_run_cmd(cmd: list[str], timeout: int = 0) -> subprocess.CompletedProcess[str]:
        seen.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "I: -14.0 LUFS\nPeak: -2.0 dBFS\n")

    monkeypatch.setattr(deliverable, "run_cmd", fake_run_cmd)
    lufs, peak = deliverable.measure_loudness(tmp_path / "short.mp4")
    assert (lufs, peak) == (-14.0, -2.0)
    assert seen[-1][0] == str(fake)
    deliverable.find_black_segments(tmp_path / "short.mp4")
    assert seen[-1][0] == str(fake)

    seen_audio: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_audio.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(audio_qc.subprocess, "run", fake_run)
    assert audio_qc.detect_gaps(tmp_path / "a.wav", duration=10.0) == []
    assert seen_audio[-1][0] == str(fake)

    out_frame = tmp_path / "frame.png"
    seen_video: list[list[str]] = []

    def fake_run_video(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_video.append(list(cmd))
        out_frame.write_bytes(b"png")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(video_qc.subprocess, "run", fake_run_video)
    video_qc._extract_frame(tmp_path / "short.mp4", 1.0, out_frame)
    assert seen_video[-1][0] == str(fake)


def test_video_qc_ref_times_drives_extraction_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    still = tmp_path / "still.jpg"
    still.write_bytes(b"x")
    called: list[float] = []
    monkeypatch.setattr(video_qc, "_extract_frame", lambda short, t, out: called.append(t))
    monkeypatch.setattr(video_qc, "_compare", lambda a, b: {"nmad": 0.0, "mad": 0.0, "chroma_mad": 0.0})
    res = video_qc.check_conformance(tmp_path, 50.0, ref_frames=[still], ref_times=[12.5])
    assert res["ok"] is True
    assert called == [12.5]

    bad = video_qc.check_conformance(tmp_path, 50.0, ref_frames=[still], ref_times=[1.0, 2.0])
    assert bad["ok"] is False
    assert any("meme taille" in e for e in bad["errors"])


def test_video_qc_manifest_opt_in_frames_drive_conformance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    frames_dir = tmp_path / "deliverable" / "film" / "out" / "qc_frames"
    frames_dir.mkdir(parents=True)
    frames = []
    for i, (target, actual) in enumerate(
        [(2.0, 2.01), (10.5, 10.5), (24.0, 24.0), (36.5, 36.5), (47.5, 47.5)], start=1
    ):
        name = f"qc_{i:02d}.png"
        (frames_dir / name).write_bytes(b"png")
        frames.append({"index": i, "target_t": target, "actual_t": actual, "file": name})
    (frames_dir / "qc_frames.json").write_text(
        json.dumps({"version": 1, "fps": 24, "count": len(frames), "frames": frames}), encoding="utf-8"
    )
    called: list[float] = []
    monkeypatch.setattr(video_qc, "_extract_frame", lambda short, t, out: called.append(t))
    monkeypatch.setattr(video_qc, "_compare", lambda a, b: {"nmad": 0.0, "mad": 0.0, "chroma_mad": 0.0})
    res = video_qc.check_conformance(tmp_path, 50.0)
    assert res["ok"] is True
    assert res["available"] is True
    assert res["summary"]["samples"] == 5
    assert len(called) == 5
    assert called[0] == pytest.approx(2.01)
    assert called[-1] == pytest.approx(47.5)


def test_video_qc_manifest_is_optional_and_rejects_bad_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    film = tmp_path / "deliverable" / "film"
    frames_dir = film / "out" / "qc_frames"
    frames_dir.mkdir(parents=True)
    manifest = {"frames": [{"file": "missing.png", "actual_t": 1.0}, {"file": "../x.png", "actual_t": "abc"}]}
    (frames_dir / "qc_frames.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert video_qc._load_qc_manifest_frames(film, 2) is None
    # Manifeste absent ou invalide : le controle retombe sur le rendu HTML (ici introuvable -> non verifie).
    monkeypatch.setattr(video_qc, "find_lemo_lib", lambda *_: None)
    res = video_qc.check_conformance(tmp_path, 50.0)
    assert res["available"] is False
    assert "Lemo-Opuscar" in str(res.get("reason"))


# --- Point 4 : voice ----------------------------------------------------------


def test_line_cache_hash_includes_all_voice_args() -> None:
    ln = {"id": "l01", "text": "Bonjour.", "speed": 1.0, "seed": 7}
    base: dict[str, Any] = {
        "voice": "ryan",
        "delivery": "doc_dynamique",
        "model": "qwen3-tts-1.7b",
        "base_seed": 42,
        "speed_scale": 1.0,
        "rate": 0.0,
        "language": "fr",
        "base_instruct": "Speak fluent standard French.",
        "max_pause": 1.5,
    }
    h0 = tts.line_cache_hash(ln, **base)
    assert h0 == tts.line_cache_hash(ln, **base)
    variants: dict[str, Any] = {
        "base_seed": 43,
        "speed_scale": 1.1,
        "rate": 3.5,
        "language": "en",
        "base_instruct": "Speak English.",
        "max_pause": 1.2,
    }
    for key, value in variants.items():
        changed = {**base, key: value}
        assert tts.line_cache_hash(ln, **changed) != h0, key


def test_vad_probe_unavailable_cached_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vad, "_vad_unavailable", False)
    calls: list[list[str]] = []

    class Failed:
        returncode = 1
        stdout = ""
        stderr = "erreur : modele silero-vad introuvable"

    def fake_run(cmd: list[str], **kwargs: Any) -> Failed:
        calls.append(list(cmd))
        return Failed()

    monkeypatch.setattr(vad.subprocess, "run", fake_run)
    assert vad.speech_regions(Path("a.wav"), speech_bin="speech") is None
    assert vad.speech_regions(Path("b.wav"), speech_bin="speech") is None
    assert len(calls) == 1


# --- Point 5 : expurgation des secrets JSON ----------------------------------


def test_redact_secrets_masks_quoted_json_keys() -> None:
    raw = (
        '{"refresh_token": "1//0gSecretValue123", '
        '"client_secret": "GOCSPX-abcdef123456", '
        '"authToken": "eyJhbGciOiJIUzI1NiJ9.payload"}'
    )
    out = redact_secrets(raw)
    for secret in ("1//0gSecretValue123", "GOCSPX-abcdef123456", "eyJhbGciOiJIUzI1NiJ9.payload"):
        assert secret not in out
    assert '"refresh_token": "***"' in out
    assert '"client_secret": "***"' in out
    assert '"authToken": "***"' in out
    assert redact_secrets("Authorization: Bearer abcdef123456") == "Authorization: Bearer ***"
    assert redact_secrets("password=hunter2xx") == "password=***"
    assert redact_secrets('{"apiKey": "abcdef123456"}') == '{"apiKey": "***"}'


# --- Point 6 : petits correctifs ---------------------------------------------


def test_analytics_reads_duration_limits_from_format_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    published = tmp_path / "published.json"
    published.write_text(json.dumps({"version": 2, "videos": []}), encoding="utf-8")
    cfg = tmp_path / "channel.json"
    cfg.write_text(
        json.dumps({"format": {"duration_min_s": 40, "duration_max_s": 70}, "limits": {"duration_min_s": 10}}),
        encoding="utf-8",
    )
    out = tmp_path / "latest.json"
    assert (
        analytics.main(["--end", "2026-12-26", "--out", str(out), "--published", str(published), "--config", str(cfg)])
        == 0
    )
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["duration_buckets"] == {"min_s": 40.0, "max_s": 70.0}

    cfg.write_text(json.dumps({"format": {}, "limits": {"duration_min_s": 50, "duration_max_s": 60}}), encoding="utf-8")
    assert (
        analytics.main(["--end", "2026-12-26", "--out", str(out), "--published", str(published), "--config", str(cfg)])
        == 0
    )
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["duration_buckets"] == {"min_s": 50.0, "max_s": 60.0}


def test_audio_context_sample_rate_is_16khz() -> None:
    assert media_context.AUDIO_SR == 16000


def test_analytics_public_payload_drops_raw_message_and_unknown_keys() -> None:
    payload = {
        "schema": 1,
        "status": "error",
        "message": "token=ghp_secret auteur@example.com",
        "scope": analytics.ANALYTICS_SCOPE,
        "window": {"start_date": "2026-12-20", "end_date": "2026-12-26", "days": 7},
        "totals": {"views": 0},
        "groups": [],
        "raw_log_path": "C:/Users/Alice/analytics.log",
        "email": "auteur@example.com",
    }
    clean = analytics.public_payload(payload)
    assert clean["message"] == ""
    assert "raw_log_path" not in clean
    assert "email" not in clean
    assert clean["status"] == "error"
    assert clean["totals"] == {"views": 0}
    assert clean["groups"] == []
    assert "ghp_secret" not in json.dumps(clean) and "auteur@example.com" not in json.dumps(clean)
