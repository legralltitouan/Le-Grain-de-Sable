#!/usr/bin/env python3
"""Revue de la video rendue : planches contact horodatees + alertes plans vides / fixes.

Extrait une image du MP4 toutes les `--every` secondes, compose des planches contact
(grille 4x4 par defaut, chaque tuile horodatee) pour que l'agent regarde tout le film
mouvement par mouvement, et signale :
  - les images quasi vides (peu de contraste : ecran presque uni / noir) ;
  - les plans fixes (plusieurs images consecutives identiques = plan immobile) ;
  - les images demandees en pleine resolution (`--stills t1,t2,...`).

Usage :
  python3 scripts/review_sheets.py --video film/out/video.mp4 --out film/out/revue_video \\
      [--every 0.5] [--cols 4] [--rows 4] [--width 360] [--prefix sheet] \\
      [--stills "1.5,3.0,18.9"] [--stills-dir film/out/keys/passe3]

Sorties : <out>/<prefix>_NN.jpg, <out>/report.json, <stills-dir>/t_<T>.jpg (si --stills).
Code 0 si l'analyse a reussi (les alertes sont des indices a verifier a l'oeil, pas un verdict).
"""
from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as exc:  # noqa: BLE001
    sys.exit(f"review_sheets: Pillow requis (pip install Pillow) : {exc}")

EMPTY_STD = 14.0        # ecart-type de luminance sous lequel l'image est jugee quasi vide
EMPTY_DOM = 0.80        # part de pixels colles a la mediane au-dela de laquelle l'image est quasi unie
STATIC_DIFF = 0.8       # difference moyenne (0-255) sous laquelle deux images sont identiques
ALERT_STATIC_S = 1.5    # duree a partir de laquelle une suite d'images identiques est un plan fixe


def which(*names: str) -> str:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    sys.exit(f"review_sheets: outil introuvable : {' / '.join(names)}")


def probe_duration(video: Path) -> float:
    p = subprocess.run(
        [which("ffprobe", "ffprobe.exe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True, timeout=120,
    )
    try:
        return float((p.stdout or "").strip())
    except ValueError:
        sys.exit(f"review_sheets: duree illisible pour {video} : {(p.stderr or '').strip()[:200]}")


def extract_frames(video: Path, tmp: Path, fps: float, width: int) -> list[Path]:
    ffmpeg = which("ffmpeg", "ffmpeg.exe")
    vf = f"fps={fps:.6f},scale={width}:-2"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vf", vf,
           "-q:v", "3", str(tmp / "f_%05d.jpg")]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        sys.exit(f"review_sheets: ffmpeg a echoue : {(p.stderr or '')[-400:]}")
    return sorted(tmp.glob("f_*.jpg"))


def frame_stats(img: Image.Image) -> tuple[float, float]:
    small = img.convert("L").resize((36, 64), Image.BILINEAR)
    px = list(small.tobytes())
    mean = statistics.mean(px)
    sd = statistics.pstdev(px)
    med = statistics.median(px)
    dom = sum(1 for x in px if abs(x - med) <= 8) / max(1, len(px))
    return sd, dom


def thumb_diff(a: Image.Image, b: Image.Image) -> float:
    sa = a.convert("L").resize((36, 64), Image.BILINEAR).tobytes()
    sb = b.convert("L").resize((36, 64), Image.BILINEAR).tobytes()
    return sum(abs(x - y) for x, y in zip(sa, sb)) / max(1, len(sa))


def load_font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except Exception:  # noqa: BLE001
        try:
            return ImageFont.load_default()
        except Exception:  # noqa: BLE001
            return None


def make_sheet(tiles: list[dict], cols: int, rows: int, title: str) -> Image.Image:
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
    if font is not None:
        draw.text((pad, sheet_h - 2), "", fill=(200, 200, 200), font=font)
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
    fps = 1.0 / args.every
    with tempfile.TemporaryDirectory(prefix="review_sheets_") as td:
        tmp = Path(td)
        frames = extract_frames(video, tmp, fps, args.width)
        tiles: list[dict] = []
        prev_img = None
        static_run = 0
        static_start = 0.0
        static_runs: list[dict] = []
        for i, f in enumerate(frames):
            t = round(i / fps, 2)
            if t >= dur - 0.02:
                break
            img = Image.open(f).convert("RGB")
            sd, dom = frame_stats(img)
            empty = sd < EMPTY_STD or dom > EMPTY_DOM
            d = thumb_diff(prev_img, img) if prev_img is not None else 99.0
            if prev_img is not None and d < STATIC_DIFF:
                if static_run == 0:
                    static_start = round((i - 1) / fps, 2)
                static_run += 1
            else:
                if static_run > 0 and (static_run + 1) * args.every >= ALERT_STATIC_S:
                    static_runs.append({"start": static_start, "end": round(t, 2)})
                static_run = 0
            prev_img = img
            tiles.append({"t": t, "img": img.copy(), "sd": round(sd, 1), "dom": round(dom, 2), "empty": empty, "diff": round(d, 2)})
        if static_run > 0 and (static_run + 1) * args.every >= ALERT_STATIC_S:
            static_runs.append({"start": static_start, "end": round(dur, 2)})

    per = args.cols * args.rows
    sheet_paths: list[str] = []
    for si in range(0, len(tiles), per):
        chunk = tiles[si:si + per]
        sheet = make_sheet(chunk, args.cols, args.rows, f"{args.prefix}_{si // per + 1}")
        sp = out / f"{args.prefix}_{si // per + 1:02d}.jpg"
        sheet.save(sp, "JPEG", quality=84, optimize=True)
        sheet_paths.append(str(sp))

    stills_out: list[str] = []
    if args.stills.strip():
        sdir = Path(args.stills_dir) if args.stills_dir else out / "stills"
        sdir.mkdir(parents=True, exist_ok=True)
        ffmpeg = which("ffmpeg", "ffmpeg.exe")
        for tok in args.stills.split(","):
            tok = tok.strip()
            if not tok:
                continue
            try:
                ts = float(tok)
            except ValueError:
                print(f"[skip] instant invalide : {tok}")
                continue
            if ts < 0 or ts >= dur:
                print(f"[skip] instant hors video : {ts} (duree {dur:.1f}s)")
                continue
            dst = sdir / f"t_{ts:g}.jpg"
            p = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(video),
                 "-frames:v", "1", "-q:v", "2", str(dst)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if p.returncode == 0 and dst.is_file():
                stills_out.append(str(dst))
                print(f"still {dst} (t={ts:g}s)")
            else:
                print(f"[echec] still t={ts:g}s : {(p.stderr or '')[-160:]}")

    empties = [{"t": x["t"], "std": x["sd"], "dominant": x["dom"]} for x in tiles if x["empty"]]
    report = {
        "video": str(video),
        "duration_s": round(dur, 2),
        "every_s": args.every,
        "frames": len(tiles),
        "sheets": sheet_paths,
        "grid": f"{args.cols}x{args.rows}",
        "empty_frames": empties,
        "static_runs": static_runs,
        "stills": stills_out,
        "thresholds": {"empty_std": EMPTY_STD, "empty_dominant": EMPTY_DOM, "static_diff": STATIC_DIFF},
    }
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"REVUE VIDEO : {dur:.1f} s, {len(tiles)} images (1 toutes les {args.every} s), {len(sheet_paths)} planche(s) -> {out}")
    for sp in sheet_paths:
        print(f"  {sp}")
    if empties:
        print("ALERTE images quasi vides (a verifier a l'oeil) : " +
              ", ".join(f"t={e['t']}s (std {e['std']})" for e in empties[:12]))
    else:
        print("Aucune image quasi vide detectee.")
    if static_runs:
        print("ALERTE plans fixes (images identiques) : " +
              ", ".join(f"{r['start']}-{r['end']}s" for r in static_runs[:12]))
    else:
        print("Aucun plan fixe detecte.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
