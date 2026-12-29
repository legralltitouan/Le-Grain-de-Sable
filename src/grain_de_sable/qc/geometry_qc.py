"""P2 — Controles geometriques deterministes YouTube Shorts (1080x1920).

Verifie :
  - zones sures YouTube Shorts : marge gauche/haute >= 60 px, colonne droite 140 px (x <= 940),
    bas 22 % (y <= 1498 hors sous-titres dynamiques) ;
  - tailles minimales (texte >= 28 px, tags >= 22 px) et glyphes ambigus en petit (1948/1998, I/l) ;
  - chevauchements entre boites de texte d'un meme plan ;
  - repetition visuelle de cadrage entre plans consecutifs.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

SHORTS_W = 1080
SHORTS_H = 1920
SAFE_LEFT = 60
SAFE_TOP = 60
SAFE_RIGHT = SHORTS_W - 140  # 940
SAFE_BOTTOM = round(SHORTS_H * 0.78)  # 1498
AMBIGUOUS_RE = re.compile(r"(19[0-9]{2}|20[0-2][0-9]|[Il1]{2,})")


def check_geometry(boxes: list[dict[str, Any]], shots: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    for b in boxes:
        bid = str(b.get("id") or "?")
        x = float(b.get("x", 0))
        y = float(b.get("y", 0))
        w = float(b.get("w", 0))
        h = float(b.get("h", 0))
        role = str(b.get("role") or "label")
        shot = b.get("shot")
        text = str(b.get("text") or "")
        font_px = b.get("fontSizePx")

        if x < SAFE_LEFT:
            issues.append(
                {
                    "code": "safe_zone_left",
                    "severity": "medium",
                    "shot": shot,
                    "id": bid,
                    "message": f"x={x} < {SAFE_LEFT}",
                }
            )
        if y < SAFE_TOP:
            issues.append(
                {
                    "code": "safe_zone_top",
                    "severity": "medium",
                    "shot": shot,
                    "id": bid,
                    "message": f"y={y} < {SAFE_TOP}",
                }
            )
        if x + w > SAFE_RIGHT:
            issues.append(
                {
                    "code": "safe_zone_right",
                    "severity": "high",
                    "shot": shot,
                    "id": bid,
                    "message": f"x2={x + w} > {SAFE_RIGHT}",
                }
            )
        if role != "subtitle" and y + h > SAFE_BOTTOM:
            issues.append(
                {
                    "code": "safe_zone_bottom",
                    "severity": "high",
                    "shot": shot,
                    "id": bid,
                    "message": f"y2={y + h} > {SAFE_BOTTOM}",
                }
            )

        if isinstance(font_px, (int, float)):
            min_px = 22 if role == "tag" else 28
            if font_px < min_px:
                issues.append(
                    {
                        "code": "font_too_small",
                        "severity": "high",
                        "shot": shot,
                        "id": bid,
                        "message": f"{font_px}px < {min_px}px",
                    }
                )
            if font_px < 36 and AMBIGUOUS_RE.search(text):
                issues.append(
                    {
                        "code": "ambiguous_small_glyphs",
                        "severity": "low",
                        "shot": shot,
                        "id": bid,
                        "message": f"'{text}' a {font_px}px",
                    }
                )

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a.get("shot") is not None and b.get("shot") is not None and a["shot"] != b["shot"]:
                continue
            ox = max(0.0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
            oy = max(0.0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
            if ox > 2 and oy > 2:
                issues.append(
                    {
                        "code": "text_overlap",
                        "severity": "high",
                        "shot": a.get("shot") or b.get("shot"),
                        "id": f"{a.get('id')}+{b.get('id')}",
                        "message": f"overlap {ox:.0f}x{oy:.0f}px",
                    }
                )

    ordered = sorted(shots or [], key=lambda s: float(s.get("t0", 0)))
    for i in range(1, len(ordered)):
        prev, cur = ordered[i - 1], ordered[i]
        if prev.get("framing") and cur.get("framing") and prev["framing"] == cur["framing"]:
            same_cam = bool(prev.get("camera") and cur.get("camera") and prev["camera"] == cur["camera"])
            pf, cf = prev.get("focalPoint"), cur.get("focalPoint")
            if same_cam or not (pf and cf):
                issues.append(
                    {
                        "code": "repeated_framing",
                        "severity": "high" if same_cam else "medium",
                        "shot": cur.get("shot"),
                        "message": f"cadrage repete plans {prev.get('shot')}->{cur.get('shot')} ({cur['framing']})",
                    }
                )
            elif abs(pf[0] - cf[0]) < 80 and abs(pf[1] - cf[1]) < 80:
                issues.append(
                    {
                        "code": "repeated_framing",
                        "severity": "medium",
                        "shot": cur.get("shot"),
                        "message": f"deplacement focal < 80px plans {prev.get('shot')}->{cur.get('shot')}",
                    }
                )

    return {
        "ok": not any(i["severity"] == "high" for i in issues),
        "safe_bounds": {"left": SAFE_LEFT, "top": SAFE_TOP, "right": SAFE_RIGHT, "bottom": SAFE_BOTTOM},
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--layout", required=True, type=Path, help="JSON {boxes: [...], shots: [...]}")
    args = ap.parse_args(argv)
    data = json.loads(args.layout.read_text(encoding="utf-8"))
    res = check_geometry(data.get("boxes") or [], data.get("shots") or [])
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
