#!/usr/bin/env python3
"""Genere une miniature YouTube verticale 9:16 (1080x1920) a partir d'une image du film et d'une spec JSON.

5 mises en page distinctes (`layout`) pour eviter la repetition :
  - cinema    : titre centre en bas, halo/vignette dramatique, mot cle surligne par un bandeau incline
  - dossier   : style enquete (tampon incline en haut a droite, cadre fin a reperes, titre ferre a gauche)
  - poster    : titre geant en haut (quand le sujet principal est en bas), bandeau d'accent incline
  - split     : cartouche sombre net en bas avec liseré d'accent + pilule en haut
  - spotlight : vignette radiale + cercle de focus optionnel (`callout: [x, y, r]`) sur un indice

Usage :
  python3 scripts/make_thumbnail.py --spec work/<run>/deliverable/thumbnail.json --out work/<run>/deliverable/thumbnail.jpg

Spec JSON :
{
  "frame": "frame.jpg",            # image source verticale (chemin relatif a la spec, au repo ou absolu)
  "layout": "auto",                # auto | cinema | dossier | poster | split | spotlight
  "style": "halftone-dossier",     # optionnel : choisit la palette du style si accent absent
  "kicker": "1872 · ATLANTIQUE",   # optionnel (pilule / bandeau haut court, 2-4 mots max)
  "badge": "AFFAIRE CLASSEE",      # optionnel (tampon ou etiquette haut droite)
  "title": "LE NAVIRE\nFANTOME",   # 2 a 5 mots, retours de ligne avec \n
  "highlight": "FANTOME",          # mot du titre mis en valeur (optionnel)
  "footline": "10 disparus. Aucune trace.",   # promesse courte (optionnel)
  "accent": "#FFD23F",             # couleur d'accent (optionnel, sinon palette du style)
  "ink": "#FFFFFF",
  "zoom": 1.06,                    # zoom sur l'image (defaut 1.04)
  "focus": [0.5, 0.42],            # point focal du recadrage (x, y de 0 a 1)
  "callout": [0.5, 0.45, 0.14],    # optionnel (spotlight) : cercle d'indice [x, y, rayon_norm]
  "shade": 0.82                    # force de l'assombrissement (0 a 1)
}
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent

LAYOUTS = ("cinema", "dossier", "poster", "split", "spotlight")

# Palettes adaptees a chaque style Lemo-Opuscar : (accent, dark_shade, badge_default)
STYLE_PALETTES: dict[str, tuple[str, str, str]] = {
    "urban-sketch": ("#FF7A3D", "#0E131E", "CARNET DE TERRAIN"),
    "impasto": ("#FFB703", "#0B132B", "CHRONIQUE"),
    "halftone-dossier": ("#E63946", "#0D0F14", "DOSSIER"),
    "flat-space-explainer": ("#38BDF8", "#070B19", "ARCHIVE"),
    "crayon-book": ("#F4A261", "#14110E", "RECIT VRAI"),
    "paper-lantern": ("#FF4D6D", "#0D0812", "MYSTERE"),
    "silkscreen-poster": ("#FFE66D", "#101018", "AFFAIRE"),
    "vintage-collage": ("#F77F00", "#14110E", "ARCHIVES"),
    "spy-titles": ("#EF233C", "#08090D", "TOP SECRET"),
    "assembly-line-diagram": ("#06D6A0", "#09131C", "ENQUETE"),
    "rubber-hose": ("#FFD166", "#121016", "HISTOIRE VRAIE"),
    # Styles cinematographiques et 3D
    "dark-documentary": ("#00F5D4", "#060B10", "RADAR ARCHIVE"),
    "archive-lighttable": ("#FBBF24", "#0E1117", "PIECE D'ARCHIVE"),
    "map-explainer": ("#F97316", "#08101C", "CARTOGRAPHIE 3D"),
    "engraving": ("#E9C46A", "#120E0B", "GRAVURE"),
    "visual-investigation": ("#EF4444", "#0A0D12", "ENQUETE VISUELLE"),
    "white-model": ("#60A5FA", "#090C12", "MAQUETTE 3D"),
}

STYLE_DEFAULT_LAYOUT: dict[str, str] = {
    "urban-sketch": "cinema",
    "impasto": "poster",
    "halftone-dossier": "dossier",
    "flat-space-explainer": "spotlight",
    "crayon-book": "cinema",
    "paper-lantern": "poster",
    "silkscreen-poster": "split",
    "vintage-collage": "dossier",
    "spy-titles": "dossier",
    "assembly-line-diagram": "split",
    "rubber-hose": "cinema",
    "dark-documentary": "spotlight",
    "archive-lighttable": "dossier",
    "map-explainer": "poster",
    "engraving": "cinema",
    "visual-investigation": "dossier",
    "white-model": "spotlight",
}


def hex_rgb(value: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    try:
        v = value.strip().lstrip("#")
        if len(v) == 3:
            v = "".join(c * 2 for c in v)
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:
        return default


def contrast_ink(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return (12, 14, 18) if lum > 145 else (255, 255, 255)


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
                val = max(0.0, 1.0 - ny / 0.44) ** 1.25
            elif direction == "left":
                val = max(0.0, 1.0 - nx / 0.72) ** 1.35
            elif direction == "vignette":
                dx = (nx - 0.5) * 2.0
                dy = (ny - 0.45) * 2.0
                r = (dx * dx + dy * dy) ** 0.5
                val = max(0.0, (r - 0.45) / 0.95) ** 1.4
            else:  # bottom
                val = max(0.0, (ny - 0.34) / 0.66) ** 1.30
            px[x, y] = int(max(0.0, min(1.0, val)) * 255)
    return m.resize((w, h), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(18))


def wrap_words(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    out: list[str] = []
    for raw_line in text.split("\n"):
        words = raw_line.split()
        if not words:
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


def fit_title(text: str, font_path: Path, max_w: int, max_h: int, start_size: int = 230):
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    for size in range(start_size, 58, -4):
        font = ImageFont.truetype(str(font_path), size)
        lines = wrap_words(probe, text, font, max_w)
        line_h = int(size * 1.04)
        total_h = line_h * len(lines)
        widest = max((probe.textlength(l, font=font) for l in lines), default=0)
        if total_h <= max_h and widest <= max_w:
            return (font, size, lines, line_h)
    font = ImageFont.truetype(str(font_path), 60)
    lines = wrap_words(probe, text, font, max_w)
    return (font, 60, lines, 64)


def draw_pill(layer: Image.Image, xy: tuple[int, int], text: str, font: ImageFont.FreeTypeFont,
              bg: tuple[int, int, int], fg: tuple[int, int, int], pad_x: int = 24, pad_y: int = 12,
              radius: int = 16, border: tuple[int, int, int, int] | None = None) -> tuple[int, int, int, int]:
    draw = ImageDraw.Draw(layer)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x, y = xy
    box = (x, y, x + tw + 2 * pad_x, y + th + 2 * pad_y)
    draw.rounded_rectangle(box, radius=radius, fill=bg + (242,), outline=border, width=3 if border else 0)
    draw.text((x + pad_x - bbox[0], y + pad_y - bbox[1]), text, font=font, fill=fg + (255,))
    return box


def draw_stamp(layer: Image.Image, center_xy: tuple[int, int], text: str, font: ImageFont.FreeTypeFont,
               color: tuple[int, int, int], angle: float = -7.0) -> None:
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    bbox = probe.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 22, 12
    sw, sh = tw + 2 * pad_x + 12, th + 2 * pad_y + 12
    stamp = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp)
    sd.rounded_rectangle((4, 4, sw - 5, sh - 5), radius=8, fill=(10, 12, 16, 185), outline=color + (245,), width=5)
    sd.text((4 + pad_x - bbox[0], 4 + pad_y - bbox[1]), text, font=font, fill=color + (255,))
    rot = stamp.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    cx, cy = center_xy
    layer.alpha_composite(rot, (int(cx - rot.width / 2), int(cy - rot.height / 2)))


def draw_title_block(
    layer: Image.Image,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    size: int,
    line_h: int,
    top_y: int,
    margin: int,
    W: int,
    ink: tuple[int, int, int],
    accent: tuple[int, int, int],
    highlight: str | None,
    align: str = "left",
    hl_box: bool = True,
) -> int:
    draw = ImageDraw.Draw(layer)
    highlight_norm = (highlight or "").strip(".,!?:;\"'«»").upper()
    stroke_w = max(6, size // 20)
    shadow_off = max(5, size // 24)
    space_w = draw.textlength(" ", font=font)
    hl_ink = contrast_ink(accent)

    ty = top_y
    for line in lines:
        words = line.split(" ")
        line_w = draw.textlength(line, font=font)
        if align == "center":
            x = (W - line_w) / 2.0
        else:
            x = float(margin)
        for word in words:
            ww = draw.textlength(word, font=font)
            clean = word.strip(".,!?:;\"'«»").upper()
            is_hl = bool(highlight_norm) and clean == highlight_norm
            if is_hl and hl_box:
                bbox = draw.textbbox((x, ty), word, font=font)
                pad_x, pad_y = max(12, size // 12), max(6, size // 20)
                bx0, by0, bx1, by1 = bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y
                draw.rounded_rectangle((bx0 + 4, by0 + 6, bx1 + 4, by1 + 6), radius=12, fill=(0, 0, 0, 160))
                draw.rounded_rectangle((bx0, by0, bx1, by1), radius=12, fill=accent + (255,))
                draw.text((x, ty), word, font=font, fill=hl_ink + (255,))
            else:
                fill = (accent if is_hl else ink) + (255,)
                draw.text((x + shadow_off, ty + shadow_off), word, font=font, fill=(0, 0, 0, 185),
                          stroke_width=stroke_w, stroke_fill=(0, 0, 0, 145))
                draw.text((x, ty), word, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=(8, 8, 12, 255))
            x += ww + space_w
        ty += line_h
    return ty


def pick_layout(requested: str | None, style: str, title: str) -> str:
    req = (requested or "auto").strip().lower()
    if req in LAYOUTS:
        return req
    if style in STYLE_DEFAULT_LAYOUT:
        return STYLE_DEFAULT_LAYOUT[style]
    h = int(hashlib.sha256(title.encode("utf-8")).hexdigest(), 16)
    return LAYOUTS[h % len(LAYOUTS)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", default="", help="spec JSON")
    ap.add_argument("--out", required=True, help="thumbnail.jpg de sortie")
    ap.add_argument("--frame", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--layout", default=None)
    ap.add_argument("--style", default="")
    ap.add_argument("--highlight", default=None)
    ap.add_argument("--kicker", default=None)
    ap.add_argument("--badge", default=None)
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

    style = str(pick("style", args.style) or "").strip()
    pal = STYLE_PALETTES.get(style, (tcfg.get("accent", "#FFD23F"), tcfg.get("shade", "#07070B"), ""))
    accent = hex_rgb(str(pick("accent", args.accent) or pal[0]), (255, 210, 63))
    shade_rgb = hex_rgb(str(spec.get("shade_color") or pal[1]), (7, 7, 11))
    ink = hex_rgb(str(spec.get("ink") or tcfg.get("ink", "#FFFFFF")), (255, 255, 255))

    kicker = (pick("kicker", args.kicker) or tcfg.get("kicker", "") or "").strip()
    badge = (pick("badge", args.badge) or pal[2] or "").strip()
    footline = (pick("footline", args.footline) or "").strip()
    highlight = pick("highlight", args.highlight)
    layout = pick_layout(pick("layout", args.layout), style, title)

    shade = float(spec.get("shade", 0.82))
    zoom = float(spec.get("zoom", 1.05))
    focus = spec.get("focus", [0.5, 0.42])
    if isinstance(focus, (int, float)):
        focus = [0.5, float(focus)]
    bottom_safe = int(spec.get("bottom_safe", 260 if vertical else 40))
    margin = 64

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

    # 1. Fond : recadrage + etalonnage dynamique (contraste + eclat)
    img = Image.open(frame_path).convert("RGB")
    img = cover_crop(img, W, H, focus=(float(focus[0]), float(focus[1])), zoom=zoom)
    img = ImageEnhance.Contrast(img).enhance(1.12)
    img = ImageEnhance.Color(img).enhance(1.14)

    # 2. Assombrissement adapte au layout
    shade_layer = Image.new("RGB", (W, H), shade_rgb)
    vig = gradient_mask(W, H, "vignette").point(lambda v: int(v * 0.55))
    img = Image.composite(shade_layer, img, vig)

    if layout == "poster":
        mask_top = gradient_mask(W, H, "top").point(lambda v: int(v * min(1.0, shade + 0.08)))
        mask_bot = gradient_mask(W, H, "bottom").point(lambda v: int(v * 0.58))
        img = Image.composite(shade_layer, img, mask_top)
        img = Image.composite(shade_layer, img, mask_bot)
    else:
        mask_top = gradient_mask(W, H, "top").point(lambda v: int(v * 0.48))
        mask_bot = gradient_mask(W, H, "bottom").point(lambda v: int(v * min(1.0, shade + 0.06)))
        img = Image.composite(shade_layer, img, mask_top)
        img = Image.composite(shade_layer, img, mask_bot)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    max_w = W - 2 * margin

    # 3. Callout cercle d'indice optionnel (layout spotlight ou spec.callout)
    callout = spec.get("callout")
    if isinstance(callout, (list, tuple)) and len(callout) >= 2:
        cx = int(float(callout[0]) * W)
        cy = int(float(callout[1]) * H)
        cr = int(float(callout[2] if len(callout) > 2 else 0.13) * W)
        draw.ellipse((cx - cr - 6, cy - cr - 6, cx + cr + 6, cy + cr + 6), outline=(0, 0, 0, 170), width=12)
        draw.ellipse((cx - cr, cy - cr, cx + cr, cy + cr), outline=accent + (245,), width=7)

    # 4. Elements haut (kicker pilule / tampon / cadre dossier)
    k_size = 42 if vertical else 34
    kfont = ImageFont.truetype(str(font_kicker), k_size)
    if kicker:
        ktext = kicker.upper()
        while k_size > 26 and probe.textlength(ktext, font=kfont) + 48 > max_w * 0.72:
            k_size -= 2
            kfont = ImageFont.truetype(str(font_kicker), k_size)
        if layout in ("cinema", "split", "spotlight"):
            draw_pill(layer, (margin, 72), ktext, kfont, bg=shade_rgb, fg=accent, border=accent + (220,))
        elif layout == "dossier":
            draw_pill(layer, (margin, 72), ktext, kfont, bg=accent, fg=contrast_ink(accent))
        elif layout == "poster":
            draw_pill(layer, (margin, H - bottom_safe - 82), ktext, kfont, bg=shade_rgb, fg=accent, border=accent + (220,))

    if layout == "dossier":
        # Cadre fin d'enquete + tampon incline en haut a droite
        draw.rectangle((36, 36, W - 36, H - 36), outline=accent + (110,), width=3)
        if badge:
            bfont = ImageFont.truetype(str(font_kicker), 34)
            draw_stamp(layer, (W - 210, 125), badge.upper(), bfont, accent, angle=-8.0)
    elif badge and layout in ("cinema", "spotlight"):
        bfont = ImageFont.truetype(str(font_kicker), 32)
        bw = probe.textlength(badge.upper(), font=bfont) + 44
        draw_pill(layer, (int(W - margin - bw), 74), badge.upper(), bfont, bg=(18, 20, 26), fg=(235, 235, 240), pad_x=20, pad_y=10)

    # 5. Footline + Titre selon layout
    foot_h = 0
    flines: list[str] = []
    ffont = ImageFont.truetype(str(font_foot), 54)
    f_line_h = 60
    if footline:
        f_size = 54 if vertical else 42
        ffont = ImageFont.truetype(str(font_foot), f_size)
        flines = wrap_words(probe, footline, ffont, max_w - 24)
        f_line_h = int(f_size * 1.14)
        foot_h = f_line_h * len(flines)

    if layout == "poster":
        # Titre geant en HAUT de l'image (sous le badge), footline au-dessus du bottom_safe
        title_top = 158 if (kicker or badge) else 86
        max_h = int(H * 0.34)
        font, size, lines, line_h = fit_title(title.strip().upper(), font_title, max_w, max_h, start_size=220)
        draw_title_block(layer, lines, font, size, line_h, title_top, margin, W, ink, accent, highlight, align="center", hl_box=True)
        if flines:
            fy = H - bottom_safe - foot_h - (88 if kicker else 10)
            for fl in flines:
                fw = draw.textlength(fl, font=ffont)
                fx = (W - fw) / 2.0
                draw.text((fx + 3, fy + 4), fl, font=ffont, fill=(0, 0, 0, 210), stroke_width=6, stroke_fill=(0, 0, 0, 180))
                draw.text((fx, fy), fl, font=ffont, fill=(248, 248, 252, 255))
                fy += f_line_h
    elif layout == "split":
        # Cartouche editorial sombre net en bas (au-dessus de bottom_safe)
        title_bottom_pad = 36
        max_h = int(H * 0.32)
        font, size, lines, line_h = fit_title(title.strip().upper(), font_title, max_w - 40, max_h, start_size=200)
        total_title_h = line_h * len(lines)
        panel_h = total_title_h + (foot_h + 36 if flines else 0) + 72
        panel_bot = H - bottom_safe
        panel_top = panel_bot - panel_h
        draw.rounded_rectangle((44, panel_top, W - 44, panel_bot), radius=24, fill=shade_rgb + (235,), outline=accent + (230,), width=4)
        draw.rectangle((44, panel_top, W - 44, panel_top + 10), fill=accent + (255,))
        ty = panel_top + 34
        ty = draw_title_block(layer, lines, font, size, line_h, ty, margin + 12, W, ink, accent, highlight, align="left", hl_box=True)
        if flines:
            fy = ty + 18
            for fl in flines:
                draw.text((margin + 12, fy), fl, font=ffont, fill=(225, 228, 236, 255))
                fy += f_line_h
    else:
        # cinema, dossier, spotlight : titre ancre au-dessus de bottom_safe + footline
        if flines:
            foot_top = H - bottom_safe - foot_h
            title_bottom = foot_top - 34
        else:
            foot_top = H - bottom_safe
            title_bottom = H - bottom_safe - 12

        title_min_top = int(H * 0.36)
        max_h = max(220, title_bottom - title_min_top)
        font, size, lines, line_h = fit_title(title.strip().upper(), font_title, max_w, max_h, start_size=225)
        total_h = line_h * len(lines)
        ty = title_bottom - total_h
        align = "center" if layout in ("cinema", "spotlight") else "left"

        if layout == "dossier":
            # Barre verticale accent a gauche du bloc titre
            draw.rectangle((margin - 22, ty + 8, margin - 10, ty + total_h - 8), fill=accent + (255,))

        draw_title_block(layer, lines, font, size, line_h, ty, margin, W, ink, accent, highlight, align=align, hl_box=True)

        if flines:
            fy = foot_top
            for fl in flines:
                if align == "center":
                    fx = (W - draw.textlength(fl, font=ffont)) / 2.0
                else:
                    fx = float(margin)
                draw.text((fx + 3, fy + 4), fl, font=ffont, fill=(0, 0, 0, 210), stroke_width=6, stroke_fill=(0, 0, 0, 185))
                draw.text((fx, fy), fl, font=ffont, fill=(246, 246, 250, 255))
                fy += f_line_h

    out_img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path, "JPEG", quality=92, optimize=True, progressive=True)
    print(f"thumbnail [{layout}]: {out_path} ({W}x{H}, {out_path.stat().st_size // 1024} Ko, title {size}px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
