#!/usr/bin/env python3
"""Voix hors-ligne Qwen3-TTS via speech.cpp (voix aiden, ryan, vivian, ...).

Usage :
  python3 scripts/qwen_tts.py --lines voice/lines.json --out voice \
      [--voice ryan] [--model qwen3-tts-1.7b] [--language fr] [--instruct "..."] \
      [--speed 1.0] [--gap 0.28] [--concat voice/narration.wav] \
      [--seed 42] [--threads 4] [--force]

lines.json : [{"id": "l01", "text": "...", "say": "texte prononce (optionnel)",
               "voice": "aiden", "delivery": "murmure", "speed": 0.95,
               "pause_before": 0.0, "pause_after": 0.4, "instruct": "...", "seed": 7}]

- `voice` : aiden, dylan, eric, ono_anna, ryan, serena, sohee, uncle_fu, vivian (defaut --voice).
  Surchargeable ligne par ligne.
- `delivery` : ton de la ligne (preset ci-dessous : narration, normal, murmure, cri, urgence, peur,
  suspense, grave, doux, triste, colere, moqueur). Ajoute sa direction de jeu a l'instruction de
  base et donne une vitesse par defaut.
- `speed` : vitesse demandee (atempo ffmpeg, hauteur conservee ; jamais < 1.0). Surcharge la vitesse
  du preset ; `--speed` multiplie celle des presets.
- Debit calibre automatiquement : chaque ligne est ramenee vers `--rate` syllabes/s (defaut 4.8) en
  accelerant seulement (jamais ralenti) ; une ligne deja dans la tolerance (~10 %) garde sa vitesse.
  `--rate 0` desactive ce calage. Evite les lignes molles generees par le modele.
- `pause_before` / `pause_after` : blancs en secondes autour de la ligne dans la piste concatenee
  (--concat) et dans <concat>.json.
- `instruct` : precision de jeu supplementaire (en anglais), ajoutee a l'instruction de base.
- `seed` : graine de generation (defaut --seed + index de la ligne).

Sortie : <out>/<id>.wav (mono 16-bit, silences de debut/fin coupes, vitesse appliquee), <out>/dur.json
(duree de chaque ligne), et avec --concat la piste <concat> + <concat>.json (debut/fin de chaque
ligne, blancs compris) pour caler la timeline et les sous-titres.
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
import unicodedata
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_qc import count_syllables  # noqa: E402

DEFAULT_MODEL = "qwen3-tts-1.7b"
DEFAULT_RATE = 4.8  # syllabes/s visees (voix de short dynamique : ~4,5-5,2)
DEFAULT_VOICE = "ryan"
DEFAULT_LANG = "fr"
SAMPLE_RATE = 24000
DEFAULT_BASE_INSTRUCT = (
    "Speak fluent standard French with a natural French accent, clear articulation, "
    "expressive film narration. Never speak English."
)

QWEN_VOICES = ("aiden", "dylan", "eric", "ono_anna", "ryan", "serena", "sohee", "uncle_fu", "vivian")

# Preset de jeu : nom -> (direction de jeu ajoutee a l'instruction de base, vitesse par defaut)
# NB : pas de mots comme "slow" dans les directions de jeu (Qwen3-TTS etire alors enormement la
# duree) ; le tempo est gere par la vitesse par defaut et par `speed` (atempo).
DELIVERIES: dict[str, tuple[str, float]] = {
    "narration": ("Natural, engaging storytelling delivery, steady, vivid and clear.", 1.0),
    "normal": ("Natural conversational delivery, clear and relaxed.", 1.0),
    "murmure": ("Whispered softly, breathy, secretive and intimate.", 1.0),
    "cri": ("Shout this line loud and alarmed, at full voice, with raw urgency.", 1.05),
    "urgence": ("Urgent and pressing, driving the words forward with tense energy.", 1.06),
    "peur": ("Frightened and breathless, the voice trembling with fear.", 1.04),
    "suspense": ("Low, hushed and tense, dark and mysterious, dramatic weight.", 1.0),
    "grave": ("Deep, grave and solemn, weighty, like delivering a verdict.", 1.0),
    "doux": ("Soft, warm and gentle, tender and intimate.", 1.0),
    "triste": ("Sad and heavy-hearted, subdued and mournful.", 1.0),
    "colere": ("Angry and forceful, sharp and intense, barely contained fury.", 1.05),
    "moqueur": ("Smug and mocking, light and teasing, with a sly smile in the voice.", 1.02),
}

DELIVERY_ALIASES = {
    "neutre": "normal", "calme": "normal", "chuchote": "murmure", "chuchoter": "murmure",
    "chuchotement": "murmure", "whisper": "murmure", "crie": "cri", "crier": "cri", "shout": "cri",
    "rapide": "urgence", "lent": "grave", "solennel": "grave", "tendre": "doux", "effroi": "peur",
    "ironique": "moqueur", "sarcastique": "moqueur",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_delivery(value: object) -> str:
    raw = strip_accents(str(value or "narration").strip().lower())
    raw = DELIVERY_ALIASES.get(raw, raw)
    if raw not in DELIVERIES:
        sys.exit(f"qwen_tts: delivery '{value}' inconnu (connus : {', '.join(DELIVERIES)})")
    return raw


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


def find_ffmpeg() -> str:
    cands: list[Path] = []
    env = os.environ.get("FFMPEG", "").strip()
    if env:
        p = Path(env)
        cands += [p / "ffmpeg.exe", p / "ffmpeg"] if p.is_dir() else [p]
    for name in ("ffmpeg", "ffmpeg.exe"):
        found = shutil.which(name)
        if found:
            cands.append(Path(found))
    for c in cands:
        if c.is_file():
            return str(c)
    sys.exit("qwen_tts: ffmpeg introuvable (necessaire pour changer la vitesse d'une ligne).")


def read_wav(path: Path) -> tuple[array, int, int]:
    with wave.open(str(path), "rb") as w:
        if w.getcomptype() != "NONE":
            raise RuntimeError("WAV compresse non supporte")
        sw, sr, nch = w.getsampwidth(), w.getframerate(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise RuntimeError(f"WAV {8 * sw} bits non supporte (16 bits attendu)")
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


def apply_speed(src: Path, dst: Path, speed: float) -> None:
    """Change la vitesse sans changer la hauteur (filtre atempo de ffmpeg)."""
    filters, rem = [], speed
    while rem < 0.5:
        filters.append("atempo=0.5")
        rem /= 0.5
    while rem > 2.0:
        filters.append("atempo=2.0")
        rem /= 2.0
    filters.append(f"atempo={rem:.4f}")
    cmd = [
        find_ffmpeg(), "-y", "-v", "error", "-i", str(src),
        "-filter:a", ",".join(filters), "-ac", "1", "-c:a", "pcm_s16le", str(dst),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 or not dst.is_file() or dst.stat().st_size <= 1000:
        raise RuntimeError(f"ffmpeg atempo a echoue : {(p.stderr or p.stdout or '').strip()[-300:]}")


def synth_line(speech: str, model: str, voice: str, lang: str, instruct: str, seed: int,
               text: str, out_tmp: Path, device: str | None, threads: int | None, retries: int = 2) -> None:
    base = [speech, "tts", model, "--voice", voice, "--language", lang, "--seed", str(seed), "-o", str(out_tmp)]
    if instruct:
        base += ["--instructions", instruct]
    if device:
        base += ["--device", device]
    if threads:
        base += ["--threads", str(threads)]
    last_err = ""
    rc = -1
    for attempt in range(retries + 1):
        cmd = base[:]
        if attempt:
            # nouveau seed pour eviter une generation pathologique
            cmd[cmd.index("--seed") + 1] = str(seed + attempt * 7919)
        cmd += ["--", text]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        rc = p.returncode
        if p.returncode == 0 and out_tmp.is_file() and out_tmp.stat().st_size > 1000:
            return
        last_err = (p.stderr or p.stdout or "").strip()[-400:]
        time.sleep(1.0)
    raise RuntimeError(f"speech a echoue (code {rc}) : {last_err}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lines", required=True, help="lines.json")
    ap.add_argument("--out", required=True, help="dossier de sortie des WAV")
    ap.add_argument("--voice", default=os.environ.get("TTS_VOICE") or DEFAULT_VOICE,
                    help="voix par defaut : aiden|ryan|vivian|... (defaut ryan)")
    ap.add_argument("--model", default=os.environ.get("QWEN_TTS_MODEL", DEFAULT_MODEL))
    ap.add_argument("--language", default=os.environ.get("QWEN_TTS_LANG", DEFAULT_LANG))
    ap.add_argument("--instruct", default=os.environ.get("QWEN_TTS_INSTRUCT", DEFAULT_BASE_INSTRUCT),
                    help="instruction de base (francais fluide) commune a toutes les lignes")
    ap.add_argument("--speed", type=float, default=float(os.environ.get("TTS_SPEED", "1.0")),
                    help="multiplicateur de vitesse des presets (>= 1.0 ; 1.0 = rythme du modele)")
    ap.add_argument("--rate", type=float, default=float(os.environ.get("TTS_RATE", str(DEFAULT_RATE))),
                    help="debit vise en syllabes/s (defaut 4.8 ; 0 = pas de calage)")
    ap.add_argument("--rate-tol", type=float, default=0.10,
                    help="tolerance autour du debit vise avant d'accelerer une ligne (defaut 0.10)")
    ap.add_argument("--max-speed", type=float, default=1.5, help="vitesse totale maximale (defaut 1.5 ; au-dela, reecrire la ligne plus courte)")
    ap.add_argument("--min-speed", type=float, default=1.0,
                    help="vitesse totale minimale (defaut 1.0 : on ne ralentit jamais une ligne)")
    ap.add_argument("--gap", type=float, default=0.28, help="silence de base entre deux lignes pour --concat (s)")
    ap.add_argument("--concat", default="", help="ecrit aussi la piste concatenee vers ce WAV (+ <concat>.json)")
    ap.add_argument("--seed", type=int, default=int(os.environ.get("QWEN_TTS_SEED", "42")))
    ap.add_argument("--speech-bin", default="")
    ap.add_argument("--device", default=os.environ.get("SPEECH_DEVICE", ""))
    ap.add_argument("--threads", type=int, default=int(os.environ.get("SPEECH_THREADS", "0")) or None)
    ap.add_argument("--force", action="store_true", help="regenere une ligne deja presente")
    args = ap.parse_args()

    voice_default = str(args.voice).strip().lower()
    if voice_default not in QWEN_VOICES:
        sys.exit(f"qwen_tts: voix '{args.voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
    if not 0.9 <= args.speed <= 2.0:
        sys.exit("qwen_tts: --speed doit etre entre 0.9 et 2.0")
    if args.max_speed < args.min_speed:
        sys.exit("qwen_tts: --max-speed doit etre >= --min-speed")

    lines_path = Path(args.lines)
    lines = json.loads(lines_path.read_text(encoding="utf-8"))
    if not isinstance(lines, list) or not lines:
        sys.exit("qwen_tts: lines.json doit etre une liste non vide")
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict) or "id" not in ln or ("text" not in ln and "say" not in ln):
            sys.exit(f"qwen_tts: ligne {i} invalide (id + text requis)")

    speech = find_speech_bin(args.speech_bin or None)
    base_instruct = str(args.instruct or DEFAULT_BASE_INSTRUCT).strip()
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
    used_voices: set[str] = set()
    used_speeds: dict[str, float] = {}
    syl_counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="qwen_tts_") as td:
        for i, ln in enumerate(lines):
            lid = str(ln["id"])
            text = str(ln.get("say") or ln.get("text"))
            wav_path = out / f"{lid}.wav"
            syll = count_syllables(text)
            syl_counts[lid] = syll
            if wav_path.is_file() and lid in durations and not args.force:
                print(f"[skip] {lid} {durations[lid]:.2f}s (deja genere)")
                total_audio += float(durations[lid])
                used_speeds.setdefault(lid, round(float(ln.get("speed", DELIVERIES[normalize_delivery(ln.get("delivery"))][1] * args.speed)), 3))
                continue
            line_voice = str(ln.get("voice") or voice_default).strip().lower()
            if line_voice not in QWEN_VOICES:
                sys.exit(f"qwen_tts: ligne {lid} : voix '{line_voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
            delivery = normalize_delivery(ln.get("delivery"))
            preset_instruct, preset_speed = DELIVERIES[delivery]
            speed_req = float(ln.get("speed", preset_speed * args.speed))
            if not 0.5 <= speed_req <= 2.0:
                sys.exit(f"qwen_tts: ligne {lid} : speed {speed_req} hors limites (0.5 a 2.0)")
            extra = str(ln.get("instruct") or "").strip()
            instruct = " ".join(x for x in (base_instruct, preset_instruct, extra) if x)
            seed = int(ln.get("seed", args.seed + i))
            tmp = Path(td) / f"{lid}.raw.wav"
            tmp_trim = Path(td) / f"{lid}.trim.wav"
            tmp_speed = Path(td) / f"{lid}.speed.wav"
            t_line = time.time()
            synth_line(speech, args.model, line_voice, str(ln.get("language") or args.language),
                       instruct, seed, text, tmp, args.device or None, args.threads)
            raw_samples, sr, _ = read_wav(tmp)
            raw_samples = trim_silence(raw_samples, sr)
            d_raw = len(raw_samples) / sr
            # calage du debit : accelere la ligne si le modele l'a etiree (jamais de ralentissement)
            total_speed = max(args.min_speed, speed_req)
            if args.rate > 0 and syll > 0 and d_raw > 0:
                target_d = syll / args.rate
                rate_req = syll / (d_raw / max(speed_req, 1e-6))
                need = d_raw / target_d
                if rate_req < args.rate * (1.0 - args.rate_tol) and need > total_speed:
                    total_speed = min(args.max_speed, need)
            total_speed = round(min(args.max_speed, max(args.min_speed, total_speed)), 3)
            src = tmp
            if abs(total_speed - 1.0) >= 0.005:
                write_wav(tmp_trim, raw_samples, sr)
                apply_speed(tmp_trim, tmp_speed, total_speed)
                src = tmp_speed
            samples, sr, _ = read_wav(src)
            samples = trim_silence(samples, sr)
            write_wav(wav_path, samples, sr)
            d = round(len(samples) / sr, 3)
            rate_sps = round(syll / d, 2) if syll and d > 0 else 0.0
            durations[lid] = d
            used_speeds[lid] = total_speed
            total_audio += d
            used_voices.add(line_voice)
            print(f"[ok] {lid} {d:.2f}s (voix {line_voice}, {delivery}, x{total_speed:.2f}, {syll} syl, {rate_sps:.2f} syl/s) "
                  f"({time.time() - t_line:.1f}s) {str(ln.get('text', ''))[:70]}", flush=True)
            # sauvegarde incrementale
            dur_path.write_text(json.dumps(durations, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # on garde l'ordre de lines.json dans dur.json
    ordered = {str(ln["id"]): durations[str(ln["id"])] for ln in lines if str(ln["id"]) in durations}
    dur_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if args.concat:
        gap = max(0.0, float(args.gap))
        track = array("h")
        entries: list[dict] = []
        prev_after = 0.0

        def add_silence(seconds: float) -> None:
            n = int(round(max(0.0, seconds) * SAMPLE_RATE))
            if n > 0:
                track.extend(array("h", [0] * n))

        for ln in lines:
            wav_path = out / f"{fn_id(ln)}.wav"
            if not wav_path.is_file():
                continue
            samples, sr, _ = read_wav(wav_path)
            if sr != SAMPLE_RATE:
                samples = resample_linear(samples, sr, SAMPLE_RATE)
            pb = max(0.0, float(ln.get("pause_before", 0.0)))
            pa = max(0.0, float(ln.get("pause_after", 0.0)))
            add_silence(pb if not entries else gap + prev_after + pb)
            start = len(track) / SAMPLE_RATE
            track.extend(samples)
            end = len(track) / SAMPLE_RATE
            entries.append({
                "id": fn_id(ln),
                "start": round(start, 3),
                "end": round(end, 3),
                "dur": round(end - start, 3),
                "voice": str(ln.get("voice") or voice_default),
                "delivery": normalize_delivery(ln.get("delivery")),
                "speed": used_speeds.get(fn_id(ln), round(float(ln.get("speed", DELIVERIES[normalize_delivery(ln.get("delivery"))][1] * args.speed)), 3)),
                "syllables": syl_counts.get(fn_id(ln), count_syllables(str(ln.get("say") or ln.get("text") or ""))),
                "rate_sps": round(syl_counts.get(fn_id(ln), count_syllables(str(ln.get("say") or ln.get("text") or ""))) / max(0.001, end - start), 2),
                "pause_before": round(pb, 3),
                "pause_after": round(pa, 3),
            })
            prev_after = pa
        if entries:
            add_silence(prev_after)
        out_wav = Path(args.concat)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        write_wav(out_wav, track, SAMPLE_RATE)
        timing = {
            "sample_rate": SAMPLE_RATE,
            "duration_s": round(len(track) / SAMPLE_RATE, 3),
            "gap_s": gap,
            "lines": entries,
        }
        timing_path = out_wav.with_suffix(".json")
        timing_path.write_text(json.dumps(timing, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"[concat] {out_wav} : {len(track) / SAMPLE_RATE:.2f}s, {len(entries)} lignes, gap {gap}s ; "
              f"timing {timing_path}")

    total_speech = sum(ordered.values())
    sps = [syl_counts.get(lid, 0) / ordered[lid] for lid in ordered if syl_counts.get(lid) and ordered[lid] > 0]
    sps_txt = ""
    if sps:
        srt = sorted(sps)
        med = srt[len(srt) // 2] if len(srt) % 2 else (srt[len(srt) // 2 - 1] + srt[len(srt) // 2]) / 2
        sps_txt = f", debit median {med:.2f} syl/s (min {min(sps):.2f}, max {max(sps):.2f})"
    print(f"[done] {len(ordered)} lignes, parole {total_speech:.1f}s, generation {time.time() - t0:.0f}s, "
          f"modele {args.model}, voix {', '.join(sorted(used_voices)) or voice_default}{sps_txt}")
    return 0


def fn_id(ln: dict) -> str:
    return str(ln["id"])


if __name__ == "__main__":
    raise SystemExit(main())
