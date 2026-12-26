#!/usr/bin/env python3
"""Controle de parite visuelle d'un kit CI (KIT_SPEC §4) : SSIM et PSNR sur 5 images cles.

Compare deux dossiers d'images (rendu sans kit = reference, rendu avec kit = kit), appariees
par nom de fichier. Chaque image est convertie en luminance et redimensionnee en 256x256
(LANCZOS) ; SSIM est calcule sur des fenetres 8x8 uniformes et PSNR sur la luminance.

Usage : python3 assets/kits/_base/parity_check.py --ref DIR --kit DIR
        [--min-ssim 0.97] [--min-psnr 30] [--min-frames 5] [--size 256] [--json]
Code 0 = parite OK, 1 = ecart sous le seuil, 2 = erreur d'entree.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from PIL import Image

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def luma_pixels(path: Path, size: int = 256) -> list[int]:
    """Luminance 8 bits redimensionnee en size x size (LANCZOS), ordonnee ligne par ligne."""
    with Image.open(path) as img:
        gray = img.convert("L").resize((size, size), Image.Resampling.LANCZOS)
        return list(gray.tobytes())


def psnr(ref: list[int], kit: list[int]) -> float:
    """PSNR (dB) entre deux images de meme taille ; inf si identiques."""
    mse = sum((a - b) ** 2 for a, b in zip(ref, kit)) / max(1, len(ref))
    if mse == 0:
        return math.inf
    return 10.0 * math.log10((255.0 * 255.0) / mse)


def ssim(ref: list[int], kit: list[int], size: int = 256, window: int = 8) -> float:
    """SSIM moyen sur fenetres window x window uniformes (luminance 8 bits)."""
    if len(ref) != size * size or len(kit) != size * size:
        raise ValueError("les images doivent etre en size x size")
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    n = window * window
    total = 0.0
    count = 0
    for wy in range(0, size, window):
        for wx in range(0, size, window):
            s_ref = s_kit = s_ref2 = s_kit2 = s_both = 0.0
            for y in range(wy, wy + window):
                row = y * size
                for x in range(wx, wx + window):
                    a = ref[row + x]
                    b = kit[row + x]
                    s_ref += a
                    s_kit += b
                    s_ref2 += a * a
                    s_kit2 += b * b
                    s_both += a * b
            mu_ref = s_ref / n
            mu_kit = s_kit / n
            var_ref = max(0.0, s_ref2 / n - mu_ref * mu_ref)
            var_kit = max(0.0, s_kit2 / n - mu_kit * mu_kit)
            cov = s_both / n - mu_ref * mu_kit
            num = (2 * mu_ref * mu_kit + c1) * (2 * cov + c2)
            den = (mu_ref * mu_ref + mu_kit * mu_kit + c1) * (var_ref + var_kit + c2)
            if den:
                total += num / den
                count += 1
    return total / count if count else 0.0


def _images(directory: Path) -> dict[str, Path]:
    if not directory.is_dir():
        raise FileNotFoundError(f"dossier introuvable : {directory}")
    return {
        p.name: p
        for p in sorted(directory.iterdir())
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    }


def compare(ref_dir: Path, kit_dir: Path, size: int = 256) -> list[dict[str, object]]:
    refs = _images(ref_dir)
    kits = _images(kit_dir)
    names = sorted(set(refs) & set(kits))
    rows: list[dict[str, object]] = []
    for name in names:
        ref = luma_pixels(refs[name], size)
        kit = luma_pixels(kits[name], size)
        value_psnr = psnr(ref, kit)
        rows.append(
            {
                "image": name,
                "ssim": round(ssim(ref, kit, size), 6),
                "psnr": None if math.isinf(value_psnr) else round(value_psnr, 3),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True, help="dossier des images de reference (sans kit)")
    ap.add_argument("--kit", required=True, help="dossier des images rendues avec le kit")
    ap.add_argument("--min-ssim", type=float, default=0.97)
    ap.add_argument("--min-psnr", type=float, default=30.0)
    ap.add_argument("--min-frames", type=int, default=5)
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args(argv)
    try:
        rows = compare(Path(args.ref), Path(args.kit), args.size)
    except Exception as exc:  # dossier absent, image illisible...
        print(f"PARITE : erreur — {exc}", file=sys.stderr)
        return 2
    problems: list[str] = []
    if len(rows) < args.min_frames:
        problems.append(f"{len(rows)} image(s) commune(s) < {args.min_frames} requise(s)")
    for row in rows:
        value_ssim = float(row["ssim"])  # type: ignore[arg-type]
        raw_psnr = row["psnr"]
        value_psnr = math.inf if raw_psnr is None else float(raw_psnr)  # type: ignore[arg-type]
        if value_ssim < args.min_ssim:
            problems.append(f"{row['image']} : SSIM {value_ssim:.4f} < {args.min_ssim}")
        if value_psnr < args.min_psnr:
            problems.append(f"{row['image']} : PSNR {value_psnr:.2f} dB < {args.min_psnr} dB")
    ok = not problems
    if args.json:
        print(
            json.dumps(
                {
                    "ok": ok,
                    "min_ssim": args.min_ssim,
                    "min_psnr": args.min_psnr,
                    "min_frames": args.min_frames,
                    "images": rows,
                    "problems": problems,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for row in rows:
            value_psnr = "inf" if row["psnr"] is None else f"{row['psnr']:.2f} dB"
            print(f"{row['image']} : SSIM {float(row['ssim']):.4f}  PSNR {value_psnr}")  # type: ignore[arg-type]
        for problem in problems:
            print(f"  - {problem}")
        print("PARITE VISUELLE : " + ("OK" if ok else "ECHEC"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
