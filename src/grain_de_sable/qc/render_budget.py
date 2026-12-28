#!/usr/bin/env python3
"""Estime le temps de rendu d'un film en mode CI (4 vCPU, pas de GPU) avant de lancer video.mjs.

1. Rend une rafale d'images consecutives du film avec core/render/still.mjs de Lemo-Opuscar sous
   LEMO_ANGLE=swiftshader (le mode reel de la CI) : 1 image de warmup (exclue) + BURST_FRAMES
   images consecutives a 1/fps dans un meme plan -> cout net d'une image stabilisee, comme
   video.mjs qui enchaine les frames d'un plan. Le chargement de la page est deduit du wall
   moins toutes les images mesurees (warmup compris) : pas de cout fixe gonfle.
2. Lance workers processus still.mjs EN PARALLELE, chacun avec 1 warmup + 1 image nette dans un
   plan (a l'ecart des coupes) -> cout reel par image sous contention (le warmup evite de
   mesurer le demarrage froid d'un worker).
3. Estime le rendu complet = chargement + 5 % de marge, compare 1 worker et workers, et
   recommande workers des que le gain net atteint MIN_WORKER_GAIN (ex. 2-4 workers sur 4 vCPU).

Usage : python3 -m grain_de_sable.qc.render_budget --film work/<run>/deliverable/film
        [--dur 58] [--fps 24] [--workers 4] [--max-min 45] [--size 1080x1920] [--times 6 26 44]
Code 0 = budget OK, code 1 = trop lent (optimiser avant de lancer), code 2 = mesure impossible.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..common.paths import find_lemo_lib
from .motion_audit import load_cut_times

DEFAULT_MAX_MIN = 45.0  # budget de rendu CI maximal (minutes)
MIN_WORKER_GAIN = 1.15  # gain net minimal (temps 1 worker / temps N workers) pour recommander N workers
WARMUP_FRAMES = 1  # premiere image d'un process still.mjs : demarrage/JIT/bake, exclue du cout net
BURST_FRAMES = 4  # images consecutives mesurees apres le warmup (comme video.mjs dans un plan)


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


def steady_frame_seconds(ms: list[object], warmup: int = WARMUP_FRAMES) -> float | None:
    """Cout net d'une image (s) : mediane des ms utiles, la 1re image froide (warmup) est exclue."""
    vals = [float(m) / 1000.0 for m in (ms or []) if isinstance(m, (int, float)) and float(m) > 0]
    if not vals:
        return None
    if warmup > 0 and len(vals) > warmup:
        vals = vals[warmup:]
    return max(0.05, float(statistics.median(vals)))


def parallel_frame_seconds(results: list[dict], warmup: int = WARMUP_FRAMES) -> list[float]:
    """Cout net par image de chaque worker en parallele (s/image, warmup exclu)."""
    out: list[float] = []
    for r in results:
        if r.get("error"):
            continue
        sec = steady_frame_seconds(r.get("ms") or [], warmup=warmup)
        if sec is not None:
            out.append(sec)
    return out


def net_setup_seconds(wall_s: float, ms: list[object]) -> float:
    """Cout fixe net (s) : wall moins TOUTES les images rendues (warmup compris) -> pas de gonflement."""
    rendered = sum(float(m) for m in (ms or []) if isinstance(m, (int, float))) / 1000.0
    return max(0.0, float(wall_s) - rendered)


def _away_from_cuts(t: float, cuts: list[float], duration: float, pad: float = 0.4) -> float:
    """Decale un instant s'il tombe a +/- pad d'une coupe documentee (reste dans un plan)."""
    for _ in range(8):
        near = [c for c in cuts if abs(t - c) < pad]
        if not near:
            break
        t = min(duration - pad, max(pad, max(near) + pad + 0.1))
    return round(max(0.05, min(duration - 0.05, t)), 3)


def solo_probe_times(duration: float, fps: float, cuts: list[float] | None = None) -> list[float]:
    """1 warmup + BURST_FRAMES images consecutives au milieu d'un plan (pas en pleine transition)."""
    dt = 1.0 / max(1.0, float(fps))
    mid = _away_from_cuts(duration * 0.5, cuts or [], duration)
    t0 = round(max(dt, min(duration - dt, mid - (BURST_FRAMES / 2.0) * dt)), 3)
    frames = [round(min(duration - dt, t0 + i * dt), 3) for i in range(BURST_FRAMES)]
    return [round(max(0.0, frames[0] - dt), 3)] + frames


def estimate_render(
    frames: int,
    solo_frame_s: float,
    setup_s: float,
    *,
    par_frames: list[float] | None = None,
    workers: int = 4,
    overhead: float = 1.05,
    min_gain: float = MIN_WORKER_GAIN,
) -> dict:
    """Estimation en secondes + workers recommandes (gain net vs 1 worker, cout fixe non double)."""
    frames = max(0, int(frames))
    solo_total = solo_frame_s * frames
    est_one = setup_s + overhead * solo_total
    out = {
        "frames": frames,
        "solo_frame_s": round(solo_frame_s, 4),
        "setup_s": round(setup_s, 2),
        "t_single_s": round(solo_total, 2),
        "par_frame_s": None,
        "t_workers_s": None,
        "gain": 1.0,
        "workers": 1,
        "est_s": est_one,
        "lo_s": est_one,
        "hi_s": est_one,
    }
    if workers > 1 and par_frames:
        pf = sorted(float(x) for x in par_frames)
        par_med = float(statistics.median(pf))
        par_max = pf[-1]
        t_par = par_med * frames / workers
        t_par_max = par_max * frames / workers
        est_w = setup_s + overhead * t_par
        gain = est_one / max(1e-9, est_w)
        out.update(
            par_frame_s=round(par_med, 4),
            t_workers_s=round(t_par, 2),
            gain=round(gain, 3),
        )
        if gain >= min_gain and est_w < est_one:
            out.update(
                workers=workers,
                est_s=est_w,
                lo_s=setup_s + overhead * min(solo_total, t_par),
                hi_s=setup_s + overhead * max(solo_total, t_par_max),
            )
        else:
            out.update(workers=1, est_s=est_one, lo_s=est_one, hi_s=est_one)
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
    events_path = film / "events.json"
    cuts = load_cut_times(events_path, dur) if events_path.is_file() else []
    dt = 1.0 / max(1.0, float(args.fps))
    if args.times:
        given = [round(float(t), 1) for t in args.times]
        single_times = [round(max(0.0, given[0] - dt), 3)] + given
    else:
        single_times = solo_probe_times(dur, args.fps, cuts)
    env = dict(os.environ)
    env["LEMO_ANGLE"] = "swiftshader"
    frames = int(round(dur * args.fps))
    with tempfile.TemporaryDirectory(prefix="budget_") as td:
        tmp = Path(td)
        # 1) rafale d'images consecutives : 1 warmup + BURST_FRAMES images nettes
        solo = run_still(lib, film, single_times, args.size, tmp / "solo", env)
        if solo["error"]:
            print(solo["error"], file=sys.stderr)
            return 2
        solo_net = steady_frame_seconds(solo["ms"], warmup=WARMUP_FRAMES)
        if solo_net is None:
            print("aucune mesure exploitable dans la rafale solo", file=sys.stderr)
            return 2
        # cout fixe net : wall moins TOUTES les images rendues (warmup compris), pas de gonflement
        setup = net_setup_seconds(solo["wall"], solo["ms"])
        med = int(round(solo_net * 1000))
        print(
            f"Film : {film.name} — {dur:.1f} s a {args.fps:g} i/s = {frames} images "
            f"(mode CI, SwiftShader, {workers} workers max)"
        )
        print("Images mesurees seules (ms, 1re = warmup exclu du calcul) : " + " ".join(str(m) for m in solo["ms"]))
        print(f"Chargement de la page (polices, planches, bakes) : ~{setup:.0f} s ; mediane nette : {med} ms/image")

        # 2) sondage parallele : chaque worker rend 1 warmup + 1 image nette dans un plan
        par_frames: list[float] = []
        par_error = ""
        if workers > 1:
            spots = [_away_from_cuts(dur * (0.12 + 0.76 * (i + 0.5) / workers), cuts, dur) for i in range(workers)]
            par_times = [[t, round(min(dur - 0.05, t + dt), 3)] for t in spots]
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [
                    ex.submit(run_still, lib, film, ts, args.size, tmp / f"par{i}", env)
                    for i, ts in enumerate(par_times)
                ]
                results = [f.result() for f in futs]
            errors = [r["error"] for r in results if r["error"]]
            if errors:
                par_error = errors[0]
            else:
                par_frames = parallel_frame_seconds(results, warmup=WARMUP_FRAMES)
                if not par_frames:
                    par_error = 'aucune mesure r["ms"] dans le sondage parallele'
                print(
                    "Images en parallele (s/image nettes, "
                    + str(workers)
                    + " processus) : "
                    + " ".join(f"{x:.2f}" for x in par_frames)
                )

        est = estimate_render(frames, solo_net, setup, par_frames=par_frames or None, workers=workers)
        if par_frames:
            suffix = "" if est["workers"] > 1 else " (gain insuffisant : garder 1 worker)"
            print(f"Gain des workers : x{est['gain']:.1f} vs 1 processus{suffix}")
            print(
                f"Rendu complet estime : {est['est_s'] / 60.0:.1f} min "
                f"(fourchette {est['lo_s'] / 60.0:.1f}–{est['hi_s'] / 60.0:.1f} min, budget {args.max_min:g} min)"
            )
        else:
            if par_error:
                print(f"sondage parallele impossible ({par_error}) -> estimation sans gain des workers")
            print(f"Rendu complet estime (pessimiste) : {est['est_s'] / 60.0:.1f} min (budget {args.max_min:g} min)")
        rec_workers = int(est["workers"])
        print(f"Workers recommandes : {rec_workers}")
        if est["est_s"] / 60.0 <= args.max_min:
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
