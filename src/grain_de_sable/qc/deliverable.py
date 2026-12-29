#!/usr/bin/env python3
"""Controle qualite du livrable d'un run avant publication.

Usage : gds qc --run-dir work/<run_id> [--no-registry] [--skip-conformance]
        gds qc --preflight-frames <dir>   (4 bordures 12 px des stills, avant le 1er rendu video)
        (ou python3 -m grain_de_sable.qc.deliverable --run-dir work/<run_id>)
Code 0 = PASS, code 1 = au moins un echec (liste dans la sortie et dans deliverable/validation.json).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from ..common.config import load_config
from ..common.fs import atomic_write_text, sha256_file
from ..common.paths import find_bin, repo_root
from ..common.subprocess_utils import ffprobe_json, run_cmd
from ..state import registry
from ..voice import deliveries as voice_deliveries
from ..voice import tts as voice_tts
from ..voice.deliveries import SPEED_FAIL, SPEED_WARN
from . import audio_artifacts_qc, audio_qc, geometry_qc, motion_audit, sources_qc, video_qc
from .media_context import MediaContext
from .review_sheets import frame_stats, preflight_frames

ROOT = repo_root()

HASHTAG_RE = re.compile(r"#[A-Za-z0-9_\u00C0-\u024F]+")
SMIL_ANIMATE_RE = re.compile(r"<\s*animate", re.IGNORECASE)
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

LOUDNESS_MIN = -15.5
LOUDNESS_MAX = -12.5
TRUE_PEAK_MAX_DBTP = -1.0
COLOR_SPACE_EXPECTED = "bt709"
MIN_KEYS_PASSE1 = 12
MIN_KEYS_PASSE2 = 4
MIN_KEYS_PASSE3 = 6
MIN_ROWS_PASSE1 = 12
MIN_ROWS_PASSE2 = 4
MIN_ROWS_PASSE3 = 12
MIX_MIN_DELTA_VM_DB = 11.0  # voix - musique minimum par ligne (mix_report.json)
MIX_MAX_FOLEY_BELOW_MUSIC_DB = -3.0  # foley moyen maximum sous la musique pendant les lignes
MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB = -8.0  # musique des pauses maximum sous la voix
MIN_JOURNAL_LINES = 6  # lignes minimiques dans work/<run>/JOURNAL.md
MIN_DISTINCT_DELIVERIES = 3  # tons distincts minimum quand le film a >= 6 lignes


def check_no_smil(index_path: Path) -> dict:
    """Refuse les balises SMIL <animate...> dans film/index.html (timeouts still.mjs)."""
    errors: list[str] = []
    info: dict = {"checked": False, "animates": 0}
    p = Path(index_path)
    if not p.is_file():
        return {"errors": errors, "info": info}
    try:
        html = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"errors": [f"film/index.html illisible : {exc}"], "info": info}
    info["checked"] = True
    cleaned = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), html, flags=re.DOTALL)
    hits: list[dict] = []
    for m in SMIL_ANIMATE_RE.finditer(cleaned):
        line = cleaned.count("\n", 0, m.start()) + 1
        snippet = cleaned[m.start() : m.start() + 100].split("\n", 1)[0]
        hits.append({"line": line, "snippet": snippet.strip()})
    info["animates"] = len(hits)
    if hits:
        first = hits[0]
        errors.append(
            f"film/index.html : {len(hits)} balise(s) SMIL <animate...> interdite(s) — ligne {first['line']} "
            f"({first['snippet']}) : elles bloquent still.mjs (timeout 30 s) et faussent render_budget ; "
            'filtre #boil autorise avec graine fixe seed="4" ou pilotee par window.render(t)'
        )
    return {"errors": errors, "info": info}


def parse_rate(rate: str) -> float:
    try:
        if "/" in rate:
            a, b = rate.split("/", 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(rate)
    except Exception:
        return 0.0


def measure_loudness(path: Path) -> tuple[float | None, float | None]:
    p = run_cmd(
        [
            find_bin("ffmpeg", env_var="FFMPEG"),
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        timeout=600,
    )
    text = p.stderr or ""
    lufs = None
    peak = None
    m = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", text)
    if m:
        lufs = float(m[-1])
    m = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", text)
    if m:
        peak = float(m[-1])
    return lufs, peak


def find_black_segments(path: Path, min_dur: float = 1.0) -> list[tuple[float, float]]:
    p = run_cmd(
        [
            find_bin("ffmpeg", env_var="FFMPEG"),
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-vf",
            f"blackdetect=d={min_dur}:pix_th=0.06",
            "-an",
            "-f",
            "null",
            "-",
        ],
        timeout=600,
    )
    out = []
    for m in re.finditer(
        r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?)", p.stderr or ""
    ):
        out.append((float(m.group(1)), float(m.group(3))))
    return out


def video_color_errors(stream: dict) -> list[str]:
    cs = str(stream.get("color_space") or "").lower()
    if cs == COLOR_SPACE_EXPECTED:
        return []
    return [
        f"espace colorimetrique video '{stream.get('color_space')}' != {COLOR_SPACE_EXPECTED} "
        "(color_space bt709 requis, voir mux.sh)"
    ]


def tags_length(tags: list[str]) -> int:
    return len(",".join(tags))


PASS_HEADER_RE = r"(?im)^#{1,3}[ \t]+(?:revue[ \t]+visuelle[ \t]*[—–-][ \t]*)?passe[ \t]+{n}(?!\d)\b[^\n]*$"


def _pass_header(text: str, n: int) -> re.Match[str] | None:
    """En-tete Markdown de passe strict : `## Passe 1` ou `# Revue visuelle — passe 1`."""
    return re.search(PASS_HEADER_RE.replace("{n}", str(int(n))), text)


def _pass_rows(text: str, n: int) -> int:
    """Lignes `| ... | oui |` du seul bloc ouvert par l'en-tete de la passe n."""
    m = _pass_header(text, n)
    if not m:
        return 0
    rest = text[m.end() :]
    nxt = re.search(r"(?m)^#{1,6}[ \t]+\S", rest)
    section = rest[: nxt.start()] if nxt else rest
    return len(re.findall(r"(?im)^\s*\|[^|\n]*\|\s*oui\s*\|", section))  # 'oui' ou 'OUI'


def _lines_ids(lines_path: Path) -> list[str] | None:
    try:
        data = json.loads(lines_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, list):
        return None
    return [str(ln.get("id")) for ln in data if isinstance(ln, dict) and ln.get("id") is not None]


def check_asr_report(asr_path: Path, lines_path: Path, voice_dir: Path) -> dict:
    """Valide asr_report.json : ok, ids exacts et hash WAV a jour (B8)."""
    errors: list[str] = []
    info: dict = {}
    if not asr_path.is_file():
        errors.append(
            "controle ASR de la voix manquant : film/voice/asr_report.json (lance python -m grain_de_sable.voice.asr_check, voir 4.2.3)"
        )
        return {"errors": errors, "warnings": [], "info": info}
    try:
        asr = json.loads(asr_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"errors": [f"voice/asr_report.json illisible : {exc}"], "warnings": [], "info": info}
    alines = asr.get("lines") if isinstance(asr, dict) else None
    if not isinstance(alines, list) or not alines:
        return {
            "errors": ["voice/asr_report.json : liste 'lines' manquante ou vide"],
            "warnings": [],
            "info": info,
        }
    bad_asr = [r for r in alines if not isinstance(r, dict) or not r.get("ok")]
    sims = []
    for r in alines:
        try:
            sims.append(float(r.get("similarity") or 0.0))
        except (TypeError, ValueError, AttributeError):
            pass
    info = {
        "ok": bool(asr.get("ok")),
        "lines": len(alines),
        "min_similarity": min(sims) if sims else 0.0,
        "threshold": asr.get("threshold"),
    }
    if (not asr.get("ok")) or bad_asr:
        detail = ", ".join(
            f"{r.get('id', '?')} (sim {r.get('similarity', '?')}, entendu: {str(r.get('heard', ''))[:40]!r})"
            for r in bad_asr[:6]
            if isinstance(r, dict)
        )
        errors.append(
            f"voix : controle ASR en echec sur {len(bad_asr)} ligne(s) : {detail or 'ok=false'} — regenere "
            "ces lignes (seed / say / delivery) avec --force puis relance python -m grain_de_sable.voice.asr_check"
        )
    expected_ids = _lines_ids(lines_path) if lines_path.is_file() else None
    report_ids = [str(r.get("id")) for r in alines if isinstance(r, dict) and r.get("id") is not None]
    dups = sorted(k for k, n in Counter(report_ids).items() if n > 1)
    if dups:
        errors.append(
            f"voice/asr_report.json : ids en double : {', '.join(dups[:6])} — une seule entree par ligne, "
            "relance python -m grain_de_sable.voice.asr_check"
        )
    if expected_ids is not None:
        missing = sorted(set(expected_ids) - set(report_ids))
        extra = sorted(set(report_ids) - set(expected_ids))
        if missing or extra:
            msg = (
                "voice/asr_report.json : ids differents de lines.json "
                f"(manquants: {', '.join(missing[:6]) or '-'} ; en trop: {', '.join(extra[:6]) or '-'}) "
                "— relance python -m grain_de_sable.voice.asr_check"
            )
            if len(alines) < len(expected_ids):
                msg = (
                    f"voice/asr_report.json : {len(alines)} ligne(s) verifiee(s) sur {len(expected_ids)} — relance "
                    "python -m grain_de_sable.voice.asr_check apres toute regeneration de ligne"
                )
            errors.append(msg)
    for r in alines:
        if not isinstance(r, dict):
            continue
        lid = str(r.get("id", "?"))
        wav = voice_dir / f"{lid}.wav"
        if not wav.is_file():
            errors.append(f"voice/asr_report.json : WAV manquant pour {lid} ({wav.name})")
            continue
        recorded = r.get("wav_sha256")
        if not recorded:
            errors.append(
                f"voice/asr_report.json : wav_sha256 absent pour {lid} (rapport perime) — relance python -m grain_de_sable.voice.asr_check"
            )
            continue
        if str(recorded) != sha256_file(wav):
            errors.append(
                f"voice/asr_report.json perime pour {lid} : hash WAV different — relance python -m grain_de_sable.voice.asr_check"
            )
    return {"errors": errors, "warnings": [], "info": info}


def check_pause_report(pause_path: Path, lines_path: Path, voice_dir: Path) -> dict:
    """Valide pause_report.json : trous, vitesse, tons, ids exacts et fraicheur (B8)."""
    errors: list[str] = []
    warnings: list[str] = []
    info: dict = {}
    if not pause_path.is_file():
        errors.append(
            "controle des trous de parole manquant : film/voice/pause_report.json (ecrit par gds voice, voir 4.2)"
        )
        return {"errors": errors, "warnings": warnings, "info": info}
    try:
        pr = json.loads(pause_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"errors": [f"voice/pause_report.json illisible : {exc}"], "warnings": [], "info": info}
    plines = pr.get("lines") if isinstance(pr, dict) else None
    if not isinstance(plines, list) or not plines:
        return {
            "errors": ["voice/pause_report.json : liste 'lines' manquante ou vide"],
            "warnings": [],
            "info": info,
        }
    thr = float(pr.get("threshold_s") or 1.5)
    choppy = [
        r for r in plines if not isinstance(r, dict) or r.get("choppy") or float(r.get("max_pause_s") or 0.0) >= thr
    ]
    info = {
        "threshold_s": thr,
        "lines": len(plines),
        "choppy_lines": [str(r.get("id")) for r in choppy if isinstance(r, dict)],
    }
    if choppy:
        detail = ", ".join(f"{r.get('id')} ({r.get('max_pause_s')} s)" for r in choppy[:6] if isinstance(r, dict))
        errors.append(
            f"voix sacadee : trou de parole interne >= {thr} s sur {len(choppy)} ligne(s) : {detail} — "
            "coupe chaque ligne en deux lignes plus courtes (une a deux phrases courtes par ligne), "
            "regenere avec --force puis relance python -m grain_de_sable.voice.asr_check"
        )
    rushed_err = [str(r.get("id")) for r in plines if isinstance(r, dict) and float(r.get("speed") or 1.0) > SPEED_FAIL]
    rushed_warn = [
        str(r.get("id"))
        for r in plines
        if isinstance(r, dict) and SPEED_WARN < float(r.get("speed") or 1.0) <= SPEED_FAIL
    ]
    if rushed_err:
        errors.append(
            f"voix trop acceleree (risque robotique, > x{SPEED_FAIL}) sur : {', '.join(rushed_err[:6])} — "
            "raccourcis ces phrases, ne force pas speed, et regenere avec --force (max x1.28 recommande)"
        )
    elif rushed_warn:
        warnings.append(
            f"voix legerement acceleree (> x{SPEED_WARN}) sur : {', '.join(rushed_warn[:6])} — "
            "preferer des phrases plus courtes"
        )
    deliv_used = pr.get("deliveries_used")
    if isinstance(deliv_used, list) and len(plines) >= 6 and len(deliv_used) < MIN_DISTINCT_DELIVERIES:
        warnings.append(
            f"voix peu variee : seulement {len(deliv_used)} ton(s) ({', '.join(deliv_used)}) — "
            f"varie delivery parmi les presets valides ({voice_deliveries.allowed_text()})"
        )
    expected_ids = _lines_ids(lines_path) if lines_path.is_file() else None
    report_ids = [str(r.get("id")) for r in plines if isinstance(r, dict) and r.get("id") is not None]
    dups = sorted(k for k, n in Counter(report_ids).items() if n > 1)
    if dups:
        errors.append(
            f"voice/pause_report.json : ids en double : {', '.join(dups[:6])} — une seule entree par ligne, "
            "relance gds voice"
        )
    if expected_ids is not None:
        missing = sorted(set(expected_ids) - set(report_ids))
        extra = sorted(set(report_ids) - set(expected_ids))
        if missing or extra or len(plines) < len(expected_ids):
            errors.append(
                f"voice/pause_report.json : {len(plines)} ligne(s) sur {len(expected_ids)} "
                f"(ids manquants: {', '.join(missing[:6]) or '-'} ; en trop: {', '.join(extra[:6]) or '-'}) — "
                "relance gds voice pour mettre le rapport a jour"
            )
    if lines_path.is_file():
        try:
            loaded = json.loads(lines_path.read_text(encoding="utf-8"))
            lines_data = loaded if isinstance(loaded, list) else []
        except Exception:  # noqa: BLE001
            lines_data = []
        bad_deliv = []
        for _ln in lines_data:
            if not isinstance(_ln, dict):
                continue
            _v = str(_ln.get("voice") or voice_deliveries.DEFAULT_VOICE).strip().lower()
            _pb = voice_tts.delivery_problem(_v, _ln.get("delivery"))
            if _pb:
                bad_deliv.append(f"{_ln.get('id', '?')} ({_v}/{_ln.get('delivery')})")
        if bad_deliv:
            errors.append(
                "tons interdits dans voice/lines.json : "
                + ", ".join(bad_deliv[:6])
                + f" — presets valides uniquement ({voice_deliveries.allowed_text()}) ; presets bannis : "
                + f"{', '.join(voice_deliveries.BANNED_DELIVERIES)} ; remplace ces tons (voir 2.1), puis relance "
                "gds voice --force et python -m grain_de_sable.voice.asr_check"
            )
    # Fraicheur : priorite aux hashes (lines_sha256 + wav_sha256 par ligne). Le mtime n'est utilise
    # que pour un vieux rapport sans hashes : un cp sans -p change les mtimes et ferait un faux "perime".
    recorded_lines_sha = pr.get("lines_sha256") if isinstance(pr, dict) else None
    has_hashes = bool(recorded_lines_sha) or any(isinstance(r, dict) and r.get("wav_sha256") for r in plines)
    if has_hashes:
        if recorded_lines_sha and lines_path.is_file() and str(recorded_lines_sha) != sha256_file(lines_path):
            errors.append(
                "voice/pause_report.json perime (lines.json modifie depuis) — relance gds voice pour le regenerer"
            )
        for r in plines:
            if not isinstance(r, dict) or not r.get("wav_sha256"):
                continue
            lid = str(r.get("id", "?"))
            wav = voice_dir / f"{lid}.wav"
            if wav.is_file() and str(r.get("wav_sha256")) != sha256_file(wav):
                errors.append(
                    f"voice/pause_report.json perime pour {lid} : hash WAV different — relance gds voice pour le regenerer"
                )
    else:
        dep_paths: list[Path] = [p for p in (lines_path, voice_dir / "dur.json") if p.is_file()]
        for lid in expected_ids or report_ids:
            wav = voice_dir / f"{lid}.wav"
            if wav.is_file():
                dep_paths.append(wav)
        if dep_paths:
            try:
                newest = max(p.stat().st_mtime for p in dep_paths)
                if pause_path.stat().st_mtime + 1.0 < newest:
                    errors.append(
                        "voice/pause_report.json perime (anterieur a lines.json/dur.json/WAV) — relance gds voice "
                        "pour le regenerer"
                    )
            except OSError:
                pass
    return {"errors": errors, "warnings": warnings, "info": info}


def validate(
    run_dir: Path, root: Path | None = None, check_registry_flag: bool = True, skip_conformance_flag: bool = False
) -> dict:
    root = Path(root) if root else ROOT
    run_dir = Path(run_dir)
    if not run_dir.is_absolute():
        run_dir = (root / run_dir).resolve()
    cfg = load_config(root)
    fmt = cfg.get("format", {})
    limits = cfg.get("limits", {})
    W, H = int(fmt.get("width", 1080)), int(fmt.get("height", 1920))
    allowed_fps = [float(x) for x in fmt.get("allowed_fps", [24, 30])]
    dmin = float(limits.get("duration_min_s", fmt.get("duration_min_s", 48)))
    dmax = float(limits.get("duration_max_s", fmt.get("duration_max_s", 63)))
    min_sources = int(limits.get("min_sources", 2))
    tcfg = cfg.get("thumbnail", {})
    thumb_w, thumb_h = int(tcfg.get("width", 1080)), int(tcfg.get("height", 1920))

    errors: list[str] = []
    warnings: list[str] = []
    info: dict = {}
    deliver = run_dir / "deliverable"
    short_sha: str | None = None

    def err(msg: str) -> None:
        errors.append(msg)

    def warn(msg: str) -> None:
        warnings.append(msg)

    # --- 1. fichiers attendus -------------------------------------------------
    short = deliver / "short.mp4"
    thumb = deliver / "thumbnail.jpg"
    meta_path = deliver / "meta.json"
    film = deliver / "film"
    for f in (short, thumb, meta_path):
        if not f.is_file():
            err(f"fichier manquant : {f.relative_to(root) if f.is_relative_to(root) else f}")
    # Calcule le hash de short.mp4 AVANT de comparer deliverable/film/final.mp4 (sinon short_sha vaut None).
    if short.is_file():
        short_sha = sha256_file(short)
    if not film.is_dir():
        err("dossier manquant : deliverable/film/")
    else:
        for name in ("index.html", "TREATMENT.md", "CREDITS", "FACTS.md", "build.sh", "events.json"):
            if not (film / name).is_file():
                err(f"fichier manquant dans film/ : {name}")
        if not list(film.glob("*.srt")):
            err("sous-titres manquants : deliverable/film/*.srt")
        if (film / "index.html").is_file():
            smil = check_no_smil(film / "index.html")
            info["smil_animate"] = smil["info"]
            errors.extend(smil["errors"])
        final_in_film = film / "final.mp4"
        if not final_in_film.is_file():
            err("fichier manquant : deliverable/film/final.mp4")
        elif short_sha is not None and sha256_file(final_in_film) != short_sha:
            err("deliverable/short.mp4 doit etre la copie exacte de deliverable/film/final.mp4")

    # --- 2. video -------------------------------------------------------------
    duration = None
    video_sha = None
    media: MediaContext | None = None
    if short.is_file():
        try:
            # Un seul ffprobe sur short.mp4 : tout le reste reutilise ce contexte.
            media = MediaContext.open(short)
            pr = media.probe
            v = media.video_stream
            a = media.audio_stream
            info["format"] = pr.get("format", {})
            info["video"] = v
            info["audio"] = a
            if not v:
                err("aucun flux video dans short.mp4")
            else:
                if v.get("codec_name") != "h264":
                    err(f"codec video {v.get('codec_name')} != h264")
                if (v.get("width"), v.get("height")) != (W, H):
                    err(f"resolution {v.get('width')}x{v.get('height')} != {W}x{H}")
                if v.get("pix_fmt") != "yuv420p":
                    err(f"pix_fmt {v.get('pix_fmt')} != yuv420p")
                for msg in video_color_errors(v):
                    err(msg)
                fps = parse_rate(v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1")
                info["fps"] = round(fps, 3)
                if not any(abs(fps - af) <= 0.15 for af in allowed_fps):
                    err(f"fps {fps:.2f} hors {allowed_fps}")
            if not a:
                err("aucun flux audio dans short.mp4")
            else:
                if a.get("codec_name") != "aac":
                    err(f"codec audio {a.get('codec_name')} != aac")
                if int(a.get("channels") or 0) > 2:
                    err(f"audio {a.get('channels')} canaux (> 2)")
                if int(a.get("sample_rate") or 0) not in (44100, 48000):
                    warn(f"sample_rate audio {a.get('sample_rate')} (44100/48000 recommande)")
            duration = float(pr.get("format", {}).get("duration") or media.duration or 0)
            info["duration_s"] = round(duration, 3)
            if not (dmin <= duration <= dmax):
                err(f"duree {duration:.2f} s hors de [{dmin}, {dmax}]")
            video_sha = short_sha
            info["sha256"] = video_sha
            info["size_bytes"] = short.stat().st_size
            if info["size_bytes"] > 120 * 1024 * 1024:
                warn(
                    f"short.mp4 tres lourd ({info['size_bytes'] / (1024 * 1024):.1f} Mo) — reduis le grain dans mux.sh pour un upload YouTube rapide et propre"
                )
            lufs, peak = measure_loudness(short)
            info["lufs"] = lufs
            info["true_peak_dbfs"] = peak
            if lufs is None:
                err("loudness illisible (ebur128)")
            elif not (LOUDNESS_MIN <= lufs <= LOUDNESS_MAX):
                err(f"loudness {lufs} LUFS hors [{LOUDNESS_MIN}, {LOUDNESS_MAX}] (cible -14)")
            if peak is not None and peak > TRUE_PEAK_MAX_DBTP:
                err(f"true peak {peak} dBFS > {TRUE_PEAK_MAX_DBTP} dBFS (marge avant reencodage AAC YouTube)")
            blacks = find_black_segments(short, min_dur=1.0)
            info["black_segments"] = blacks
            if blacks:
                err(f"segments noirs >= 1 s : {blacks}")
            # --- 2b. sante du son : pas de coupure totale, pas de longue fin sans voix
            aq = audio_qc.analyze(short, film / "events.json", duration, media=media)
            info["audio_gaps"] = aq["info"]["gaps"]
            info["last_line_end_s"] = aq["info"]["last_line_end_s"]
            info["speech_tail_s"] = aq["info"]["speech_tail_s"]
            for msg in aq["errors"]:
                err(msg)
            if (film / "events.json").is_file() and aq["info"]["last_line_end_s"] is None:
                err(
                    "events.json : aucun evenement 'line' (start/end des lignes de voix) — requis pour le controle du son"
                )
        except Exception as exc:  # noqa: BLE001
            err(f"analyse video impossible : {exc}")

    # --- 2c. debit de la voix (pas de ligne molle) ---------------------------------
    pace = audio_qc.voice_pace(film / "voice" / "lines.json")
    if pace.get("available"):
        info["voice_pace"] = {
            k: pace[k] for k in ("median_sps", "min_sps", "max_sps", "slow_lines", "fast_lines", "long_lines")
        }
        if pace["median_sps"] < audio_qc.VOICE_MIN_MEDIAN_SPS:
            err(
                f"voix trop lente : debit median {pace['median_sps']} syll/s (< {audio_qc.VOICE_MIN_MEDIAN_SPS} ; "
                f"cible {audio_qc.VOICE_TARGET_MIN_SPS}-{audio_qc.VOICE_TARGET_MAX_SPS}) — raccourcis les lignes "
                "trop longues, varie delivery/seed et regenere avec --force"
            )
        for r in pace["lines"]:
            if r["sps"] < audio_qc.VOICE_MIN_LINE_SPS:
                err(
                    f"ligne {r['id']} trop lente : {r['sps']} syll/s ({r['syllables']} syll. en {r['dur']} s, min {audio_qc.VOICE_MIN_LINE_SPS})"
                )
            elif r["sps"] > audio_qc.VOICE_MAX_LINE_SPS:
                warn(f"ligne {r['id']} tres rapide : {r['sps']} syll/s")
            if r["dur"] > audio_qc.VOICE_MAX_LINE_S:
                err(
                    f"ligne {r['id']} trop longue : {r['dur']} s (max {audio_qc.VOICE_MAX_LINE_S} s) — coupe la en deux"
                )
    else:
        warn("film/voice/lines.json ou durees introuvables : debit de la voix non verifie")

    # --- 2c-bis. controle ASR de la voix (asr_check, voir 4.2.3) --------------------
    # Chaque ligne est transcrite par Qwen3-ASR et comparee au texte attendu : les lignes mal
    # prononcees (mot avale, accent etranger) sont regenerees avant DONE. Rapport obligatoire.
    asr_path = film / "voice" / "asr_report.json"
    if film.is_dir():
        asr_res = check_asr_report(asr_path, film / "voice" / "lines.json", film / "voice")
        errors.extend(asr_res["errors"])
        warnings.extend(asr_res["warnings"])
        if asr_res["info"]:
            info["voice_asr"] = asr_res["info"]

    # --- 2c-ter. trous de parole dans les lignes (voix sacadee, voir 4.2) ----------------
    # gds voice mesure les silences internes de chaque ligne : les pauses de 0,2-0,8 s aux virgules
    # et aux points sont normales (style des echantillons de voix) ; un trou >= 1,5 s coupe la phrase
    # en deux et donne une voix hachee. Rapport obligatoire.
    pause_rep_path = film / "voice" / "pause_report.json"
    if film.is_dir():
        pause_res = check_pause_report(pause_rep_path, film / "voice" / "lines.json", film / "voice")
        errors.extend(pause_res["errors"])
        warnings.extend(pause_res["warnings"])
        if pause_res["info"]:
            info["voice_pauses"] = pause_res["info"]
        # --- 2c-bis. artefacts audio Qwen3-TTS (rires/soupirs, duree vs syllabes) ----
        lines_json_path = film / "voice" / "lines.json"
        if lines_json_path.is_file():
            try:
                vlines = json.loads(lines_json_path.read_text(encoding="utf-8"))
                art_issues: list[dict] = []
                checked_wavs = 0
                if isinstance(vlines, list):
                    for vln in vlines:
                        if not isinstance(vln, dict) or not vln.get("id"):
                            continue
                        wpath = film / "voice" / f"{vln['id']}.wav"
                        if not wpath.is_file():
                            continue
                        vtxt = str(vln.get("say") or vln.get("text") or "")
                        ares = audio_artifacts_qc.analyze_wav_line(wpath, vtxt)
                        checked_wavs += 1
                        for issue in ares.get("issues", []):
                            art_issues.append({"line_id": str(vln["id"]), **issue})
                info["voice_artifacts"] = {"checked_wavs": checked_wavs, "issues": art_issues}
                strict_art = os.environ.get("GDS_STRICT_ARTIFACTS") == "1"
                for a_iss in art_issues:
                    msg = f"artefact audio ({a_iss['line_id']}) : {a_iss.get('code')} — {a_iss.get('message', '')}"
                    if strict_art:
                        err(msg)
                    else:
                        warn(msg)
            except Exception as exc:  # noqa: BLE001
                warn(f"controle artefacts audio ignore : {exc}")

    # --- 2d. equilibre du mix (rapport ecrit par mix.py) ----------------------------
    mix_rep_path = film / "out" / "mix_report.json"
    if not mix_rep_path.is_file():
        err(
            "fichier manquant : film/out/mix_report.json (rapport d'equilibre voix/musique/foley ecrit par mix.py, voir 2.3 et 4.4)"
        )
    else:
        try:
            rep = json.loads(mix_rep_path.read_text(encoding="utf-8"))
            rows = rep.get("lines") if isinstance(rep, dict) else None
            if not isinstance(rows, list) or not rows:
                err("mix_report.json : liste 'lines' manquante ou vide")
            else:
                bad_vm, bad_fol = [], []
                for r in rows:
                    try:
                        vd, mu, fo = float(r["voice_db"]), float(r["music_db"]), float(r["foley_db"])
                    except (KeyError, TypeError, ValueError):
                        err(f"mix_report.json : ligne invalide {r} (voice_db, music_db, foley_db requis)")
                        continue
                    if vd - mu < MIX_MIN_DELTA_VM_DB:
                        bad_vm.append((str(r.get("id", "?")), round(vd - mu, 1)))
                    bad_fol.append((str(r.get("id", "?")), round(fo - mu, 1)))
                if bad_vm:
                    err(
                        "musique trop forte sous la voix : ecart voix-musique < 11 dB sur "
                        + ", ".join(f"{i} ({d} dB)" for i, d in bad_vm[:6])
                    )
                if bad_fol:
                    mean_fol = sum(d for _, d in bad_fol) / len(bad_fol)
                    info["mix_foley_below_music_db"] = round(mean_fol, 1)
                    if mean_fol > MIX_MAX_FOLEY_BELOW_MUSIC_DB:
                        err(f"foley trop fort : {mean_fol:+.1f} dB sous la musique pendant les lignes (max -3 dB)")
                gaps = rep.get("gaps") or {}
                if isinstance(gaps, dict) and gaps.get("music_db") is not None and gaps.get("voice_db") is not None:
                    gd = float(gaps["music_db"]) - float(gaps["voice_db"])
                    info["mix_gap_music_db"] = round(gd, 1)
                    if gd > MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB:
                        err(f"musique trop forte dans les pauses : {gd:+.1f} dB sous la voix (max -8 dB)")
                deltas = [
                    round(float(r["voice_db"]) - float(r["music_db"]), 1)
                    for r in rows
                    if "voice_db" in r and "music_db" in r
                ]
                if deltas:
                    info["mix_min_delta_vm_db"] = min(deltas)
            # --- 2d-bis. bruitages de transition : rares, varies, discrets (brief 2.3 / 4.4) ---
            ts_err, ts_info = audio_qc.transition_sfx_check(film / "events.json", rep)
            info["transition_sfx"] = ts_info
            for msg in ts_err:
                err(msg)
        except Exception as exc:  # noqa: BLE001
            err(f"mix_report.json illisible : {exc}")

    # --- 2e. conformite du rendu (anti-diaporama) --------------------------------
    # Compare des images du mp4 a window.render(t) du film HTML : un diaporama (images fixes + zoom/pan),
    # des sous-titres figes ou une video etrangere ne collent pas et sont refuses.
    if short.is_file() and film.is_dir() and duration:
        if skip_conformance_flag:
            warn("conformite du rendu non verifiee (--skip-conformance)")
        else:
            if media is None:
                err("conformite du rendu non verifiee : contexte media indisponible")
            else:
                try:
                    vq = video_qc.check_conformance(run_dir, duration, lib=os.environ.get("LEMO_LIB"), media=media)
                    if vq.get("available"):
                        info["render_conformance"] = vq.get("summary", {})
                        for msg in vq.get("errors", []):
                            err(msg)
                        if not vq.get("ok") and not vq.get("errors"):
                            err("conformite du rendu en echec (mp4 different du film HTML)")
                    else:
                        warn("conformite du rendu non verifiee : " + str(vq.get("reason", "Lemo-Opuscar introuvable")))
                except Exception as exc:  # noqa: BLE001
                    err(f"controle de conformite du rendu a plante : {exc}")

    # --- 2e-bis. mouvement, plans fixes et images vides (mesures sur le short rendu) --------
    # Un film lent (plans quasi fixes), repete ou vide est refuse, meme si l'agent a ecrit une revue
    # "OK" (run 14 impasto : 10 plans sur 12 immobiles, 88 % du film en plage fixe, images quasi unies).
    if short.is_file() and film.is_dir() and duration and media is not None and (film / "events.json").is_file():
        try:
            mr = motion_audit.audit_motion(short, film / "events.json", media=media)
            if mr.get("available"):
                info["video_motion"] = mr["summary"]
                for msg in mr.get("errors", []):
                    err(msg)
            else:
                err("mouvement non verifie : " + str(mr.get("reason", "")))
        except Exception as exc:  # noqa: BLE001
            err(f"controle du mouvement a plante : {exc}")
    # --- 2e-ter. controles geometriques deterministes (zones sures YouTube Shorts) --
    geom_path = film / "out" / "geometry.json"
    if film.is_dir() and geom_path.is_file():
        try:
            gdata = json.loads(geom_path.read_text(encoding="utf-8"))
            boxes = gdata.get("boxes", []) if isinstance(gdata, dict) else []
            shots = gdata.get("shots") if isinstance(gdata, dict) else None
            gres = geometry_qc.check_geometry(boxes, shots)
            info["geometry_qc"] = gres
            strict_geom = os.environ.get("GDS_STRICT_GEOMETRY") == "1"
            for g_iss in gres.get("issues", []):
                msg = f"geometrie ({g_iss.get('code')}) : {g_iss.get('message', '')}"
                if strict_geom and g_iss.get("severity") == "high":
                    err(msg)
                else:
                    warn(msg)
        except Exception as exc:  # noqa: BLE001
            warn(f"controle geometrique ignore : {exc}")

    # --- 2f. boucle de revue visuelle et journal (comme en local) -----------------
    # Meme process que les demos : images cles rendues, REGARDEES, defauts corriges, deuxieme
    # passe re-rendue et relue AVANT le rendu complet (4.3a / 4.3b du brief).
    if film.is_dir():
        out = film / "out"
        look = out / "look"
        look_jpgs = sorted(look.glob("*.jpg")) if look.is_dir() else []
        dir1, dir2 = out / "keys" / "passe1", out / "keys" / "passe2"
        keys1 = sorted(dir1.glob("*.jpg")) if dir1.is_dir() else []
        keys2 = sorted(dir2.glob("*.jpg")) if dir2.is_dir() else []
        dir3 = out / "keys" / "passe3"
        keys3 = sorted(dir3.glob("*.jpg")) if dir3.is_dir() else []
        rev_dir = out / "revue_video"
        sheets = sorted(rev_dir.glob("*.jpg")) if rev_dir.is_dir() else []
        review = out / "REVIEW.md"
        info["visual_review"] = {
            "look": len(look_jpgs),
            "passe1": len(keys1),
            "passe2": len(keys2),
            "passe3": len(keys3),
            "revue_video": len(sheets),
            "review": review.is_file(),
        }
        if len(look_jpgs) < 2:
            err(f"preuve du look : {len(look_jpgs)} image(s) dans deliverable/film/out/look/ (minimum 2, voir 4.3a)")
        if not review.is_file():
            err(
                "revue visuelle manquante : deliverable/film/out/REVIEW.md (2 passes d'images cles regardees, voir 4.3b)"
            )
        else:
            rev = review.read_text(encoding="utf-8", errors="replace")
            m1 = _pass_header(rev, 1)
            m2 = _pass_header(rev, 2)
            m3 = _pass_header(rev, 3)
            has_p1 = m1 is not None
            has_p2 = m2 is not None
            if not (has_p1 and has_p2):
                err(
                    "REVIEW.md doit contenir deux passes distinctes ('# Passe 1' et '# Passe 2') "
                    "avec les defauts vus et les corrections faites"
                )
            if not m3:
                err(
                    "REVIEW.md doit contenir la revue de la video rendue ('# Revue visuelle — passe 3 (revue video)', "
                    "images extraites du mp4 regardees : mouvement, transitions, cadrage — voir 4.3b)"
                )
            if re.search(r"(?im)^\W*VERDICT\s*:\s*OK\b", rev) is None:
                err("REVIEW.md doit finir par 'VERDICT: OK' apres la derniere passe (aucun defaut restant)")
            elif m3 and rev.rfind("VERDICT") < m3.start():
                err("REVIEW.md : 'VERDICT: OK' doit venir apres la passe 3 (revue de la video)")

            n1, n2 = _pass_rows(rev, 1), _pass_rows(rev, 2)
            n3 = _pass_rows(rev, 3)
            info["visual_review"]["rows_passe1"] = n1
            info["visual_review"]["rows_passe2"] = n2
            info["visual_review"]["rows_passe3"] = n3
            if n1 < MIN_ROWS_PASSE1:
                err(
                    f"REVIEW.md : {n1} ligne(s) 'oui' en passe 1 (minimum {MIN_ROWS_PASSE1} : une image cles par plan, regardee)"
                )
            if n2 < MIN_ROWS_PASSE2:
                err(
                    f"REVIEW.md : {n2} ligne(s) 'oui' en passe 2 (minimum {MIN_ROWS_PASSE2} images re-regardees apres correction)"
                )
            if m3 and n3 < MIN_ROWS_PASSE3:
                err(
                    f"REVIEW.md : {n3} ligne(s) 'oui' en passe 3 (minimum {MIN_ROWS_PASSE3} : une ligne par plan de la video, "
                    "images extraites du mp4 regardees — voir 4.3b)"
                )
            # Test du spectateur : l'inconnu comprend-il l'image (texte, schema, instrument, pertinence) ?
            ms = re.search(r"(?ims)^#+.*test du spectateur(.*?)(?=^#+ |\Z)", rev)
            if not ms:
                err(
                    "REVIEW.md : section '## Test du spectateur' manquante (tableau: ce que dit la voix, ce que montre "
                    "l'image, un inconnu comprend-il, lisibilite, verdict - voir 4.3b)"
                )
            else:
                trows = [line for line in ms.group(1).splitlines() if line.strip().startswith("|")]
                drows = [line for line in trows if not re.match(r"^\s*\|[\s:\-|]+\|\s*$", line)]
                n_spect = max(0, len(drows) - 1)  # moins la ligne d'en-tete
                info["visual_review"]["spectator_rows"] = n_spect
                if n_spect < 6:
                    err(f"REVIEW.md : 'Test du spectateur' a {n_spect} ligne(s) de test (minimum 6 images cles)")
            if not re.search(r"(?i)\b(instrument|ruban|hud)\b", rev):
                err("REVIEW.md : aucun releve de l'instrument de coin / HUD (titre, valeur, duree, comprehension)")
            # Verifie que la passe 2 n'est pas une simple copie binaire de la passe 1 (defaut run 7)
            if keys1 and keys2:
                h1 = {sha256_file(p) for p in keys1}
                dups = [p.name for p in keys2 if sha256_file(p) in h1]
                if len(dups) >= len(keys2):
                    err(
                        f"revue visuelle : toutes les images de passe2/ sont identiques a passe1/ ({', '.join(dups[:4])}) — re-rends apres correction !"
                    )
                elif dups:
                    warn(f"revue visuelle : image(s) de passe2/ identique(s) a passe1/ : {', '.join(dups[:4])}")
        if len(keys1) < MIN_KEYS_PASSE1:
            err(
                f"revue visuelle : {len(keys1)} image(s) cle(s) en passe 1 (minimum {MIN_KEYS_PASSE1}, une par plan) "
                "dans deliverable/film/out/keys/passe1/"
            )
        if len(keys2) < MIN_KEYS_PASSE2:
            err(
                f"revue visuelle : {len(keys2)} image(s) cle(s) en passe 2 (minimum {MIN_KEYS_PASSE2}) "
                "dans deliverable/film/out/keys/passe2/ (images re-rendues apres correction)"
            )
        if len(keys3) < MIN_KEYS_PASSE3:
            err(
                f"revue video : {len(keys3)} image(s) extraite(s) de la video dans deliverable/film/out/keys/passe3/ "
                f"(minimum {MIN_KEYS_PASSE3}, voir 4.3b)"
            )
        if len(sheets) < 3:
            err(
                f"revue video : {len(sheets)} planche(s) contact dans deliverable/film/out/revue_video/ "
                "(minimum 3, generees par python -m grain_de_sable.qc.review_sheets, voir 4.3b)"
            )
        journal = run_dir / "JOURNAL.md"
        if not journal.is_file():
            err("journal manquant : work/<run>/JOURNAL.md (une ligne par etape du run, voir 0 du brief)")
        else:
            jl = [line for line in journal.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
            info["journal_lines"] = len(jl)
            if len(jl) < MIN_JOURNAL_LINES:
                err(
                    f"JOURNAL.md trop court ({len(jl)} lignes) : trace au moins traitement, look, voix, image, "
                    "revue visuelle, rendu, mix, validation"
                )

    # --- 3. miniature ---------------------------------------------------------
    if thumb.is_file():
        try:
            if thumb.stat().st_size > 2 * 1024 * 1024:
                err(f"thumbnail.jpg fait {thumb.stat().st_size / 1024:.0f} Ko (> 2 Mo)")
            pr = ffprobe_json(thumb)
            iv = next((s for s in pr.get("streams", []) if s.get("codec_type") == "video"), None)
            tw, th = (iv.get("width"), iv.get("height")) if iv else (None, None)
            info["thumbnail"] = {
                "width": tw,
                "height": th,
                "codec": iv.get("codec_name") if iv else None,
                "bytes": thumb.stat().st_size,
            }
            if (tw, th) != (thumb_w, thumb_h):
                err(f"thumbnail {tw}x{th} != {thumb_w}x{thumb_h} (format vertical 9:16 du short)")
            if iv and iv.get("codec_name") not in ("mjpeg", "jpeg"):
                warn(f"thumbnail codec {iv.get('codec_name')} (mjpeg attendu)")
        except Exception as exc:  # noqa: BLE001
            err(f"analyse miniature impossible : {exc}")

    # --- 3b. miniature = image peinte du sujet, sans texte ni assombrissement (26/12) ----
    from PIL import Image

    FORBIDDEN_THUMB_KEYS = {
        "title": "texte",
        "kicker": "texte",
        "badge": "texte",
        "footline": "texte",
        "highlight": "texte",
        "callout": "texte/forme",
        "layout": "ancien layout avec texte",
        "shade": "assombrissement",
        "shade_color": "assombrissement",
        "frame": "capture du film (ancienne methode)",
    }
    thumb_spec_path = deliver / "thumbnail.json"
    tspec: dict = {}
    if not thumb_spec_path.is_file():
        err("fichier manquant : deliverable/thumbnail.json (decrit l'image peinte : art, style, subject, scene)")
    else:
        try:
            loaded = json.loads(thumb_spec_path.read_text(encoding="utf-8"))
            tspec = loaded if isinstance(loaded, dict) else {}
            if not tspec:
                err("thumbnail.json vide ou invalide (objet JSON attendu : art, style, subject, scene)")
        except Exception as exc:  # noqa: BLE001
            err(f"thumbnail.json invalide : {exc}")
    if tspec:
        bad = sorted(k for k in FORBIDDEN_THUMB_KEYS if tspec.get(k) not in (None, "", [], {}))
        if bad:
            err(
                "thumbnail : miniature avec texte/assombrissement interdite (retire "
                + ", ".join(f"'{k}' ({FORBIDDEN_THUMB_KEYS[k]})" for k in bad)
                + ") — image peinte du sujet, sans texte ni filtre"
            )
        art_ref = str(tspec.get("art") or "").strip()
        if not art_ref:
            err("thumbnail.json : 'art' manquant (chemin de l'image peinte 1080x1920, ex. \"thumb/thumbnail_art.png\")")
        else:
            ap = Path(art_ref)
            cands = [ap] if ap.is_absolute() else [deliver / ap, film / ap, root / ap]
            art_path = next((c for c in cands if c.is_file()), None)
            if art_path is None:
                err(f"thumbnail.json : image peinte 'art' introuvable ({art_ref})")
            else:
                try:
                    with Image.open(art_path) as aim:
                        aw, ah = aim.size
                    info["thumbnail_art"] = {"path": str(art_path), "width": aw, "height": ah}
                    if aw < thumb_w or ah < thumb_h:
                        err(f"miniature : image peinte trop petite ({aw}x{ah}, {thumb_w}x{thumb_h} attendu)")
                except Exception as exc:  # noqa: BLE001
                    err(f"miniature : image peinte illisible ({art_ref}) : {exc}")
        tstyle = str(tspec.get("style") or "").strip()
        mstyle = ""
        if meta_path.is_file():
            try:
                mstyle = str(json.loads(meta_path.read_text(encoding="utf-8")).get("style") or "").strip()
            except Exception:  # noqa: BLE001
                mstyle = ""
        if not tstyle:
            err("thumbnail.json : 'style' manquant")
        elif mstyle and tstyle != mstyle:
            err(f"thumbnail.json : style '{tstyle}' != style du run '{mstyle}'")
        if not (str(tspec.get("scene") or "").strip() or str(tspec.get("subject") or "").strip()):
            err("thumbnail.json : 'scene' ou 'subject' manquant (decris l'image peinte)")
        if thumb.is_file():
            try:
                with Image.open(thumb) as tim:
                    tsd, tdom = frame_stats(tim.convert("RGB"))
                if tsd < motion_audit.EMPTY_HARD_STD or tdom >= motion_audit.EMPTY_HARD_DOM:
                    err(
                        f"miniature quasi unie ou trop sombre (ecart-type {tsd:.1f}, pixels colles {tdom:.0%}) : "
                        "image peinte du sujet attendue"
                    )
            except Exception as exc:  # noqa: BLE001
                err(f"miniature : analyse des pixels impossible : {exc}")

    # --- 4. metadonnees -------------------------------------------------------
    meta: dict = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            err(f"meta.json invalide : {exc}")
        if meta:
            title = str(meta.get("title") or "").strip()
            if not (10 <= len(title) <= 100):
                err(f"meta.title : {len(title)} caracteres (10–100 attendus)")
            if re.search(r"[<>]", title):
                err("meta.title contient < ou >")
            desc = str(meta.get("description") or "")
            if not (40 <= len(desc) <= 4900):
                err(f"meta.description : {len(desc)} caracteres (40–4900 attendus)")
            hashtags = HASHTAG_RE.findall(desc)
            if len(set(h.lower() for h in hashtags)) < 3:
                err("meta.description : au moins 3 hashtags distincts attendus")
            if not any(h.lower() == "#shorts" for h in hashtags + [str(x) for x in meta.get("hashtags", [])]):
                err("meta.description doit contenir #Shorts")
            tags = meta.get("tags")
            if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
                err("meta.tags doit etre une liste de chaines non vide")
            else:
                total = tags_length(tags)
                if total > 500:
                    err(f"meta.tags : {total} caracteres avec virgules (> 500)")
            sources = meta.get("sources") or []
            src_res = sources_qc.check_sources(sources, facts_path=film / "FACTS.md", min_sources=min_sources)
            for msg in src_res["errors"]:
                err(msg)
            for msg in src_res["warnings"]:
                warn(msg)
            info["sources_qc"] = {"urls": len(src_res["urls"]), "domains": src_res["domains"]}
            tkey = str(meta.get("topic_key") or "")
            if not SLUG_RE.match(tkey) or len(tkey) < 4:
                err("meta.topic_key invalide (minuscules, chiffres, tirets)")
            if len(str(meta.get("topic_title") or "")) < 8:
                err("meta.topic_title manquant ou trop court")
            if str(meta.get("language") or "fr").lower() not in ("fr", "fr-fr"):
                warn(f"meta.language = {meta.get('language')} (fr attendu)")
            if duration and meta.get("duration_s") is not None:
                try:
                    if abs(float(meta["duration_s"]) - duration) > 1.5:
                        err(f"meta.duration_s {meta['duration_s']} != duree reelle {duration:.2f}")
                except (TypeError, ValueError):
                    err("meta.duration_s non numerique")
            if not str(meta.get("credits") or "").strip():
                warn("meta.credits vide")
            info["meta"] = {"topic_key": tkey, "title": title, "duration_s": meta.get("duration_s")}
        info["meta_keys"] = sorted(meta.keys())

    # --- 5. registre anti-doublon --------------------------------------------
    if meta and check_registry_flag:
        state = registry.load_state(root)
        dup = registry.find_duplicate(
            state,
            topic_key=meta.get("topic_key"),
            topic_title=meta.get("topic_title"),
            title=meta.get("title"),
            sha256=video_sha,
            sources=meta.get("sources"),
        )
        if dup:
            err(
                f"DOUBLON avec une video publiee ({dup['reason']}) : {dup['video'].get('title')} [{dup['video'].get('topic_key')}]"
            )

    ok = not errors
    result = {
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "info": info,
        "checked_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if deliver.is_dir():
        try:
            atomic_write_text(deliver / "validation.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        except OSError:
            pass
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", default="", help="dossier work/<run_id> a valider")
    ap.add_argument(
        "--preflight-frames",
        default="",
        metavar="DIR",
        help="check rapide des stills : 4 bordures 12 px (bandes nues) avant le 1er rendu video",
    )
    ap.add_argument("--no-registry", action="store_true")
    ap.add_argument(
        "--skip-conformance", action="store_true", help="ne pas comparer le mp4 au rendu HTML (tests hors CI)"
    )
    args = ap.parse_args()
    if args.preflight_frames:
        pre = preflight_frames(Path(args.preflight_frames))
        print(json.dumps(pre, ensure_ascii=False, indent=2))
        if pre["ok"]:
            print("PREFLIGHT: PASS")
            return 0
        print(f"PREFLIGHT: FAIL ({len(pre['errors'])} defaut(s))", file=sys.stderr)
        for e in pre["errors"]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    if not args.run_dir:
        ap.error("--run-dir ou --preflight-frames requis")
    res = validate(
        Path(args.run_dir), check_registry_flag=not args.no_registry, skip_conformance_flag=args.skip_conformance
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res["ok"]:
        print("VALIDATION: PASS")
        return 0
    print(f"VALIDATION: FAIL ({len(res['errors'])} erreur(s))", file=sys.stderr)
    for e in res["errors"]:
        print(f"  - {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
