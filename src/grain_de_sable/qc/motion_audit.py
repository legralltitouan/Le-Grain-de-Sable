"""Audit dur du mouvement du film rendu (extrait du module qc.review_sheets, Lot 6).

Corrections :
  - si events.json n'a aucun ``shot``, l'audit ECHOUE (plus de saut silencieux) ;
  - la bande des sous-titres (y > 0.72 * H) est MASQUEE avant toute mesure : un plan fige
    dont seuls les sous-titres changent ne gagne plus de faux mouvement ;
  - aucune sortie brutale (``sys.exit``) : exceptions propres ``MediaError``.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .media_context import (
    FRAME_H,
    FRAME_W,
    SUBTITLE_MASK_RATIO,
    MediaContext,
    MediaError,
    mask_frame,
)

EMPTY_HARD_STD = 11.0  # ecart-type de luminance sous lequel l'image est vraiment vide
EMPTY_HARD_DOM = 0.85  # part de pixels colles a la mediane au-dela de laquelle l'image est unie
LOW_MOTION_DIFF = 3.0  # difference moyenne (0-255) entre debut et fin de plan = plan quasi fixe
MIN_MOVING_SHOTS_RATIO = 0.75  # au moins 75 % des plans doivent avoir un vrai mouvement
STATIC_COVER_MAX_RATIO = 0.12  # part max de la duree totale en plages fixes
STATIC_RUN_MAX_S = 2.5  # duree max d'une seule plage fixe
EMPTY_MAX_RATIO = 0.05  # part max d'images vraiment vides
EMPTY_RUN_MAX_FRAMES = 3  # 3 images vraiment vides consecutives (1,5 s) = plan vide
AUDIT_EVERY_S = 0.5  # pas d'echantillonnage de l'audit


def frame_stats_bytes(masked: bytes) -> tuple[float, float]:
    """(ecart-type, part dominante) d'une image grise deja masquee."""
    px = list(masked)
    if not px:
        return 0.0, 1.0
    sd = statistics.pstdev(px)
    med = statistics.median(px)
    dom = sum(1 for x in px if abs(x - med) <= 8) / len(px)
    return sd, dom


def diff_bytes(a: bytes, b: bytes) -> float:
    """Difference moyenne (0-255) entre deux images grises masquees."""
    n = max(1, min(len(a), len(b)))
    return sum(abs(x - y) for x, y in zip(a, b)) / n


def find_static_runs(
    diffs: Sequence[float],
    every: float,
    *,
    diff_threshold: float = 0.8,
    min_dur: float = 1.5,
    duration: float | None = None,
) -> list[dict[str, float]]:
    """Plages d'images identiques (``diffs[i]`` = diff entre l'image i et i-1 ; diffs[0] ignoree)."""
    runs: list[dict[str, float]] = []
    run_len = 0
    start_idx = 0
    for i, diff in enumerate(diffs):
        if i > 0 and diff < diff_threshold:
            if run_len == 0:
                start_idx = i - 1
            run_len += 1
        else:
            if run_len > 0 and (run_len + 1) * every >= min_dur:
                runs.append({"start": round(start_idx * every, 2), "end": round(i * every, 2)})
            run_len = 0
    if run_len > 0 and (run_len + 1) * every >= min_dur:
        end = round(duration, 2) if duration is not None else round(len(diffs) * every, 2)
        runs.append({"start": round(start_idx * every, 2), "end": end})
    return runs


def load_shots(events_path: Path, duration: float) -> list[tuple[float, float]]:
    """Plans (t, t1) de events.json (format {'dur':.., 'ev':[...]} ou liste d'evenements)."""
    try:
        data = json.loads(Path(events_path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    items = data.get("ev") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    raw: list[tuple[float, float | None]] = []
    for e in items:
        if isinstance(e, dict) and e.get("type") == "shot" and e.get("t") is not None:
            try:
                t0 = float(e["t"])
            except (TypeError, ValueError):
                continue
            t1_val = e.get("t1")
            t1: float | None = None
            if t1_val is not None:
                try:
                    t1 = float(t1_val)
                except (TypeError, ValueError):
                    t1 = None
            raw.append((t0, t1))
    raw.sort(key=lambda item: item[0])
    shots: list[tuple[float, float]] = []
    for i, (a, b) in enumerate(raw):
        if b is None:
            b = raw[i + 1][0] if i + 1 < len(raw) else duration
        if b > a:
            shots.append((a, b))
    return shots


def load_cut_times(events_path: Path, duration: float) -> list[float]:
    """Instants de coupe/transition documentes dans events.json (debut de chaque plan apres le 1er, transitions)."""
    cuts = [a for a, _b in load_shots(events_path, duration) if a > 0.05]
    try:
        data = json.loads(Path(events_path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return sorted({round(c, 3) for c in cuts if c > 0})
    items = data.get("ev") if isinstance(data, dict) else data
    if isinstance(items, list):
        for e in items:
            if not isinstance(e, dict):
                continue
            if str(e.get("type") or "").lower() in ("transition", "cut", "wipe"):
                try:
                    cuts.append(float(e["t"]))
                except (KeyError, TypeError, ValueError):
                    continue
    return sorted({round(c, 3) for c in cuts if c > 0 and (duration <= 0 or c < duration)})


def audit_motion(
    video: Path | str,
    events_path: Path | str,
    *,
    media: MediaContext | None = None,
    every: float = AUDIT_EVERY_S,
    width: int = FRAME_W,
    height: int = FRAME_H,
) -> dict[str, Any]:
    """Mesure sur le mp4 rendu : plans quasi fixes, plages fixes, images vraiment vides.

    La bande sous-titre (y > 0.72 * H) est masquee. Leve ``MediaError`` si la video est
    illisible ; retourne des erreurs si des ``shot`` manquent dans events.json.
    """
    video = Path(video)
    ctx = media if media is not None else MediaContext.open(video)
    dur = float(ctx.duration or 0.0)
    if dur <= 0:
        raise MediaError(f"duree illisible pour {video}")
    shots = load_shots(Path(events_path), dur)
    raw_frames = ctx.frames_gray(every=every, width=width, height=height)
    frames = [mask_frame(f, width, height, SUBTITLE_MASK_RATIO) for f in raw_frames]

    errors: list[str] = []
    if not shots:
        errors.append(
            "events.json : aucun evenement 'shot' (debut/fin de chaque plan) — impossible de mesurer le "
            "mouvement par plan (voir 4.3)"
        )
    if not frames:
        raise MediaError(f"aucune image decodee pour {video}")

    empty_flags: list[bool] = []
    diffs: list[float] = []
    prev: bytes | None = None
    for i, frame in enumerate(frames):
        t = round(i * every, 2)
        if t >= dur - 0.02:
            break
        sd, dom = frame_stats_bytes(frame)
        empty_flags.append(sd < EMPTY_HARD_STD or dom > EMPTY_HARD_DOM)
        diffs.append(diff_bytes(prev, frame) if prev is not None else 99.0)
        prev = frame
    if len(diffs) < len(frames):
        pass
    static_runs = find_static_runs(diffs, every, duration=dur)

    motions: list[dict[str, Any]] = []
    for k, (a, b) in enumerate(shots):
        if b - a < 1.2:
            continue
        ia = int(round((a + 0.4) / every))
        ib = int(round((b - 0.4) / every))
        ia = max(0, min(len(frames) - 1, ia))
        ib = max(0, min(len(frames) - 1, ib))
        if ib <= ia:
            continue
        md = diff_bytes(frames[ia], frames[ib])
        motions.append({"shot": k + 1, "start": round(a, 2), "end": round(b, 2), "motion": round(md, 1)})

    low = [m for m in motions if m["motion"] < LOW_MOTION_DIFF]
    moving_ratio = (1.0 - len(low) / len(motions)) if motions else 0.0
    static_cov = sum(r["end"] - r["start"] for r in static_runs)
    longest_static = max((r["end"] - r["start"] for r in static_runs), default=0.0)
    n_empty = sum(1 for x in empty_flags if x)
    empty_ratio = n_empty / max(1, len(empty_flags))
    empty_run = 0
    max_empty_run = 0
    for flag in empty_flags:
        empty_run = empty_run + 1 if flag else 0
        max_empty_run = max(max_empty_run, empty_run)

    if motions and moving_ratio < MIN_MOVING_SHOTS_RATIO:
        detail = ", ".join(f"S{m['shot']} ({m['motion']})" for m in low[:8])
        errors.append(
            f"film lent : {len(low)} plan(s) sur {len(motions)} sont quasi fixes (mouvement < {LOW_MOTION_DIFF} : "
            f"{detail}) — chaque plan doit avoir une camera qui bouge (zoom, panoramique, travelling) ET des "
            "elements animes (personnages, objets, eau, traits) ; un plan fixe ou une planche qui glisse de "
            "quelques pixels = a refaire"
        )
    if static_runs and (static_cov / max(dur, 0.1) > STATIC_COVER_MAX_RATIO or longest_static >= STATIC_RUN_MAX_S):
        errors.append(
            f"plans fixes : {len(static_runs)} plage(s) sans aucun mouvement ({static_cov:.1f} s = "
            f"{100 * static_cov / max(dur, 0.1):.0f} % du film, max {longest_static:.1f} s) — chaque seconde "
            "doit bouger (camera + animation)"
        )
    if n_empty and (empty_ratio > EMPTY_MAX_RATIO or max_empty_run >= EMPTY_RUN_MAX_FRAMES):
        errors.append(
            f"images quasi vides : {n_empty} image(s) sur {len(empty_flags)} sans matiere (ecran presque uni, "
            f"std < {EMPTY_HARD_STD} ou {int(EMPTY_HARD_DOM * 100)} % d'une meme teinte ; suite la plus longue = "
            f"{max_empty_run * every:.1f} s) — chaque plan doit montrer un sujet identifiable (personnage, objet, "
            "lieu) et une matiere peinte ; remplace les fonds nus par un decor ou un sujet"
        )
    summary = {
        "shots": len(shots),
        "shots_measured": len(motions),
        "low_motion_shots": [m["shot"] for m in low],
        "min_motion": min((m["motion"] for m in motions), default=None),
        "median_motion": (round(statistics.median([m["motion"] for m in motions]), 1) if motions else None),
        "static_runs": len(static_runs),
        "static_coverage_s": round(static_cov, 1),
        "static_ratio": round(static_cov / max(dur, 0.1), 3),
        "empty_frames": n_empty,
        "empty_ratio": round(empty_ratio, 3),
        "max_empty_run_s": round(max_empty_run * every, 1),
        "limit_low_motion_ratio": round(1 - MIN_MOVING_SHOTS_RATIO, 2),
        "subtitle_mask_ratio": SUBTITLE_MASK_RATIO,
    }
    return {"available": True, "summary": summary, "errors": errors}
