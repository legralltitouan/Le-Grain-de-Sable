#!/usr/bin/env python3
"""Voix hors-ligne Qwen3-TTS via speech.cpp (voix aiden, ryan, vivian, ...).

Usage :
  python3 scripts/qwen_tts.py --lines voice/lines.json --out voice \
      [--voice ryan] [--model qwen3-tts-1.7b] [--language fr] [--instruct "..."] \
      [--speed 1.0] [--gap 0.28] [--concat voice/narration.wav] \
      [--seed 42] [--threads 4] [--force]

lines.json : [{"id": "l01", "text": "...", "say": "texte prononce (optionnel)",
               "voice": "ryan", "delivery": "suspense", "speed": 0.95,
               "pause_before": 0.0, "pause_after": 0.4, "instruct": "...", "seed": 7}]

- `voice` : ryan (narrateur) et vivian (femme) ; les autres voix Qwen existent mais sont deconseillees
  en francais (aiden = accent anglais). Surchargeable ligne par ligne.
- `delivery` : ton de la ligne (presets : narration, normal, murmure, cri, peur, suspense, doux,
  triste, colere, moqueur). Ajoute sa direction de jeu a l'instruction de base et donne une vitesse
  par defaut (les tons poses ralentissent legerement : 0.95-0.96). Les modes `grave` et `urgence`
  sont retires ; `murmure` et `peur` sont interdits avec `ryan` (trop lents/robotiques, retour du
  25/12) et reserves a `vivian` — le script refuse la ligne.
- `speed` : vitesse demandee (atempo ffmpeg, hauteur conservee ; de 0.9 a 2.0). Surcharge la vitesse
  du preset ; `--speed` multiplie celle des presets.
- Debit : par defaut `--rate 0` = pas de calage force ; le modele garde son rythme naturel et les
  pauses des virgules et des points (style des echantillons de voix valides : narration, suspense,
  murmure, doux). Mettre `--rate 4.8` (ou autre) pour ramener les lignes vers ce debit en
  accelerant seulement (jamais ralenti).
- Texte : `prepare_french_tts_text` met nombres, symboles et abreviations en toutes lettres et retire
  guillemets/parentheses, mais CONSERVE virgules, points et points d'interrogation (pauses naturelles).
- `pause_before` / `pause_after` : blancs en secondes autour de la ligne dans la piste concatenee
  (--concat) et dans <concat>.json.
- `instruct` : precision de jeu supplementaire (en anglais), ajoutee a l'instruction de base.
- `seed` : graine de generation (defaut --seed + index de la ligne).

Sortie : <out>/<id>.wav (mono 16-bit, silences de debut/fin coupes, vitesse appliquee), <out>/dur.json
(duree de chaque ligne), et avec --concat la piste <concat> + <concat>.json (debut/fin de chaque
ligne, blancs compris) pour caler la timeline et les sous-titres.

- `--takes N` (defaut 3) : chaque ligne est generee en N prises au plus ; le script garde la prise
  la mieux notee par Qwen3-ASR (similarite >= `--min-asr`, defaut 0.93), la plus proche du preset et
  sans trou de parole >= `--max-pause` (defaut 1.5 s : en dessous, ce sont les pauses naturelles des
  virgules et des points). Ecrit aussi <out>/pause_report.json (trous internes par ligne, liste
  `choppy` : lignes a couper en deux).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from difflib import SequenceMatcher
from pathlib import Path

from ..common.paths import MissingBinaryError, find_bin
from ..common.text import digits_to_words, normalize_for_asr, strip_accents
from ..qc.audio_qc import count_syllables

DEFAULT_MODEL = "qwen3-tts-1.7b"
DEFAULT_RATE = 0.0  # 0 = pas de calage force : rythme naturel du modele et pauses des virgules
DEFAULT_VOICE = "ryan"
DEFAULT_LANG = "fr"
SAMPLE_RATE = 24000
DEFAULT_BASE_INSTRUCT = (
    "Speak fluent standard French with a natural French accent, clear articulation, "
    "expressive film narration. Never speak English."
)

QWEN_VOICES = ("aiden", "dylan", "eric", "ono_anna", "ryan", "serena", "sohee", "uncle_fu", "vivian")

# Preset de jeu : nom -> (direction de jeu ajoutee a l'instruction de base, vitesse par defaut)
# Ces directions sont celles des echantillons de voix valides (base 2d4abf1 + "dramatic pauses" pour
# les tons poses). Le tempo naturel vient du modele (`--rate 0`) ; les tons poses ralentissent
# legerement via atempo ; les pauses viennent des virgules et des points conserves dans le texte.
DELIVERIES: dict[str, tuple[str, float]] = {
    "narration": ("Natural, engaging storytelling delivery, steady, vivid and clear.", 1.0),
    "normal": ("Natural conversational delivery, clear and relaxed.", 1.0),
    "murmure": ("Whispered softly, breathy, secretive and intimate. Dramatic pauses between sentences.", 0.96),
    "cri": ("Shout this line loud and alarmed, at full voice, with raw urgency.", 1.04),
    "peur": ("Frightened and breathless, the voice trembling with fear, steady and continuous.", 1.04),
    "suspense": ("Low, hushed and tense, dark and mysterious, dramatic weight.", 0.96),
    "doux": ("Soft, warm and gentle, tender and intimate.", 0.96),
    "triste": ("Sad and heavy-hearted, subdued and mournful.", 0.95),
    "colere": ("Angry and forceful, sharp and intense, barely contained fury.", 1.05),
    "moqueur": ("Smug and mocking, light and teasing, with a sly smile in the voice.", 1.02),
}

# Modes retires (25/12, retour utilisateur sur le show de voix) : `grave` et `urgence` ne s'utilisent
# plus ; `murmure` et `peur` sont reserves a `vivian`. Avec `ryan`, ces tons sont juges trop lents,
# desagreables et robotiques.
RETIRED_DELIVERIES = ("grave", "urgence")
FORBIDDEN_BY_VOICE: dict[str, tuple[str, ...]] = {"ryan": ("murmure", "peur")}

DELIVERY_ALIASES = {
    "neutre": "normal",
    "calme": "normal",
    "chuchote": "murmure",
    "chuchoter": "murmure",
    "chuchotement": "murmure",
    "whisper": "murmure",
    "crie": "cri",
    "crier": "cri",
    "shout": "cri",
    "tendre": "doux",
    "effroi": "peur",
    "ironique": "moqueur",
    "sarcastique": "moqueur",
}


def prepare_french_tts_text(text: str) -> str:
    """Normalise un texte pour une prononciation francaise propre, sans casser le rythme.

    Nombres, symboles et abreviations passent en toutes lettres ; guillemets, parentheses et tirets
    sont retires ; les virgules, points et points d'interrogation sont CONSERVES : le modele y place
    des pauses naturelles (style des echantillons de voix valides).
    """
    t = str(text or "").strip()
    if not t:
        return t
    # Symboles et abreviations courantes
    replacements = [
        (r"(\d+)\s*%", r"\1 pour cent"),
        (r"(\d+)\s*€", r"\1 euros"),
        (r"(\d+)\s*\$", r"\1 dollars"),
        (r"(\d+)\s*°\s*C\b", r"\1 degrés"),
        (r"(\d+)\s*km/h\b", r"\1 kilomètres heure"),
        (r"(\d+)\s*km\b", r"\1 kilomètres"),
        (r"\bM\.\s+", "Monsieur "),
        (r"\bMme\s+", "Madame "),
        (r"\bDr\s+", "Docteur "),
        (r"\b1er\b", "premier"),
        (r"\b1ère\b", "première"),
        (r"\s*&\s*", " et "),
    ]
    for pat, rep in replacements:
        t = re.sub(pat, rep, t, flags=re.IGNORECASE)
    # Retire seulement guillemets, parentheses et tirets ; virgules, points et deux-points restent
    t = re.sub(r"[—–]+", " ", t)
    t = re.sub(r"…+", ".", t)
    t = re.sub(r"[()\[\]«»\"]", " ", t)
    # Convertit les nombres restants en toutes lettres pour eviter une lecture anglaise
    t = digits_to_words(t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r"([,.;:!?])(?=\S)", r"\1 ", t)
    t = t.strip()
    if t and t[-1] not in ".!?":
        t += "."
    return t


def normalize_delivery(value: object) -> str:
    raw = strip_accents(str(value or "narration").strip().lower())
    raw = DELIVERY_ALIASES.get(raw, raw)
    if raw not in DELIVERIES:
        sys.exit(f"qwen_tts: delivery '{value}' inconnu (connus : {', '.join(DELIVERIES)})")
    return raw


def delivery_problem(voice: object, delivery: object) -> str | None:
    """Raison du refus d'un couple voix/delivery (mode retire ou interdit avec cette voix), sinon None."""
    v = str(voice or DEFAULT_VOICE).strip().lower()
    raw = strip_accents(str(delivery or "narration").strip().lower())
    d = DELIVERY_ALIASES.get(raw, raw)
    if d in RETIRED_DELIVERIES:
        return (
            f"delivery '{delivery}' retire (juge trop lent et robotique ; jamais utilise) — "
            f"tons valides : {', '.join(DELIVERIES)}"
        )
    if d not in DELIVERIES:
        return f"delivery '{delivery}' inconnu (connus : {', '.join(DELIVERIES)})"
    if d in FORBIDDEN_BY_VOICE.get(v, ()):
        allowed = ", ".join(k for k in DELIVERIES if k not in FORBIDDEN_BY_VOICE.get(v, ()))
        return (
            f"delivery '{d}' interdit avec la voix '{v}' (juge trop lent et robotique ; reserve a vivian) — "
            f"tons de {v} : {allowed}"
        )
    return None


def find_speech_bin(explicit: str | None = None) -> str:
    fallback = [
        os.path.expanduser("~/.local/bin/speech"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "speech", "speech.exe"),
    ]
    try:
        return find_bin(
            "speech",
            "speech.exe",
            env_var="SPEECH_BIN",
            extra_candidates=[explicit] if explicit else None,
            fallback_candidates=fallback,
        )
    except MissingBinaryError:
        sys.exit(
            "qwen_tts: binaire `speech` introuvable.\n"
            "  Linux/macOS : bash scripts/install_speechcpp.sh\n"
            "  Windows     : telecharger speech-<version>-windows-x64-vulkan.zip (github.com/nyosegawa/speech.cpp/releases)\n"
            "  ou definir SPEECH_BIN=/chemin/vers/speech"
        )


def find_ffmpeg() -> str:
    try:
        return find_bin("ffmpeg", "ffmpeg.exe", env_var="FFMPEG")
    except MissingBinaryError:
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
            mono[i] = sum(samples[i * nch : (i + 1) * nch]) // nch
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
    return samples[max(0, first - lead) : min(len(samples), last + tail + 1)]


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
        find_ffmpeg(),
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-filter:a",
        ",".join(filters),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(dst),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 or not dst.is_file() or dst.stat().st_size <= 1000:
        raise RuntimeError(f"ffmpeg atempo a echoue : {(p.stderr or p.stdout or '').strip()[-300:]}")


def detect_internal_pauses(
    wav: Path, dur: float, noise_db: float = -38.0, min_dur: float = 0.15, edge_s: float = 0.12
) -> list[list[float]]:
    """Trous de parole internes d'une ligne : silences >= min_dur hors debut et fin de la ligne.

    Retourne [[debut_s, duree_s], ...] ; un trou >= 0.42 s donne une voix sacadee (phrase coupee).
    """
    p = subprocess.run(
        [
            find_ffmpeg(),
            "-hide_banner",
            "-nostats",
            "-i",
            str(wav),
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_dur}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    pauses: list[list[float]] = []
    for m in re.finditer(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)", p.stderr or ""):
        end, d = float(m.group(1)), float(m.group(2))
        start = end - d
        if d >= min_dur and start > edge_s and end < dur - edge_s:
            pauses.append([round(start, 2), round(d, 2)])
    return pauses


def asr_similarity(speech: str, model: str, wav: Path, expected: str, device: str | None = None) -> float | None:
    """Similarite Qwen3-ASR entre le texte attendu et la prise ; None si l'ASR est indisponible."""
    cmd = [speech, "asr", model, "--format", "json"]
    if device:
        cmd += ["--device", device]
    cmd.append(str(wav))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    except Exception:  # noqa: BLE001
        return None
    if p.returncode != 0:
        return None
    heard = ""
    try:
        obj = json.loads((p.stdout or "").strip().splitlines()[-1])
        heard = str(obj.get("text") or "")
    except Exception:  # noqa: BLE001
        heard = (p.stdout or "").strip()
    ne, nh = normalize_for_asr(expected), normalize_for_asr(heard)
    if not ne or not nh:
        return None
    return SequenceMatcher(None, ne, nh).ratio()


def synth_line(
    speech: str,
    model: str,
    voice: str,
    lang: str,
    instruct: str,
    seed: int,
    text: str,
    out_tmp: Path,
    device: str | None,
    threads: int | None,
    retries: int = 2,
) -> None:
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
    ap.add_argument(
        "--voice",
        default=os.environ.get("TTS_VOICE") or DEFAULT_VOICE,
        help="voix par defaut : aiden|ryan|vivian|... (defaut ryan)",
    )
    ap.add_argument("--model", default=os.environ.get("QWEN_TTS_MODEL", DEFAULT_MODEL))
    ap.add_argument("--language", default=os.environ.get("QWEN_TTS_LANG", DEFAULT_LANG))
    ap.add_argument(
        "--instruct",
        default=os.environ.get("QWEN_TTS_INSTRUCT", DEFAULT_BASE_INSTRUCT),
        help="instruction de base (francais fluide) commune a toutes les lignes",
    )
    ap.add_argument(
        "--speed",
        type=float,
        default=float(os.environ.get("TTS_SPEED", "1.0")),
        help="multiplicateur de vitesse des presets (>= 1.0 ; 1.0 = rythme du modele)",
    )
    ap.add_argument(
        "--rate",
        type=float,
        default=float(os.environ.get("TTS_RATE", str(DEFAULT_RATE))),
        help="debit vise en syllabes/s (defaut 0 = rythme naturel du modele ; >0 = calage)",
    )
    ap.add_argument(
        "--rate-tol",
        type=float,
        default=0.10,
        help="tolerance autour du debit vise avant d'accelerer une ligne (defaut 0.10)",
    )
    ap.add_argument(
        "--max-speed",
        type=float,
        default=1.28,
        help="vitesse totale maximale (defaut 1.28 ; au-dela, reecrire la ligne plus courte)",
    )
    ap.add_argument(
        "--min-speed",
        type=float,
        default=0.9,
        help="vitesse totale minimale (defaut 0.9 : les presets poses ralentissent jusqu'a 0.9)",
    )
    ap.add_argument("--gap", type=float, default=0.28, help="silence de base entre deux lignes pour --concat (s)")
    ap.add_argument("--concat", default="", help="ecrit aussi la piste concatenee vers ce WAV (+ <concat>.json)")
    ap.add_argument("--seed", type=int, default=int(os.environ.get("QWEN_TTS_SEED", "42")))
    ap.add_argument("--speech-bin", default="")
    ap.add_argument("--device", default=os.environ.get("SPEECH_DEVICE", ""))
    ap.add_argument("--threads", type=int, default=int(os.environ.get("SPEECH_THREADS", "0")) or None)
    ap.add_argument("--force", action="store_true", help="regenere une ligne deja presente")
    ap.add_argument(
        "--takes",
        type=int,
        default=int(os.environ.get("TTS_TAKES", "3")),
        help="prises par ligne (defaut 3) : garde la mieux notee par ASR et sans trou de parole",
    )
    ap.add_argument(
        "--min-asr",
        type=float,
        default=float(os.environ.get("TTS_MIN_ASR", "0.93")),
        help="similarite ASR minimale pour accepter une prise (defaut 0.93)",
    )
    ap.add_argument(
        "--max-pause",
        type=float,
        default=float(os.environ.get("TTS_MAX_PAUSE", "1.5")),
        help="trou de parole interne tolere en secondes (defaut 1.5 : pauses des virgules/points naturelles)",
    )
    ap.add_argument(
        "--asr-model",
        default=os.environ.get("ASR_MODEL", "qwen3-asr-0.6b"),
        help="modele ASR pour choisir entre les prises (defaut qwen3-asr-0.6b)",
    )
    args = ap.parse_args()

    voice_default = str(args.voice).strip().lower()
    if voice_default not in QWEN_VOICES:
        sys.exit(f"qwen_tts: voix '{args.voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
    if not 0.9 <= args.speed <= 2.0:
        sys.exit("qwen_tts: --speed doit etre entre 0.9 et 2.0")
    if args.max_speed > 1.35:
        print(
            f"qwen_tts: --max-speed {args.max_speed} trop eleve (risque de voix robotique), plafonne a 1.32", flush=True
        )
        args.max_speed = 1.32
    if args.max_speed < args.min_speed:
        sys.exit("qwen_tts: --max-speed doit etre >= --min-speed")
    if args.takes < 1:
        sys.exit("qwen_tts: --takes doit etre >= 1")
    if not 0.0 < args.max_pause <= 2.0:
        sys.exit("qwen_tts: --max-pause doit etre entre 0 et 2 s")

    lines_path = Path(args.lines)
    lines = json.loads(lines_path.read_text(encoding="utf-8"))
    if not isinstance(lines, list) or not lines:
        sys.exit("qwen_tts: lines.json doit etre une liste non vide")
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict) or "id" not in ln or ("text" not in ln and "say" not in ln):
            sys.exit(f"qwen_tts: ligne {i} invalide (id + text requis)")

    # modes retires ou interdits avec la voix : refus avant toute synthese
    for ln in lines:
        problem = delivery_problem(ln.get("voice") or voice_default, ln.get("delivery"))
        if problem:
            sys.exit(f"qwen_tts: ligne {ln.get('id')} : {problem}")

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
    pause_info: dict[str, dict] = {}
    asr_fail = 0
    with tempfile.TemporaryDirectory(prefix="qwen_tts_") as td:
        for i, ln in enumerate(lines):
            lid = str(ln["id"])
            raw_text = str(ln.get("say") or ln.get("text"))
            text = prepare_french_tts_text(raw_text)
            wav_path = out / f"{lid}.wav"
            syll = count_syllables(text)
            syl_counts[lid] = syll
            if wav_path.is_file() and lid in durations and not args.force:
                print(f"[skip] {lid} {durations[lid]:.2f}s (deja genere)")
                total_audio += float(durations[lid])
                used_speeds.setdefault(
                    lid,
                    round(
                        float(ln.get("speed", DELIVERIES[normalize_delivery(ln.get("delivery"))][1] * args.speed)), 3
                    ),
                )
                d_skip = float(durations[lid])
                ps = detect_internal_pauses(wav_path, d_skip)
                mp = max((p[1] for p in ps), default=0.0)
                pause_info[lid] = {
                    "dur": round(d_skip, 3),
                    "max_pause_s": mp,
                    "pauses": ps,
                    "choppy": mp >= args.max_pause,
                    "asr_similarity": None,
                    "takes": 0,
                    "speed": used_speeds.get(lid),
                }
                continue
            line_voice = str(ln.get("voice") or voice_default).strip().lower()
            if line_voice not in QWEN_VOICES:
                sys.exit(f"qwen_tts: ligne {lid} : voix '{line_voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
            problem = delivery_problem(line_voice, ln.get("delivery"))
            if problem:
                sys.exit(f"qwen_tts: ligne {lid} : {problem}")
            delivery = normalize_delivery(ln.get("delivery"))
            preset_instruct, preset_speed = DELIVERIES[delivery]
            speed_req = float(ln.get("speed", preset_speed * args.speed))
            if not 0.5 <= speed_req <= 2.0:
                sys.exit(f"qwen_tts: ligne {lid} : speed {speed_req} hors limites (0.5 a 2.0)")
            extra = str(ln.get("instruct") or "").strip()
            instruct = " ".join(x for x in (base_instruct, preset_instruct, extra) if x)
            seed = int(ln.get("seed", args.seed + i))
            expected_asr = str(ln.get("asr") or ln.get("say") or ln.get("text") or "")
            tmp = Path(td) / f"{lid}.raw.wav"
            tmp_trim = Path(td) / f"{lid}.trim.wav"
            tmp_speed = Path(td) / f"{lid}.speed.wav"
            cand = Path(td) / f"{lid}.cand.wav"
            t_line = time.time()
            n_takes = max(1, int(args.takes))
            best: dict | None = None
            for take in range(n_takes):
                take_seed = seed + take * 7919
                synth_line(
                    speech,
                    args.model,
                    line_voice,
                    str(ln.get("language") or args.language),
                    instruct,
                    take_seed,
                    text,
                    tmp,
                    args.device or None,
                    args.threads,
                )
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
                write_wav(cand, samples, sr)
                d_c = len(samples) / sr
                pauses = detect_internal_pauses(cand, d_c)
                max_pause = max((p[1] for p in pauses), default=0.0)
                pause_bad = max_pause >= args.max_pause
                sim = None
                if n_takes > 1 and asr_fail < 2:
                    sim = asr_similarity(speech, args.asr_model, cand, expected_asr, args.device or None)
                    asr_fail = asr_fail + 1 if sim is None else 0
                asr_bad = sim is not None and sim < args.min_asr
                score = (
                    0 if pause_bad else 1,
                    0 if total_speed > 1.25 else 1,
                    round(sim, 4) if sim is not None else -1.0,
                    -max_pause,
                    -abs(total_speed - 1.0),
                )
                if best is None or score > best["score"]:
                    best = {
                        "score": score,
                        "samples": samples,
                        "sr": sr,
                        "total_speed": total_speed,
                        "pauses": pauses,
                        "max_pause": max_pause,
                        "sim": sim,
                        "take": take + 1,
                    }
                if not pause_bad and not asr_bad and total_speed <= 1.18:
                    break
            assert best is not None
            samples, sr = best["samples"], best["sr"]
            total_speed = best["total_speed"]
            write_wav(wav_path, samples, sr)
            d = round(len(samples) / sr, 3)
            rate_sps = round(syll / d, 2) if syll and d > 0 else 0.0
            durations[lid] = d
            used_speeds[lid] = total_speed
            total_audio += d
            used_voices.add(line_voice)
            pauses, max_pause = best["pauses"], best["max_pause"]
            choppy = max_pause >= args.max_pause
            sim = best["sim"]
            pause_info[lid] = {
                "dur": d,
                "max_pause_s": max_pause,
                "pauses": pauses,
                "choppy": choppy,
                "asr_similarity": round(sim, 3) if sim is not None else None,
                "takes": best["take"],
                "speed": total_speed,
            }
            extra_txt = ""
            if best["take"] > 1:
                extra_txt += f", prises {best['take']}"
            if sim is not None:
                extra_txt += f", asr {sim:.2f}"
            extra_txt += f", trou max {max_pause:.2f}s"
            print(
                f"[ok] {lid} {d:.2f}s (voix {line_voice}, {delivery}, x{total_speed:.2f}, {syll} syl, {rate_sps:.2f} syl/s{extra_txt}) "
                f"({time.time() - t_line:.1f}s) {str(ln.get('text', ''))[:70]}",
                flush=True,
            )
            if choppy:
                print(
                    f"[trou] {lid} : pause interne de {max_pause:.2f}s ({pauses}) — coupe la ligne en deux lignes "
                    f"plus courtes puis relance avec --force",
                    flush=True,
                )
            # sauvegarde incrementale
            dur_path.write_text(json.dumps(durations, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # rapport des trous de parole (voix sacadee) + selection ASR des prises + expressivite
    ordered_pause = [{"id": str(ln["id"]), **pause_info[str(ln["id"])]} for ln in lines if str(ln["id"]) in pause_info]
    choppy_ids = [r["id"] for r in ordered_pause if r.get("choppy")]
    rushed_ids = [r["id"] for r in ordered_pause if float(r.get("speed") or 1.0) > 1.26]
    used_deliveries = sorted({normalize_delivery(ln.get("delivery")) for ln in lines})
    pause_report = {
        "threshold_s": args.max_pause,
        "max_speed": args.max_speed,
        "asr_selection_threshold": args.min_asr if args.takes > 1 else None,
        "deliveries_used": used_deliveries,
        "rushed_lines": rushed_ids,
        "lines": ordered_pause,
        "choppy_lines": choppy_ids,
    }
    (out / "pause_report.json").write_text(
        json.dumps(pause_report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    if rushed_ids:
        print(
            f"[voix] ATTENTION lignes trop accelerees (> x1.26) : {', '.join(rushed_ids)} — "
            f"raccourcis ces phrases (ou change delivery/seed), ne force pas speed",
            flush=True,
        )
    if len(used_deliveries) < 3 and len(lines) >= 6:
        print(
            f"[voix] conseil : seulement {len(used_deliveries)} ton(s) utilise(s) ({', '.join(used_deliveries)}) — "
            f"varie delivery (narration, suspense, cri, triste, colere, moqueur ; vivian : doux, murmure, peur...) pour plus de vie",
            flush=True,
        )
    if choppy_ids:
        print(
            f"[voix] trous de parole >= {args.max_pause:.2f}s sur : {', '.join(choppy_ids)} — coupe ces lignes en deux "
            f"lignes plus courtes et relance qwen_tts.py --force",
            flush=True,
        )
    else:
        print(f"[voix] aucun trou de parole >= {args.max_pause:.2f}s ; rapport {out / 'pause_report.json'}", flush=True)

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
            entries.append(
                {
                    "id": fn_id(ln),
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "dur": round(end - start, 3),
                    "voice": str(ln.get("voice") or voice_default),
                    "delivery": normalize_delivery(ln.get("delivery")),
                    "speed": used_speeds.get(
                        fn_id(ln),
                        round(
                            float(ln.get("speed", DELIVERIES[normalize_delivery(ln.get("delivery"))][1] * args.speed)),
                            3,
                        ),
                    ),
                    "syllables": syl_counts.get(fn_id(ln), count_syllables(str(ln.get("say") or ln.get("text") or ""))),
                    "rate_sps": round(
                        syl_counts.get(fn_id(ln), count_syllables(str(ln.get("say") or ln.get("text") or "")))
                        / max(0.001, end - start),
                        2,
                    ),
                    "pause_before": round(pb, 3),
                    "pause_after": round(pa, 3),
                }
            )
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
        print(
            f"[concat] {out_wav} : {len(track) / SAMPLE_RATE:.2f}s, {len(entries)} lignes, gap {gap}s ; "
            f"timing {timing_path}"
        )

    total_speech = sum(ordered.values())
    sps = [syl_counts.get(lid, 0) / ordered[lid] for lid in ordered if syl_counts.get(lid) and ordered[lid] > 0]
    sps_txt = ""
    if sps:
        srt = sorted(sps)
        med = srt[len(srt) // 2] if len(srt) % 2 else (srt[len(srt) // 2 - 1] + srt[len(srt) // 2]) / 2
        sps_txt = f", debit median {med:.2f} syl/s (min {min(sps):.2f}, max {max(sps):.2f})"
    print(
        f"[done] {len(ordered)} lignes, parole {total_speech:.1f}s, generation {time.time() - t0:.0f}s, "
        f"modele {args.model}, voix {', '.join(sorted(used_voices)) or voice_default}{sps_txt}"
    )
    return 0


def fn_id(ln: dict) -> str:
    return str(ln["id"])


if __name__ == "__main__":
    raise SystemExit(main())
