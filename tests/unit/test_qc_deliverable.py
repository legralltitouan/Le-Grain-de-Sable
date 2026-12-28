from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from grain_de_sable.common.fs import sha256_file
from grain_de_sable.qc import (
    audio_qc,
    deliverable,
    motion_audit,
    render_budget,
    review_sheets,
    sources_qc,
    thumbnail,
    video_qc,
)


def _write_voice(tmp_path: Path, ids: tuple[str, ...] = ("l01", "l02")) -> Path:
    voice = tmp_path / "voice"
    voice.mkdir()
    lines = [{"id": lid, "text": "bonjour", "voice": "ryan", "delivery": "doc_dynamique"} for lid in ids]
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
        "deliveries_used": ["doc_dynamique", "hook_choc", "cri_bref"],
        "lines": [
            {"id": "l01", "choppy": False, "max_pause_s": 0.2, "speed": 1.12},
            {"id": "l02", "choppy": False, "max_pause_s": 0.2, "speed": 1.12},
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


def test_pause_report_refuses_banned_delivery_and_lists_allowed(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    lines = [{"id": "l01", "text": "bonjour", "voice": "ryan", "delivery": "murmure"}]
    (voice / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
    rep = {
        "threshold_s": 1.5,
        "deliveries_used": ["doc_dynamique"],
        "lines": [
            {
                "id": "l01",
                "choppy": False,
                "max_pause_s": 0.2,
                "speed": 1.12,
                "wav_sha256": sha256_file(voice / "l01.wav"),
            }
        ],
    }
    pr = voice / "pause_report.json"
    pr.write_text(json.dumps(rep), encoding="utf-8")
    res = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    errs = [e for e in res["errors"] if "tons interdits" in e]
    assert errs
    assert "murmure" in errs[0]
    assert "presets valides uniquement (ryan : doc_dynamique, hook_choc" in errs[0]
    assert "vivian : hook_choc, doc_dynamique" in errs[0]
    assert "presets bannis :" in errs[0]
    assert "murmure/peur = vivian seulement" not in errs[0]


def test_pause_report_low_variety_warning_lists_allowed_presets(tmp_path: Path) -> None:
    ids = tuple(f"l{i:02d}" for i in range(1, 7))
    voice = _write_voice(tmp_path, ids=ids)
    rep = {
        "threshold_s": 1.5,
        "deliveries_used": ["doc_dynamique"],
        "lines": [
            {
                "id": lid,
                "choppy": False,
                "max_pause_s": 0.2,
                "speed": 1.12,
                "wav_sha256": sha256_file(voice / f"{lid}.wav"),
            }
            for lid in ids
        ],
    }
    pr = voice / "pause_report.json"
    pr.write_text(json.dumps(rep), encoding="utf-8")
    res = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    warns = [w for w in res["warnings"] if "voix peu variee" in w]
    assert warns
    assert "hook_choc" in warns[0] and "cri_bref" in warns[0]
    assert "suspense" not in warns[0]


def test_smil_animate_refused_but_boil_fixed_seed_allowed(tmp_path: Path) -> None:
    html = tmp_path / "index.html"
    html.write_text(
        '<svg><filter id="boil"><feTurbulence seed="4"/></filter>'
        '<script>function render(t){f.setAttribute("seed", String(4 + ((t * 12) | 0) % 2));}</script></svg>',
        encoding="utf-8",
    )
    assert deliverable.check_no_smil(html)["errors"] == []

    html.write_text(
        '<svg><filter id="boil"><feTurbulence seed="4">'
        '<animate attributeName="seed" values="1;2" dur="0.1s" repeatCount="indefinite"/>'
        "</feTurbulence></filter></svg>",
        encoding="utf-8",
    )
    res = deliverable.check_no_smil(html)
    assert res["info"]["animates"] == 1
    assert res["errors"] and "SMIL" in res["errors"][0] and "<animate" in res["errors"][0]
    assert 'seed="4"' in res["errors"][0]

    html.write_text('<svg><rect><animateTransform attributeName="transform"/></rect></svg>', encoding="utf-8")
    assert any("SMIL" in e for e in deliverable.check_no_smil(html)["errors"])

    html.write_text('<!-- <animate attributeName="seed"/> --><svg></svg>', encoding="utf-8")
    assert deliverable.check_no_smil(html)["errors"] == []


def test_render_budget_refuses_smil_before_estimation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    film = tmp_path / "film"
    film.mkdir()
    (film / "index.html").write_text(
        '<svg><filter id="boil"><feTurbulence><animate attributeName="seed"/></feTurbulence></filter></svg>',
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["render_budget", "--film", str(film)])
    assert render_budget.main() == 2
    assert "SMIL" in capsys.readouterr().err


def _patterned_image(w: int = 240, h: int = 320) -> Image.Image:
    tile = Image.new("RGB", (32, 32))
    for y in range(32):
        for x in range(32):
            tile.putpixel((x, y), ((x * 53 + y * 29) % 256, (x * 17 + y * 71) % 256, (x * 97 + y * 13) % 256))
    return tile.resize((w, h), Image.Resampling.NEAREST)


def test_check_borders_detects_bare_edges_and_accepts_full_bleed() -> None:
    rich = _patterned_image()
    good = review_sheets.check_borders(rich)
    assert good["ok"] is True
    assert good["bare_edges"] == []

    bare = rich.copy()
    draw = ImageDraw.Draw(bare)
    draw.rectangle([0, 0, bare.width - 1, bare.height - 1], outline=(250, 250, 250), width=review_sheets.BORDER_BAND_PX)
    bad = review_sheets.check_borders(bare)
    assert bad["ok"] is False
    assert set(bad["bare_edges"]) == {"haut", "bas", "gauche", "droite"}
    assert all(bad["edges"][e]["bare"] for e in ("haut", "bas", "gauche", "droite"))

    single = rich.copy()
    ImageDraw.Draw(single).rectangle([0, 0, single.width - 1, review_sheets.BORDER_BAND_PX - 1], fill=(250, 250, 250))
    one = review_sheets.check_borders(single)
    assert one["bare_edges"] == ["haut"]


def test_preflight_frames_cli_fails_on_bare_border_and_passes_on_full_bleed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    frames = tmp_path / "frames"
    frames.mkdir()
    bare = _patterned_image()
    ImageDraw.Draw(bare).rectangle(
        [0, 0, bare.width - 1, bare.height - 1], outline=(250, 250, 250), width=review_sheets.BORDER_BAND_PX
    )
    bare.save(frames / "t_1.0.jpg", quality=95)
    res = review_sheets.preflight_frames(frames)
    assert res["ok"] is False
    assert any("fillRect(-200, -200, 1480, 2320)" in e for e in res["errors"])

    monkeypatch.setattr(sys, "argv", ["gds qc", "--preflight-frames", str(frames)])
    assert deliverable.main() == 1
    cap = capsys.readouterr()
    assert "PREFLIGHT: FAIL" in cap.err

    _patterned_image().save(frames / "t_1.0.jpg", quality=95)
    monkeypatch.setattr(sys, "argv", ["gds qc", "--preflight-frames", str(frames)])
    assert deliverable.main() == 0
    assert "PREFLIGHT: PASS" in capsys.readouterr().out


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


def test_pass_rows_only_count_strict_pass_headers() -> None:
    text = "\n".join(
        [
            "passe 1 : mention en prose, ne compte pas",
            "| t_0.jpg | oui | prose hors bloc |",
            "La passe 2 et la passe 3 sont citees en prose.",
            "## Note sur la passe 1",
            "| t_1.jpg | oui | sous un autre titre |",
            "# Revue visuelle — passe 1",
            "| t_2.jpg | oui | defaut vu |",
            "| t_3.jpg | non | — |",
            "| t_4.jpg | OUI | ok |",
            "la passe 2 est aussi citee dans le corps de la passe 1",
            "# Revue visuelle — passe 2",
            "| t_5.jpg | oui | ok |",
            "## Passe 3 (revue video)",
            "| t_6.jpg | oui | ok |",
            "### Sous-titre passe 1",
            "| t_7.jpg | oui | hors bloc passe 3 |",
            "## Passe 10",
            "| t_8.jpg | oui | ne doit pas compter en passe 1 |",
        ]
    )
    assert deliverable._pass_rows(text, 1) == 2
    assert deliverable._pass_rows(text, 2) == 1
    assert deliverable._pass_rows(text, 3) == 1
    assert deliverable._pass_rows(text, 4) == 0
    assert deliverable._pass_header(text, 1) is not None


def test_sample_times_avoid_documented_cut_windows() -> None:
    cuts = [12.0, 25.5]
    times = video_qc.sample_times(52.0, 7, seed="run-cut", cuts=cuts)
    assert len(times) == 7
    assert times == sorted(times)
    for t in times:
        assert all(abs(t - c) > video_qc.CUT_AVOID_MARGIN_S for c in cuts)

    base = video_qc.sample_times(52.0, 5, seed="x")
    avoided = video_qc.sample_times(52.0, 5, seed="x", cuts=[base[2]])
    assert len(avoided) == 5
    assert all(abs(t - base[2]) > video_qc.CUT_AVOID_MARGIN_S for t in avoided)


def test_load_cut_times_and_empty_alert_suppressed_only_near_cut(tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    events.write_text(
        json.dumps(
            {
                "dur": 20.0,
                "ev": [
                    {"type": "shot", "t": 0.0, "t1": 8.0, "n": 1},
                    {"type": "shot", "t": 8.0, "t1": 15.0, "n": 2},
                    {"type": "transition", "t": 15.0},
                ],
            }
        ),
        encoding="utf-8",
    )
    cuts = motion_audit.load_cut_times(events, 20.0)
    assert cuts == [8.0, 15.0]
    frames = [
        {"t": 7.9, "empty": True},
        {"t": 8.3, "empty": True},
        {"t": 14.85, "empty": True},
        {"t": 15.1, "empty": True},
        {"t": 10.0, "empty": True},
        {"t": 11.0, "empty": False},
        {"t": 16.0, "empty": True},
    ]
    kept, suppressed = review_sheets.filter_empty_alerts(frames, cuts)
    assert suppressed == [7.9, 14.85, 15.1]
    assert kept == [8.3, 10.0, 16.0]  # detection toujours active loin des coupes
    assert [f["empty"] for f in frames] == [False, True, False, False, True, False, True]
