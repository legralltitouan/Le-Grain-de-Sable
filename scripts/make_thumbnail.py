#!/usr/bin/env python3
"""Genere une miniature YouTube verticale 9:16 (1080x1920) a partir d'une image du film et d'une spec JSON.

Usage :
  python3 scripts/make_thumbnail.py --spec work/<run>/deliverable/thumbnail.json --out work/<run>/deliverable/thumbnail.jpg

Spec JSON :
{
  "frame": "frame.jpg",            # image source verticale (chemin relatif a la spec, au repo ou absolu)
  "kicker": "L'AFFAIRE EN 60 SECONDES",
  "title": "LE NAVIRE\\nFANTOME", # 2 a 6 mots, retours de ligne avec \\n (auto-ajustement de taille)
  "highlight": "FANTOME",          # mot du titre mis en couleur d'accent (optionnel)
  "footline": "10 disparus. Aucune trace.",   # promesse courte (optionnel)
  "accent": "#FFD23F",             # couleur d'accent (optionnel, sinon config/channel.json)
  "ink": "#FFFFFF",
  "zoom": 1.06,                    # zoom sur l'image (defaut 1.04)
  "focus": [0.5, 0.4],             # point focal du recadrage (x, y de 0 a 1)
  "shade": 0.86                    # force de l'assombrissement bas (0 a 1)
}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent


def hex_rgb(value: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    try:
        v = value.strip().lstrip("#")
        if len(v) == 3:
            v = "".join(c * 2 for c in v)
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:
        return default


def cover_crop(img: Image.Image, w: int, h: int, focus=(0.5, 0.5), zoom: float = 1.04) -> Image.Image:
    iw, ih = img.size
    scale = max(w / iw, h / ih) * max(1.0, zoom)
    nw, nh = max(w, int(iw * scale + 0.5)), max(h, int(ih * scale + 0.5))
    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    fx, fy = focus
    left = int((nw - w) * min(1.0, max(0.0, fx)))
    top = int((nh - h) * min(1.0, max(0.0, fy)))
    return img.crop((left, top, left + w, top + h))


def gradient_mask(w: int, h: int, direction: str = "bottom") -> Image.Image:
    """Masque 0..255 : fort la ou le texte doit se lire."""
    small_w, small_h = 90, 160
    m = Image.new("L", (small_w, small_h))
    px = m.load()
    for y in range(small_h):
        ny = y / (small_h - 1)
        for x in range(small_w):
            nx = x / (small_w - 1)
            if direction == "top":
                val = max(0.0, 1.0 - ny / 0.42) ** 1.25 * (0.75 + 0.25 * (1.0 - abs(nx - 0.2)))
            elif direction == "left":
                val = max(0.0, 1.0 - nx / 0.72) ** 1.35
            else:  # bottom
                val = max(0.0, (ny - 0.30) / 0.70) ** 1.35
            px[x, y] = int(max(0.0, min(1.0, val)) * 255)
    return m.resize((w, h), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(18))


def wrap_words(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    out: list[str] = []
    for raw_line in text.split("\n"):
        words = raw_line.split()
        if not words:
            out.append("")
            continue
        line = words[0]
        for w in words[1:]:
            trial = line + " " + w
            if draw.textlength(trial, font=font) <= max_w:
                line = trial
            else:
                out.append(line)
                line = w
        out.append(line)
    return out


def fit_title(text: str, font_path: Path, max_w: int, max_h: int, start_size: int = 250):
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    best = None
    for size in range(start_size, 56, -4):
        font = ImageFont.truetype(str(font_path), size)
        lines = wrap_words(probe, text, font, max_w)
        line_h = int(size * 1.0)
        total_h = line_h * len(lines)
        widest = max(probe.textlength(l, font=font) for l in lines) if lines else 0
        if total_h <= max_h and widest <= max_w:
            best = (font, size, lines, line_h)
            break
    if best is None:
        font = ImageFont.truetype(str(font_path), 60)
        lines = wrap_words(probe, text, font, max_w)
        best = (font, 60, lines, 60)
    return best


def draw_tracked(draw: ImageDraw.ImageDraw, xy, text: str, font, fill, tracking: int = 2, stroke: int = 0, stroke_fill=None):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
        x += draw.textlength(ch, font=font) + tracking
    return x


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", default="", help="spec JSON")
    ap.add_argument("--out", required=True, help="thumbnail.jpg de sortie")
    ap.add_argument("--frame", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--highlight", default=None)
    ap.add_argument("--kicker", default=None)
    ap.add_argument("--footline", default=None)
    ap.add_argument("--accent", default=None)
    args = ap.parse_args()

    cfg = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    tcfg = cfg.get("thumbnail", {})
    W, H = int(tcfg.get("width", 1080)), int(tcfg.get("height", 1920))
    vertical = H > W

    spec: dict = {}
    spec_dir = Path.cwd()
    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.is_absolute():
            spec_path = (ROOT / spec_path) if (ROOT / spec_path).exists() else (Path.cwd() / spec_path)
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec_dir = spec_path.parent

    def pick(key: str, cli_val):
        if cli_val is not None and cli_val != "":
            return cli_val
        return spec.get(key)

    frame_val = pick("frame", args.frame)
    title = pick("title", args.title) or ""
    if not frame_val or not title.strip():
        sys.exit("make_thumbnail: 'frame' et 'title' sont obligatoires (spec JSON ou options)")
    kicker = pick("kicker", args.kicker) or tcfg.get("kicker", "")
    footline = pick("footline", args.footline) or ""
    highlight = pick("highlight", args.highlight)
    accent = hex_rgb(str(pick("accent", args.accent) or tcfg.get("accent", "#FFD23F")), (255, 210, 63))
    ink = hex_rgb(str(spec.get("ink") or tcfg.get("ink", "#FFFFFF")), (255, 255, 255))
    shade = float(spec.get("shade", 0.86))
    zoom = float(spec.get("zoom", 1.04))
    focus = spec.get("focus", [0.5, 0.42])
    if isinstance(focus, (int, float)):
        focus = [0.5, float(focus)]
    bottom_safe = int(spec.get("bottom_safe", 260 if vertical else 40))
    margin = 64 if vertical else 64

    frame_path = Path(frame_val)
    if not frame_path.is_absolute():
        for base in (spec_dir, ROOT, Path.cwd()):
            if (base / frame_path).is_file():
                frame_path = base / frame_path
                break
    if not frame_path.is_file():
        sys.exit(f"make_thumbnail: image source introuvable : {frame_val}")

    font_title = ROOT / tcfg.get("font_title", "assets/fonts/Anton-Regular.ttf")
    font_kicker = ROOT / tcfg.get("font_kicker", "assets/fonts/BarlowCondensed-Bold.ttf")
    font_foot = ROOT / tcfg.get("font_foot", "assets/fonts/BarlowCondensed-SemiBold.ttf")
    for f in (font_title, font_kicker, font_foot):
        if not f.is_file():
            sys.exit(f"make_thumbnail: police manquante : {f}")

    # 1. fond : recadrage + etalonnage leger
    img = Image.open(frame_path).convert("RGB")
    img = cover_crop(img, W, H, focus=(float(focus[0]), float(focus[1])), zoom=zoom)
    img = ImageEnhance.Contrast(img).enhance(1.07)
    img = ImageEnhance.Color(img).enhance(1.10)

    # 2. assombrissement local pour la lisibilite (haut pour le kicker, bas pour le titre)
    shade_layer = Image.new("RGB", (W, H), (7, 7, 11))
    mask_top = gradient_mask(W, H, "top").point(lambda v: int(v * 0.62))
    mask_bottom = gradient_mask(W, H, "bottom").point(lambda v: int(v * min(1.0, shade + 0.08)))
    img = Image.composite(shade_layer, img, mask_top)
    img = Image.composite(shade_layer, img, mask_bottom)
    if not vertical:
        mask_left = gradient_mask(W, H, "left").point(lambda v: int(v * shade))
        img = Image.composite(shade_layer, img, mask_left)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))

    # 3. bandeau haut (kicker) : barre accent + texte
    k_size = 54 if vertical else 42
    kfont = ImageFont.truetype(str(font_kicker), k_size)
    ktext = kicker.upper()
    while k_size > 28 and probe.textlength(ktext, font=kfont) + 28 + 10 > W - 2 * margin:
        k_size -= 2
        kfont = ImageFont.truetype(str(font_kicker), k_size)
    if kicker:
        x0, y = margin, (78 if vertical else 46)
        bar_h = int(k_size * 1.05)
        draw.rectangle([x0, y + 4, x0 + 10, y + 4 + bar_h], fill=accent + (255,))
        draw_tracked(draw, (x0 + 28, y), ktext, kfont, accent + (255,), tracking=2, stroke=3, stroke_fill=(0, 0, 0, 200))

    # 4. bas de l'image : footline (promesse) puis titre geant, ancres au-dessus de la zone sure
    max_w = W - 2 * margin
    if footline:
        f_size = 62 if vertical else 46
        ffont = ImageFont.truetype(str(font_foot), f_size)
        flines = wrap_words(probe, footline, ffont, max_w - 30)
        f_line_h = int(f_size * 1.12)
        foot_h = f_line_h * len(flines)
        foot_top = H - bottom_safe - foot_h
        draw.rectangle([margin, foot_top - 34, margin + 140, foot_top - 24], fill=accent + (255,))
        fy = foot_top
        for fl in flines:
            draw.text((margin + 2, fy + 3), fl, font=ffont, fill=(0, 0, 0, 190), stroke_width=5, stroke_fill=(0, 0, 0, 150))
            draw.text((margin, fy), fl, font=ffont, fill=(245, 245, 248, 255))
            fy += f_line_h
        title_bottom = foot_top - (56 if vertical else 34)
    else:
        title_bottom = H - bottom_safe - (16 if vertical else 24)

    title_min_top = int(H * 0.34) if vertical else 128
    max_h = title_bottom - title_min_top
    if max_h < 200:
        max_h = 200
    font, size, lines, line_h = fit_title(title.strip().upper(), font_title, max_w, max_h)
    total_h = line_h * len(lines)
    ty = title_bottom - total_h
    highlight_norm = (highlight or "").strip().upper()
    stroke_w = max(6, size // 22)
    shadow_off = max(5, size // 26)
    for line in lines:
        words = line.split(" ")
        space_w = draw.textlength(" ", font=font)
        x = margin
        for word in words:
            is_hl = bool(highlight_norm) and word.strip(".,!?:;\"'«»").upper() == highlight_norm.strip(".,!?:;\"'«»")
            fill = (accent if is_hl else ink) + (255,)
            draw.text((x + shadow_off, ty + shadow_off), word, font=font, fill=(0, 0, 0, 175),
                      stroke_width=stroke_w, stroke_fill=(0, 0, 0, 130))
            draw.text((x, ty), word, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=(8, 8, 12, 255))
            x += draw.textlength(word, font=font) + space_w
        ty += line_h

    out_img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path, "JPEG", quality=92, optimize=True, progressive=True)
    print(f"thumbnail: {out_path} ({W}x{H}, {out_path.stat().st_size // 1024} Ko, title {size}px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
