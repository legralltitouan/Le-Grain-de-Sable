#!/usr/bin/env python3
"""Voix hors-ligne Qwen3-TTS via speech.cpp (voix validees au showroom : ryan, vivian).

Usage :
  gds voice --lines voice/lines.json --out voice \
  (ou python3 -m grain_de_sable.voice.tts --lines voice/lines.json --out voice)
      [--voice ryan] [--model qwen3-tts-1.7b] [--language fr] [--instruct "..."] \
      [--speed 1.10] [--gap 0.28] [--concat voice/narration.wav] \
      [--seed 42] [--threads 4] [--force]

lines.json : [{"id": "l01", "text": "...", "say": "texte prononce (optionnel)",
               "asr": "forme attendue ASR (optionnel)",
               "voice": "ryan", "delivery": "doc_dynamique", "speed": 1.12,
               "pause_before": 0.0, "pause_after": 0.4, "instruct": "...", "seed": 7}]

- `voice` : ryan (narrateur) et vivian (femme, dialogue/citation seulement) ; seules ces voix
  validees au showroom sont acceptees (liste blanche `ALLOWED_BY_VOICE`, deliveries.py).
- `delivery` : preset valide de la voix (liste blanche : ryan = doc_dynamique, hook_choc,
  conteur_captivant, tension_propre, curieux, sceptique, cri_bref ; vivian = hook_choc,
  doc_dynamique). Ajoute sa direction de jeu anglaise exacte a l'instruction de base et donne une
  vitesse par defaut de 1.10 a 1.15 (aucun multiplicateur < 1.05). Les presets bannis (`grave`,
  `murmure`, `peur`, `urgence`, `suspense`, `triste`, anciens tons, presets showroom non retenus)
  sont refuses avant toute synthese.
- `speed` : vitesse demandee (atempo ffmpeg, hauteur conservee ; de 1.05 a 1.25). Surcharge la
  vitesse du preset ; `--speed` (defaut 1.10 = `SPEED_DEFAULT`) conserve la vitesse exacte des
  presets et l'echelle proportionnellement si on le change.
- Debit : par defaut `--rate 0` = pas de calage force ; le modele garde son rythme naturel et les
  pauses des virgules et des points (style des echantillons de voix valides au showroom).
  Mettre `--rate 4.8` (ou autre) pour ramener les lignes vers ce debit en accelerant seulement
  (jamais ralenti).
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
  virgules et des points). Une prise dont la transcription ASR finit par un rire ou bruit parasite
  (`ha ha`, `haha`, `rire`) est ecartee. Ecrit aussi <out>/pause_report.json (trous internes par
  ligne, liste `choppy` : lignes a couper en deux).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path

from ..common.fs import sha256_file
from ..common.paths import MissingBinaryError, find_bin
from ..qc.audio_qc import count_syllables
from . import artifacts as _artifacts
from . import vad as _vad
from .deliveries import (
    DEFAULT_SPEED,
    DEFAULT_VOICE,
    DELIVERIES,
    QWEN_VOICES,
    SPEED_FAIL,
    SPEED_HARD_MAX,
    SPEED_MAX,
    SPEED_MIN,
    SPEED_WARN,
    allowed_text,
    delivery_problem,
    normalize_delivery,
    preset_speed,
    speed_problem,
    speed_warning,
)
from .speech_server import SpeechSession, asr_cli, find_speech_bin
from .text_norm_fr import prepare_french_tts_text, trailing_asr_artifact
from .text_norm_fr import similarity as text_similarity

DEFAULT_MODEL = "qwen3-tts-1.7b"
DEFAULT_TAKES = 3  # prises generees par ligne (defaut)
DEFAULT_MIN_ASR = 0.93  # similarite ASR minimale pour accepter une prise
DEFAULT_MAX_PAUSE_S = 1.5  # trou de parole interne tolere (au-dela : ligne choppy)
DEFAULT_RATE = 0.0  # 0 = pas de calage force : rythme naturel du modele et pauses des virgules
DEFAULT_LANG = "fr"
SAMPLE_RATE = 24000
DEFAULT_BASE_INSTRUCT = (
    "Speak fluent standard French with a natural French accent, clear articulation, "
    "expressive film narration. Never speak English."
)

# Voix, tons et plages de vitesse : source unique dans voice/deliveries.py (re-exportee ici).
# text_norm_fr.py : normalisation FR unifiee (tts_text / asr_expected coherents).
# speech_server.py : speech serve loopback + repli CLI transparent.
# vad.py : Silero VAD (speech vad) + repli silencedetect corrige EOF.


def find_ffmpeg() -> str:
    try:
        return find_bin("ffmpeg", "ffmpeg.exe", env_var="FFMPEG")
    except MissingBinaryError:
        sys.exit("gds voice: ffmpeg introuvable (necessaire pour changer la vitesse d'une ligne).")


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
    wav: Path,
    dur: float,
    noise_db: float = -38.0,
    min_dur: float = 0.15,
    edge_s: float = 0.12,
    speech_bin: str | None = None,
    device: str | None = None,
    threads: int | None = None,
) -> list[list[float]]:
    """Trous de parole internes : Silero VAD si dispo, sinon silencedetect (EOF gere)."""
    return _vad.detect_internal_pauses(
        Path(wav),
        dur,
        min_dur=min_dur,
        edge_s=edge_s,
        noise_db=noise_db,
        speech_bin=speech_bin,
        device=device,
        threads=threads,
    )


def line_cache_hash(
    ln: dict,
    *,
    voice: str,
    delivery: str,
    model: str,
    base_seed: int | None = None,
    speed_scale: float | None = None,
    rate: float | None = None,
    language: str | None = None,
    base_instruct: str | None = None,
    max_pause: float | None = None,
) -> str:
    """Empreinte de cache d'une ligne : texte, say, voix, ton, vitesse, seed, modele et reglages globaux.

    Inclut les arguments de ``gds voice`` qui changent le rendu : ``--seed``, ``--speed``, ``--rate``,
    ``--language``, ``--instruct`` et ``--max-pause``.
    """
    payload = {
        "text": ln.get("text"),
        "say": ln.get("say"),
        "voice": voice,
        "delivery": delivery,
        "speed": ln.get("speed"),
        "seed": ln.get("seed"),
        "model": model,
        "line_language": ln.get("language"),
        "line_instruct": ln.get("instruct"),
        "base_seed": base_seed,
        "speed_scale": speed_scale,
        "rate": rate,
        "language": language,
        "base_instruct": base_instruct,
        "max_pause": max_pause,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def asr_similarity(
    speech: str,
    model: str,
    wav: Path,
    expected: str,
    device: str | None = None,
    threads: int | None = None,
    timeout: float = 300.0,
) -> float | None:
    """Similarite Qwen3-ASR (repli CLI) ; None si l'ASR est indisponible."""
    res = asr_cli(speech, model, Path(wav), device=device, threads=threads, timeout=timeout)
    if res.get("returncode") != 0 or not str(res.get("text") or "").strip():
        return None
    sim = text_similarity(expected, str(res["text"]))
    return sim if sim > 0 else None


def requested_speed(ln: dict, delivery: str, global_speed: float) -> float:
    """Vitesse d'une ligne : `speed` explicite, sinon vitesse exacte du preset a DEFAULT_SPEED."""
    raw = ln.get("speed")
    if raw is not None:
        return float(raw)
    return preset_speed(delivery, global_speed)


def asr_take_problem(heard: str, sim: float | None, min_asr: float) -> str | None:
    """Raison d'ecarter une prise : rire/bruit parasite en fin de transcription ou ASR trop bas."""
    artifact = trailing_asr_artifact(heard)
    if artifact:
        return f"artefact en fin de phrase ({artifact!r})"
    if sim is not None and sim < min_asr:
        return f"similarite ASR {sim:.2f} < {min_asr}"
    return None


def take_score(
    *,
    pause_bad: bool,
    artifact: str | None,
    total_speed: float,
    sim: float | None,
    max_pause: float,
    artifact_flags: list[dict] | None = None,
) -> tuple[int, int, int, int, float, float, float]:
    """Note d'une prise : sans trou, sans artefact ASR/TTS, vitesse raisonnable, ASR eleve, pause faible."""
    return (
        0 if pause_bad else 1,
        0 if artifact else 1,
        0 if artifact_flags else 1,
        0 if total_speed > 1.25 else 1,
        round(sim, 4) if sim is not None else -1.0,
        -max_pause,
        -abs(total_speed - 1.0),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lines", required=True, help="lines.json")
    ap.add_argument("--out", required=True, help="dossier de sortie des WAV")
    ap.add_argument(
        "--voice",
        default=os.environ.get("TTS_VOICE") or DEFAULT_VOICE,
        help="voix par defaut : ryan|vivian (voix validees au showroom ; defaut ryan)",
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
        default=float(os.environ.get("TTS_SPEED", str(DEFAULT_SPEED))),
        help=f"vitesse globale ({SPEED_MIN}-{SPEED_MAX} ; defaut {DEFAULT_SPEED} = vitesses exactes des presets validees au showroom)",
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
        default=float(SPEED_HARD_MAX),
        help=f"vitesse totale maximale (defaut {SPEED_HARD_MAX} ; refus au-dela de {SPEED_FAIL})",
    )
    ap.add_argument(
        "--min-speed",
        type=float,
        default=SPEED_MIN,
        help=f"vitesse totale minimale (defaut {SPEED_MIN} : aucun preset ni ligne sous {SPEED_MIN})",
    )
    ap.add_argument(
        "--asr-timeout",
        type=float,
        default=float(os.environ.get("SPEECH_ASR_TIMEOUT", "300")),
        help="timeout d'une transcription ASR en secondes (defaut 300)",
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
        default=int(os.environ.get("TTS_TAKES", str(DEFAULT_TAKES))),
        help="prises par ligne (defaut 3) : garde la mieux notee par ASR et sans trou de parole",
    )
    ap.add_argument(
        "--min-asr",
        type=float,
        default=float(os.environ.get("TTS_MIN_ASR", str(DEFAULT_MIN_ASR))),
        help="similarite ASR minimale pour accepter une prise (defaut 0.93)",
    )
    ap.add_argument(
        "--max-pause",
        type=float,
        default=float(os.environ.get("TTS_MAX_PAUSE", str(DEFAULT_MAX_PAUSE_S))),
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
        sys.exit(f"gds voice: voix '{args.voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
    if not SPEED_MIN <= args.speed <= SPEED_MAX:
        sys.exit(f"gds voice: --speed doit etre entre {SPEED_MIN} et {SPEED_MAX}")
    if args.max_speed > SPEED_FAIL:
        print(
            f"gds voice: --max-speed {args.max_speed} trop eleve (risque de voix robotique), plafonne a {SPEED_FAIL}",
            flush=True,
        )
        args.max_speed = SPEED_FAIL
    if args.max_speed < args.min_speed:
        sys.exit("gds voice: --max-speed doit etre >= --min-speed")
    if args.takes < 1:
        sys.exit("gds voice: --takes doit etre >= 1")
    if not 0.0 < args.max_pause <= 2.0:
        sys.exit("gds voice: --max-pause doit etre entre 0 et 2 s")

    lines_path = Path(args.lines)
    lines = json.loads(lines_path.read_text(encoding="utf-8"))
    if not isinstance(lines, list) or not lines:
        sys.exit("gds voice: lines.json doit etre une liste non vide")
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict) or "id" not in ln or ("text" not in ln and "say" not in ln):
            sys.exit(f"gds voice: ligne {i} invalide (id + text requis)")

    # ids uniques : un doublon ecraserait un WAV et fausserait les rapports (ASR, pauses)
    seen_ids: set[str] = set()
    duplicate_ids: list[str] = []
    for ln in lines:
        lid = str(ln["id"])
        if lid in seen_ids:
            if lid not in duplicate_ids:
                duplicate_ids.append(lid)
        else:
            seen_ids.add(lid)
    if duplicate_ids:
        sys.exit(f"gds voice: ids en double dans lines.json : {', '.join(duplicate_ids)}")
    lines_sha256 = sha256_file(lines_path)

    # modes retires ou interdits avec la voix : refus avant toute synthese
    for ln in lines:
        problem = delivery_problem(ln.get("voice") or voice_default, ln.get("delivery"))
        if problem:
            sys.exit(f"gds voice: ligne {ln.get('id')} : {problem}")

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

    prev_entries: dict[str, dict] = {}
    prev_report_path = out / "tts_report.json"
    if prev_report_path.is_file() and not args.force:
        try:
            prev_data = json.loads(prev_report_path.read_text(encoding="utf-8"))
            raw_lines = prev_data.get("lines") if isinstance(prev_data, dict) else None
            for entry in raw_lines if isinstance(raw_lines, list) else []:
                if isinstance(entry, dict) and entry.get("id"):
                    prev_entries[str(entry["id"])] = entry
        except Exception:  # noqa: BLE001
            prev_entries = {}

    t0 = time.time()
    total_audio = 0.0
    used_voices: set[str] = set()
    used_speeds: dict[str, float] = {}
    syl_counts: dict[str, int] = {}
    pause_info: dict[str, dict] = {}
    tts_entries: dict[str, dict] = {}
    asr_fail = 0
    asr_disabled_reason = ""
    session = SpeechSession(
        speech,
        tts_model=args.model,
        asr_model=args.asr_model if args.takes > 1 else None,
        device=args.device or None,
        threads=args.threads,
    )
    with tempfile.TemporaryDirectory(prefix="gds_voice_") as td, session:
        for i, ln in enumerate(lines):
            lid = str(ln["id"])
            raw_text = str(ln.get("say") or ln.get("text"))
            line_voice = str(ln.get("voice") or voice_default).strip().lower()
            if line_voice not in QWEN_VOICES:
                sys.exit(f"gds voice: ligne {lid} : voix '{line_voice}' inconnue (connues : {', '.join(QWEN_VOICES)})")
            problem = delivery_problem(line_voice, ln.get("delivery"))
            if problem:
                sys.exit(f"gds voice: ligne {lid} : {problem}")
            delivery = normalize_delivery(ln.get("delivery"))
            preset_instruct = DELIVERIES[delivery][0]
            speed_req = requested_speed(ln, delivery, args.speed)
            if ln.get("speed") is not None:
                sp_problem = speed_problem(speed_req, explicit=True)
                if sp_problem:
                    sys.exit(f"gds voice: ligne {lid} : {sp_problem}")
                sp_warn = speed_warning(speed_req)
                if sp_warn:
                    print(f"gds voice: ligne {lid} : {sp_warn}", flush=True)
            elif speed_req < SPEED_MIN:
                speed_req = SPEED_MIN
            line_lang = str(ln.get("language") or args.language)
            line_hash = line_cache_hash(
                ln,
                voice=line_voice,
                delivery=delivery,
                model=args.model,
                base_seed=args.seed,
                speed_scale=args.speed,
                rate=args.rate,
                language=args.language,
                base_instruct=base_instruct,
                max_pause=args.max_pause,
            )
            text = prepare_french_tts_text(raw_text)
            wav_path = out / f"{lid}.wav"
            syll = count_syllables(text)
            syl_counts[lid] = syll
            prev_entry = prev_entries.get(lid)
            if (
                wav_path.is_file()
                and lid in durations
                and not args.force
                and prev_entry is not None
                and prev_entry.get("hash") == line_hash
            ):
                d_skip = float(durations[lid])
                print(f"[skip] {lid} {d_skip:.2f}s (deja genere, hash inchange)", flush=True)
                total_audio += d_skip
                used_voices.add(line_voice)
                prev_pauses = prev_entry.get("pauses")
                if isinstance(prev_pauses, list):
                    ps = [
                        [float(p[0]), float(p[1])] for p in prev_pauses if isinstance(p, (list, tuple)) and len(p) == 2
                    ]
                    mp = max((p[1] for p in ps), default=0.0)
                else:
                    ps = detect_internal_pauses(
                        wav_path,
                        d_skip,
                        speech_bin=speech,
                        device=args.device or None,
                        threads=args.threads,
                    )
                    mp = max((p[1] for p in ps), default=0.0)
                used_speeds.setdefault(lid, round(float(prev_entry.get("speed") or speed_req), 3))
                pause_info[lid] = {
                    "dur": round(d_skip, 3),
                    "max_pause_s": mp,
                    "pauses": ps,
                    "choppy": mp >= args.max_pause,
                    "asr_similarity": prev_entry.get("asr_similarity"),
                    "asr_artifact": prev_entry.get("asr_artifact"),
                    "artifact_flags": prev_entry.get("artifact_flags") or [],
                    "takes": int(prev_entry.get("takes") or 0),
                    "speed": used_speeds.get(lid),
                    "hash": line_hash,
                    "wav_sha256": sha256_file(wav_path),
                }
                tts_entries[lid] = dict(pause_info[lid])
                continue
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
                take_mode = session.synthesize(
                    text=text,
                    voice=line_voice,
                    language=line_lang,
                    instruct=instruct,
                    seed=take_seed,
                    out_wav=tmp,
                    timeout=args.asr_timeout * 2,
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
                art = _artifacts.analyze_artifacts(samples, sr, syllables=syll)
                if art.get("trim") is not None:
                    trimmed = _artifacts.trim_edge_bursts(samples, sr, art)
                    if len(trimmed) < len(samples):
                        samples = trimmed
                write_wav(cand, samples, sr)
                d_c = len(samples) / sr
                pauses = detect_internal_pauses(
                    cand,
                    d_c,
                    speech_bin=speech,
                    device=args.device or None,
                    threads=args.threads,
                )
                max_pause = max((p[1] for p in pauses), default=0.0)
                pause_bad = max_pause >= args.max_pause
                sim = None
                heard = ""
                if n_takes > 1 and not asr_disabled_reason:
                    res = session.transcribe(cand, timeout=args.asr_timeout)
                    heard = str(res.get("text") or "")
                    if res.get("returncode") == 0 and heard.strip():
                        raw_sim = text_similarity(expected_asr, heard)
                        sim = raw_sim if raw_sim > 0 else None
                        asr_fail = 0
                    else:
                        asr_fail += 1
                        err_msg = str(res.get("error") or f"code {res.get('returncode')}")
                        print(
                            f"[asr] echec transcription {lid} ({err_msg}) : note ASR absente pour cette prise",
                            flush=True,
                        )
                        if asr_fail >= 2:
                            asr_disabled_reason = f"2 echecs ASR consecutifs ({err_msg})"
                            print(
                                f"[asr] ATTENTION selection ASR desactivee pour les lignes restantes : {asr_disabled_reason}",
                                flush=True,
                            )
                artifact = trailing_asr_artifact(heard)
                artifact_flags = list(art.get("flags") or [])
                asr_bad = asr_take_problem(heard, sim, args.min_asr) is not None
                score = take_score(
                    pause_bad=pause_bad,
                    artifact=artifact,
                    total_speed=total_speed,
                    sim=sim,
                    max_pause=max_pause,
                    artifact_flags=artifact_flags,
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
                        "artifact": artifact,
                        "artifact_flags": artifact_flags,
                        "mode": take_mode,
                        "take": take + 1,
                    }
                if not pause_bad and not asr_bad and not artifact_flags and total_speed <= 1.18:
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
                "asr_artifact": best["artifact"],
                "artifact_flags": best["artifact_flags"],
                "takes": best["take"],
                "speed": total_speed,
                "hash": line_hash,
                "wav_sha256": sha256_file(wav_path),
            }
            tts_entries[lid] = dict(pause_info[lid])
            extra_txt = ""
            if best["take"] > 1:
                extra_txt += f", prises {best['take']}"
            if sim is not None:
                extra_txt += f", asr {sim:.2f}"
            if best["artifact"]:
                extra_txt += f", artefact ASR {best['artifact']!r}"
            if best["artifact_flags"]:
                kinds = ", ".join(sorted({str(f.get("type", "?")) for f in best["artifact_flags"]}))
                extra_txt += f", artefacts TTS [{kinds}]"
            extra_txt += f", trou max {max_pause:.2f}s"
            print(
                f"[ok] {lid} {d:.2f}s (voix {line_voice}, {delivery}, x{total_speed:.2f}, {syll} syl, {rate_sps:.2f} syl/s{extra_txt}) "
                f"({time.time() - t_line:.1f}s) {str(ln.get('text', ''))[:70]}",
                flush=True,
            )
            mode_label = session.tts_mode_label(str(best["mode"]))
            print(
                f"[voice] mode={mode_label} duree={time.time() - t_line:.1f}s ligne={lid} prises={best['take']}",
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

    # rapport TTS (cache par hash, prises, scores ASR) : ecrit avant les autres rapports
    ordered_tts = [{"id": str(ln["id"]), **tts_entries[str(ln["id"])]} for ln in lines if str(ln["id"]) in tts_entries]
    tts_report = {
        "model": args.model,
        "voice_default": voice_default,
        "lines_sha256": lines_sha256,
        "takes_requested": args.takes,
        "asr_selection": "disabled" if asr_disabled_reason else ("enabled" if args.takes > 1 else "off"),
        "asr_disabled_reason": asr_disabled_reason,
        "lines": ordered_tts,
    }
    (out / "tts_report.json").write_text(json.dumps(tts_report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # rapport des trous de parole (voix sacadee) + selection ASR des prises + expressivite
    ordered_pause = [{"id": str(ln["id"]), **pause_info[str(ln["id"])]} for ln in lines if str(ln["id"]) in pause_info]
    choppy_ids = [r["id"] for r in ordered_pause if r.get("choppy")]
    rushed_ids = [r["id"] for r in ordered_pause if float(r.get("speed") or 1.0) > SPEED_WARN]
    used_deliveries = sorted({normalize_delivery(ln.get("delivery")) for ln in lines})
    pause_report = {
        "threshold_s": args.max_pause,
        "max_speed": args.max_speed,
        "lines_sha256": lines_sha256,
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
            f"[voix] ATTENTION lignes trop accelerees (> x{SPEED_WARN}) : {', '.join(rushed_ids)} — "
            f"raccourcis ces phrases (ou change delivery/seed), ne force pas speed",
            flush=True,
        )
    if len(used_deliveries) < 3 and len(lines) >= 6:
        print(
            f"[voix] conseil : seulement {len(used_deliveries)} ton(s) utilise(s) ({', '.join(used_deliveries)}) — "
            f"varie delivery parmi les presets valides ({allowed_text()}) pour plus de vie",
            flush=True,
        )
    if choppy_ids:
        print(
            f"[voix] trous de parole >= {args.max_pause:.2f}s sur : {', '.join(choppy_ids)} — coupe ces lignes en deux "
            f"lignes plus courtes et relance gds voice --force",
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
                        round(requested_speed(ln, normalize_delivery(ln.get("delivery")), args.speed), 3),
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
