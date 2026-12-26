#!/usr/bin/env python3
"""Miniature YouTube verticale 9:16 (1080x1920) : finalise l'image peinte du sujet.

Depuis le 26/12/2026 (retour du run 15), la miniature n'est plus une capture du film avec du texte et
un filtre sombre : c'est une **image peinte dediee** au sujet du short, dans le style du film (ex.
Alcatraz sur la mer au crepuscule, en impasto), **sans aucun texte** et **sans assombrissement**.

Ce script ne fait que la finalisation, sans retouche :
  - lit l'image peinte (`art`, PNG/JPEG 1080x1920 ; sinon recadrage 9:16 au centre),
  - refuse une source trop petite (il faut rendre l'art en 1080x1920, pas agrandir),
  - ecrit `thumbnail.jpg` en JPEG (1080x1920, < 2 Mo, qualite 92),
  - ne pose aucun texte, aucun degrade, aucune vignette, aucun filtre de couleur.

Usage :
  python3 scripts/make_thumbnail.py --spec work/<run>/deliverable/thumbnail.json --out work/<run>/deliverable/thumbnail.jpg
  python3 scripts/make_thumbnail.py --art work/<run>/deliverable/film/thumb/thumbnail_art.png --out work/<run>/deliverable/thumbnail.jpg

Spec JSON (thumbnail.json) :
{
  "art": "thumb/thumbnail_art.png",   # image peinte 1080x1920 (relatif a la spec, au film, au depot ou absolu)
  "style": "impasto",
  "subject": "ile-prison d'Alcatraz",
  "scene": "Alcatraz au crepuscule sur la mer, phare allume, reflets sur l'eau",
  "tool": "kit impasto + thumb/thumb.js"
}
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from PIL import Image

from ..common.config import load_config
from ..common.paths import repo_root
from .motion_audit import EMPTY_HARD_DOM, EMPTY_HARD_STD

ROOT = repo_root()
MAX_BYTES = 2 * 1024 * 1024
QUALITIES = (92, 86, 80, 74, 68, 62)


def find_art(ref: str, bases: list[Path]) -> Path | None:
    """Resout le chemin de l'image peinte : absolu, sinon relatif a chaque base dans l'ordre."""
    p = Path(ref)
    if p.is_absolute():
        return p if p.is_file() else None
    for base in bases:
        cand = base / p
        if cand.is_file():
            return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", default="", help="spec JSON (thumbnail.json)")
    ap.add_argument("--art", default="", help="image peinte 1080x1920 (sinon cle 'art' de la spec)")
    ap.add_argument("--out", required=True, help="thumbnail.jpg de sortie")
    args = ap.parse_args()

    cfg = load_config(ROOT)
    tcfg = cfg.get("thumbnail", {})
    W, H = int(tcfg.get("width", 1080)), int(tcfg.get("height", 1920))

    spec: dict = {}
    spec_dir = Path.cwd()
    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.is_absolute():
            spec_path = (ROOT / spec_path) if (ROOT / spec_path).exists() else (Path.cwd() / spec_path)
        if not spec_path.is_file():
            sys.exit(f"make_thumbnail: spec introuvable : {args.spec}")
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec_dir = spec_path.parent

    art_ref = str(args.art or spec.get("art") or "").strip()
    if not art_ref:
        sys.exit(
            "make_thumbnail: 'art' obligatoire (chemin de l'image peinte du sujet, sans texte ; "
            "l'ancienne miniature texte + assombrissement n'existe plus)"
        )

    bases = [spec_dir, spec_dir / "film", spec_dir.parent / "film", spec_dir.parent, ROOT, Path.cwd()]
    art_path = find_art(art_ref, bases)
    if art_path is None:
        sys.exit(f"make_thumbnail: image peinte introuvable : {art_ref}")

    with Image.open(art_path) as opened:
        mode = opened.mode
        # B19 : refuser une image peinte avec transparence (RGBA) — aplatir sur fond opaque.
        has_alpha = mode in ("RGBA", "LA", "PA", "RGBa", "La") or ("transparency" in opened.info)
        if has_alpha:
            rgba = opened.convert("RGBA")
            hist = rgba.getchannel("A").histogram()
            amin = next((i for i, count in enumerate(hist) if count), 255)
            if amin < 255:
                sys.exit(
                    f"make_thumbnail: image peinte {art_path.name} contient de la transparence (mode {mode}, "
                    f"alpha min {amin}) — aplatir l'image sur un fond opaque avant de la fournir "
                    "(la miniature YouTube ne doit pas avoir de zones transparentes)"
                )
        img = opened.convert("RGB")
    iw, ih = img.size

    if (iw, ih) != (W, H):
        scale = max(W / iw, H / ih)
        if scale > 1.0001:
            sys.exit(
                f"make_thumbnail: image peinte trop petite ({iw}x{ih}) pour une miniature {W}x{H} "
                f"sans agrandissement — rends l'art en {W}x{H}"
            )
        nw, nh = int(round(iw * scale)), int(round(ih * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - W) // 2, (nh - H) // 2
        img = img.crop((left, top, left + W, top + H))

    # B19 : refuser une image quasi unie (fond nu sans sujet ni matiere).
    probe = img.convert("L").resize((36, 64), Image.Resampling.BILINEAR)
    px = list(probe.tobytes())
    sd = statistics.pstdev(px) if px else 0.0
    med = statistics.median(px) if px else 0
    dom = (sum(1 for x in px if abs(x - med) <= 8) / len(px)) if px else 1.0
    if sd < EMPTY_HARD_STD or dom > EMPTY_HARD_DOM:
        sys.exit(
            f"make_thumbnail: image peinte quasi unie (ecart-type {sd:.1f} < {EMPTY_HARD_STD} ou "
            f"{dom:.0%} des pixels colles a la teinte mediane > {EMPTY_HARD_DOM:.0%}) — fournis une vraie "
            "image peinte du sujet (matiere, lumiere, contraste)"
        )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    quality = QUALITIES[0]
    for q in QUALITIES:
        quality = q
        img.save(out_path, "JPEG", quality=q, optimize=True, progressive=True)
        if out_path.stat().st_size <= MAX_BYTES:
            break
    ko = out_path.stat().st_size // 1024
    if out_path.stat().st_size > MAX_BYTES:
        sys.exit(f"make_thumbnail: {out_path} fait {ko} Ko (> 2 Mo) meme en qualite {quality}")
    print(
        f"thumbnail [art]: {out_path} ({W}x{H}, {ko} Ko, qualite {quality}, source {iw}x{ih}, "
        f"aucun texte, aucun assombrissement)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
