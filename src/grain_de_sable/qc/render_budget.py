#!/usr/bin/env python3
"""Estime le temps de rendu d'un film en mode CI (4 vCPU, pas de GPU) avant de lancer video.mjs.

1. Rend 5 images du film avec core/render/still.mjs de Lemo-Opuscar sous LEMO_ANGLE=swiftshader
   (le mode reel de la CI) -> cout d'une image seule + chargement de la page.
2. Lance le meme nombre de processus still.mjs EN PARALLELE (= --workers) sur d'autres instants
   du film -> mesure le cout reel d'une image quand les workers se partagent les 4 vCPU.
   (Sur les styles WebGL lourds, SwiftShader sature deja le CPU : 4 workers n'accelerent rien,
   voire ralentissent. L'ancienne estimation divisait par 4 sans mesurer : 10 min annoncees,
   45 min reelles.)
3. Estime le rendu complet = chargement + min(cout image seul, cout image parallele / workers)
   avec 5 % de marge, et recommande le nombre de workers.

Usage : python3 -m grain_de_sable.qc.render_budget --film work/<run>/deliverable/film
        [--dur 58] [--fps 24] [--workers 4] [--max-min 45] [--size 1080x1920] [--times 6 26 44]
Code 0 = budget OK, code 1 = trop lent (optimiser avant de lancer), code 2 = mesure impossible.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..common.paths import find_lemo_lib

DEFAULT_MAX_MIN = 45.0  # budget de rendu CI maximal (minutes)


def parse_events_duration(data: object) -> float | None:
    """Duree lue dans events.json au vrai schema {"dur": ..., "ev": [{"t", "t1"}, ...]} (B1)."""
    evs: list[object] = []
    dur_val: float | None = None
    if isinstance(data, dict):
        raw_dur = data.get("dur")
        if isinstance(raw_dur, (int, float)) and float(raw_dur) > 5:
            dur_val = float(raw_dur)
        raw_ev = data.get("ev")
        if isinstance(raw_ev, list):
            evs = raw_ev
    elif isinstance(data, list):
        evs = data
    ends: list[float] = []
    for e in evs:
        if not isinstance(e, dict):
            continue
        for key in ("t1", "end", "t"):
            val = e.get(key)
            if isinstance(val, (int, float)):
                ends.append(float(val))
    best = max(ends, default=0.0)
    candidates = [x for x in (dur_val, best) if x is not None and x > 5]
    return max(candidates) if candidates else None


def guess_duration(film: Path) -> float:
    for ev in (film / "out" / "events.json", film / "events.json"):
        if not ev.is_file():
            continue
        try:
            parsed = parse_events_duration(json.loads(ev.read_text(encoding="utf-8")))
            if parsed:
                return parsed
        except Exception:
            pass
    return 58.0


def parallel_frame_seconds(results: list[dict]) -> list[float]:
    """Cout reel par image en parallele : r["ms"] mesure par still.mjs (B2), pas wall - setup solo."""
    out: list[float] = []
    for r in results:
        ms = r.get("ms") or []
        if r.get("error") or not ms:
            continue
        out.append(max(0.05, float(ms[-1]) / 1000.0))
    return out


def run_still(
    lib: Path, film: Path, times: list[float], size: str, outdir: Path, env: dict, timeout: int = 1200
) -> dict:
    """Un processus still.mjs : renvoie wall (s), ms (liste par image) et l'erreur eventuelle."""
    cmd = [
        "node",
        str(lib / "core" / "render" / "still.mjs"),
        str(film),
        *[str(t) for t in times],
        "--size",
        size,
        "--out",
        str(outdir),
    ]
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            cmd,
            cwd=str(lib),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"wall": float(timeout), "ms": [], "error": f"still.mjs a depasse {timeout // 60} min"}
    wall = time.monotonic() - t0
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-3:]
        return {"wall": wall, "ms": [], "error": "still.mjs a echoue : " + " / ".join(tail)}
    ms = [int(m) for m in re.findall(r"(\d+)ms\s*$", p.stdout or "", re.M)]
    if not ms:
        return {"wall": wall, "ms": [], "error": "aucune mesure lue dans la sortie de still.mjs"}
    return {"wall": wall, "ms": ms, "error": ""}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--film", required=True)
    ap.add_argument("--dur", type=float, default=None)
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-min", type=float, default=DEFAULT_MAX_MIN)
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--times", nargs="+", type=float, default=None)
    args = ap.parse_args()
    film = Path(args.film).resolve()
    if not (film / "index.html").is_file():
        print(f"pas d'index.html dans {film}", file=sys.stderr)
        return 2
    from .deliverable import check_no_smil

    smil = check_no_smil(film / "index.html")
    if smil["errors"]:
        for msg in smil["errors"]:
            print(msg, file=sys.stderr)
        print("render_budget: estimation refusee tant que les balises SMIL <animate...> restent", file=sys.stderr)
        return 2
    lib = find_lemo_lib()
    if lib is None:
        print("Lemo-Opuscar introuvable (LEMO_LIB ou ~/lemo-opuscar)", file=sys.stderr)
        return 2
    dur = args.dur or guess_duration(film)
    workers = max(1, args.workers)
    if args.times:
        single_times = [round(float(t), 1) for t in args.times]
    else:
        single_times = [round(dur * f, 1) for f in (0.08, 0.25, 0.45, 0.65, 0.85)]
    env = dict(os.environ)
    env["LEMO_ANGLE"] = "swiftshader"
    frames = int(round(dur * args.fps))
    with tempfile.TemporaryDirectory(prefix="budget_") as td:
        tmp = Path(td)
        # 1) image seule (5 instants repartis sur le film)
        solo = run_still(lib, film, single_times, args.size, tmp / "solo", env)
        if solo["error"]:
            print(solo["error"], file=sys.stderr)
            return 2
        ms_sorted = sorted(solo["ms"])
        med = ms_sorted[len(ms_sorted) // 2]
        setup = max(0.0, solo["wall"] - sum(solo["ms"]) / 1000.0)
        t_single = med / 1000.0 * frames
        print(
            f"Film : {film.name} — {dur:.1f} s a {args.fps:g} i/s = {frames} images "
            f"(mode CI, SwiftShader, {workers} workers max)"
        )
        print("Images mesurees seules (ms) : " + " ".join(str(m) for m in solo["ms"]))
        print(f"Chargement de la page (polices, planches, bakes) : ~{setup:.0f} s ; mediane : {med} ms/image")

        # 2) sondage parallele : workers processus still.mjs en meme temps
        par_frames: list[float] = []
        par_error = ""
        if workers > 1:
            par_times = [round(dur * (0.12 + 0.76 * (i + 0.5) / workers), 1) for i in range(workers)]
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [
                    ex.submit(run_still, lib, film, [t], args.size, tmp / f"par{i}", env)
                    for i, t in enumerate(par_times)
                ]
                results = [f.result() for f in futs]
            errors = [r["error"] for r in results if r["error"]]
            if errors:
                par_error = errors[0]
            else:
                par_frames = parallel_frame_seconds(results)
                if not par_frames:
                    par_error = 'aucune mesure r["ms"] dans le sondage parallele'
                print(
                    "Images en parallele (s/image, "
                    + str(workers)
                    + " processus) : "
                    + " ".join(f"{x:.1f}" for x in par_frames)
                )
        if par_frames:
            pf = sorted(par_frames)
            par_med = pf[len(pf) // 2]
            par_max = pf[-1]
            t_par = par_max * frames / workers  # worker le plus lent
            t_par_med = par_med * frames / workers
            speedup = t_single / max(1e-9, t_par_med)
            est_s = min(t_single, t_par)
            est_min = (setup + 1.05 * est_s) / 60.0
            lo_min = (setup + 1.05 * min(t_single, t_par_med)) / 60.0
            hi_min = (setup + 1.05 * max(t_single, t_par)) / 60.0
            rec_workers = workers if speedup >= 1.3 else 1
            print(
                f"Gain des workers : x{speedup:.1f} vs 1 processus"
                + ("" if speedup >= 1.3 else " (aucun gain : le CPU est deja sature)")
            )
            print(
                f"Rendu complet estime : {est_min:.1f} min (fourchette {lo_min:.1f}–{hi_min:.1f} min, budget {args.max_min:g} min)"
            )
        else:
            if par_error:
                print(f"sondage parallele impossible ({par_error}) -> estimation sans gain des workers")
            est_min = (setup + 1.05 * t_single) / 60.0
            lo_min = hi_min = est_min
            rec_workers = 1
            print(f"Rendu complet estime (pessimiste) : {est_min:.1f} min (budget {args.max_min:g} min)")
        print(f"Workers recommandes : {rec_workers}")
        if est_min <= args.max_min:
            print("BUDGET RENDU : OK — lancer video.mjs en arriere-plan maintenant :")
            print(
                f'  node core/render/video.mjs "{film}" --fps {args.fps:g} --workers {rec_workers} '
                f'--size {args.size} --out "{film / "out" / "video.mp4"}"'
            )
            return 0
        print("BUDGET RENDU : TROP LENT — optimiser AVANT de lancer :")
        print("  - style WebGL (crayon-book, etc.) : SwiftShader sature les 4 vCPU ; 1 worker suffit.")
        print("    Baker les couches fixes (papier, cire, lavis hors action) en images une fois, ne garder")
        print("    qu'une passe WebGL par image, ss=1 ; ne recolorer le lavis que quand il est actif.")
        print(
            "  - pre-peindre les plans fixes une fois (canvas hors ecran / drawImage) et ne redessiner par image que ce qui bouge"
        )
        print("  - pas de ctx.filter blur / shadowBlur plein ecran par image ; pas de WebGL lourd recree")
        print("  - style impasto : utiliser assets/kits/impasto/ (planches bakees, ~0,17 s/image en local)")
        print("  - interdit : baisser les i/s sous 24 ou livrer des images fixes ; garder 1080x1920.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
