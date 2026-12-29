"""P4 — Backend TTS de secours (contrat identique a voice/ : <id>.wav, dur.json, narration.wav, pause_report.json).

Ordre de repli :
  1. `qwen`  (commande `gds voice` via speech.cpp)
  2. `piper` (binaire local Piper FR hors-ligne)
  3. `http`  (API TTS compatible JSON/WAV via TTS_FALLBACK_URL + TTS_FALLBACK_API_KEY)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.request
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any


def wav_duration_s(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    return frames / max(1, rate)


def concat_wavs_with_gaps(items: list[tuple[Path, float]], out_path: Path) -> float:
    """Assemble des WAV PCM identiques en inserant des silences (gap_s) entre lignes."""
    if not items:
        raise ValueError("Aucun fichier WAV a concatener")
    first_wav = items[0][0]
    with wave.open(str(first_wav), "rb") as wf0:
        params = wf0.getparams()
        sr = wf0.getframerate()
        nch = wf0.getnchannels()
        sw = wf0.getsampwidth()

    total_frames = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as out:
        out.setparams(params)
        for idx, (wav_path, gap_s) in enumerate(items):
            with wave.open(str(wav_path), "rb") as wf:
                data = wf.readframes(wf.getnframes())
                out.writeframes(data)
                total_frames += wf.getnframes()
            if idx < len(items) - 1 and gap_s > 0:
                silence_frames = int(round(sr * gap_s))
                out.writeframes(b"\x00" * (silence_frames * nch * sw))
                total_frames += silence_frames
    return total_frames / max(1, sr)


def synth_piper(text: str, out_wav: Path, *, piper_bin: str, model_path: str) -> None:
    proc = subprocess.run(
        [piper_bin, "--model", model_path, "--output_file", str(out_wav)],
        input=text.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not out_wav.is_file():
        raise RuntimeError(f"piper failed (rc={proc.returncode}): {proc.stderr.decode('utf-8', 'replace')[:200]}")


def synth_http(text: str, out_wav: Path, *, url: str, api_key: str, voice: str) -> None:
    req = urllib.request.Request(
        url,
        data=json.dumps({"text": text, "voice": voice, "language": "fr", "format": "wav"}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        out_wav.write_bytes(resp.read())


def generate_voice_with_fallback(
    lines: list[dict[str, Any]],
    out_dir: Path,
    *,
    gap_s: float = 0.3,
    synth_override: Callable[[str, str, Path], None] | None = None,
) -> dict[str, Any]:
    """Genere les WAV + dur.json + narration.wav + pause_report.json via le 1er backend disponible."""
    out_dir.mkdir(parents=True, exist_ok=True)
    piper_bin = os.environ.get("PIPER_BIN") or shutil.which("piper")
    piper_model = os.environ.get("PIPER_MODEL_FR", "")
    http_url = os.environ.get("TTS_FALLBACK_URL", "").strip()
    http_key = os.environ.get("TTS_FALLBACK_API_KEY", "").strip()

    backend = "none"
    if synth_override is not None:
        backend = "custom"
    elif piper_bin and piper_model and Path(piper_model).is_file():
        backend = "piper"
    elif http_url and http_key:
        backend = "http"
    else:
        raise RuntimeError("Aucun backend TTS de secours configure (PIPER_BIN+PIPER_MODEL_FR ou TTS_FALLBACK_URL+KEY).")

    dur_map: dict[str, float] = {}
    pause_gaps: list[float] = []
    concat_items: list[tuple[Path, float]] = []

    for item in lines:
        lid = str(item["id"])
        text = str(item.get("say") or item.get("text") or "")
        voice = str(item.get("voice") or "ryan")
        wav_path = out_dir / f"{lid}.wav"
        if synth_override is not None:
            synth_override(text, voice, wav_path)
        elif backend == "piper":
            assert piper_bin is not None
            synth_piper(text, wav_path, piper_bin=piper_bin, model_path=piper_model)
        else:
            synth_http(text, wav_path, url=http_url, api_key=http_key, voice=voice)

        dur = wav_duration_s(wav_path)
        dur_map[lid] = round(dur, 3)
        pause_after = float(item.get("pause_after", gap_s))
        concat_items.append((wav_path, pause_after))
        pause_gaps.append(round(pause_after, 3))

    narration_wav = out_dir / "narration.wav"
    total_dur = concat_wavs_with_gaps(concat_items, narration_wav)
    gaps_only = pause_gaps[:-1] if len(pause_gaps) > 1 else []
    sorted_gaps = sorted(gaps_only)
    median_gap = sorted_gaps[len(sorted_gaps) // 2] if sorted_gaps else 0.0

    (out_dir / "dur.json").write_text(json.dumps(dur_map, indent=2) + "\n", encoding="utf-8")
    pause_report = {
        "backend": backend,
        "total_duration_s": round(total_dur, 3),
        "median_gap_s": round(median_gap, 3),
        "max_gap_s": max(gaps_only) if gaps_only else 0.0,
        "gaps_s": gaps_only,
    }
    (out_dir / "pause_report.json").write_text(json.dumps(pause_report, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "backend": backend,
        "dur": dur_map,
        "narration_wav": str(narration_wav),
        "pause_report": pause_report,
    }
