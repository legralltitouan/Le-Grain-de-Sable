from __future__ import annotations

from pathlib import Path

from grain_de_sable.qc import render_budget


def test_parse_events_duration_schema_dur_ev() -> None:
    data = {
        "dur": 57.2,
        "ev": [
            {"type": "line", "t": 1.0, "t1": 3.0},
            {"type": "shot", "t": 0.0, "t1": 55.0},
        ],
    }
    assert render_budget.parse_events_duration(data) == 57.2


def test_parse_events_duration_from_t1_when_dur_missing() -> None:
    data = {"ev": [{"type": "shot", "t": 0.0, "t1": 52.5}, {"type": "line", "t": 1.0, "t1": 4.0}]}
    assert render_budget.parse_events_duration(data) == 52.5


def test_parse_events_duration_ignores_old_events_key() -> None:
    assert render_budget.parse_events_duration({"events": [{"end": 60.0}]}) is None


def test_guess_duration_reads_out_events_dur(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "events.json").write_text('{"dur": 59.5, "ev": [{"type":"shot","t":0,"t1":50}]}', encoding="utf-8")
    assert render_budget.guess_duration(tmp_path) == 59.5


def test_parallel_frame_seconds_uses_real_ms_not_wall_minus_setup() -> None:
    results = [
        {"wall": 14.0, "ms": [1250], "error": None},  # wall - setup solo (2 s) = 12 s, mais vrai ms = 1.25 s
        {"wall": 12.5, "ms": [1100], "error": None},
    ]
    assert render_budget.parallel_frame_seconds(results) == [1.25, 1.1]


def test_parallel_frame_seconds_skips_errors_and_missing_ms() -> None:
    results = [
        {"wall": 9.0, "ms": [], "error": None},
        {"wall": 3.0, "ms": [900], "error": "boom"},
    ]
    assert render_budget.parallel_frame_seconds(results) == []
