"""Suite de tests reelle P1-P4 (stdlib unittest uniquement)."""

from __future__ import annotations

import json
import math
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from grain_de_sable.orchestration import hybrid_plan  # noqa: E402
from grain_de_sable.publish import youtube_thumbnail_wait  # noqa: E402
from grain_de_sable.qc import (  # noqa: E402
    audio_artifacts_qc,
    geometry_qc,
    vision_judge,
)
from grain_de_sable.voice import tts_fallback  # noqa: E402


def _write_pcm16_wav(path: Path, segments: list[tuple[float, float]], sr: int = 16000) -> None:
    """Genere un WAV PCM 16-bit avec (duree_s, amplitude_0_1) pour chaque segment."""
    frames: list[int] = []
    for dur, amp in segments:
        n = int(round(sr * dur))
        for i in range(n):
            val = int(round(amp * 20000 * math.sin(2 * math.pi * 220 * i / sr)))
            frames.append(max(-32768, min(32767, val)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(frames)}h", *frames))


class FakeExecute:
    def __init__(self, payload: object, exc: Exception | None = None):
        self._payload = payload
        self._exc = exc

    def execute(self) -> object:
        if self._exc is not None:
            raise self._exc
        return self._payload


class FakeYouTubeVideos:
    def __init__(self, responses: list[object]):
        self._responses = list(responses)
        self.calls = 0

    def list(self, **_: object) -> FakeExecute:
        item = self._responses[min(self.calls, len(self._responses) - 1)]
        self.calls += 1
        if isinstance(item, Exception):
            return FakeExecute(None, exc=item)
        return FakeExecute(item)


class FakeYouTube:
    def __init__(self, responses: list[object]):
        self._videos = FakeYouTubeVideos(responses)

    def videos(self) -> FakeYouTubeVideos:
        return self._videos


class TestP1ThumbnailWait(unittest.TestCase):
    def test_waits_until_succeeded_then_sets(self) -> None:
        yt = FakeYouTube(
            [
                {"items": [{"processingDetails": {"processingStatus": "processing"}}]},
                {"items": [{"processingDetails": {"processingStatus": "succeeded"}}]},
            ]
        )
        t = [0.0]
        res = youtube_thumbnail_wait.set_thumbnail_with_processing_wait(
            yt,
            "vid123",
            lambda: {"items": ["ok"]},
            sleep_fn=lambda d: t.__setitem__(0, t[0] + d),
            clock_fn=lambda: t[0],
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["processing_status"], "succeeded")
        self.assertEqual(res["attempts"], 1)
        self.assertEqual(yt._videos.calls, 2)

    def test_scope_missing_403_falls_back_cleanly(self) -> None:
        yt = FakeYouTube([RuntimeError("403 insufficient authentication scopes")])
        res = youtube_thumbnail_wait.set_thumbnail_with_processing_wait(
            yt, "vid123", lambda: {"ok": True}, sleep_fn=lambda _: None
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["processing_status"], "scope_missing_grace_wait")

    def test_failed_processing_aborts_without_thumbnail(self) -> None:
        yt = FakeYouTube([{"items": [{"processingDetails": {"processingStatus": "failed"}}]}])
        called = [False]
        res = youtube_thumbnail_wait.set_thumbnail_with_processing_wait(
            yt, "vid123", lambda: called.__setitem__(0, True) or {}, sleep_fn=lambda _: None
        )
        self.assertFalse(res["ok"])
        self.assertFalse(called[0])


class TestP2VisionJudge(unittest.TestCase):
    def test_valid_verdict_with_high_issue_triggers_fix_brief(self) -> None:
        raw = {
            "pass": False,
            "issues": [
                {
                    "t": 14.2,
                    "shot": 6,
                    "severity": "high",
                    "category": "floating_object",
                    "reason": "Valise sans main de soutien",
                    "fix_hint": "Attacher la poignee a la main droite",
                }
            ],
        }
        out = vision_judge.validate_verdict(raw)
        self.assertTrue(out["valid"])
        self.assertTrue(out["needs_fix"])
        brief = vision_judge.render_fix_brief(out["high_issues"])
        self.assertIn("plan 6 @ 14.20s", brief)
        self.assertIn("Attacher la poignee", brief)

    def test_incoherent_pass_true_with_high_issue_rejected(self) -> None:
        raw = {
            "pass": True,
            "issues": [
                {"t": 2.0, "shot": 1, "severity": "high", "category": "text_overlap", "reason": "Chevauchement"}
            ],
        }
        out = vision_judge.validate_verdict(raw)
        self.assertFalse(out["valid"])

    def test_strip_json_fences(self) -> None:
        fenced = '```json\n{"pass": true, "issues": []}\n```'
        parsed = json.loads(vision_judge._strip_json_fences(fenced))
        self.assertTrue(parsed["pass"])


class TestP2AudioArtifacts(unittest.TestCase):
    def test_detects_isolated_trailing_laugh_spike(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "01.wav"
            # 1.8 s de voix, 0.25 s silence, puis 0.20 s pic isole (micro-rire/soupir)
            _write_pcm16_wav(wav, [(1.8, 0.7), (0.25, 0.0), (0.20, 0.6)])
            res = audio_artifacts_qc.analyze_wav_line(wav, "Un signal mysterieux dure soixante douze secondes.")
            codes = {i["code"] for i in res["issues"]}
            self.assertIn("isolated_trailing_spike", codes)
            self.assertFalse(res["ok"])

    def test_detects_internal_long_silence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "03.wav"
            _write_pcm16_wav(wav, [(0.8, 0.65), (1.0, 0.0), (0.8, 0.65)])
            res = audio_artifacts_qc.analyze_wav_line(wav, "Le navire derive sans personne a bord.")
            codes = {i["code"] for i in res["issues"]}
            self.assertIn("internal_long_silence", codes)
            self.assertFalse(res["ok"])

    def test_clean_line_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "02.wav"
            _write_pcm16_wav(wav, [(2.0, 0.65), (0.15, 0.0)])
            res = audio_artifacts_qc.analyze_wav_line(wav, "La cargaison est intacte mais personne a bord.")
            self.assertTrue(res["ok"])


class TestP2GeometryQc(unittest.TestCase):
    def test_detects_safe_zones_overlap_and_repeated_framing(self) -> None:
        boxes = [
            {
                "id": "a",
                "text": "1948",
                "x": 850,
                "y": 1520,
                "w": 160,
                "h": 50,
                "fontSizePx": 24,
                "role": "label",
                "shot": 1,
            },
            {
                "id": "b",
                "text": "Titre",
                "x": 880,
                "y": 1530,
                "w": 120,
                "h": 40,
                "fontSizePx": 32,
                "role": "label",
                "shot": 1,
            },
        ]
        shots = [
            {"shot": 1, "t0": 0, "t1": 2, "framing": "medium", "camera": "static"},
            {"shot": 2, "t0": 2, "t1": 4, "framing": "medium", "camera": "static"},
        ]
        res = geometry_qc.check_geometry(boxes, shots)
        codes = {i["code"] for i in res["issues"]}
        self.assertFalse(res["ok"])
        self.assertIn("safe_zone_right", codes)
        self.assertIn("safe_zone_bottom", codes)
        self.assertIn("font_too_small", codes)
        self.assertIn("ambiguous_small_glyphs", codes)
        self.assertIn("text_overlap", codes)
        self.assertIn("repeated_framing", codes)


class TestP4TtsFallbackAndHybrid(unittest.TestCase):
    def test_tts_fallback_writes_full_voice_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "voice"
            lines = [
                {"id": "01", "voice": "ryan", "say": "Premiere phrase.", "pause_after": 0.2},
                {"id": "02", "voice": "ryan", "say": "Deuxieme phrase.", "pause_after": 0.25},
            ]
            res = tts_fallback.generate_voice_with_fallback(
                lines,
                out_dir,
                synth_override=lambda _t, _v, wav: _write_pcm16_wav(wav, [(1.0, 0.5)]),
            )
            self.assertTrue(res["ok"])
            self.assertTrue((out_dir / "01.wav").is_file())
            self.assertTrue((out_dir / "02.wav").is_file())
            self.assertTrue((out_dir / "narration.wav").is_file())
            self.assertTrue((out_dir / "dur.json").is_file())
            self.assertTrue((out_dir / "pause_report.json").is_file())
            pause = json.loads((out_dir / "pause_report.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(pause["total_duration_s"], 2.2, delta=0.05)

    def test_hybrid_bundle_validates_and_writes_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            bundle = {
                "facts_md": "# Facts",
                "treatment_md": "# Treatment",
                "lines": [{"id": f"0{i}", "say": "Test"} for i in range(1, 5)],
                "meta": {
                    "topic_key": "test-1900",
                    "sources": ["https://en.wikipedia.org/wiki/Test", "https://www.smithsonianmag.com/test/"],
                },
            }
            paths = hybrid_plan.write_hybrid_bundle(bundle, run_dir)
            for p in paths.values():
                self.assertTrue(Path(p).is_file())


if __name__ == "__main__":
    unittest.main()
