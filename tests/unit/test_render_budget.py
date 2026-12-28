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


def test_steady_frame_seconds_excludes_warmup() -> None:
    assert render_budget.steady_frame_seconds([4000, 1000, 1000, 1000, 1000]) == 1.0
    assert render_budget.steady_frame_seconds([1250]) == 1.25  # une seule mesure : repli sur elle
    assert render_budget.steady_frame_seconds([]) is None


def test_parallel_frame_seconds_ignores_worker_warmup() -> None:
    results = [
        {"wall": 5.0, "ms": [5000, 900], "error": ""},
        {"wall": 5.0, "ms": [4500, 1100], "error": None},
    ]
    assert render_budget.parallel_frame_seconds(results) == [0.9, 1.1]


def test_net_setup_seconds_subtracts_warmup_render_from_fixed_cost() -> None:
    # wall 20 s dont 4 s de warmup + 4 images a 1 s : cout fixe net = 12 s (pas 16 s)
    assert render_budget.net_setup_seconds(20.0, [4000, 1000, 1000, 1000, 1000]) == 12.0


def test_solo_probe_times_is_warmup_plus_consecutive_frames() -> None:
    times = render_budget.solo_probe_times(46.0, 24.0, cuts=[23.0])
    assert len(times) == render_budget.BURST_FRAMES + 1
    assert times == sorted(times)
    dt = 1.0 / 24.0
    for a, b in zip(times[1:], times[2:]):
        assert abs((b - a) - dt) < 0.002
    assert all(abs(t - 23.0) > 0.3 for t in times)  # rafale a l'ecart de la coupe documentee


def test_estimate_render_d_b_cooper_recommends_parallel_workers() -> None:
    # D. B. Cooper : 1105 frames, 237 s en 1 worker, 194 s en 4 workers (4 vCPU).
    est = render_budget.estimate_render(1105, 0.19, 20.0, par_frames=[0.61, 0.60, 0.62, 0.59], workers=4)
    assert est["workers"] == 4
    assert est["gain"] >= render_budget.MIN_WORKER_GAIN
    assert 180.0 <= est["est_s"] <= 230.0
    assert est["est_s"] / 60.0 < 4.0  # plus de rechute a 15.7 min


def test_estimate_render_keeps_one_worker_when_no_gain() -> None:
    est = render_budget.estimate_render(1105, 0.19, 20.0, par_frames=[0.9, 0.92, 0.95, 0.98], workers=4)
    assert est["workers"] == 1
    assert est["gain"] < render_budget.MIN_WORKER_GAIN
    assert est["est_s"] == est["lo_s"] == est["hi_s"]
