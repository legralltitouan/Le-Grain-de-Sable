from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from grain_de_sable.common.fs import sha256_file
from grain_de_sable.qc import audio_qc, deliverable, sources_qc, thumbnail, video_qc


def _write_voice(tmp_path: Path, ids: tuple[str, ...] = ("l01", "l02")) -> Path:
    voice = tmp_path / "voice"
    voice.mkdir()
    lines = [{"id": lid, "text": "bonjour", "voice": "ryan", "delivery": "narration"} for lid in ids]
    (voice / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
    for lid in ids:
        (voice / f"{lid}.wav").write_bytes(b"wav-" + lid.encode())
    return voice


def test_asr_report_stale_hash_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    records = [
        {"id": "l01", "ok": True, "similarity": 0.97, "wav_sha256": sha256_file(voice / "l01.wav")},
        {"id": "l02", "ok": True, "similarity": 0.96, "wav_sha256": "deadbeef"},
    ]
    asr = voice / "asr_report.json"
    asr.write_text(json.dumps({"ok": True, "threshold": 0.8, "lines": records}), encoding="utf-8")
    res = deliverable.check_asr_report(asr, voice / "lines.json", voice)
    assert any("hash WAV different" in e for e in res["errors"])
    assert not any("l01" in e for e in res["errors"])


def test_asr_report_missing_id_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    rec = {
        "id": "l01",
        "ok": True,
        "similarity": 0.99,
        "wav_sha256": sha256_file(voice / "l01.wav"),
    }
    asr = voice / "asr_report.json"
    asr.write_text(json.dumps({"ok": True, "lines": [rec]}), encoding="utf-8")
    res = deliverable.check_asr_report(asr, voice / "lines.json", voice)
    assert any("ids differents" in e or "ligne(s) verifiee" in e for e in res["errors"])


def test_asr_report_without_wav_sha256_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path, ids=("l01",))
    asr = voice / "asr_report.json"
    asr.write_text(json.dumps({"ok": True, "lines": [{"id": "l01", "ok": True, "similarity": 0.98}]}), encoding="utf-8")
    res = deliverable.check_asr_report(asr, voice / "lines.json", voice)
    assert any("wav_sha256 absent" in e for e in res["errors"])


def test_asr_report_fresh_hash_ok(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    records = [
        {
            "id": lid,
            "ok": True,
            "similarity": 0.97,
            "wav_sha256": sha256_file(voice / f"{lid}.wav"),
        }
        for lid in ("l01", "l02")
    ]
    asr = voice / "asr_report.json"
    asr.write_text(json.dumps({"ok": True, "lines": records}), encoding="utf-8")
    res = deliverable.check_asr_report(asr, voice / "lines.json", voice)
    assert res["errors"] == []


def test_pause_report_stale_refused(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    rep = {
        "threshold_s": 1.5,
        "deliveries_used": ["narration", "suspense", "cri"],
        "lines": [
            {"id": "l01", "choppy": False, "max_pause_s": 0.2, "speed": 1.0},
            {"id": "l02", "choppy": False, "max_pause_s": 0.2, "speed": 1.0},
        ],
    }
    pr = voice / "pause_report.json"
    pr.write_text(json.dumps(rep), encoding="utf-8")
    now = time.time()
    os.utime(pr, (now - 3600, now - 3600))
    os.utime(voice / "lines.json", (now, now))
    res = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    assert any("perime" in e for e in res["errors"])
    os.utime(pr, (now + 60, now + 60))
    res2 = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    assert res2["errors"] == []


def test_color_space_bt709_and_tightened_limits() -> None:
    assert deliverable.video_color_errors({"color_space": "bt709"}) == []
    assert deliverable.video_color_errors({"color_space": "bt470bg"})
    assert deliverable.video_color_errors({})
    assert (deliverable.LOUDNESS_MIN, deliverable.LOUDNESS_MAX) == (-15.5, -12.5)
    assert deliverable.TRUE_PEAK_MAX_DBTP == -1.0
    assert audio_qc.TRUE_PEAK_MAX_DBTP == -1.0


def test_tags_length_counts_single_commas() -> None:
    assert deliverable.tags_length(["a", "b", "c"]) == 5  # "a,b,c" ; ancien calcul sum(len+1) = 6
    assert deliverable.tags_length(["ab", "cd"]) == 5


def test_sources_qc_https_unique_and_domains(tmp_path: Path) -> None:
    facts = tmp_path / "FACTS.md"
    facts.write_text("Source principale : https://histo.example/a", encoding="utf-8")
    ok = sources_qc.check_sources(["https://histo.example/a", "https://www.autre.fr/b"], facts_path=facts)
    assert ok["ok"] is True
    assert ok["domains"] == ["autre.fr", "histo.example"]
    assert any("absente de FACTS.md" in w for w in ok["warnings"])

    bad = sources_qc.check_sources(["http://a.example/x", "https://a.example/x", "https://a.example/x"])
    assert not bad["ok"]
    assert any("HTTPS" in e for e in bad["errors"])
    assert any("double" in e for e in bad["errors"])

    same = sources_qc.check_sources(["https://www.a.example/x", "https://a.example/y"])
    assert not same["ok"]
    assert any("domaine" in e for e in same["errors"])

    too_few = sources_qc.check_sources(["https://a.example/x"])
    assert any("minimum" in e for e in too_few["errors"])


def test_sample_times_always_returns_requested_count() -> None:
    times = video_qc.sample_times(52.0, 5, seed="run-1")
    assert len(times) == 5
    assert times == sorted(times)
    lo, hi = 1.8, 52.0 - 1.8
    span = hi - lo
    for i, t in enumerate(times):
        assert lo + span * i / 5 <= t <= lo + span * (i + 1) / 5
    assert video_qc.sample_times(10.0, 7, seed="x") != []


def test_video_qc_chroma_detects_desaturation(tmp_path: Path) -> None:
    color = tmp_path / "color.png"
    gray = tmp_path / "gray.png"
    im = Image.new("RGB", (270, 480), (220, 40, 40))
    for y in range(480):
        for x in range(135, 270):
            im.putpixel((x, y), (30, 160, 220))
    im.save(color)
    im.convert("L").convert("RGB").save(gray)
    cmp = video_qc._compare(color, gray)
    assert cmp["chroma_mad"] > video_qc.MAX_CHROMA_MAD


def test_make_thumbnail_refuses_rgba_transparency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    art = tmp_path / "art.png"
    Image.new("RGBA", (1080, 1920), (10, 20, 30, 0)).save(art)
    out = tmp_path / "thumb.jpg"
    monkeypatch.setattr(sys, "argv", ["make_thumbnail", "--art", str(art), "--out", str(out)])
    with pytest.raises(SystemExit) as excinfo:
        thumbnail.main()
    assert "transparence" in str(excinfo.value)
    assert not out.exists()


def test_make_thumbnail_refuses_near_uniform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    art = tmp_path / "art.png"
    Image.new("RGB", (1080, 1920), (120, 90, 60)).save(art)
    out = tmp_path / "thumb.jpg"
    monkeypatch.setattr(sys, "argv", ["make_thumbnail", "--art", str(art), "--out", str(out)])
    with pytest.raises(SystemExit) as excinfo:
        thumbnail.main()
    assert "quasi unie" in str(excinfo.value)
    assert not out.exists()


def test_sources_domain_ignores_www(tmp_path: Path) -> None:
    res = sources_qc.check_sources(["https://www.lemonde.fr/a", "https://lemonde.fr/b"])
    assert not res["ok"]
    assert res["domains"] == ["lemonde.fr"]
