"""P2 — Controle audio anti-artefacts Qwen3-TTS (stdlib wave/struct uniquement).

Detecte sur chaque `<id>.wav` :
  - duree excessive (ou trop rapide) par rapport au nombre de syllabes francaises ;
  - pics d'energie isoles en fin de ligne apres le dernier mot (micro-rires, soupirs) ;
  - pics d'energie parasites en debut de ligne (inspiration bruyante, clic).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import unicodedata
import wave
from pathlib import Path
from typing import Any

_VOWELS = set("aeiouy")


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def count_syllables_fr(text: str) -> int:
    t = _strip_accents(text.lower()).replace("qu", "k")
    total = 0
    for w in re.findall(r"[a-z]+", t):
        if len(w) > 4 and w.endswith("ent") and w[-4] not in _VOWELS:
            w = w[:-3]
        elif len(w) > 3 and w.endswith("es") and w[-3] not in _VOWELS:
            w = w[:-2]
        elif len(w) > 2 and w.endswith("e") and w[-2] not in _VOWELS:
            w = w[:-1]
        total += max(1, len(re.findall(r"[aeiouy]+", w)))
    return total


def _rms_db(samples: list[int]) -> float:
    if not samples:
        return -91.0
    mean_sq = sum(s * s for s in samples) / len(samples)
    if mean_sq <= 0:
        return -91.0
    rms = math.sqrt(mean_sq) / 32768.0
    return max(-91.0, 20.0 * math.log10(rms))


def read_pcm16_mono(wav_path: Path) -> tuple[int, list[int]]:
    with wave.open(str(wav_path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError(f"{wav_path}: PCM 16-bit attendu (got {wf.getsampwidth() * 8}-bit)")
        sr = wf.getframerate()
        nchannels = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    raw = list(struct.unpack(f"<{len(frames) // 2}h", frames))
    if nchannels > 1:
        raw = [raw[i] for i in range(0, len(raw), nchannels)]
    return sr, raw


def analyze_wav_line(
    wav_path: Path,
    text: str,
    *,
    line_id: str | None = None,
    tail_window_s: float = 0.25,
    head_window_s: float = 0.18,
    min_sps: float = 2.6,
    max_sps: float = 6.4,
    max_dur_s: float = 6.0,
) -> dict[str, Any]:
    sr, samples = read_pcm16_mono(wav_path)
    duration_s = len(samples) / max(1, sr)
    syllables = count_syllables_fr(text)
    sps = syllables / max(0.01, duration_s)

    # Decoupe en fenetres de 50 ms pour estimer le niveau de voix actif et les pics isolés
    win = max(1, int(sr * 0.05))
    frame_dbs = [_rms_db(samples[i : i + win]) for i in range(0, len(samples), win)]
    active_dbs = [d for d in frame_dbs if d > -45.0]
    voice_mean_db = sum(active_dbs) / len(active_dbs) if active_dbs else -91.0

    # Detecte un pic d'energie isole apres un silence relatif >= 150 ms en queue (micro-rire / soupir)
    tail_frames = max(1, int(round(tail_window_s / 0.05)))
    head_frames = max(1, int(round(head_window_s / 0.05)))
    trailing_spike = False
    trailing_db = max(frame_dbs[-tail_frames:]) if frame_dbs else -91.0
    if len(frame_dbs) > tail_frames + 4:
        gap_before_tail = frame_dbs[-(tail_frames + 3) : -tail_frames]
        if gap_before_tail and max(gap_before_tail) < voice_mean_db - 18.0 and trailing_db > voice_mean_db - 12.0:
            trailing_spike = True

    leading_spike = False
    leading_db = max(frame_dbs[:head_frames]) if frame_dbs else -91.0
    if len(frame_dbs) > head_frames + 4:
        gap_after_head = frame_dbs[head_frames : head_frames + 3]
        if gap_after_head and max(gap_after_head) < voice_mean_db - 18.0 and leading_db > voice_mean_db - 12.0:
            leading_spike = True

    # Detecte un silence interne anormalement long (> 0.80 s) entre deux mots d'une meme ligne
    max_internal_silence_s = 0.0
    cur_sil = 0
    seen_voice = False
    for db in frame_dbs:
        if db > -45.0:
            if seen_voice and cur_sil > 0:
                max_internal_silence_s = max(max_internal_silence_s, cur_sil * 0.05)
            cur_sil = 0
            seen_voice = True
        elif seen_voice:
            cur_sil += 1

    issues: list[dict[str, str]] = []
    if duration_s > max_dur_s:
        issues.append({"code": "line_too_long", "severity": "high", "message": f"{duration_s:.2f}s > {max_dur_s}s"})
    if syllables >= 6 and sps < min_sps:
        issues.append(
            {
                "code": "excessive_duration_vs_syllables",
                "severity": "high",
                "message": f"{sps:.2f} syl/s ({syllables} syllabes en {duration_s:.2f}s < {min_sps})",
            }
        )
    if syllables >= 6 and sps > max_sps:
        issues.append(
            {
                "code": "too_fast_vs_syllables",
                "severity": "medium",
                "message": f"{sps:.2f} syl/s (> {max_sps})",
            }
        )
    if max_internal_silence_s > 0.80:
        issues.append(
            {
                "code": "internal_long_silence",
                "severity": "high",
                "message": f"silence interne de {max_internal_silence_s:.2f}s (> 0.80s) dans la ligne",
            }
        )
    if trailing_spike:
        issues.append(
            {
                "code": "isolated_trailing_spike",
                "severity": "high",
                "message": f"pic isole en fin de ligne ({trailing_db:.1f} dBFS vs voix {voice_mean_db:.1f} dBFS) : micro-rire/soupir possible",
            }
        )
    if leading_spike:
        issues.append(
            {
                "code": "isolated_leading_spike",
                "severity": "medium",
                "message": f"pic isole en debut de ligne ({leading_db:.1f} dBFS vs voix {voice_mean_db:.1f} dBFS) : clic/inspiration",
            }
        )

    return {
        "line_id": line_id or wav_path.stem,
        "wav": str(wav_path),
        "duration_s": round(duration_s, 3),
        "syllables": syllables,
        "sps": round(sps, 2),
        "voice_mean_db": round(voice_mean_db, 1),
        "trailing_db": round(trailing_db, 1),
        "leading_db": round(leading_db, 1),
        "max_internal_silence_s": round(max_internal_silence_s, 2),
        "ok": not any(i["severity"] == "high" for i in issues),
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lines", required=True, type=Path)
    ap.add_argument("--voice-dir", required=True, type=Path)
    ap.add_argument("--report", type=Path)
    args = ap.parse_args(argv)

    lines = json.loads(args.lines.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    for item in lines:
        lid = str(item.get("id") or "")
        wav = args.voice_dir / f"{lid}.wav"
        if not wav.is_file():
            results.append(
                {
                    "line_id": lid,
                    "ok": False,
                    "issues": [{"code": "missing_wav", "severity": "high", "message": str(wav)}],
                }
            )
            continue
        results.append(analyze_wav_line(wav, str(item.get("say") or item.get("text") or ""), line_id=lid))

    report = {"ok": all(r["ok"] for r in results), "lines": results}
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
