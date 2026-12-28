"""Detection des regions de parole : Silero VAD (``speech vad``) + repli ``silencedetect``.

``speech vad silero-vad --format json WAV`` ecrit un objet JSON par fichier :
``{"file": "...", "regions": [{"start": s, "end": s}, ...]}`` (docs speech.cpp 0.20.0).
Le repli ``ffmpeg silencedetect`` corrige le bug EOF : un silence qui court jusqu'a la fin du
fichier (sans ``silence_end``) est bien compte.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from ..common.paths import MissingBinaryError, find_bin

SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
SILENCE_END_RE = re.compile(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")

# Sonde ``speech vad`` une seule fois par process : si le modele silero-vad manque (ou si la
# commande echoue), on met l'indisponibilite en cache pour ne pas relancer un subprocess en
# echec a chaque prise ; le repli silencedetect prend le relais.
_vad_unavailable = False


def reset_vad_probe_cache() -> None:
    """Reinitialise le cache d'indisponibilite de ``speech vad`` (tests)."""
    global _vad_unavailable
    _vad_unavailable = False


def _find_ffmpeg() -> str:
    try:
        return find_bin("ffmpeg", "ffmpeg.exe", env_var="FFMPEG")
    except MissingBinaryError:
        sys.exit("vad: ffmpeg introuvable (necessaire pour le repli silencedetect).")


def speech_regions(
    wav: Path,
    *,
    speech_bin: str | None = None,
    vad_model: str = "silero-vad",
    device: str | None = None,
    threads: int | None = None,
    timeout: float = 120.0,
) -> list[tuple[float, float]] | None:
    """Regions de parole (start, end) en secondes ; None si ``speech vad`` indisponible."""
    global _vad_unavailable
    if os.environ.get("SPEECH_VAD", "1").strip() == "0" or _vad_unavailable:
        return None
    binary = speech_bin
    if not binary:
        try:
            binary = find_bin("speech", "speech.exe", env_var="SPEECH_BIN")
        except MissingBinaryError:
            _vad_unavailable = True
            return None
    cmd = [binary, "vad", vad_model, "--format", "json"]
    if device:
        cmd += ["--device", device]
    if threads:
        cmd += ["--threads", str(threads)]
    cmd.append(str(wav))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except Exception:  # noqa: BLE001
        _vad_unavailable = True
        return None
    if p.returncode != 0:
        _vad_unavailable = True
        return None
    regions: list[tuple[float, float]] = []
    for raw in (p.stdout or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        for reg in obj.get("regions") or []:
            if not isinstance(reg, dict):
                continue
            try:
                start, end = float(reg["start"]), float(reg["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if end > start:
                regions.append((start, end))
    return regions


def silencedetect_regions(
    audio: Path,
    *,
    noise_db: float = -38.0,
    min_dur: float = 0.15,
    timeout: float = 120.0,
    duration: float | None = None,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Silences (start, end) et regions de parole via ffmpeg silencedetect (EOF gere)."""
    cmd = [
        _find_ffmpeg(),
        "-hide_banner",
        "-nostats",
        "-i",
        str(audio),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f",
        "null",
        "-",
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except Exception:  # noqa: BLE001
        return [], []
    text = p.stderr or ""
    # Duree lue dans ffmpeg (Time: HH:MM:SS.xx) pour fermer un silence qui court jusqu'a l'EOF.
    probed = 0.0
    for m in re.finditer(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", text):
        probed = max(probed, int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)))
    duration = max(float(duration or 0.0), probed)
    events: list[tuple[int, float, float]] = []
    for m in SILENCE_START_RE.finditer(text):
        events.append((m.start(), max(0.0, float(m.group(1))), -1.0))
    for m in SILENCE_END_RE.finditer(text):
        end = float(m.group(1))
        events.append((m.start(), max(0.0, end - float(m.group(2))), end))
    events.sort(key=lambda e: (e[1], e[0]))
    silences: list[tuple[float, float]] = []
    i = 0
    while i < len(events):
        _, start, end = events[i]
        if end < 0:
            # silence_start : le silence_end eventuel est plus loin dans le texte.
            nxt = next((e for e in events[i + 1 :] if e[0] > events[i][0] and e[2] >= 0 and e[1] >= start - 0.05), None)
            end_use = nxt[2] if nxt else (duration if duration > start else start)
            if end_use - start >= min_dur:
                silences.append((start, end_use))
            i += 1
        else:
            if end - start >= min_dur:
                silences.append((start, end))
            i += 1
    silences.sort()
    # Dedupe (silence_start + silence_end peuvent produire deux fois le meme silence).
    uniq: list[tuple[float, float]] = []
    for s, e in silences:
        if uniq and abs(uniq[-1][0] - s) < 0.05 and abs(uniq[-1][1] - e) < 0.05:
            continue
        uniq.append((s, e))
    regions: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in uniq:
        if s > cursor + 0.01:
            regions.append((cursor, s))
        cursor = max(cursor, e)
    if duration > cursor + 0.01:
        regions.append((cursor, duration))
    return uniq, regions


def detect_internal_pauses(
    wav: Path,
    dur: float,
    *,
    min_dur: float = 0.15,
    edge_s: float = 0.12,
    noise_db: float = -38.0,
    speech_bin: str | None = None,
    device: str | None = None,
    threads: int | None = None,
    timeout: float = 120.0,
) -> list[list[float]]:
    """Trous de parole internes d'une ligne : ``[[debut_s, duree_s], ...]``.

    Utilise Silero VAD (``speech vad``) quand il est disponible ; sinon repli silencedetect
    (silences fermes a l'EOF inclus). Les silences de debut/fin de ligne sont exclus.
    """
    regions = speech_regions(Path(wav), speech_bin=speech_bin, device=device, threads=threads, timeout=timeout)
    if regions is not None:
        gaps: list[tuple[float, float]] = []
        for (_, end_a), (start_b, _) in zip(regions, regions[1:]):
            if start_b - end_a >= min_dur:
                gaps.append((end_a, start_b))
    else:
        silences, _ = silencedetect_regions(
            Path(wav), noise_db=noise_db, min_dur=min_dur, timeout=timeout, duration=dur
        )
        gaps = silences
    pauses: list[list[float]] = []
    for start, end in gaps:
        gap = end - start
        if gap >= min_dur and start > edge_s and end < dur - edge_s:
            pauses.append([round(start, 2), round(gap, 2)])
    return pauses
