#!/usr/bin/env python3
"""Controle du son d'un film (pendant la production ou avant publication).

Detecte deux defauts qui ont deja gache un short :
  - coupure totale du son (voix + musique + bruitages a zero, sous -50 dB) pendant 0,3 s ou plus ;
  - fin trop longue sans voix : derniere ligne de narration terminee plus de 3,8 s avant la fin.

Usage :
  python3 scripts/audio_qc.py --run-dir work/<run_id>
  python3 scripts/audio_qc.py --audio deliverable/film/out/mix.wav --events deliverable/film/events.json
Code 0 = PASS, code 1 = au moins un defaut.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

NOISE_DB = -50.0        # seuil de silence numerique (coupure totale)
MIN_GAP_S = 0.3         # duree minimale d'une coupure totale signalee
MAX_TAIL_S = 3.8        # queue maximale apres la fin de la derniere ligne de voix
TAIL_TOLERANCE_S = 0.6  # on ignore une extinction naturelle dans les derniers 0,6 s

SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
SILENCE_END_RE = re.compile(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")


def probe_duration(audio: Path) -> float:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(audio)],
        capture_output=True, text=True, timeout=120,
    )
    try:
        return float((p.stdout or "").strip())
    except ValueError:
        return 0.0


def detect_gaps(audio: Path, noise_db: float = NOISE_DB, min_dur: float = MIN_GAP_S,
                duration: float | None = None) -> list[tuple[float, float]]:
    """Intervalles ou le son est quasi nul (coupure totale), en secondes (debut, fin)."""
    duration = duration or probe_duration(audio)
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio), "-map", "0:a:0",
         "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    gaps: list[tuple[float, float]] = []
    start: float | None = None
    for line in (p.stderr or "").splitlines():
        m = SILENCE_START_RE.search(line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = SILENCE_END_RE.search(line)
        if m and start is not None:
            end = float(m.group(1))
            if not (duration and start >= duration - TAIL_TOLERANCE_S):
                gaps.append((round(start, 2), round(end, 2)))
            start = None
    return gaps


def speech_end(events_path: Path) -> float | None:
    """Fin de la derniere ligne de voix (evenements 'line' de events.json)."""
    if not events_path.is_file():
        return None
    try:
        data = json.loads(events_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    ends = []
    for e in data.get("ev", []):
        if isinstance(e, dict) and e.get("type") == "line":
            try:
                ends.append(float(e.get("end", e.get("t", 0))))
            except (TypeError, ValueError):
                pass
    return max(ends) if ends else None


def analyze(audio: Path, events: Path | None = None, duration: float | None = None) -> dict:
    audio = Path(audio)
    duration = float(duration or probe_duration(audio) or 0.0)
    gaps = detect_gaps(audio, duration=duration)
    last_end = speech_end(events) if events else None
    tail = round(duration - last_end, 2) if (last_end is not None and duration) else None
    errors: list[str] = []
    for s, e in gaps:
        errors.append(
            f"coupure totale du son de {s:.2f} s a {e:.2f} s ({e - s:.2f} s sans voix, musique ni bruitage)"
        )
    if tail is not None and tail > MAX_TAIL_S:
        errors.append(
            f"fin trop longue sans voix : derniere ligne terminee a {last_end:.2f} s, "
            f"film de {duration:.2f} s (queue de {tail:.1f} s, max {MAX_TAIL_S} s)"
        )
    return {
        "ok": not errors,
        "errors": errors,
        "info": {
            "audio": str(audio),
            "duration_s": round(duration, 3),
            "gaps": [{"start": s, "end": e, "duration": round(e - s, 2)} for s, e in gaps],
            "last_line_end_s": round(last_end, 3) if last_end is not None else None,
            "speech_tail_s": tail,
            "max_tail_s": MAX_TAIL_S,
            "noise_db": NOISE_DB,
            "min_gap_s": MIN_GAP_S,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", default="", help="dossier work/<run_id> (lit deliverable/short.mp4 et film/events.json)")
    ap.add_argument("--audio", default="", help="fichier audio ou video a analyser")
    ap.add_argument("--events", default="", help="events.json du film")
    args = ap.parse_args()

    audio: Path | None = None
    events: Path | None = None
    if args.run_dir:
        run = Path(args.run_dir)
        if not run.is_absolute():
            run = (Path.cwd() / run).resolve()
        deliver = run / "deliverable"
        video = deliver / "short.mp4"
        audio = video if video.is_file() else deliver / "film" / "out" / "mix.wav"
        events = deliver / "film" / "events.json"
    if args.audio:
        audio = Path(args.audio)
    if args.events:
        events = Path(args.events)
    if audio is None or not audio.is_file():
        sys.exit("audio_qc: aucun fichier audio a analyser (--run-dir ou --audio).")

    res = analyze(audio, events)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res["ok"]:
        print("AUDIO_QC: PASS")
        return 0
    print(f"AUDIO_QC: FAIL ({len(res['errors'])} defaut(s))", file=sys.stderr)
    for e in res["errors"]:
        print(f"  - {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
