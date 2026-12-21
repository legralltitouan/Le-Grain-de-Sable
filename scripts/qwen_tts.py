#!/usr/bin/env python3
"""Voix hors-ligne : Piper (voix francaises natives, defaut) ou Qwen3-TTS via speech.cpp.

Usage :
  python3 scripts/qwen_tts.py --lines voice/lines.json --out voice \
      [--engine piper|qwen] [--voice tom|pierre|jessica|siwis|ryan|...] [--length-scale 0.97] \
      [--piper-dir DIR] [--model qwen3-tts-1.7b] [--language fr] [--instruct "..."] \
      [--seed 42] [--threads 4] [--gap 0.30] [--concat voice/narration.wav]

lines.json : [{"id": "l01", "text": "...", "say": "texte prononce (optionnel)",
              "voice": "pierre", "length_scale": 1.1, "seed": 7, "instruct": "..."}]

- engine=piper : voix francaises natives (rhasspy/piper-voices, fr_FR) : `tom` (homme),
  `pierre` (homme, upmc), `jessica` (femme, upmc), `siwis` (femme). `voice` et `length_scale`
  (>1 = plus lent, <1 = plus rapide) sont surchargeables ligne par ligne.
- engine=qwen : Qwen3-TTS via speech.cpp (voix anglais/chinois/japonais/coreen ; instruct + seed
  par ligne). Le binaire `speech` est cherche dans --speech-bin, $SPEECH_BIN, le PATH, ~/.local/bin/speech.

Sortie : <out>/<id>.wav (mono 16-bit, silences de debut/fin coupes), <out>/dur.json
(compatible avec l'ecosysteme Lemo-Opuscar), et la piste concatenee avec --concat.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path

DEFAULT_MODEL = "qwen3-tts-1.7b"
DEFAULT_VOICE = "ryan"
DEFAULT_LANG = "fr"

# Voix Piper francaises natives : nom court -> (fichier modele, locuteur pour les modeles multi-locuteurs)
PIPER_VOICES: dict[str, tuple[str, str | None]] = {
    "tom": ("fr_FR-tom-medium", None),
    "pierre": ("fr_FR-upmc-medium", "pierre"),
    "jessica": ("fr_FR-upmc-medium", "jessica"),
    "siwis": ("fr_FR-siwis-medium", None),
}


def find_piper_dir(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    if os.environ.get("PIPER_VOICES_DIR"):
        return Path(os.environ["PIPER_VOICES_DIR"])
    cands = []
    if os.environ.get("LOCALAPPDATA"):
        cands.append(Path(os.environ["LOCALAPPDATA"]) / "piper" / "voices")
    cands += [Path.home() / ".cache" / "piper" / "voices", Path.home() / ".local" / "share" / "piper" / "voices"]
    for c in cands:
        if c.is_dir():
            return c
    return cands[0]


def resolve_piper_voice(voice: str, voices_dir: Path, speaker_override: str | None = None) -> tuple[Path, Path, str | None, dict]:
    """Retourne (modele .onnx, config .onnx.json, locuteur, params par defaut)."""
    spec = PIPER_VOICES.get(voice)
    if spec:
        model_name, speaker = spec
        onnx = voices_dir / f"{model_name}.onnx"
    else:
        speaker = None
        onnx = Path(voice) if voice.endswith(".onnx") else voices_dir / f"{voice}.onnx"
    cfg_path = Path(str(onnx) + ".json")
    if not onnx.is_file() or not cfg_path.is_file():
        sys.exit(
            f"qwen_tts: voix Piper '{voice}' introuvable ({onnx}).\n"
            "  Installer les voix : bash scripts/install_piper.sh\n"
            "  ou definir PIPER_VOICES_DIR=/dossier/des/voix"
        )
    conf = json.loads(cfg_path.read_text(encoding="utf-8"))
    speaker_map = conf.get("speaker_id_map") or {}
    spk = speaker_override or speaker
    if spk is not None and speaker_map:
        if str(spk) in speaker_map:
            spk = str(speaker_map[str(spk)])
        elif str(spk) not in [str(v) for v in speaker_map.values()]:
            sys.exit(f"qwen_tts: locuteur '{spk}' inconnu pour {onnx.name} (connus : {', '.join(speaker_map)})")
    elif not speaker_map:
        spk = None
    return onnx, cfg_path, spk, {"length_scale": 1.0, **(conf.get("inference") or {})}


def resample_linear(samples: array, sr_from: int, sr_to: int) -> array:
    if sr_from == sr_to or not len(samples):
        return samples
    n_out = int(round(len(samples) * sr_to / sr_from))
    out = array("h", [0] * n_out)
    step = (len(samples) - 1) / max(1, n_out - 1) if n_out > 1 else 0.0
    for i in range(n_out):
        pos = i * step
        i0 = int(pos)
        i1 = min(i0 + 1, len(samples) - 1)
        frac = pos - i0
        out[i] = int(samples[i0] + (samples[i1] - samples[i0]) * frac)
    return out


def find_speech_bin(explicit: str | None = None) -> str:
    candidates = [
        explicit,
        os.environ.get("SPEECH_BIN"),
        shutil.which("speech"),
        shutil.which("speech.exe"),
        os.path.expanduser("~/.local/bin/speech"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "speech", "speech.exe"),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    sys.exit(
        "qwen_tts: binaire `speech` introuvable.\n"
        "  Linux/macOS : bash scripts/install_speechcpp.sh\n"
        "  Windows     : telecharger speech-<version>-windows-x64-vulkan.zip (github.com/nyosegawa/speech.cpp/releases)\n"
        "  ou definir SPEECH_BIN=/chemin/vers/speech"
    )


def read_wav(path: Path) -> tuple[array, int, int]:
    with wave.open(str(path), "rb") as w:
        if w.getcomptype() != "NONE":
            raise RuntimeError("WAV compresse non supporte")
        sw, sr, nch = w.getsampwidth(), w.getframerate(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise RuntimeError(f"WAV {8*sw} bits non supporte (16 bits attendu)")
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    if nch > 1:
        mono = array("h", [0] * (len(samples) // nch))
        for i in range(len(mono)):
            mono[i] = sum(samples[i * nch:(i + 1) * nch]) // nch
        samples = mono
    return samples, sr, 2


def trim_silence(samples: array, sr: int, lead_s: float = 0.04, tail_s: float = 0.10) -> array:
    if not len(samples):
        return samples
    peak = max(abs(min(samples)), abs(max(samples)))
    if peak == 0:
        return samples
    thresh = max(40, int(peak * 0.02))
    first, last = 0, len(samples) - 1
    while first < last and abs(samples[first]) <= thresh:
        first += 1
    while last > first and abs(samples[last]) <= thresh:
        last -= 1
    lead = int(lead_s * sr)
    tail = int(tail_s * sr)
    return samples[max(0, first - lead):min(len(samples), last + tail + 1)]


def write_wav(path: Path, samples: array, sr: int) -> None:
    data = array("h", samples)
    if sys.byteorder == "big":
        data.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


def synth_line(speech: str, model: str, voice: str, lang: str, instruct: str, seed: int,
               text: str, out_tmp: Path, device: str | None, threads: int | None, retries: int = 2) -> float:
    base = [speech, "tts", model, "--voice", voice, "--language", lang, "--seed", str(seed), "-o", str(out_tmp)]
    if instruct:
        base += ["--instructions", instruct]
    if device:
        base += ["--device", device]
    if threads:
        base += ["--threads", str(threads)]
    last_err = ""
    for attempt in range(retries + 1):
        cmd = base[:]
        if attempt:
            # nouveau seed pour eviter une generation pathologique
            cmd[cmd.index("--seed") + 1] = str(seed + attempt * 7919)
        cmd += ["--", text]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode == 0 and out_tmp.is_file() and out_tmp.stat().st_size > 1000:
            return 0.0
        last_err = (p.stderr or p.stdout or "").strip()[-400:]
        time.sleep(1.0)
    raise RuntimeError(f"speech a echoue (code {p.returncode}) : {last_err}")


def synth_line_piper(model_path: Path, cfg_path: Path, speaker: str | None, length_scale: float,
                     noise_scale: float | None, noise_w: float | None, text: str, out_tmp: Path) -> None:
    cmd = [sys.executable, "-m", "piper", "-m", str(model_path), "-c", str(cfg_path), "-f", str(out_tmp),
           "--length-scale", str(length_scale), "--sentence-silence", "0.06"]
    if noise_scale is not None:
        cmd += ["--noise-scale", str(noise_scale)]
    if noise_w is not None:
        cmd += ["--noise-w-scale", str(noise_w)]
    if speaker is not None:
        cmd += ["-s", str(speaker)]
    p = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 or not out_tmp.is_file() or out_tmp.stat().st_size <= 1000:
        raise RuntimeError(f"piper a echoue (code {p.returncode}) : {(p.stderr or p.stdout or '').strip()[-400:]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lines", required=True, help="lines.json")
    ap.add_argument("--out", required=True, help="dossier de sortie des WAV")
    ap.add_argument("--engine", choices=["piper", "qwen"], default=os.environ.get("TTS_ENGINE", "piper"),
                    help="piper (voix francaises natives, defaut) ou qwen (Qwen3-TTS via speech.cpp)")
    ap.add_argument("--voice", default=os.environ.get("TTS_VOICE") or None,
                    help="piper : tom|pierre|jessica|siwis ; qwen : ryan|aiden|vivian|...")
    ap.add_argument("--length-scale", type=float, default=float(os.environ.get("TTS_LENGTH_SCALE", "1.0")),
                    help="piper : vitesse (>1 plus lent, <1 plus rapide)")
    ap.add_argument("--piper-dir", default="", help="dossier des voix Piper (.onnx + .onnx.json)")
    ap.add_argument("--model", default=os.environ.get("QWEN_TTS_MODEL", DEFAULT_MODEL))
    ap.add_argument("--language", default=os.environ.get("QWEN_TTS_LANG", DEFAULT_LANG))
    ap.add_argument("--instruct", default=os.environ.get("QWEN_TTS_INSTRUCT", ""))
    ap.add_argument("--seed", type=int, default=int(os.environ.get("QWEN_TTS_SEED", "42")))
    ap.add_argument("--gap", type=float, default=0.30, help="silence entre lignes pour --concat (s)")
    ap.add_argument("--concat", default="", help="ecrit aussi la piste concatenee vers ce WAV")
    ap.add_argument("--speech-bin", default="")
    ap.add_argument("--device", default=os.environ.get("SPEECH_DEVICE", ""))
    ap.add_argument("--threads", type=int, default=int(os.environ.get("SPEECH_THREADS", "0")) or None)
    ap.add_argument("--force", action="store_true", help="regenere une ligne deja presente")
    args = ap.parse_args()

    lines_path = Path(args.lines)
    lines = json.loads(lines_path.read_text(encoding="utf-8"))
    if not isinstance(lines, list) or not lines:
        sys.exit("qwen_tts: lines.json doit etre une liste non vide")
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict) or "id" not in ln or ("text" not in ln and "say" not in ln):
            sys.exit(f"qwen_tts: ligne {i} invalide (id + text requis)")

    engine = args.engine
    if not args.voice:
        args.voice = "tom" if engine == "piper" else DEFAULT_VOICE
    speech = find_speech_bin(args.speech_bin or None) if engine == "qwen" else ""
    piper_dir = find_piper_dir(args.piper_dir or None) if engine == "piper" else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    dur_path = out / "dur.json"
    durations: dict[str, float] = {}
    if dur_path.exists() and not args.force:
        try:
            durations = json.loads(dur_path.read_text(encoding="utf-8"))
        except Exception:
            durations = {}

    t0 = time.time()
    total_audio = 0.0
    sr_out = 24000
    with tempfile.TemporaryDirectory(prefix="qwen_tts_") as td:
        for i, ln in enumerate(lines):
            lid = str(ln["id"])
            text = str(ln.get("say") or ln.get("text"))
            wav_path = out / f"{lid}.wav"
            if wav_path.is_file() and lid in durations and not args.force:
                print(f"[skip] {lid} {durations[lid]:.2f}s (deja genere)")
                total_audio += float(durations[lid])
                continue
            tmp = Path(td) / f"{lid}.raw.wav"
            t_line = time.time()
            line_voice = str(ln.get("voice", args.voice))
            if engine == "piper":
                onnx, cfg_path, spk, defaults = resolve_piper_voice(line_voice, piper_dir, ln.get("speaker"))
                ls = float(ln.get("length_scale", args.length_scale))
                ns = ln.get("noise_scale", defaults.get("noise_scale"))
                nw = ln.get("noise_w", defaults.get("noise_w"))
                synth_line_piper(onnx, cfg_path, spk, ls, ns, nw, text, tmp)
            else:
                seed = int(ln.get("seed", args.seed + i))
                instruct = str(ln.get("instruct", args.instruct))
                synth_line(speech, args.model, line_voice, ln.get("language", args.language),
                           instruct, seed, text, tmp, args.device or None, args.threads)
            samples, sr, _ = read_wav(tmp)
            sr_out = sr
            samples = trim_silence(samples, sr)
            write_wav(wav_path, samples, sr)
            d = round(len(samples) / sr, 3)
            durations[lid] = d
            total_audio += d
            print(f"[ok] {lid} {d:.2f}s ({time.time() - t_line:.1f}s) {str(ln.get('text', ''))[:70]}", flush=True)
            # sauvegarde incrementale
            dur_path.write_text(json.dumps(durations, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # on garde l'ordre de lines.json dans dur.json
    ordered = {str(ln["id"]): durations[str(ln["id"])] for ln in lines if str(ln["id"]) in durations}
    dur_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if args.concat:
        gap = array("h", [0] * int(args.gap * sr_out))
        track = array("h")
        for ln in lines:
            wav_path = out / f"{fn_id(ln)}.wav"
            if not wav_path.is_file():
                continue
            samples, sr, _ = read_wav(wav_path)
            if sr != sr_out:
                samples = resample_linear(samples, sr, sr_out)
            if len(track):
                track.extend(gap)
            track.extend(samples)
        out_wav = Path(args.concat)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        write_wav(out_wav, track, sr_out)
        print(f"[concat] {out_wav} : {len(track) / sr_out:.2f}s, {len(lines)} lignes, gap {args.gap}s")

    total_speech = sum(ordered.values())
    gaps = max(0, len(ordered) - 1) * args.gap
    model_label = args.model if engine == "qwen" else f"piper/{piper_dir}"
    print(f"[done] {len(ordered)} lignes, parole {total_speech:.1f}s, avec pauses {total_speech + gaps:.1f}s, "
          f"generation {time.time() - t0:.0f}s, engine {engine}, modele {model_label}, voix {args.voice}")
    return 0


def fn_id(ln: dict) -> str:
    return str(ln["id"])


if __name__ == "__main__":
    raise SystemExit(main())
