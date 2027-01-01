#!/usr/bin/env python3
"""Controle de conformite du rendu d'un short (anti-diaporama).

Compare des images du `short.mp4` a des images rendues en direct par le film HTML
(`window.render(t)` via `core/render/still.mjs` de Lemo-Opuscar) aux memes instants.
Un film rendu image par image par `video.mjs` colle au rendu HTML ; un diaporama
(images cles fixes + zoom/pan ffmpeg), une video etrangere ou des sous-titres figes
ne collent pas et sont refuses.

La comparaison est normalisee (moyenne/contraste de chaque image) : un simple ecart
d'etalonnage ou de compression entre le mp4 et le HTML ne declenche pas d'alerte.

Usage : python3 -m grain_de_sable.qc.video_qc --run-dir work/<run_id> [--lib ~/lemo-opuscar] [--samples 5]
        [--ref-frames IMG...] [--ref-times T...]
Code 0 = PASS (ou controle impossible hors CI), code 1 = ecart trop grand.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from ..common.paths import find_bin, find_lemo_lib
from .media_context import MediaContext
from .motion_audit import load_cut_times

SIZE = (270, 480)  # comparaison en basse resolution (moyenne les artefacts de compression)
MAX_NMAD = 0.35  # ecart normalise tolere pour UNE image (en ecarts-types ; 0 = identique)
MEDIAN_NMAD = 0.20  # ecart normalise median tolere
MAX_CHROMA_MAD = 12.0  # ecart chroma moyen (Cb/Cr 0-255) tolere
DEFAULT_SAMPLES = 5
CUT_AVOID_MARGIN_S = 0.25  # fenetre +/- autour des coupes/transitions : jamais compares en plein milieu""


def sample_times(
    duration: float,
    n: int = DEFAULT_SAMPLES,
    seed: str = "",
    cuts: Sequence[float] | None = None,
    cut_margin: float = CUT_AVOID_MARGIN_S,
) -> list[float]:
    """Un instant par quintile de la duree utile : exactement ``n`` images garanties (B18).

    Si ``cuts`` est fourni (debuts de plans apres le 1er, transitions d'events.json), un tirage
    qui tombe a +/- ``cut_margin`` s d'une coupe est remplace par le point le plus eloigne de la
    coupe a l'interieur du meme quintile : on ne compare jamais une frame en pleine transition.
    """
    rng = random.Random(seed or "grain-de-sable")
    n = max(1, int(n))
    lo, hi = 1.8, max(2.0, duration - 1.8)
    if hi <= lo + 0.05:
        lo, hi = 0.0, max(0.2, duration)
    span = hi - lo
    cut_list = sorted(float(c) for c in (cuts or []))
    out: list[float] = []
    for i in range(n):
        a = lo + span * i / n
        b = lo + span * (i + 1) / n
        width = max(0.0, b - a)
        t = round(min(hi, max(lo, a + rng.uniform(0.05, 0.95) * width)), 2)
        if cut_list and width > 0:
            dmin = min(abs(t - c) for c in cut_list)
            if dmin <= cut_margin:
                best_t, best_d = t, dmin
                steps = 24
                for k in range(steps + 1):
                    cand = round(min(hi, max(lo, a + width * (0.03 + 0.94 * k / steps))), 2)
                    cand_d = min(abs(cand - c) for c in cut_list)
                    if cand_d > best_d:
                        best_t, best_d = cand, cand_d
                if best_d > dmin:
                    t = best_t
        out.append(t)
    return out


def _nmad(a: Image.Image, b: Image.Image) -> float:
    """Ecart moyen en ecarts-types apres normalisation (moyenne 0, sigma 1) des deux images."""
    ga, gb = a.convert("L"), b.convert("L")
    sa, sb = ImageStat.Stat(ga), ImageStat.Stat(gb)
    ma, da = sa.mean[0], max(sa.stddev[0], 1.0)
    mb, db = sb.mean[0], max(sb.stddev[0], 1.0)
    la = [max(0, min(255, int(round(128 + (v - ma) * 40.0 / da)))) for v in range(256)]
    lb = [max(0, min(255, int(round(128 + (v - mb) * 40.0 / db)))) for v in range(256)]
    d = ImageChops.difference(ga.point(la), gb.point(lb))
    return sum(ImageStat.Stat(d).mean) / 40.0


def _chroma_mad(a: Image.Image, b: Image.Image) -> float:
    """Ecart chroma moyen (Cb/Cr) : detecte une video devenue grise ou desaturee."""
    ca, cb = a.convert("YCbCr").split(), b.convert("YCbCr").split()
    dcb = ImageStat.Stat(ImageChops.difference(ca[1], cb[1])).mean[0]
    dcr = ImageStat.Stat(ImageChops.difference(ca[2], cb[2])).mean[0]
    return (dcb + dcr) / 2.0


def _compare(path_a: Path, path_b: Path) -> dict:
    a = Image.open(path_a).convert("RGB").resize(SIZE, Image.Resampling.BILINEAR)
    b = Image.open(path_b).convert("RGB").resize(SIZE, Image.Resampling.BILINEAR)
    raw = sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3.0
    return {
        "nmad": round(_nmad(a, b), 3),
        "mad": round(raw, 2),
        "chroma_mad": round(_chroma_mad(a, b), 2),
    }


def _extract_frame(short: Path, t: float, out: Path) -> None:
    cmd = [
        find_bin("ffmpeg", env_var="FFMPEG"),
        "-v",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, t - 0.02):.3f}",
        "-i",
        str(short),
        "-frames:v",
        "1",
        str(out),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if p.returncode != 0 or not out.is_file():
        raise RuntimeError(f"extraction de l'image a t={t} impossible : {p.stderr.strip()[:200]}")


def _load_qc_manifest_frames(film: Path, samples: int) -> tuple[list[Path | str], list[float]] | None:
    """Images de reference capturees en opt-in par ``video_qc_capture.mjs`` (manifest qc_frames.json)."""
    manifest_path = film / "out" / "qc_frames" / "qc_frames.json"
    if not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    items = raw.get("frames") if isinstance(raw, dict) else None
    expected = max(1, samples)
    if not isinstance(items, list) or len(items) < expected:
        return None
    frames: list[Path | str] = []
    times: list[float] = []
    for item in items[:expected]:
        if not isinstance(item, dict):
            return None
        filename = item.get("file")
        if not isinstance(filename, str) or not filename.strip():
            return None
        frame = Path(filename)
        if not frame.is_absolute():
            frame = manifest_path.parent / frame
        if not frame.is_file():
            return None
        raw_t = item.get("actual_t")
        if raw_t is None:
            raw_t = item.get("target_t")
        if raw_t is None:
            raw_t = item.get("t")
        if raw_t is None or isinstance(raw_t, bool):
            return None
        try:
            t = float(raw_t)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(t) or t < 0:
            return None
        frames.append(frame)
        times.append(t)
    return frames, times


def check_conformance(
    run_dir: Path,
    duration: float,
    lib: Path | str | None = None,
    samples: int = DEFAULT_SAMPLES,
    timeout: int = 1500,
    *,
    media: MediaContext | None = None,
    ref_frames: list[Path | str] | None = None,
    ref_times: list[float] | None = None,
) -> dict:
    """Rend `samples` images du film HTML (ou utilise --ref-frames) et compare au mp4."""
    run_dir = Path(run_dir).resolve()
    film = run_dir / "deliverable" / "film"
    short = media.path if media is not None else run_dir / "deliverable" / "short.mp4"
    if media is not None and media.duration > 0:
        duration = media.duration
    if not ref_frames:
        manifest_frames = _load_qc_manifest_frames(film, samples)
        if manifest_frames is not None:
            ref_frames, ref_times = manifest_frames
    n = len(ref_frames) if ref_frames else samples
    if ref_frames and ref_times:
        if len(ref_times) != len(ref_frames):
            return {
                "available": True,
                "ok": False,
                "samples": [],
                "summary": {},
                "errors": [
                    f"--ref-times ({len(ref_times)} instant(s)) et --ref-frames ({len(ref_frames)} image(s)) "
                    "doivent avoir la meme taille"
                ],
            }
        times = [round(max(0.0, float(t)), 2) for t in ref_times]
    else:
        events_path = film / "events.json"
        cuts = load_cut_times(events_path, duration) if events_path.is_file() else []
        times = sample_times(duration, n, seed=str(run_dir.name), cuts=cuts)
    times_s = [f"{t:.2f}" for t in times]
    tmp = Path(tempfile.mkdtemp(prefix="videoqc_"))
    try:
        stills: list[Path]
        if ref_frames:
            # Images de reference pre-capturees : pas de second demarrage Chromium/node.
            stills = [Path(f) for f in ref_frames][: len(times)]
            if len(stills) < len(times):
                return {
                    "available": True,
                    "ok": False,
                    "samples": [],
                    "summary": {},
                    "errors": [
                        f"images de reference pre-capturees insuffisantes ({len(stills)} pour {len(times)} instants)"
                    ],
                }
        else:
            libp = find_lemo_lib(str(lib) if lib else None)
            if libp is None:
                return {"available": False, "ok": True, "reason": "Lemo-Opuscar (core/render/still.mjs) introuvable"}
            if shutil.which("node") is None:
                return {"available": False, "ok": True, "reason": "node introuvable"}
            if not (film / "index.html").is_file():
                return {
                    "available": True,
                    "ok": False,
                    "samples": [],
                    "summary": {},
                    "errors": ["film/index.html manquant : rendu HTML non verifiable"],
                }
            stills_dir = tmp / "stills"
            stills_dir.mkdir()
            env = dict(os.environ)
            env.setdefault("LEMO_ANGLE", "swiftshader")  # meme mode qu'en CI (pas de GPU)
            try:
                p = subprocess.run(
                    [
                        "node",
                        str(libp / "core" / "render" / "still.mjs"),
                        str(film),
                        *times_s,
                        "--size",
                        "1080x1920",
                        "--out",
                        str(stills_dir),
                        "--prefix",
                        "s_",
                    ],
                    cwd=str(libp),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                return {
                    "available": True,
                    "ok": False,
                    "samples": [],
                    "summary": {},
                    "errors": [
                        f"controle de conformite : rendu HTML trop lent (> {timeout} s pour {len(times)} images) — film trop lourd pour la CI ?"
                    ],
                }
            if p.returncode != 0:
                tail = (p.stderr or p.stdout or "").strip().splitlines()[-3:]
                return {
                    "available": True,
                    "ok": False,
                    "samples": [],
                    "summary": {},
                    "errors": ["le film HTML ne se rend plus (still.mjs a echoue) : " + " | ".join(tail)[:300]],
                }
            stills = [stills_dir / f"s_{ts}.jpg" for ts in times_s]
        rows: list[dict] = []
        for ts, t, still in zip(times_s, times, stills):
            if not still.is_file():
                return {
                    "available": True,
                    "ok": False,
                    "samples": rows,
                    "summary": {},
                    "errors": [f"image de reference manquante pour t={ts}"],
                }
            frame = tmp / f"f_{ts}.png"
            _extract_frame(short, t, frame)
            c = _compare(still, frame)
            rows.append({"t": t, **c})
        n_vals = sorted(r["nmad"] for r in rows)
        med = n_vals[len(n_vals) // 2] if n_vals else 0.0
        worst = max(rows, key=lambda r: r["nmad"]) if rows else {"nmad": 0.0, "mad": 0.0, "chroma_mad": 0.0, "t": 0.0}
        max_chroma = max((float(r.get("chroma_mad", 0.0)) for r in rows), default=0.0)
        errors: list[str] = []
        if med > MEDIAN_NMAD or worst["nmad"] > MAX_NMAD:
            errors.append(
                "le mp4 ne correspond pas au film HTML (ecart normalise median %.2f / max %.2f a t=%.2f s ; "
                "limites %.2f / %.2f) — diaporama, images cles fixes, sous-titres figes ou video non rendue par video.mjs ?"
                % (med, worst["nmad"], worst["t"], MEDIAN_NMAD, MAX_NMAD)
            )
        if max_chroma > MAX_CHROMA_MAD:
            errors.append(
                f"chroma du mp4 differente du film HTML (ecart moyen Cb/Cr max {max_chroma:.1f} > {MAX_CHROMA_MAD}) "
                "— video desaturee, noir et blanc ou etalonnage different du rendu HTML"
            )
        return {
            "available": True,
            "ok": not errors,
            "errors": errors,
            "samples": rows,
            "summary": {
                "median_nmad": round(med, 3),
                "max_nmad": worst["nmad"],
                "max_at_s": worst["t"],
                "max_chroma_mad": round(max_chroma, 2),
                "samples": len(rows),
                "limit_max": MAX_NMAD,
                "limit_median": MEDIAN_NMAD,
                "limit_chroma": MAX_CHROMA_MAD,
            },
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--lib", default=None)
    ap.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    ap.add_argument("--ref-frames", nargs="+", default=None, help="images de reference pre-capturees")
    ap.add_argument(
        "--ref-times",
        nargs="+",
        type=float,
        default=None,
        help="instants (s) des images --ref-frames (defaut : instants echantillonnes)",
    )
    args = ap.parse_args()
    if args.ref_times and not args.ref_frames:
        print("--ref-times exige --ref-frames", file=sys.stderr)
        return 2
    run_dir = Path(args.run_dir)
    short = run_dir / "deliverable" / "short.mp4"
    if not short.is_file():
        print("short.mp4 manquant", file=sys.stderr)
        return 1
    media = MediaContext.open(short)
    res = check_conformance(
        run_dir,
        media.duration,
        args.lib,
        args.samples,
        media=media,
        ref_frames=args.ref_frames,
        ref_times=args.ref_times,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res.get("available"):
        print("CONFORMITE: NON VERIFIEE —", res.get("reason"))
        return 0
    if res.get("ok"):
        print("CONFORMITE: PASS")
        return 0
    for e in res.get("errors", []):
        print("  -", e, file=sys.stderr)
    print("CONFORMITE: FAIL", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
