#!/usr/bin/env python3
"""Revue de la video rendue : planches contact horodatees + arrets sur image.

Extrait une image du MP4 toutes les `--every` secondes, compose des planches contact
(grille 4x4 par defaut, chaque tuile horodatee) pour que l'agent regarde tout le film
mouvement par mouvement, et signale :
  - les images quasi vides (peu de contraste : ecran presque uni / noir) ;
  - les plans fixes (plusieurs images consecutives identiques = plan immobile) ;
  - les images demandees en pleine resolution (`--stills t1,t2,...`).

L'audit dur du mouvement (plans fixes, images vides, masque sous-titre y > 0.72 * H) vit
dans ``motion_audit.py`` ; ce module ne produit que les planches et les stills.

Usage :
  python3 -m grain_de_sable.qc.review_sheets --video film/out/video.mp4 --out film/out/revue_video \\
      [--every 0.5] [--cols 4] [--rows 4] [--width 360] [--prefix sheet] \\
      [--stills "1.5,3.0,18.9"] [--stills-dir film/out/keys/passe3]

Sorties : <out>/<prefix>_NN.jpg, <out>/report.json, <stills-dir>/t_<T>.jpg (si --stills).
Code 0 si l'analyse a reussi (les alertes sont des indices a verifier a l'oeil, pas un verdict).

Preflight rapide des stills (avant le 1er rendu video) : ``preflight_frames()`` /
``gds qc --preflight-frames <dir>`` inspecte les 4 bordures exterieures (12 px) pour detecter les
bandes nues / fonds trop courts sous zoom camera. Overscan obligatoire :
``fillRect(-200, -200, 1480, 2320)`` hors camera.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as exc:  # noqa: BLE001
    sys.exit(f"review_sheets: Pillow requis (pip install Pillow) : {exc}")

from ..common.paths import MissingBinaryError, find_bin
from ..common.subprocess_utils import probe_duration
from .motion_audit import find_static_runs, load_cut_times

EMPTY_STD = 14.0  # ecart-type de luminance sous lequel l'image est jugee quasi vide
EMPTY_DOM = 0.80  # part de pixels colles a la mediane au-dela de laquelle l'image est quasi unie
STATIC_DIFF = 0.8  # difference moyenne (0-255) sous laquelle deux images sont identiques
ALERT_STATIC_S = 1.5  # duree a partir de laquelle une suite d'images identiques est un plan fixe
CUT_EMPTY_MARGIN_S = 0.18  # fenetre +/- autour d'une coupe documentee ou l'alerte 'quasi vide' est ignoree

# Preflight des stills : bandes exterieures nues (fond trop court sous zoom camera).
BORDER_BAND_PX = 12  # epaisseur inspectee sur chaque bord
BORDER_FLAT_STD = 4.0  # ecart-type de luminance sous lequel la bande est quasi unie
BORDER_FLAT_DOM = 0.96  # part de pixels colles a la mediane d'une bande quasi unie
BORDER_INNER_STD = 10.0  # la bande interieure voisine est detaillee -> bord nu probable
BORDER_INNER_DELTA = 14.0  # ou sa luminance mediane differe nettement du bord
BORDER_EDGES = ("haut", "bas", "gauche", "droite")
OVERSCAN_HINT = "fillRect(-200, -200, 1480, 2320)"


def _bin(name: str) -> str:
    env_var = {"ffmpeg": "FFMPEG", "ffprobe": "FFPROBE"}.get(name)
    try:
        return find_bin(name, f"{name}.exe", env_var=env_var)
    except MissingBinaryError as exc:
        sys.exit(f"review_sheets: {exc}")


def extract_frames(video: Path, tmp: Path, fps: float, width: int) -> list[Path]:
    ffmpeg = _bin("ffmpeg")
    vf = f"fps={fps:.6f},scale={width}:-2"
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video),
        "-vf",
        vf,
        "-q:v",
        "3",
        str(tmp / "f_%05d.jpg"),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        sys.exit(f"review_sheets: ffmpeg a echoue : {(p.stderr or '')[-400:]}")
    return sorted(tmp.glob("f_*.jpg"))


def frame_stats(img: Image.Image) -> tuple[float, float]:
    small = img.convert("L").resize((36, 64), Image.Resampling.BILINEAR)
    px = list(small.tobytes())
    sd = statistics.pstdev(px)
    med = statistics.median(px)
    dom = sum(1 for x in px if abs(x - med) <= 8) / max(1, len(px))
    return sd, dom


def thumb_diff(a: Image.Image, b: Image.Image) -> float:
    sa = a.convert("L").resize((36, 64), Image.Resampling.BILINEAR).tobytes()
    sb = b.convert("L").resize((36, 64), Image.Resampling.BILINEAR).tobytes()
    return sum(abs(x - y) for x, y in zip(sa, sb)) / max(1, len(sa))


def _luma_stats(crop: Image.Image) -> tuple[float, float, float]:
    px = crop.convert("L").tobytes()
    if not px:
        return 0.0, 1.0, 0.0
    vals = list(px)
    sd = statistics.pstdev(vals)
    med = float(statistics.median(vals))
    dom = sum(1 for v in vals if abs(v - med) <= 8) / len(vals)
    return sd, dom, med


def check_borders(img: Image.Image, band: int = BORDER_BAND_PX) -> dict:
    """Inspecte les 4 bordures exterieures (12 px) : bande quasi unie differente de l'interieur = nue."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    b = max(1, min(int(band), w // 4, h // 4))
    deep = 3 * b  # bande interieure elargie : detecte une bande nue jusqu'a ~36 px
    boxes = {
        "haut": ((0, 0, w, b), (0, b, w, min(h, deep))),
        "bas": ((0, h - b, w, h), (0, max(0, h - deep), w, h - b)),
        "gauche": ((0, 0, b, h), (b, 0, min(w, deep), h)),
        "droite": ((w - b, 0, w, h), (max(0, w - deep), 0, w - b, h)),
    }
    edges: dict[str, dict] = {}
    bare_edges: list[str] = []
    for name in BORDER_EDGES:
        outer_box, inner_box = boxes[name]
        sd, dom, med = _luma_stats(rgb.crop(outer_box))
        in_sd, _in_dom, in_med = _luma_stats(rgb.crop(inner_box))
        inner_delta = abs(med - in_med)
        bare = (
            sd <= BORDER_FLAT_STD
            and dom >= BORDER_FLAT_DOM
            and (in_sd >= BORDER_INNER_STD or inner_delta >= BORDER_INNER_DELTA)
        )
        edges[name] = {
            "std": round(sd, 2),
            "dominant": round(dom, 2),
            "inner_std": round(in_sd, 2),
            "inner_delta": round(inner_delta, 1),
            "bare": bare,
        }
        if bare:
            bare_edges.append(name)
    return {"ok": not bare_edges, "band_px": b, "edges": edges, "bare_edges": bare_edges}


def preflight_frames(frames_dir: Path, band: int = BORDER_BAND_PX) -> dict:
    """Check rapide des stills (4 bordures 12 px) avant le 1er rendu video."""
    d = Path(frames_dir)
    if not d.is_dir():
        return {"ok": False, "frames": 0, "errors": [f"dossier introuvable : {d}"], "results": []}
    files = sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not files:
        return {
            "ok": False,
            "frames": 0,
            "errors": [f"aucune image .jpg/.png dans {d}"],
            "results": [],
        }
    errors: list[str] = []
    results: list[dict] = []
    for p in files:
        try:
            with Image.open(p) as im:
                res = check_borders(im, band=band)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{p.name} : image illisible ({exc})")
            results.append({"file": p.name, "ok": False, "bare_edges": [], "error": str(exc)})
            continue
        results.append({"file": p.name, "ok": res["ok"], "bare_edges": res["bare_edges"], "edges": res["edges"]})
        if res["bare_edges"]:
            errors.append(
                f"{p.name} : bande(s) nue(s) sur bord {', '.join(res['bare_edges'])} "
                f"({res['band_px']} px) — fond trop court sous zoom camera ; etends le decor hors cadre "
                f"({OVERSCAN_HINT} hors camera)"
            )
    return {
        "ok": not errors,
        "frames": len(files),
        "band_px": band,
        "errors": errors,
        "results": results,
        "thresholds": {
            "flat_std": BORDER_FLAT_STD,
            "flat_dominant": BORDER_FLAT_DOM,
            "inner_std": BORDER_INNER_STD,
            "inner_delta": BORDER_INNER_DELTA,
        },
    }


def filter_empty_alerts(
    frames: list[dict], cuts: Sequence[float], margin: float = CUT_EMPTY_MARGIN_S
) -> tuple[list[float], list[float]]:
    """Separe les alertes quasi vide : detection active partout sauf a +/- margin d'une coupe documentee."""
    kept: list[float] = []
    suppressed: list[float] = []
    for f in frames:
        if not f.get("empty"):
            continue
        t = float(f.get("t", 0.0))
        if any(abs(t - float(c)) <= margin for c in cuts):
            f["empty"] = False
            f["empty_near_cut"] = True
            suppressed.append(t)
        else:
            kept.append(t)
    return kept, suppressed


def load_font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except Exception:  # noqa: BLE001
        try:
            return ImageFont.load_default()
        except Exception:  # noqa: BLE001
            return None


def make_sheet(tiles: list[dict], cols: int, rows: int) -> Image.Image:
    w, h = tiles[0]["img"].size
    bar = 26
    pad = 6
    sheet_w = cols * w + (cols + 1) * pad
    sheet_h = rows * (h + bar) + (rows + 1) * pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 18, 22))
    draw = ImageDraw.Draw(sheet)
    font = load_font(18)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        x = pad + c * (w + pad)
        y = pad + r * (h + bar + pad)
        lab = f"t={t['t']:.1f}s"
        if t["empty"]:
            lab += "  [quasi vide]"
        bg = (120, 34, 34) if t["empty"] else (34, 34, 40)
        draw.rectangle([x, y, x + w, y + bar], fill=bg)
        if font is not None:
            draw.text((x + 6, y + 4), lab, fill=(245, 245, 245), font=font)
        sheet.paste(t["img"], (x, y + bar))
        if t["empty"]:
            draw.rectangle([x, y + bar, x + w - 1, y + bar + h - 1], outline=(220, 70, 70), width=3)
    return sheet


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", required=True, help="mp4 a analyser (brouillon ou final)")
    ap.add_argument("--out", required=True, help="dossier des planches contact + report.json")
    ap.add_argument("--every", type=float, default=0.5, help="intervalle entre deux images en secondes (defaut 0.5)")
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--width", type=int, default=360, help="largeur d'une tuile en px (defaut 360)")
    ap.add_argument("--prefix", default="sheet", help="prefixe des planches (defaut sheet)")
    ap.add_argument("--stills", default="", help="instants en pleine resolution, separes par des virgules : 1.5,18.9")
    ap.add_argument("--stills-dir", default="", help="dossier des arrets sur image (defaut: <out>/stills)")
    ap.add_argument("--events", default="", help="events.json du film (defaut: <film>/events.json deduit de la video)")
    args = ap.parse_args()

    video = Path(args.video)
    if not video.is_file():
        sys.exit(f"review_sheets: video introuvable : {video}")
    if args.every <= 0.02:
        sys.exit("review_sheets: --every doit etre >= 0.05 s")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.glob(f"{args.prefix}_*.jpg")) + [out / "report.json"]:
        try:
            old.unlink()
        except OSError:
            pass

    dur = probe_duration(video)
    if dur <= 0:
        sys.exit(f"review_sheets: duree illisible pour {video}")
    fps = 1.0 / args.every
    events_path = Path(args.events) if args.events else None
    if events_path is None:
        for cand in (video.parent.parent / "events.json", video.parent / "events.json"):
            if cand.is_file():
                events_path = cand
                break
    cuts = load_cut_times(events_path, dur) if events_path is not None and events_path.is_file() else []

    with tempfile.TemporaryDirectory(prefix="sheets_") as td:
        tmp = Path(td)
        frame_paths = extract_frames(video, tmp, fps, args.width)
        tiles: list[dict] = []
        frames_info: list[dict] = []
        diffs: list[float] = []
        prev_img: Image.Image | None = None
        for i, path in enumerate(frame_paths):
            t = round(i * args.every, 2)
            if t >= dur - 0.02:
                break
            with Image.open(path) as im:
                img = im.convert("RGB")
            sd, dom = frame_stats(img)
            empty = sd < EMPTY_STD or dom > EMPTY_DOM
            d = thumb_diff(prev_img, img) if prev_img is not None else 99.0
            prev_img = img
            diffs.append(d)
            tiles.append({"t": t, "img": img, "empty": empty})
            frames_info.append(
                {
                    "t": t,
                    "std": round(sd, 1),
                    "dominant": round(dom, 2),
                    "empty": empty,
                    "diff": round(d, 2),
                    "file": path.name,
                }
            )

        static_runs = find_static_runs(
            diffs, args.every, diff_threshold=STATIC_DIFF, min_dur=ALERT_STATIC_S, duration=dur
        )
        empty_times, suppressed_empty = filter_empty_alerts(frames_info, cuts)
        for tile, info in zip(tiles, frames_info):
            tile["empty"] = info["empty"]

        sheets: list[str] = []
        per = max(1, args.cols * args.rows)
        for si in range(0, len(tiles), per):
            chunk = tiles[si : si + per]
            rows_used = max(1, (len(chunk) + args.cols - 1) // args.cols)
            sheet = make_sheet(chunk, args.cols, rows_used)
            name = f"{args.prefix}_{si // per + 1:02d}.jpg"
            sheet.save(out / name, "JPEG", quality=88)
            sheets.append(name)

        stills: list[str] = []
        if args.stills:
            sdir = Path(args.stills_dir) if args.stills_dir else out / "stills"
            sdir.mkdir(parents=True, exist_ok=True)
            ffmpeg = _bin("ffmpeg")
            for tok in args.stills.split(","):
                tok = tok.strip()
                if not tok:
                    continue
                try:
                    t = float(tok)
                except ValueError:
                    continue
                if t < 0 or t > dur:
                    continue
                dst = sdir / f"t_{t:.1f}.jpg"
                p = subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-ss",
                        f"{t:.3f}",
                        "-i",
                        str(video),
                        "-frames:v",
                        "1",
                        "-q:v",
                        "2",
                        str(dst),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
                if p.returncode == 0 and dst.is_file():
                    stills.append(str(dst))

        report = {
            "video": str(video),
            "duration_s": round(dur, 2),
            "every_s": args.every,
            "frames": frames_info,
            "sheets": sheets,
            "grid": {"cols": args.cols, "rows": args.rows},
            "empty_frames": empty_times,
            "empty_near_cut_suppressed": suppressed_empty,
            "cuts": cuts,
            "cut_empty_margin_s": CUT_EMPTY_MARGIN_S,
            "static_runs": static_runs,
            "stills": stills,
            "thresholds": {
                "empty_std": EMPTY_STD,
                "empty_dominant": EMPTY_DOM,
                "static_diff": STATIC_DIFF,
            },
        }
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    suppressed_note = f" ({len(suppressed_empty)} ignoree(s) pres de coupe)" if suppressed_empty else ""
    print(
        f"review_sheets: {len(tiles)} images, {len(sheets)} planche(s), {len(empty_times)} quasi vide(s){suppressed_note}"
    )
    for run in static_runs:
        print(f"  alerte plan fixe : {run['start']:.1f}-{run['end']:.1f} s")
    if empty_times:
        print(f"  alerte images quasi vides : {empty_times[:8]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
