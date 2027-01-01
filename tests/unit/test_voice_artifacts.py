"""Artefacts Qwen3-TTS (P2) : bursts isoles en bordure, duree anormale, rognage sur."""

from __future__ import annotations

import math
from array import array

from grain_de_sable.voice import artifacts, tts

SR = 16000


def _silence(duration_s: float, sr: int = SR) -> array:
    return array("h", [0] * int(round(duration_s * sr)))


def _tone(duration_s: float, amp: float = 12000.0, freq: float = 180.0, sr: int = SR) -> array:
    n = int(round(duration_s * sr))
    return array("h", [int(amp * math.sin(2.0 * math.pi * freq * i / sr)) for i in range(n)])


def _concat(*parts: array) -> array:
    out = array("h")
    for part in parts:
        out.extend(part)
    return out


def test_clean_speech_has_no_flag_or_trim() -> None:
    samples = _concat(_tone(1.2), _silence(0.05), _tone(0.4, amp=9000.0))
    res = artifacts.analyze_artifacts(samples, SR, syllables=6)
    assert res["flags"] == []
    assert res["trim"] is None
    assert res["speech_regions"] == 1
    assert artifacts.trim_edge_bursts(samples, SR, res) is samples


def test_tail_micro_laugh_is_flagged_and_trimmed() -> None:
    samples = _concat(_tone(1.0), _silence(0.35), _tone(0.18, amp=4500.0, freq=420.0))
    res = artifacts.analyze_artifacts(samples, SR, syllables=4)
    bursts = [f for f in res["flags"] if f["type"] == "edge_burst"]
    assert len(bursts) == 1
    assert bursts[0]["side"] == "tail"
    assert bursts[0]["trimmed"] is True
    assert bursts[0]["gap_s"] >= artifacts.EDGE_SILENCE_S
    assert res["trim"] is not None and res["trim"]["side"] == "tail"
    trimmed = artifacts.trim_edge_bursts(samples, SR, res)
    assert len(trimmed) < len(samples)
    assert len(trimmed) / SR < 1.2
    # Le bruit parasite est bien parti : la fin de la prise rognee est dans le silence.
    assert max(abs(v) for v in trimmed[-int(0.04 * SR) :]) < 100


def test_lead_sigh_is_flagged_and_trimmed() -> None:
    samples = _concat(_tone(0.15, amp=4000.0, freq=300.0), _silence(0.30), _tone(1.0))
    res = artifacts.analyze_artifacts(samples, SR, syllables=5)
    bursts = [f for f in res["flags"] if f["type"] == "edge_burst"]
    assert len(bursts) == 1
    assert bursts[0]["side"] == "lead"
    assert bursts[0]["trimmed"] is True
    trimmed = artifacts.trim_edge_bursts(samples, SR, res)
    assert len(trimmed) < len(samples)
    assert max(abs(v) for v in trimmed[: int(0.02 * SR)]) < 100


def test_long_burst_is_flagged_but_not_trimmed() -> None:
    samples = _concat(_tone(0.8), _silence(0.30), _tone(0.50, amp=4500.0, freq=360.0))
    res = artifacts.analyze_artifacts(samples, SR, syllables=4)
    bursts = [f for f in res["flags"] if f["type"] == "edge_burst"]
    assert len(bursts) == 1
    assert bursts[0]["side"] == "tail"
    assert bursts[0]["trimmed"] is False
    assert res["trim"] is None
    assert artifacts.trim_edge_bursts(samples, SR, res) is samples


def test_loud_burst_is_flagged_but_not_trimmed() -> None:
    samples = _concat(_tone(0.8), _silence(0.30), _tone(0.15, amp=15000.0, freq=360.0))
    res = artifacts.analyze_artifacts(samples, SR, syllables=4)
    bursts = [f for f in res["flags"] if f["type"] == "edge_burst"]
    assert len(bursts) == 1
    assert bursts[0]["trimmed"] is False
    assert res["trim"] is None


def test_duration_anomaly_flag_against_syllables() -> None:
    samples = _tone(2.0)
    bad = artifacts.analyze_artifacts(samples, SR, syllables=3)
    assert any(f["type"] == "duration_anomaly" for f in bad["flags"])
    assert bad["trim"] is None
    good = artifacts.analyze_artifacts(samples, SR, syllables=8)
    assert not any(f["type"] == "duration_anomaly" for f in good["flags"])


def test_take_score_penalizes_tts_artifact_flags() -> None:
    clean = tts.take_score(pause_bad=False, artifact=None, total_speed=1.12, sim=0.97, max_pause=0.3)
    flagged = tts.take_score(
        pause_bad=False,
        artifact=None,
        total_speed=1.12,
        sim=0.99,
        max_pause=0.3,
        artifact_flags=[{"type": "edge_burst", "side": "tail", "duration": 0.5, "trimmed": False}],
    )
    assert clean > flagged
