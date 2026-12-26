#!/usr/bin/env python3
"""Controle du son d'un film (pendant la production ou avant publication).

Detecte les defauts qui ont deja gache des shorts :
  - coupure totale du son (voix + musique + bruitages a zero, sous -50 dB) pendant 0,3 s ou plus ;
  - fin trop longue sans voix : derniere ligne de narration terminee plus de 3,8 s avant la fin ;
  - pauses trop fortes : musique/bruitages presque aussi forts que la voix entre deux lignes
    (la musique doit rester au moins 5,5 dB sous le niveau moyen de la voix dans les pauses) ;
  - bruitages de transition repetes, identiques ou trop forts (run 8 : la meme raclette + whoosh sur
    les 14 transitions du film, RMS au niveau de la voix) : au plus 1 transition sur 3 porte un bruit,
    jamais deux transitions voisines avec le meme type, RMS <= musique des pauses + 3 dB et
    pic <= pic de la voix - 6 dB (lit `shot` dans events.json et `foley_events` dans mix_report.json).

Fournit aussi count_syllables() (estimation du nombre de syllabes d'un texte francais) et le
controle du debit de parole voice_pace() utilise par validate_deliverable.py.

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
from typing import Any

from ..common.subprocess_utils import probe_duration
from ..common.text import strip_accents

NOISE_DB = -50.0  # seuil de silence numerique (coupure totale)
MIN_GAP_S = 0.3  # duree minimale d'une coupure totale signalee
MAX_TAIL_S = 3.8  # queue maximale apres la fin de la derniere ligne de voix
TAIL_TOLERANCE_S = 0.6  # on ignore une extinction naturelle dans les derniers 0,6 s
MIN_GAP_DROP_DB = 5.5  # niveau des pauses au moins 5,5 dB sous le niveau moyen de la voix
MIN_PAUSE_S = 0.35  # on ne mesure que les pauses d'au moins 0,35 s

# Debit de parole (syllabes par seconde) : voix naturelle et expressive (echantillons valides) :
# narration ~4,2-5,0, tons poses (suspense, murmure, doux) ~2,8-4,2, pauses des virgules comprises.
VOICE_MIN_MEDIAN_SPS = 3.0  # debit median minimal accepte
VOICE_MIN_LINE_SPS = 1.6  # aucune ligne sous ce debit
VOICE_MAX_LINE_SPS = 6.4  # au-dela : trop rapide
VOICE_MAX_LINE_S = 6.0  # aucune ligne de plus de 6,0 s

# Bruitages de transition (run 8 : la meme raclette + whoosh sur les 14 transitions du film, RMS au
# niveau de la voix et +8 dB au-dessus de la musique des pauses). Regles du brief 2.3 / 4.4.
TRANSITION_SHOT_TOL_S = 0.15  # un foley a +/- 0,15 s du debut d'un plan = bruit de transition
TRANSITION_MAX_RATIO = 3  # au plus 1 transition sur 3 porte un bruit
TRANSITION_MAX_RMS_OVER_GAP_DB = 3.0  # RMS du bruit <= musique des pauses + 3 dB
TRANSITION_MAX_PEAK_OVER_VOICE_DB = -6.0  # pic du bruit <= pic de la voix - 6 dB

SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
SILENCE_END_RE = re.compile(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")
MEAN_VOL_RE = re.compile(r"mean_volume:\s*(-?[\d.]+)\s*dB")

_VOWELS = set("aeiouy")


def count_syllables(text: str) -> int:
    """Estimation du nombre de syllabes prononcees d'un texte francais.

    Compte les groupes de voyelles apres avoir neutralise le 'u' de 'qu', le 'e' muet final,
    les '-es' et '-ent' muets. Suffisant pour mesurer un debit de parole (syllabes/s).
    """
    t = strip_accents(str(text or "").lower()).replace("qu", "k")
    total = 0
    for w in re.findall(r"[a-z]+", t):
        if len(w) > 4 and w.endswith("ent") and w[-4] not in _VOWELS:
            w = w[:-3]
        elif len(w) > 3 and w.endswith("es") and w[-3] not in _VOWELS:
            w = w[:-2]
        elif len(w) > 2 and w.endswith("e") and w[-2] not in _VOWELS:
            w = w[:-1]
        count = 0
        prev = False
        for ch in w:
            v = ch in _VOWELS
            if v and not prev:
                count += 1
            prev = v
        total += max(count, 1 if w else 0)
    return total


def detect_gaps(
    audio: Path, noise_db: float = NOISE_DB, min_dur: float = MIN_GAP_S, duration: float | None = None
) -> list[tuple[float, float]]:
    """Intervalles ou le son est quasi nul (coupure totale), en secondes (debut, fin)."""
    duration = duration or probe_duration(audio)
    p = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(audio),
            "-map",
            "0:a:0",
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
        timeout=600,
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


def line_events(events_path: Path | None) -> list[dict]:
    """Evenements 'line' de events.json tries par debut, avec start/end numeriques."""
    if not events_path or not Path(events_path).is_file():
        return []
    try:
        data = json.loads(Path(events_path).read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[dict] = []
    for e in data.get("ev", []):
        if isinstance(e, dict) and e.get("type") == "line":
            try:
                raw_start = e.get("start", e.get("t", 0))
                if raw_start is None:
                    continue
                start = float(raw_start)
                raw_end = e.get("end", start)
                if raw_end is None:
                    continue
                end = float(raw_end)
            except (TypeError, ValueError):
                continue
            out.append({"id": str(e.get("id", "")), "start": start, "end": max(start, end)})
    out.sort(key=lambda e: e["start"])
    return out


def speech_end(events_path: Path) -> float | None:
    """Fin de la derniere ligne de voix (evenements 'line' de events.json)."""
    lines = line_events(events_path)
    return max((line["end"] for line in lines), default=None)


def shot_starts(events_path: Path | None) -> list[float]:
    """Debuts des plans apres le premier (evenements 'shot' de n >= 2, t > 0), tries."""
    if not events_path or not Path(events_path).is_file():
        return []
    try:
        data = json.loads(Path(events_path).read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[float] = []
    for e in data.get("ev", []):
        if not isinstance(e, dict) or e.get("type") != "shot":
            continue
        try:
            t = float(e.get("t", 0))
            n_raw = e.get("n")
            n = int(n_raw) if n_raw is not None else None
        except (TypeError, ValueError):
            continue
        if t > 0.1 and (n is None or n >= 2):
            out.append(t)
    return sorted(out)


def transition_sfx_check(events: Path | None, mix_report) -> tuple[list[str], dict]:
    """Controle les bruitages de transition (events.json + film/out/mix_report.json).

    Regles : au plus 1 transition sur 3 porte un bruit ; jamais deux transitions voisines avec le meme
    type de bruit (et pas tous identiques) ; RMS du bruit <= musique des pauses + 3 dB ; pic du bruit
    <= pic de la voix - 6 dB. `mix_report` = dict du rapport ou chemin vers mix_report.json.
    Retourne (erreurs, info).
    """
    info: dict = {"checked": False}
    errors: list[str] = []
    shots: list[float] = []
    if events is not None:
        shots = shot_starts(events)
        if not shots:
            errors.append(
                "events.json : aucun evenement 'shot' (debut/fin de chaque plan) — requis pour controler "
                "les transitions et leurs bruitages (voir 4.3)"
            )
    rep = mix_report
    if isinstance(rep, (str, Path)):
        p = Path(rep)
        if not p.is_file():
            return errors, info
        try:
            rep = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return errors, info
    if not isinstance(rep, dict):
        return errors, info
    fe = rep.get("foley_events")
    if not isinstance(fe, list) or not fe:
        errors.append(
            "mix_report.json : liste 'foley_events' manquante ou vide (un objet {t,type,dur,rms_db,peak_db} "
            "par bruitage, voir 4.4)"
        )
        return errors, info
    if not shots:
        return errors, info

    voice_db = None
    try:
        raw_voice_db = rep.get("voice_db")
        if raw_voice_db is not None:
            voice_db = float(raw_voice_db)
    except (TypeError, ValueError):
        pass
    raw_gaps = rep.get("gaps")
    gaps: dict = raw_gaps if isinstance(raw_gaps, dict) else {}
    gap_music_db = None
    try:
        if gaps.get("music_db") is not None:
            gap_music_db = float(gaps["music_db"])
        elif voice_db is not None and gaps.get("delta_vm_db") is not None:
            gap_music_db = voice_db + float(gaps["delta_vm_db"])
    except (TypeError, ValueError):
        gap_music_db = None
    if gap_music_db is None and voice_db is not None:
        gap_music_db = voice_db - 9.0
    voice_peak_db = None
    raw_peak_db = rep.get("voice_peak_db")
    if raw_peak_db is not None:
        try:
            voice_peak_db = float(raw_peak_db)
        except (TypeError, ValueError):
            voice_peak_db = None
    if voice_peak_db is None:
        errors.append("mix_report.json : 'voice_peak_db' manquant (pic de la voix en dBFS, voir 4.4)")

    parsed = []
    for i, e in enumerate(fe):
        try:
            t = float(e["t"])
            typ = str(e.get("type", "?"))
            rms = float(e["rms_db"])
            peak = float(e["peak_db"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"mix_report.json : foley_events[{i}] invalide (t, type, rms_db, peak_db requis)")
            continue
        parsed.append((t, typ, rms, peak))

    trans: dict[int, list[tuple[str, float, float]]] = {}
    for t, typ, rms, peak in parsed:
        for k, st in enumerate(shots):
            if abs(t - st) <= TRANSITION_SHOT_TOL_S:
                trans.setdefault(k, []).append((typ, rms, peak))
                break
    n = len(shots)
    max_sfx = max(1, n // TRANSITION_MAX_RATIO)
    info.update(
        {
            "checked": True,
            "transitions": n,
            "with_sfx": len(trans),
            "max_allowed": max_sfx,
            "types": [trans[k][0][0] for k in sorted(trans)],
        }
    )
    if len(trans) > max_sfx:
        errors.append(
            f"bruitages de transition trop nombreux : {len(trans)} transitions sur {n} portent un bruit "
            f"(max 1 sur {TRANSITION_MAX_RATIO} = {max_sfx}) — un changement de plan n'a pas de son par defaut (voir 2.3)"
        )
    seq = [(k, trans[k][0][0]) for k in sorted(trans)]
    types = [typ for _, typ in seq]
    if len(types) >= 2 and len(set(types)) == 1:
        errors.append(
            f"tous les bruits de transition sont identiques ('{types[0]}', {len(types)} fois) : varie la matiere, "
            "la duree, la hauteur et le panoramique (voir 2.3)"
        )
    else:
        for (k1, t1_), (k2, t2_) in zip(seq, seq[1:]):
            if k2 == k1 + 1 and t1_ == t2_:
                errors.append(
                    f"meme bruit de transition ('{t1_}') sur deux plans voisins (transitions {k1 + 2} et {k2 + 2}) : varie (voir 2.3)"
                )
    if gap_music_db is not None and voice_peak_db is not None:
        rms_cap = gap_music_db + TRANSITION_MAX_RMS_OVER_GAP_DB
        peak_cap = voice_peak_db + TRANSITION_MAX_PEAK_OVER_VOICE_DB
        too_loud = []
        for k in sorted(trans):
            for typ, rms, peak in trans[k]:
                if rms > rms_cap or peak > peak_cap:
                    too_loud.append(f"transition {k + 2} ('{typ}') RMS {rms:.1f} dBFS, pic {peak:.1f} dBFS")
        if too_loud:
            errors.append(
                f"bruitages de transition trop forts : {len(too_loud)} au-dessus des seuils "
                f"(RMS <= musique des pauses + 3 dB = {rms_cap:.1f} dBFS ; pic <= pic de la voix - 6 dB = {peak_cap:.1f} dBFS) — "
                + " ; ".join(too_loud[:3])
                + (" ..." if len(too_loud) > 3 else "")
            )
    return errors, info


def mean_volume_db(audio: Path, start: float, dur: float) -> float | None:
    """Niveau moyen (dB) d'une fenetre audio, mesure par ffmpeg volumedetect."""
    if dur <= 0.02:
        return None
    p = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-t",
            f"{dur:.3f}",
            "-i",
            str(audio),
            "-map",
            "0:a:0",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    m = MEAN_VOL_RE.search(p.stderr or "")
    return float(m.group(1)) if m else None


def gap_loudness(audio: Path, lines: list[dict]) -> dict:
    """Compare le niveau des pauses (entre deux lignes) a celui de la voix.

    Retourne {'speech_db', 'gap_db', 'gap_drop_db', 'gaps': [{start, end, db}]} ; les valeurs
    peuvent etre None si aucune pause exploitable.
    """
    speech_vals = []
    for line in lines:
        v = mean_volume_db(audio, line["start"], line["end"] - line["start"])
        if v is not None:
            speech_vals.append(v)
    if not speech_vals:
        return {"speech_db": None, "gap_db": None, "gap_drop_db": None, "gaps": []}
    speech_db = sum(speech_vals) / len(speech_vals)
    gaps = []
    for a, b in zip(lines, lines[1:]):
        if b["start"] - a["end"] < MIN_PAUSE_S:
            continue
        v = mean_volume_db(audio, a["end"], b["start"] - a["end"])
        if v is not None:
            gaps.append({"start": round(a["end"], 2), "end": round(b["start"], 2), "db": round(v, 1)})
    if not gaps:
        return {"speech_db": round(speech_db, 1), "gap_db": None, "gap_drop_db": None, "gaps": []}
    gap_db = sum(g["db"] for g in gaps) / len(gaps)
    return {
        "speech_db": round(speech_db, 1),
        "gap_db": round(gap_db, 1),
        "gap_drop_db": round(gap_db - speech_db, 1),
        "gaps": gaps,
    }


def voice_pace(lines_path: Path, timing_path: Path | None = None) -> dict[str, Any]:
    """Debit de parole (syllabes/s) de chaque ligne a partir de lines.json + narration.json/dur.json."""
    lines_path = Path(lines_path)
    if not lines_path.is_file():
        return {"available": False}
    try:
        lines = json.loads(lines_path.read_text(encoding="utf-8"))
    except Exception:
        return {"available": False}
    durs: dict[str, float] = {}
    cand = [timing_path] if timing_path else []
    cand += [lines_path.parent / "narration.json", lines_path.parent / "dur.json"]
    for p in cand:
        if not p or not Path(p).is_file():
            continue
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and isinstance(data.get("lines"), list):
            for e in data["lines"]:
                if "id" in e and "dur" in e:
                    durs[str(e["id"])] = float(e["dur"])
        elif isinstance(data, dict):
            for k, v in data.items():
                try:
                    durs[str(k)] = float(v)
                except (TypeError, ValueError):
                    pass
        if durs:
            break
    if not durs:
        return {"available": False}
    rows: list[dict[str, Any]] = []
    rates: list[float] = []
    for ln in lines:
        lid = str(ln.get("id", ""))
        if lid not in durs:
            continue
        dur = durs[lid]
        syl = count_syllables(str(ln.get("say") or ln.get("text") or ""))
        if syl <= 0 or dur <= 0:
            continue
        sps = syl / dur
        rows.append({"id": lid, "syllables": syl, "dur": round(dur, 3), "sps": round(sps, 2)})
        rates.append(sps)
    if not rates:
        return {"available": False}
    srt = sorted(rates)
    n = len(srt)
    median = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    return {
        "available": True,
        "median_sps": round(median, 2),
        "min_sps": round(min(rates), 2),
        "max_sps": round(max(rates), 2),
        "slow_lines": [r["id"] for r in rows if r["sps"] < VOICE_MIN_LINE_SPS],
        "fast_lines": [r["id"] for r in rows if r["sps"] > VOICE_MAX_LINE_SPS],
        "long_lines": [r["id"] for r in rows if r["dur"] > VOICE_MAX_LINE_S],
        "lines": rows,
    }


def analyze(
    audio: Path, events: Path | None = None, duration: float | None = None, mix_report: Path | None = None
) -> dict:
    audio = Path(audio)
    duration = float(duration or probe_duration(audio) or 0.0)
    gaps = detect_gaps(audio, duration=duration)
    lines = line_events(events)
    last_end = max((line["end"] for line in lines), default=None)
    tail = round(duration - last_end, 2) if (last_end is not None and duration) else None
    loud = gap_loudness(audio, lines)
    errors: list[str] = []
    for s, e in gaps:
        errors.append(f"coupure totale du son de {s:.2f} s a {e:.2f} s ({e - s:.2f} s sans voix, musique ni bruitage)")
    if tail is not None and tail > MAX_TAIL_S:
        errors.append(
            f"fin trop longue sans voix : derniere ligne terminee a {last_end:.2f} s, "
            f"film de {duration:.2f} s (queue de {tail:.1f} s, max {MAX_TAIL_S} s)"
        )
    if loud["gap_drop_db"] is not None and loud["gap_drop_db"] > -MIN_GAP_DROP_DB:
        errors.append(
            f"musique/trop fort dans les pauses : niveau moyen des pauses {loud['gap_db']} dB contre "
            f"{loud['speech_db']} dB pour la voix ({loud['gap_drop_db']:+.1f} dB, il faut au moins "
            f"-{MIN_GAP_DROP_DB} dB)"
        )
    info: dict = {
        "audio": str(audio),
        "duration_s": round(duration, 3),
        "gaps": [{"start": s, "end": e, "duration": round(e - s, 2)} for s, e in gaps],
        "last_line_end_s": round(last_end, 3) if last_end is not None else None,
        "speech_tail_s": tail,
        "max_tail_s": MAX_TAIL_S,
        "noise_db": NOISE_DB,
        "min_gap_s": MIN_GAP_S,
        "speech_db": loud["speech_db"],
        "gap_db": loud["gap_db"],
        "gap_drop_db": loud["gap_drop_db"],
        "gap_windows": loud["gaps"],
        "min_gap_drop_db": MIN_GAP_DROP_DB,
    }
    if mix_report is not None:
        tsfx_err, tsfx_info = transition_sfx_check(events, mix_report)
        errors.extend(tsfx_err)
        info["transition_sfx"] = tsfx_info
    return {"ok": not errors, "errors": errors, "info": info}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--run-dir", default="", help="dossier work/<run_id> (lit deliverable/short.mp4 et film/events.json)"
    )
    ap.add_argument("--audio", default="", help="fichier audio ou video a analyser")
    ap.add_argument("--events", default="", help="events.json du film")
    args = ap.parse_args()

    audio: Path | None = None
    events: Path | None = None
    mix_report: Path | None = None
    if args.run_dir:
        run = Path(args.run_dir)
        if not run.is_absolute():
            run = (Path.cwd() / run).resolve()
        deliver = run / "deliverable"
        video = deliver / "short.mp4"
        audio = video if video.is_file() else deliver / "film" / "out" / "mix.wav"
        events = deliver / "film" / "events.json"
        mix_report = deliver / "film" / "out" / "mix_report.json"
    if args.audio:
        audio = Path(args.audio)
    if args.events:
        events = Path(args.events)
    if mix_report is None and events is not None:
        cand = Path(events).resolve().parent / "out" / "mix_report.json"
        if cand.is_file():
            mix_report = cand
    if audio is None or not audio.is_file():
        sys.exit("audio_qc: aucun fichier audio a analyser (--run-dir ou --audio).")

    res = analyze(audio, events, mix_report=mix_report)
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
