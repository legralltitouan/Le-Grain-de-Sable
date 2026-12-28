"""Contexte media mutualise : 1 seul ffprobe + 1 decodage audio PCM + 1 pipe video.

Les modules QC (audio_qc, motion_audit, video_qc) recoivent un ``MediaContext`` optionnel
pour eviter de relancer ffprobe/ffmpeg a chaque mesure : un appel ``gds qc`` fait un seul
ffprobe sur short.mp4, decode l'audio une fois (PCM 16 kHz mono) et les images une fois
(rawvideo gris a 2 i/s).
"""

from __future__ import annotations

import subprocess
import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..common.paths import find_bin
from ..common.subprocess_utils import ffprobe_json

FRAME_W = 72
FRAME_H = 128
SUBTITLE_MASK_RATIO = 0.72  # bande sous-titre masquee dans les mesures de mouvement
AUDIO_SR = 16000  # 16 kHz : garde-fou pour les niveaux audio au-dela de 4 kHz


class MediaError(RuntimeError):
    """Erreur de decodage media (jamais sys.exit dans les modules QC)."""


def _ffmpeg() -> str:
    try:
        return find_bin("ffmpeg", "ffmpeg.exe", env_var="FFMPEG")
    except Exception as exc:  # noqa: BLE001
        raise MediaError(str(exc)) from exc


def parse_gray_frames(raw: bytes, width: int = FRAME_W, height: int = FRAME_H) -> list[bytes]:
    """Decoupe un flux rawvideo gris en images de width*height octets."""
    size = width * height
    if size <= 0:
        return []
    return [raw[i : i + size] for i in range(0, len(raw) - size + 1, size)]


def mask_rows(height: int = FRAME_H, ratio: float = SUBTITLE_MASK_RATIO) -> int:
    """Nombre de lignes conservees : tout ce qui est sous y = ratio * H est masque."""
    return max(1, int(round(height * ratio)))


def mask_frame(frame: bytes, width: int = FRAME_W, height: int = FRAME_H, ratio: float = SUBTITLE_MASK_RATIO) -> bytes:
    return frame[: mask_rows(height, ratio) * width]


def decode_audio_pcm(path: Path | str, sr: int = AUDIO_SR, timeout: int = 600) -> array:
    """Decode la piste audio d'un media en PCM 16 bits mono a 16 kHz (un seul processus ffmpeg)."""
    cmd = [
        _ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "s16le",
        "-",
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        raise MediaError(f"decodage audio impossible : {exc}") from exc
    if p.returncode != 0 or not p.stdout:
        err = (p.stderr or b"").decode("utf-8", errors="replace").strip()[-300:]
        raise MediaError(f"decodage audio impossible (code {p.returncode}) : {err}")
    raw = p.stdout[: len(p.stdout) // 2 * 2]
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


@dataclass
class MediaContext:
    path: Path
    probe: dict[str, Any]
    duration: float
    video_stream: dict[str, Any] | None
    audio_stream: dict[str, Any] | None
    _audio: array | None = field(default=None, repr=False)
    _frames: list[bytes] | None = field(default=None, repr=False)
    _frames_every: float | None = field(default=None, repr=False)

    @classmethod
    def open(cls, path: Path | str) -> MediaContext:
        """Ouvre un media : UNE seule passe ffprobe."""
        p = Path(path)
        if not p.is_file():
            raise MediaError(f"fichier media introuvable : {p}")
        try:
            probe = ffprobe_json(p)
        except Exception as exc:  # noqa: BLE001
            raise MediaError(f"ffprobe a echoue sur {p.name}: {exc}") from exc
        raw_streams = probe.get("streams")
        streams: list[Any] = raw_streams if isinstance(raw_streams, list) else []
        video = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), None)
        audio = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"), None)
        try:
            duration = float(probe.get("format", {}).get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0 and isinstance(video, dict):
            try:
                duration = float(video.get("duration") or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
        return cls(path=p, probe=probe, duration=duration, video_stream=video, audio_stream=audio)

    def audio_samples(self, sr: int = AUDIO_SR, timeout: int = 600) -> array:
        """Decode la piste audio en PCM 16 bits mono (une seule fois, mis en cache)."""
        if self._audio is not None and sr == AUDIO_SR:
            return self._audio
        samples = decode_audio_pcm(self.path, sr=sr, timeout=timeout)
        if sr == AUDIO_SR:
            self._audio = samples
        return samples

    def frames_gray(
        self, every: float = 0.5, width: int = FRAME_W, height: int = FRAME_H, timeout: int = 600
    ) -> list[bytes]:
        """Decode les images en niveaux de gris (1 image toutes les ``every`` s), mis en cache."""
        if (
            self._frames is not None
            and self._frames_every == every
            and self._frames
            and len(self._frames[0]) == width * height
        ):
            return self._frames
        fps = 1.0 / max(0.02, every)
        cmd = [
            _ffmpeg(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(self.path),
            "-vf",
            f"fps={fps:.6f},scale={width}:{height},format=gray",
            "-f",
            "rawvideo",
            "-",
        ]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            raise MediaError(f"decodage video impossible : {exc}") from exc
        if p.returncode != 0:
            err = (p.stderr or b"").decode("utf-8", errors="replace").strip()[-300:]
            raise MediaError(f"decodage video impossible (code {p.returncode}) : {err}")
        frames = parse_gray_frames(p.stdout, width, height)
        self._frames = frames
        self._frames_every = every
        return frames
