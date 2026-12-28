from __future__ import annotations

import json
from array import array
from pathlib import Path
from typing import Any, cast

import pytest

from grain_de_sable.qc import audio_qc, media_context, motion_audit

W, H = media_context.FRAME_W, media_context.FRAME_H
MASKED = media_context.mask_rows(H) * W


class FakeMedia:
    def __init__(self, frames: list[bytes], duration: float = 8.0) -> None:
        self._frames = frames
        self.duration = duration

    def frames_gray(self, every: float = 0.5, width: int = W, height: int = H) -> list[bytes]:
        return self._frames


def fake_media(frames: list[bytes], duration: float = 8.0) -> Any:
    return cast(media_context.MediaContext, FakeMedia(frames, duration))


def _frames_animated_subtitles(n: int = 16) -> list[bytes]:
    """Haut de l'image (y <= 0.72 * H) totalement fixe et texture ; bande sous-titre animee."""
    top = bytes(((x * 37) % 251) for x in range(MASKED))
    sub_h = H - media_context.mask_rows(H)
    return [top + bytes(((i * 31 + j) % 255) for j in range(W * sub_h)) for i in range(n)]


def test_mask_rows_masks_subtitle_band() -> None:
    assert media_context.SUBTITLE_MASK_RATIO == 0.72
    assert media_context.mask_rows(H) == int(round(H * 0.72))
    assert len(media_context.mask_frame(b"x" * (W * H))) == media_context.mask_rows(H) * W


def test_fixed_shot_with_animated_subtitles_is_refused(tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    events.write_text(json.dumps({"dur": 8.0, "ev": [{"type": "shot", "t": 0.0, "t1": 8.0}]}), encoding="utf-8")
    res = motion_audit.audit_motion(Path("short.mp4"), events, media=fake_media(_frames_animated_subtitles()))
    assert res["available"] is True
    assert res["summary"]["subtitle_mask_ratio"] == 0.72
    # Les sous-titres changent a chaque image mais sont masques : mouvement nul.
    assert res["summary"]["min_motion"] == 0.0
    assert res["summary"]["min_motion"] < motion_audit.LOW_MOTION_DIFF
    assert any("film lent" in e for e in res["errors"])
    assert any("plans fixes" in e for e in res["errors"])


def test_missing_shot_events_fails_instead_of_skipping(tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    events.write_text(json.dumps({"dur": 8.0, "ev": [{"type": "line", "t": 0.0, "t1": 2.0}]}), encoding="utf-8")
    frames = [bytes(((x + i * 13) % 200) for x in range(W * H)) for i in range(4)]
    res = motion_audit.audit_motion(Path("short.mp4"), events, media=fake_media(frames))
    assert any("aucun evenement 'shot'" in e for e in res["errors"])


def test_media_error_raised_not_system_exit(tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    events.write_text("[]", encoding="utf-8")
    with pytest.raises(media_context.MediaError):
        motion_audit.audit_motion(Path("short.mp4"), events, media=fake_media([], duration=0.0))


def test_one_ffprobe_reused_by_audio_and_motion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    short = tmp_path / "short.mp4"
    short.write_bytes(b"fake")
    calls: list[Path] = []
    probe: dict[str, Any] = {
        "format": {"duration": "8.0"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
            {"codec_type": "audio", "codec_name": "aac"},
        ],
    }

    def fake_ffprobe(path: Path) -> dict[str, Any]:
        calls.append(Path(path))
        return probe

    monkeypatch.setattr(media_context, "ffprobe_json", fake_ffprobe)
    ctx = media_context.MediaContext.open(short)
    assert ctx.duration == 8.0
    assert len(calls) == 1
    monkeypatch.setattr(ctx, "audio_samples", lambda sr=8000: array("h", [10000] * 9000))
    frames = _frames_animated_subtitles()
    monkeypatch.setattr(ctx, "frames_gray", lambda **kwargs: frames)
    events = tmp_path / "events.json"
    events.write_text(json.dumps({"dur": 8.0, "ev": [{"type": "shot", "t": 0.0, "t1": 8.0}]}), encoding="utf-8")
    audio_qc.analyze(short, events, media=ctx)
    motion_audit.audit_motion(short, events, media=ctx)
    video_qc_probe = ctx.probe
    assert video_qc_probe is probe
    assert len(calls) == 1  # un seul ffprobe sur short.mp4 pour tout le QC
