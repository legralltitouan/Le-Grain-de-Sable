"""Critique visuelle deterministe (P2) : plans repetes + safe zones Shorts, mode warn."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from grain_de_sable.qc import deliverable, media_context, visual_critic

W, H = media_context.FRAME_W, media_context.FRAME_H


class FakeMedia:
    def __init__(self, frames: list[bytes], duration: float = 6.0) -> None:
        self._frames = frames
        self.duration = duration

    def frames_gray(self, every: float = 0.5, width: int = W, height: int = H) -> list[bytes]:
        return self._frames


def _pattern(seed: int = 0, w: int = W, h: int = H) -> bytes:
    """Image de synthese douce (degrade + formes), proche d'une image peinte redimensionnee."""
    out = bytearray()
    cx = w * (0.35 + 0.15 * (seed % 4))
    cy = h * (0.4 + 0.1 * (seed % 3))
    for y in range(h):
        for x in range(w):
            base = 70 + (40 * x) // w + (50 * y) // h + (30 if seed % 2 else 0)
            disc = 70 if (x - cx) ** 2 + (y - cy) ** 2 < (w * 0.22) ** 2 else 0
            band = 45 if ((x + seed * 11) // 9 + (y // 13)) % 3 == 0 else 0
            out.append(max(0, min(255, base + disc + band)))
    return bytes(out)


def _zoom(frame: bytes, w: int = W, h: int = H, margin: int = 2) -> bytes:
    """Leger zoom : recadre ``margin`` px puis re-etire vers w x h (plus proche voisin)."""
    out = bytearray()
    for y in range(h):
        sy = margin + (y * (h - 2 * margin)) // h
        for x in range(w):
            sx = margin + (x * (w - 2 * margin)) // w
            out.append(frame[sy * w + sx])
    return bytes(out)


def _events(tmp_path: Path, shots: list[tuple[float, float]]) -> Path:
    ev = tmp_path / "events.json"
    ev.write_text(
        json.dumps(
            {
                "dur": shots[-1][1],
                "ev": [{"type": "shot", "t": a, "t1": b, "n": i + 1} for i, (a, b) in enumerate(shots)],
            }
        ),
        encoding="utf-8",
    )
    return ev


def _frames_for(base: bytes, second: bytes) -> list[bytes]:
    # 12 images a 0,5 s : plans [0, 3] et [3, 6], milieux a 1,5 s (idx 3) et 4,5 s (idx 9).
    return [base] * 4 + [base] * 5 + [second] * 3


def test_repeated_shot_with_slight_zoom_is_warned(tmp_path: Path) -> None:
    base = _pattern(0)
    zoomed = _zoom(base, margin=2)
    dist = visual_critic.signature_distance(visual_critic.frame_signature(base), visual_critic.frame_signature(zoomed))
    assert 0.0 <= dist <= visual_critic.REPEAT_SIGNATURE_MAX_DIST, dist
    events = _events(tmp_path, [(0.0, 3.0), (3.0, 6.0)])
    res = visual_critic.check_repeated_shots(
        cast(media_context.MediaContext, FakeMedia(_frames_for(base, zoomed))), events
    )
    assert res["checked"] is True
    assert res["mode"] == "warn"
    assert len(res["repeats"]) == 1
    assert res["repeats"][0]["pair"] == [1, 2]
    assert len(res["warnings"]) == 1
    assert "plans consecutifs quasi identiques" in res["warnings"][0]


def test_distinct_shots_produce_no_warning(tmp_path: Path) -> None:
    first = _pattern(0)
    second = _pattern(7)
    events = _events(tmp_path, [(0.0, 3.0), (3.0, 6.0)])
    res = visual_critic.check_repeated_shots(
        cast(media_context.MediaContext, FakeMedia(_frames_for(first, second))), events
    )
    assert res["checked"] is True
    assert res["repeats"] == []
    assert res["warnings"] == []


def test_safe_zones_warn_on_right_140px_and_bottom_22pct() -> None:
    res = visual_critic.check_safe_zones(
        [{"id": "lbl", "text": "1902", "t": 12.5, "x0": 950, "y0": 300, "x1": 1060, "y1": 400}],
        width=1080,
        height=1920,
    )
    assert res["checked"] is True
    assert len(res["violations"]) == 1
    assert any("140 px" in h for h in res["violations"][0]["hits"])
    assert "safe zone Shorts" in res["warnings"][0]
    assert "12.5" in res["warnings"][0]

    bottom = visual_critic.check_safe_zones(
        [{"id": "lbl", "text": "bas", "x0": 300, "y0": 1500, "x1": 700, "y1": 1600}], width=1080, height=1920
    )
    assert len(bottom["violations"]) == 1
    assert any("22 %" in h for h in bottom["violations"][0]["hits"])

    ok = visual_critic.check_safe_zones(
        [{"id": "lbl", "text": "ok", "x0": 100, "y0": 200, "x1": 900, "y1": 1400}], width=1080, height=1920
    )
    assert ok["violations"] == [] and ok["warnings"] == []


def test_safe_zones_skipped_cleanly_without_boxes() -> None:
    res = visual_critic.check_safe_zones(None)
    assert res["checked"] is False
    assert res["warnings"] == []
    assert "indisponibles" in res["reason"]


def test_load_readcheck_boxes_supports_timed_texts(tmp_path: Path) -> None:
    data = {"t": 4.0, "texts": [{"id": "a", "text": "Etiquette", "x0": 10, "y0": 20, "x1": 300, "y1": 80}]}
    boxes = visual_critic.load_readcheck_boxes(data)
    assert boxes == [{"x0": 10.0, "y0": 20.0, "x1": 300.0, "y1": 80.0, "text": "Etiquette", "id": "a", "t": 4.0}]
    path = tmp_path / "readcheck_boxes.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert visual_critic.load_readcheck_boxes(path) == boxes


def test_critique_run_combines_warnings_and_finds_readcheck_file(tmp_path: Path) -> None:
    film = tmp_path / "film"
    out = film / "out"
    out.mkdir(parents=True)
    (out / "readcheck_boxes.json").write_text(
        json.dumps([{"id": "x", "text": "titre", "x0": 900, "y0": 100, "x1": 1050, "y1": 200}]),
        encoding="utf-8",
    )
    events = _events(tmp_path, [(0.0, 3.0), (3.0, 6.0)])
    frames = _frames_for(_pattern(0), _zoom(_pattern(0)))
    res = visual_critic.critique_run(cast(media_context.MediaContext, FakeMedia(frames)), events, film_dir=film)
    assert res["checked"] is True
    assert res["summary"]["repeated_shots"] == 1
    assert res["summary"]["safe_zones_checked"] is True
    assert res["summary"]["safe_zone_violations"] == 1
    assert len(res["warnings"]) == 2


def test_qc_visual_only_is_non_blocking_warn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = tmp_path / "work" / "run1"
    deliver = run / "deliverable"
    film = deliver / "film"
    film.mkdir(parents=True)
    (deliver / "short.mp4").write_bytes(b"fake")
    (film / "events.json").write_text(json.dumps({"dur": 2.0, "ev": []}), encoding="utf-8")

    class Dummy:
        duration = 2.0

    monkeypatch.setattr(deliverable.MediaContext, "open", classmethod(lambda cls, p: Dummy()))
    monkeypatch.setattr(
        deliverable.visual_critic,
        "critique_run",
        lambda *a, **k: {"checked": True, "mode": "warn", "warnings": ["plan repete"], "summary": {}},
    )
    monkeypatch.setattr(sys, "argv", ["gds qc", "--visual-only", "--run-dir", str(run)])
    assert deliverable.main() == 0
    out = capsys.readouterr().out
    assert "VISUAL CRITIC: WARN" in out
    assert "plan repete" in out


def test_visual_only_skips_without_media(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = tmp_path / "work" / "empty"
    run.mkdir(parents=True)
    monkeypatch.setattr(sys, "argv", ["gds qc", "--visual-only", "--run-dir", str(run)])
    assert deliverable.main() == 0
    assert "VISUAL CRITIC: SKIPPED" in capsys.readouterr().out


def test_visual_only_module_imports_without_errors() -> None:
    assert isinstance(visual_critic.DEFAULT_MODE, str)
    assert visual_critic.DEFAULT_MODE == "warn"
    assert visual_critic.SHORTS_BOTTOM_RATIO == 0.22
    assert visual_critic.SHORTS_RIGHT_PX == 140
    assert Any is not None
