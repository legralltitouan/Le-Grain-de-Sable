"""Detection d'artefacts Qwen3-TTS : micro-rires / soupirs isoles non transcrits.

Analyse l'enveloppe d'energie RMS d'un WAV (PCM 16 bits mono) avant/apres selection :

  - ``edge_burst`` : burst sonore isole en debut (``lead``) ou fin (``tail``) de prise,
    separe du bloc vocal principal par un silence net >= ``EDGE_SILENCE_S`` (0,18 s).
    Un burst court et plus discret que la voix est rogne proprement (``trim``) ; un burst
    long ou trop fort reste en place mais penalise la prise lors du choix multi-prises.
  - ``duration_anomaly`` : duree anormalement longue par rapport au nombre de syllabes
    (``dur / syllabes > MAX_SEC_PER_SYLLABLE``) : un rire ou un soupir etire la prise
    sans ajouter de syllabes.

Heuristiques non calibrees sur de vrais runs CI : mode avertissement par defaut, aucune
exception ni echec n'est leve sur une prise propre (``flags == []``).
"""

from __future__ import annotations

from array import array
from typing import Any

FRAME_MS = 20.0  # fenetre RMS
HOP_MS = 10.0  # pas d'analyse
VOICE_REL_THRESHOLD = 0.08  # fraction du pic RMS pour declarer une image sonore
VOICE_MIN_RMS = 24.0  # plancher RMS en PCM 16 bits (bruit de fond ignore)
MIN_REGION_S = 0.03  # region sonore plus courte ignoree
EDGE_SILENCE_S = 0.18  # silence net mini separant un burst isole du bloc principal
EDGE_MAX_TRIM_S = 0.35  # au-dela : burst signale mais pas rogne
TRIM_MAX_REL_RMS = 0.85  # burst rogne seulement s'il est plus discret que la voix
TRIM_LEAD_S = 0.03  # marge conservee avant le bloc principal apres rognage
TRIM_TAIL_S = 0.08  # marge conservee apres le bloc principal apres rognage
MAX_SEC_PER_SYLLABLE = 0.55  # debit minimal ~1,8 syll/s : au-dela, duree anormale


def rms_envelope(
    samples: array, sr: int, *, frame_s: float = FRAME_MS / 1000.0, hop_s: float = HOP_MS / 1000.0
) -> list[float]:
    """Enveloppe RMS (une valeur par fenetre, pas ``hop_s``)."""
    n = len(samples)
    if n <= 0 or sr <= 0:
        return []
    win = max(1, int(round(sr * frame_s)))
    hop = max(1, int(round(sr * hop_s)))
    env: list[float] = []
    for start in range(0, n, hop):
        seg = samples[start : start + win]
        if not seg:
            break
        energy = sum(v * v for v in seg) / len(seg)
        env.append(energy**0.5)
    return env


def speech_regions(
    samples: array,
    sr: int,
    *,
    frame_s: float = FRAME_MS / 1000.0,
    hop_s: float = HOP_MS / 1000.0,
) -> list[dict[str, float]]:
    """Regions sonores (start, end, rms) en secondes, d'apres l'enveloppe RMS."""
    env = rms_envelope(samples, sr, frame_s=frame_s, hop_s=hop_s)
    if not env:
        return []
    peak = max(env)
    if peak <= 0:
        return []
    threshold = max(peak * VOICE_REL_THRESHOLD, VOICE_MIN_RMS)
    regions: list[dict[str, float]] = []
    start_idx: int | None = None
    peak_in_region = 0.0
    sum_sq = 0.0
    count = 0
    for i, value in enumerate(env + [0.0]):
        voiced = value >= threshold
        if voiced:
            if start_idx is None:
                start_idx = i
                peak_in_region = 0.0
                sum_sq = 0.0
                count = 0
            peak_in_region = max(peak_in_region, value)
            sum_sq += value * value
            count += 1
        elif start_idx is not None:
            start = start_idx * hop_s
            end = i * hop_s + frame_s
            duration = end - start
            if duration >= MIN_REGION_S and count > 0:
                regions.append(
                    {
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "rms": round((sum_sq / count) ** 0.5, 2),
                        "peak": round(peak_in_region, 2),
                    }
                )
            start_idx = None
    # Fusionne les regions separees par un silence < EDGE_SILENCE_S (meme bloc vocal).
    merged: list[dict[str, float]] = []
    for reg in regions:
        if merged and reg["start"] - merged[-1]["end"] < EDGE_SILENCE_S:
            prev = merged[-1]
            prev_d = prev["end"] - prev["start"]
            reg_d = reg["end"] - reg["start"]
            total = max(1e-6, prev_d + reg_d)
            prev["end"] = reg["end"]
            prev["rms"] = round((prev["rms"] * prev_d + reg["rms"] * reg_d) / total, 2)
            prev["peak"] = max(prev["peak"], reg["peak"])
        else:
            merged.append(dict(reg))
    return merged


def analyze_artifacts(samples: array, sr: int, *, syllables: int | None = None) -> dict[str, Any]:
    """Analyse une prise : flags d'artefacts, bornes de rognage eventuel, duree."""
    duration = round(len(samples) / sr, 3) if sr > 0 and len(samples) else 0.0
    result: dict[str, Any] = {
        "duration_s": duration,
        "flags": [],
        "trim": None,
        "speech_regions": 0,
    }
    if duration <= 0:
        return result
    regions = speech_regions(samples, sr)
    result["speech_regions"] = len(regions)
    flags: list[dict[str, Any]] = []
    trim: dict[str, Any] | None = None
    if len(regions) >= 2:
        blocks = regions
        main_idx = max(range(len(blocks)), key=lambda i: blocks[i]["end"] - blocks[i]["start"])
        main = blocks[main_idx]
        main_dur = main["end"] - main["start"]
        main_rms = max(1.0, float(main["rms"]))
        for idx in sorted({0, main_idx - 1}):
            if idx >= 0 and idx < main_idx:
                edge = blocks[idx]
                gap = round(main["start"] - edge["end"], 3)
                if gap < EDGE_SILENCE_S:
                    continue
                edge_dur = edge["end"] - edge["start"]
                safe = (
                    edge_dur <= EDGE_MAX_TRIM_S
                    and float(edge["rms"]) <= main_rms * TRIM_MAX_REL_RMS
                    and main_dur >= 0.5
                )
                flags.append(
                    {
                        "type": "edge_burst",
                        "side": "lead",
                        "start": edge["start"],
                        "end": edge["end"],
                        "duration": round(edge_dur, 3),
                        "gap_s": gap,
                        "trimmed": safe,
                    }
                )
                if safe and trim is None:
                    trim = {
                        "side": "lead",
                        "start": max(0.0, round(main["start"] - TRIM_LEAD_S, 3)),
                        "end": duration,
                        "removed_s": round(max(0.0, main["start"] - TRIM_LEAD_S), 3),
                    }
        for idx in sorted({len(blocks) - 1, main_idx + 1}):
            if main_idx < idx < len(blocks):
                edge = blocks[idx]
                gap = round(edge["start"] - main["end"], 3)
                if gap < EDGE_SILENCE_S:
                    continue
                edge_dur = edge["end"] - edge["start"]
                safe = (
                    edge_dur <= EDGE_MAX_TRIM_S
                    and float(edge["rms"]) <= main_rms * TRIM_MAX_REL_RMS
                    and main_dur >= 0.5
                )
                flags.append(
                    {
                        "type": "edge_burst",
                        "side": "tail",
                        "start": edge["start"],
                        "end": edge["end"],
                        "duration": round(edge_dur, 3),
                        "gap_s": gap,
                        "trimmed": safe,
                    }
                )
                if safe and trim is None:
                    trim = {
                        "side": "tail",
                        "start": 0.0,
                        "end": min(duration, round(main["end"] + TRIM_TAIL_S, 3)),
                        "removed_s": round(max(0.0, duration - (main["end"] + TRIM_TAIL_S)), 3),
                    }
    if syllables and syllables > 0 and duration / syllables > MAX_SEC_PER_SYLLABLE:
        flags.append(
            {
                "type": "duration_anomaly",
                "duration_s": duration,
                "syllables": int(syllables),
                "sec_per_syllable": round(duration / syllables, 3),
                "threshold_s_per_syllable": MAX_SEC_PER_SYLLABLE,
                "trimmed": False,
            }
        )
    result["flags"] = flags
    result["trim"] = trim
    return result


def trim_edge_bursts(samples: array, sr: int, analysis: dict[str, Any]) -> array:
    """Rogne le burst isole sur si l'analyse l'a juge sur ; sinon retourne la prise inchangee."""
    trim = analysis.get("trim") if isinstance(analysis, dict) else None
    if not isinstance(trim, dict) or sr <= 0:
        return samples
    i0 = max(0, int(round(float(trim.get("start", 0.0)) * sr)))
    i1 = min(len(samples), int(round(float(trim.get("end", len(samples) / sr)) * sr)))
    if i1 - i0 < int(0.1 * sr):
        return samples
    return samples[i0:i1]
