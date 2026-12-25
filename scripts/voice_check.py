#!/usr/bin/env python3
"""Verification de la voix generee (Qwen3-ASR via speech.cpp).

Usage :
  python3 scripts/voice_check.py --lines voice/lines.json --voice-dir voice \
      [--report voice/asr_report.json] [--language fr] [--model qwen3-asr-0.6b] \
      [--threshold 0.86] [--speech-bin ...]

Transcrit chaque <id>.wav et compare au texte attendu (normalise : minuscules, sans accents
ni ponctuation, nombres en chiffres conserves). Code 0 si toutes les lignes passent, 1 sinon.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qwen_tts import find_speech_bin  # noqa: E402


_UNITS = ["zero", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix",
          "onze", "douze", "treize", "quatorze", "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf"]
_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante", 80: "quatre-vingt"}


def _below_100(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    if n < 70:
        t, u = (n // 10) * 10, n % 10
        return _TENS[t] + (" et un" if u == 1 else (" " + _UNITS[u] if u else ""))
    if n < 80:
        return "soixante" + (" et onze" if n == 71 else " " + _below_100(n - 60))
    rest = n - 80
    if rest == 0:
        return "quatre-vingts"
    return "quatre-vingt " + _below_100(rest)


def _below_1000(n: int) -> str:
    if n < 100:
        return _below_100(n)
    h, rest = n // 100, n % 100
    head = "cent" if h == 1 else _UNITS[h] + " cent"
    if rest == 0:
        return head + ("s" if h > 1 else "")
    return head + " " + _below_100(rest)


def number_to_french(n: int) -> str:
    if n < 0:
        return "moins " + number_to_french(-n)
    if n < 1000:
        return _below_1000(n)
    if n < 1_000_000:
        thousands, rest = n // 1000, n % 1000
        head = "mille" if thousands == 1 else _below_1000(thousands) + " mille"
        return head + (" " + _below_1000(rest) if rest else "")
    return str(n)  # au-dela, on laisse les chiffres


def digits_to_words(text: str) -> str:
    def repl(m: re.Match) -> str:
        raw = m.group(0)
        if len(raw) > 1 and raw.startswith("0"):
            return " ".join(_UNITS[int(c)] for c in raw)
        return number_to_french(int(raw))
    return re.sub(r"\d{1,6}", repl, text)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    # abreviations courantes : le TTS les prononce en clair (« Mme » -> « madame »)
    text = re.sub(r"\bmme\b\.?", "madame", text)
    text = re.sub(r"\bmr\b\.?", "monsieur", text)
    text = re.sub(r"\bm\.", " monsieur ", text)
    text = re.sub(r"\bdr\b\.?", "docteur", text)
    text = digits_to_words(text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lines", required=True)
    ap.add_argument("--voice-dir", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--language", default="fr")
    ap.add_argument("--model", default="qwen3-asr-0.6b")
    ap.add_argument("--threshold", type=float, default=0.86)
    ap.add_argument("--speech-bin", default="")
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()

    lines = json.loads(Path(args.lines).read_text(encoding="utf-8"))
    vdir = Path(args.voice_dir)
    speech = find_speech_bin(args.speech_bin or None)
    results = []
    ok_all = True

    for ln in lines:
        lid = str(ln["id"])
        wav = vdir / f"{lid}.wav"
        expected = str(ln.get("asr") or ln.get("say") or ln.get("text") or "")
        if not wav.is_file():
            results.append({"id": lid, "ok": False, "error": "wav manquant", "expected": expected})
            ok_all = False
            continue
        cmd = [speech, "asr", args.model, "--format", "json"]
        if args.device:
            cmd += ["--device", args.device]
        cmd += [str(wav)]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        heard = ""
        try:
            obj = json.loads((p.stdout or "").strip().splitlines()[-1])
            heard = str(obj.get("text") or "")
        except Exception:
            heard = (p.stdout or "").strip()
        ne, nh = normalize(expected), normalize(heard)
        sim = SequenceMatcher(None, ne, nh).ratio() if (ne or nh) else 0.0
        ok = p.returncode == 0 and sim >= args.threshold
        ok_all = ok_all and ok
        results.append({"id": lid, "ok": ok, "similarity": round(sim, 3), "expected": expected,
                        "heard": heard, "returncode": p.returncode})
        print(f"[{'ok' if ok else 'KO'}] {lid} sim={sim:.2f} | attendu: {expected[:60]} | entendu: {heard[:60]}", flush=True)

    report = {"ok": ok_all, "language": args.language, "model": args.model,
              "threshold": args.threshold, "lines": results}
    report_path = Path(args.report) if args.report else vdir / "asr_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"VOICE CHECK: {'PASS' if ok_all else 'FAIL'} -> {report_path}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
