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
