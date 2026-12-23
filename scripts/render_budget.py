#!/usr/bin/env python3
"""Estime le temps de rendu d'un film en mode CI (4 vCPU, pas de GPU) avant de lancer video.mjs.

Rend 3 images du film avec core/render/still.mjs de Lemo-Opuscar sous LEMO_ANGLE=swiftshader
(le mode reel de la CI) et extrapole le temps du rendu complet image par image.

Usage : python3 scripts/render_budget.py --film work/<run>/deliverable/film
        [--dur 58] [--fps 24] [--workers 4] [--max-min 35] [--size 1080x1920] [--times 6 26 44]
Code 0 = budget OK, code 1 = trop lent (optimiser avant de lancer), code 2 = mesure impossible.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def find_lib() -> Path | None:
    p = Path(os.environ.get("LEMO_LIB") or str(Path.home() / "lemo-opuscar")).expanduser()
    return p if (p / "core" / "render" / "still.mjs").is_file() else None


def guess_duration(film: Path) -> float:
    for ev in (film / "out" / "events.json", film / "events.json"):
        if not ev.is_file():
            continue
        try:
            import json
            data = json.loads(ev.read_text(encoding="utf-8"))
            ends = [float(e.get("end") or e.get("t") or 0) for e in (data if isinstance(data, list) else data.get("events", []))]
            if ends and max(ends) > 5:
                return max(ends)
        except Exception:
            pass
    return 58.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--film", required=True)
    ap.add_argument("--dur", type=float, default=None)
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-min", type=float, default=35.0)
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--times", nargs="+", type=float, default=None)
    args = ap.parse_args()
    film = Path(args.film).resolve()
    if not (film / "index.html").is_file():
        print(f"pas d'index.html dans {film}", file=sys.stderr)
        return 2
    lib = find_lib()
    if lib is None:
        print("Lemo-Opuscar introuvable (LEMO_LIB ou ~/lemo-opuscar)", file=sys.stderr)
        return 2
    dur = args.dur or guess_duration(film)
    times = args.times or [round(dur * 0.12, 1), round(dur * 0.45, 1), round(dur * 0.8, 1)]
    env = dict(os.environ)
    env["LEMO_ANGLE"] = "swiftshader"
    with tempfile.TemporaryDirectory(prefix="budget_") as td:
        cmd = ["node", str(lib / "core" / "render" / "still.mjs"), str(film), *[str(t) for t in times],
               "--size", args.size, "--out", td]
        t0 = time.monotonic()
        try:
            p = subprocess.run(cmd, cwd=str(lib), env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=1800)
        except subprocess.TimeoutExpired:
            print("mesure impossible : still.mjs a depasse 30 min (film beaucoup trop lourd)", file=sys.stderr)
            return 1
        wall = time.monotonic() - t0
        if p.returncode != 0:
            tail = (p.stderr or p.stdout or "").strip().splitlines()[-4:]
            print("still.mjs a echoue :\n  " + "\n  ".join(tail), file=sys.stderr)
            return 2
        ms = [int(m) for m in re.findall(r"(\d+)ms\s*$", p.stdout or "", re.M)]
        if not ms:
            print("aucune mesure lue dans la sortie de still.mjs", file=sys.stderr)
            return 2
        ms_sorted = sorted(ms)
        med = ms_sorted[len(ms_sorted) // 2]
        frames = int(round(dur * args.fps))
        # chargement de la page (polices, planches, bakes) = temps total - rendu des images ; chaque worker recharge la page
        setup = max(0.0, wall - sum(ms) / 1000.0)
        setup_scale = 1.0 if args.workers <= 1 else 1.5
        est_min = (setup * setup_scale + med / 1000.0 * frames / max(1, args.workers)) / 60.0
        print(f"Film : {film.name} — {dur:.1f} s a {args.fps:g} i/s = {frames} images, {args.workers} workers (mode CI, SwiftShader)")
        print("Images mesurees (ms) : " + " ".join(str(m) for m in ms))
        print(f"Chargement de la page (polices, planches, bakes) : ~{setup:.0f} s")
        print(f"Mediane : {med} ms/image -> rendu complet estime : {est_min:.1f} min (budget {args.max_min:g} min)")
        if est_min <= args.max_min:
            print("BUDGET RENDU : OK — lancer video.mjs en arriere-plan maintenant.")
            return 0
        print("BUDGET RENDU : TROP LENT — optimiser AVANT de lancer :")
        print("  - pre-peindre les plans fixes une fois (canvas hors ecran / drawImage) et ne redessiner par image que ce qui bouge")
        print("  - pas de ctx.filter blur / shadowBlur plein ecran par image ; pas de WebGL lourd recree")
        print("  - style impasto : utiliser assets/kits/impasto/ (planches bakees, ~0,17 s/image en local)")
        print("  - verifier aussi le nombre de workers : la CI publique a 4 vCPU (--workers 4)")
        print("  - style WebGL : baisser ss a 1 (et eventuellement baker les planches), garder 1080x1920 ;")
        print("  - interdit : baisser les i/s sous 24 ou livrer des images fixes.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
