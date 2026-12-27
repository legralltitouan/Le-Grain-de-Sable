from __future__ import annotations

import json
import math
from array import array
from pathlib import Path

import pytest

from grain_de_sable.qc import audio_qc


def test_detect_gaps_reports_silence_running_to_eof() -> None:
    stderr = (
        "[silencedetect @ 0x1] silence_start: 5.0\n"
        "[silencedetect @ 0x1] silence_end: 9.0 | silence_duration: 4.0\n"
        "[silencedetect @ 0x1] silence_start: 20.0\n"
    )
    gaps = audio_qc.parse_silencedetect_gaps(stderr, duration=24.0)
    assert (5.0, 9.0) in gaps
    assert (20.0, 24.0) in gaps


def test_detect_gaps_keeps_tail_tolerance() -> None:
    stderr = "[silencedetect @ 0x1] silence_start: 23.7\n"
    assert audio_qc.parse_silencedetect_gaps(stderr, duration=24.0) == []


def test_detect_gaps_pcm_eof() -> None:
    sr = 1000  # 1000 echantillons/s -> fenetre 20 ms = 20 echantillons
    samples = array("h", [10000] * (2 * sr) + [0] * (2 * sr) + [10000] * (3 * sr) + [0] * (2 * sr))
    gaps = audio_qc.detect_gaps_pcm(samples, sr, 9.0)
    assert gaps == [(2.0, 4.0), (7.0, 9.0)]


def test_energetic_mean_db_is_energy_weighted_not_arithmetic() -> None:
    mean = audio_qc.energetic_mean_db([(-10.0, 1.0), (-20.0, 3.0)])
    expected = 10.0 * math.log10((1.0 * 10**-1.0 + 3.0 * 10**-2.0) / 4.0)
    assert mean is not None
    assert mean == pytest.approx(expected, abs=1e-6)
    assert mean == pytest.approx(-14.8812, abs=1e-3)
    assert mean != pytest.approx(-17.5, abs=0.1)  # moyenne arithmetique fausse


def test_gap_loudness_uses_pcm_without_spawning_ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sr = 1000
    samples = array("h", [20000] * 1000 + [100] * 1000 + [20000] * 1000)
    lines = [
        {"id": "l01", "start": 0.0, "end": 1.0},
        {"id": "l02", "start": 2.0, "end": 3.0},
    ]

    def boom(*args, **kwargs):
        raise AssertionError("ffmpeg ne doit pas etre appele quand le PCM est fourni")

    monkeypatch.setattr(audio_qc.subprocess, "run", boom)
    res = audio_qc.gap_loudness(tmp_path / "x.wav", lines, samples=samples, sr=sr)
    assert res["speech_db"] is not None and res["gap_db"] is not None
    assert res["speech_db"] > res["gap_db"] + 20
    assert res["gap_drop_db"] < -20
    assert len(res["gaps"]) == 1


def test_pacing_thresholds_short_dynamic() -> None:
    assert audio_qc.VOICE_MIN_MEDIAN_SPS == 3.8
    assert audio_qc.VOICE_MIN_LINE_SPS == 2.6
    assert (audio_qc.VOICE_TARGET_MIN_SPS, audio_qc.VOICE_TARGET_MAX_SPS) == (4.2, 4.8)
    assert audio_qc.MAX_TAIL_S == 0.9
    assert (audio_qc.TAIL_TARGET_MIN_S, audio_qc.TAIL_TARGET_MAX_S) == (0.35, 0.70)
    assert audio_qc.MAX_START_DELAY_S == 0.25
    assert audio_qc.MAX_MEDIAN_GAP_S == 0.35
    assert audio_qc.MAX_GAP_S == 0.80
    assert audio_qc.LONG_GAP_S == 0.50
    assert audio_qc.MAX_LONG_GAPS == 1
    assert audio_qc.MIN_ACTIVE_VOICE_RATIO == 0.78
    assert audio_qc.MIN_PAUSE_S == 0.20


def _line(lid: str, start: float, end: float) -> dict:
    return {"id": lid, "start": start, "end": end}


def test_pacing_check_accepts_dense_short_timeline() -> None:
    lines = [_line("l01", 0.1, 1.6), _line("l02", 1.85, 3.4), _line("l03", 3.65, 5.1), _line("l04", 5.4, 6.9)]
    errors, info = audio_qc.pacing_check(lines)
    assert errors == []
    assert info["checked"] is True
    assert info["first_line_start_s"] == 0.1
    assert info["active_ratio"] >= 0.78


def test_pacing_check_rejects_late_first_voice() -> None:
    errors, _ = audio_qc.pacing_check([_line("l01", 0.5, 2.0), _line("l02", 2.15, 3.8)])
    assert any("debut de voix tardif" in e and "0.25" in e for e in errors)


def test_pacing_check_rejects_median_gap_over_035() -> None:
    lines = [_line("l01", 0.1, 2.1), _line("l02", 2.5, 4.5), _line("l03", 4.9, 6.9), _line("l04", 7.3, 9.3)]
    errors, info = audio_qc.pacing_check(lines)
    assert info["median_gap_s"] == 0.4
    assert any("pauses inter-lignes trop longues" in e for e in errors)


def test_pacing_check_rejects_max_gap_over_080() -> None:
    lines = [_line("l01", 0.1, 2.0), _line("l02", 2.2, 4.0), _line("l03", 4.9, 6.8)]
    errors, info = audio_qc.pacing_check(lines)
    assert info["max_gap_s"] == 0.9
    assert any("pause inter-lignes trop longue" in e for e in errors)


def test_pacing_check_rejects_more_than_one_long_pause() -> None:
    lines = [
        _line("l01", 0.1, 2.0),
        _line("l02", 2.2, 4.1),
        _line("l03", 4.7, 6.6),
        _line("l04", 6.8, 8.7),
        _line("l05", 9.3, 11.2),
    ]
    errors, info = audio_qc.pacing_check(lines)
    assert info["long_gaps"] == 2
    assert any("trop de pauses" in e for e in errors)


def test_pacing_check_rejects_low_active_voice_ratio() -> None:
    lines = [_line(f"l{i:02d}", 0.1 + i * 0.65, 0.5 + i * 0.65) for i in range(8)]
    errors, info = audio_qc.pacing_check(lines)
    assert info["active_ratio"] < 0.78
    assert any("voix trop peu dense" in e for e in errors)
    assert not any("pauses" in e for e in errors)


def test_gap_loudness_measures_pauses_from_020s(tmp_path: Path) -> None:
    sr = 1000
    samples = array("h", [20000] * 1000 + [100] * 250 + [20000] * 1000)
    lines = [_line("l01", 0.0, 1.0), _line("l02", 1.25, 2.25)]
    res = audio_qc.gap_loudness(tmp_path / "x.wav", lines, samples=samples, sr=sr)
    assert len(res["gaps"]) == 1
    assert res["gaps"][0]["start"] == 1.0


def test_voice_pace_with_validated_speeds(tmp_path: Path) -> None:
    voice = tmp_path / "voice"
    voice.mkdir()
    texts = {
        "l01": "Un avion détourné, deux cent mille dollars, et un homme qui disparaît dans la nuit.",
        "l02": "Le FBI a clos l'enquête en 2016. Mais le dossier n'a jamais livré son nom.",
    }
    lines = [
        {"id": lid, "text": txt, "say": txt, "voice": "ryan", "delivery": "doc_dynamique"} for lid, txt in texts.items()
    ]
    (voice / "lines.json").write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
    durs = {lid: round(audio_qc.count_syllables(txt) / 4.8, 3) for lid, txt in texts.items()}
    (voice / "dur.json").write_text(json.dumps(durs), encoding="utf-8")
    pace = audio_qc.voice_pace(voice / "lines.json")
    assert pace["available"] is True
    assert pace["median_sps"] == pytest.approx(4.8, abs=0.05)
    assert pace["slow_lines"] == []
    assert pace["fast_lines"] == []
    assert pace["long_lines"] == []


def test_count_syllables_handles_phonetic_terms() -> None:
    assert audio_qc.count_syllables("Siateul") == 2
    assert audio_qc.count_syllables("Portlande") == 2


def test_transition_sfx_checks_all_sfx_on_same_transition(tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    shots = [0, 10, 20, 30, 40, 50, 60]
    events.write_text(
        json.dumps({"dur": 65.0, "ev": [{"type": "shot", "t": t} for t in shots]}),
        encoding="utf-8",
    )
    mix = {
        "voice_db": -18.0,
        "voice_peak_db": -2.0,
        "gaps": {"music_db": -27.0},
        # Transition a t=10 : deux SFX (le 2e est 'whoosh') ; transition a t=20 : 'whoosh'.
        # L'ancien code n'examinait que le 1er SFX de chaque transition (raclette vs whoosh)
        # et ne voyait pas la repetition sur deux transitions voisines.
        "foley_events": [
            {"t": 10.0, "type": "raclette", "dur": 0.3, "rms_db": -37.0, "peak_db": -22.0},
            {"t": 10.05, "type": "whoosh", "dur": 0.4, "rms_db": -37.0, "peak_db": -22.0},
            {"t": 20.0, "type": "whoosh", "dur": 0.4, "rms_db": -37.0, "peak_db": -22.0},
        ],
    }
    errors, info = audio_qc.transition_sfx_check(events, mix)
    assert info["all_types"] == ["raclette", "whoosh", "whoosh"]
    assert any("meme bruit de transition ('whoosh')" in e for e in errors)
    assert not any("identiques" in e for e in errors)
