#!/usr/bin/env python3
"""Controle de conformite du rendu d'un short (anti-diaporama).

Compare des images du `short.mp4` a des images rendues en direct par le film HTML
(`window.render(t)` via `core/render/still.mjs` de Lemo-Opuscar) aux memes instants.
Un film rendu image par image par `video.mjs` colle au rendu HTML ; un diaporama
(images cles fixes + zoom/pan ffmpeg), une video etrangere ou des sous-titres figes
ne collent pas et sont refuses.

La comparaison est normalisee (moyenne/contraste de chaque image) : un simple ecart
d'etalonnage ou de compression entre le mp4 et le HTML ne declenche pas d'alerte.

Usage : python3 scripts/video_qc.py --run-dir work/<run_id> [--lib ~/lemo-opuscar] [--samples 5]
Code 0 = PASS (ou controle impossible hors CI), code 1 = ecart trop grand.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from ..common.paths import find_lemo_lib
from ..common.subprocess_utils import probe_duration

SIZE = (270, 480)  # comparaison en basse resolution (moyenne les artefacts de compression)
MAX_NMAD = 0.35  # ecart normalise tolere pour UNE image (en ecarts-types ; 0 = identique)
MEDIAN_NMAD = 0.20  # ecart normalise median tolere
DEFAULT_SAMPLES = 5


def sample_times(duration: float, n: int = DEFAULT_SAMPLES, seed: str = "") -> list[float]:
    rng = random.Random(seed or "grain-de-sable")
    lo, hi = 1.8, max(2.0, duration - 1.8)
    ts = sorted(round(rng.uniform(lo, hi), 2) for _ in range(n))
    out: list[float] = []
    for t in ts:  # garde les instants espaces d'au moins 0,6 s
        if not out or t - out[-1] >= 0.6:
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


def _compare(path_a: Path, path_b: Path) -> dict:
    a = Image.open(path_a).convert("RGB").resize(SIZE, Image.Resampling.BILINEAR)
    b = Image.open(path_b).convert("RGB").resize(SIZE, Image.Resampling.BILINEAR)
    raw = sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3.0
    return {"nmad": round(_nmad(a, b), 3), "mad": round(raw, 2)}


def _extract_frame(short: Path, t: float, out: Path) -> None:
    cmd = [
        "ffmpeg",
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


def check_conformance(
    run_dir: Path, duration: float, lib: Path | str | None = None, samples: int = DEFAULT_SAMPLES, timeout: int = 1500
) -> dict:
    """Rend `samples` images du film HTML et les compare aux images du mp4 aux memes instants."""
    run_dir = Path(run_dir).resolve()
    film = run_dir / "deliverable" / "film"
    short = run_dir / "deliverable" / "short.mp4"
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
    times = sample_times(duration, samples, seed=str(run_dir.name))
    times_s = [f"{t:.2f}" for t in times]
    tmp = Path(tempfile.mkdtemp(prefix="videoqc_"))
    try:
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
        rows: list[dict] = []
        for ts, t in zip(times_s, times):
            still = stills_dir / f"s_{ts}.jpg"
            frame = tmp / f"f_{ts}.png"
            if not still.is_file():
                return {
                    "available": True,
                    "ok": False,
                    "samples": rows,
                    "summary": {},
                    "errors": [f"image de reference manquante pour t={ts} (still.mjs n'a rien ecrit)"],
                }
            _extract_frame(short, t, frame)
            c = _compare(still, frame)
            rows.append({"t": t, **c})
        n = sorted(r["nmad"] for r in rows)
        med = n[len(n) // 2] if n else 0.0
        worst = max(rows, key=lambda r: r["nmad"]) if rows else {"nmad": 0.0, "mad": 0.0, "t": 0.0}
        errors: list[str] = []
        if med > MEDIAN_NMAD or worst["nmad"] > MAX_NMAD:
            errors.append(
                "le mp4 ne correspond pas au film HTML (ecart normalise median %.2f / max %.2f a t=%.2f s ; "
                "limites %.2f / %.2f) — diaporama, images cles fixes, sous-titres figes ou video non rendue par video.mjs ?"
                % (med, worst["nmad"], worst["t"], MEDIAN_NMAD, MAX_NMAD)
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
                "samples": len(rows),
                "limit_max": MAX_NMAD,
                "limit_median": MEDIAN_NMAD,
            },
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--lib", default=None)
    ap.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    short = run_dir / "deliverable" / "short.mp4"
    if not short.is_file():
        print("short.mp4 manquant", file=sys.stderr)
        return 1
    dur = probe_duration(short)
    res = check_conformance(run_dir, dur, args.lib, args.samples)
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
