#!/usr/bin/env python3
"""Verification de la voix generee (Qwen3-ASR via speech.cpp ou speech serve).

Usage :
  python3 -m grain_de_sable.voice.asr_check --lines voice/lines.json --voice-dir voice \
      [--report voice/asr_report.json] [--language fr] [--model qwen3-asr-0.6b] \
      [--threshold 0.86] [--speech-bin ...] [--device auto] [--threads N] [--timeout 300]

Transcrit chaque <id>.wav et compare au texte attendu avec la normalisation francaise unifiee
(text_norm_fr : memes regles que le TTS). Respecte SPEECH_DEVICE / SPEECH_THREADS / timeout.
Chaque ligne du rapport porte le SHA-256 du WAV verifie. Code 0 si toutes les lignes passent, 1 sinon.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ..common.fs import atomic_write_text, sha256_file
from .speech_server import SpeechSession, find_speech_bin
from .text_norm_fr import similarity, trailing_asr_artifact

DEFAULT_THRESHOLD = 0.86  # similarite minimale texte attendu / transcription ASR


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lines", required=True)
    ap.add_argument("--voice-dir", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--language", default="fr")
    ap.add_argument("--model", default="qwen3-asr-0.6b")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--speech-bin", default="")
    ap.add_argument("--device", default=os.environ.get("SPEECH_DEVICE", "cpu"))
    ap.add_argument("--threads", type=int, default=int(os.environ.get("SPEECH_THREADS", "0")) or None)
    ap.add_argument("--timeout", type=float, default=float(os.environ.get("SPEECH_ASR_TIMEOUT", "300")))
    args = ap.parse_args()

    lines = json.loads(Path(args.lines).read_text(encoding="utf-8"))
    vdir = Path(args.voice_dir)
    speech = find_speech_bin(args.speech_bin or None)
    results = []
    ok_all = True

    session = SpeechSession(
        speech,
        asr_model=args.model,
        device=args.device or None,
        threads=args.threads,
        request_timeout=args.timeout,
    )
    with session:
        for ln in lines:
            lid = str(ln["id"])
            wav = vdir / f"{lid}.wav"
            expected = str(ln.get("asr") or ln.get("say") or ln.get("text") or "")
            if not wav.is_file():
                results.append({"id": lid, "ok": False, "error": "wav manquant", "expected": expected})
                ok_all = False
                continue
            res = session.transcribe(wav, timeout=args.timeout)
            heard = str(res.get("text") or "")
            rc = int(res.get("returncode", -1))
            sim = similarity(expected, heard) if rc == 0 else 0.0
            artifact = trailing_asr_artifact(heard) if rc == 0 else None
            ok = rc == 0 and sim >= args.threshold and artifact is None
            ok_all = ok_all and ok
            results.append(
                {
                    "id": lid,
                    "ok": ok,
                    "similarity": round(sim, 3),
                    "expected": expected,
                    "heard": heard,
                    "returncode": rc,
                    "artifact": artifact,
                    "wav_sha256": sha256_file(wav),
                    "source": res.get("source", ""),
                }
            )
            extra = f" rire parasite: {artifact!r}" if artifact else ""
            print(
                f"[{'ok' if ok else 'KO'}] {lid} sim={sim:.2f} ({res.get('source', '?')}) | "
                f"attendu: {expected[:60]} | entendu: {heard[:60]}{extra}",
                flush=True,
            )

    report = {
        "ok": ok_all,
        "language": args.language,
        "model": args.model,
        "threshold": args.threshold,
        "lines": results,
    }
    report_path = Path(args.report) if args.report else vdir / "asr_report.json"
    atomic_write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"VOICE CHECK: {'PASS' if ok_all else 'FAIL'} -> {report_path}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
