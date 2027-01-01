"""Critique visuelle deterministe (P2, mode avertissement non bloquant).

Deux controles legers, sans reseau ni modele :

  - anti-repetition de plans consecutifs : signature perceptuelle 16x16 normalisee (moyenne
    de blocs, zero-centree, norme L1) calculee au milieu de chaque plan sur les images grises
    de ``MediaContext`` (bande sous-titre ``y > 0.72 * H`` masquee). Deux plans consecutifs
    dont la distance cosinus <= ``REPEAT_SIGNATURE_MAX_DIST`` sont signales (meme plan avec un
    leger zoom).
  - safe zones YouTube Shorts : tout texte/etiquette dont la boite ``readcheck``
    (``window.TEXTS(t)`` : ``x0, y0, x1, y1``) entre dans les 22 % du bas ou les 140 px de
    droite est signale. Les boites sont optionnelles (fichier JSON exporte par l'agent ou
    l'outil de rendu) : sans boites, le controle est ignore proprement.

Tant que les seuils ne sont pas calibres sur de vrais runs CI, tout est en mode ``warn`` :
les fonctions retournent des ``warnings`` et jamais d'erreur bloquante.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from . import motion_audit
from .media_context import FRAME_H, FRAME_W, SUBTITLE_MASK_RATIO, MediaContext, mask_frame

DEFAULT_MODE = "warn"
SIGNATURE_SIZE = 16  # miniature perceptuelle 16x16
REPEAT_SIGNATURE_MAX_DIST = 0.08  # distance cosinus max entre deux plans consecutifs (0 = identique)
SHORTS_BOTTOM_RATIO = 0.22  # 22 % du bas interdits par YouTube Shorts
SHORTS_RIGHT_PX = 140  # 140 px de droite interdits par YouTube Shorts
READCHECK_BOX_FILENAMES = ("readcheck_boxes.json", "readcheck.json", "texts.json")


def _box_blur(gray: bytes, width: int, rows: int, radius: int) -> list[int]:
    """Flou de boite separable (rayon en px) : rend la signature tolerante a un leger zoom."""
    if radius <= 0:
        return list(gray)
    # Passe horizontale (prefix sums par ligne).
    horiz = [0] * (width * rows)
    for y in range(rows):
        base = y * width
        prefix = [0] * (width + 1)
        acc = 0
        for x in range(width):
            acc += gray[base + x]
            prefix[x + 1] = acc
        for x in range(width):
            x0 = max(0, x - radius)
            x1 = min(width, x + radius + 1)
            horiz[base + x] = (prefix[x1] - prefix[x0]) // (x1 - x0)
    # Passe verticale (prefix sums par colonne).
    out = [0] * (width * rows)
    for x in range(width):
        prefix = [0] * (rows + 1)
        acc = 0
        for y in range(rows):
            acc += horiz[y * width + x]
            prefix[y + 1] = acc
        for y in range(rows):
            y0 = max(0, y - radius)
            y1 = min(rows, y + radius + 1)
            out[y * width + x] = (prefix[y1] - prefix[y0]) // (y1 - y0)
    return out


def frame_signature(
    frame: bytes,
    width: int = FRAME_W,
    height: int = FRAME_H,
    *,
    size: int = SIGNATURE_SIZE,
    mask_ratio: float = SUBTITLE_MASK_RATIO,
) -> list[float]:
    """Signature perceptuelle 16x16 normalisee d'une image grise (bande sous-titre masquee)."""
    if size <= 0 or width <= 0 or height <= 0:
        return []
    masked = mask_frame(frame, width, height, mask_ratio)
    rows = len(masked) // width
    if rows <= 0:
        return []
    radius = max(1, min(width, rows) // 24)
    smooth = _box_blur(masked, width, rows, radius)
    sig: list[float] = []
    for gy in range(size):
        y0 = (gy * rows) // size
        y1 = max(y0 + 1, ((gy + 1) * rows) // size)
        y1 = min(rows, y1)
        for gx in range(size):
            x0 = (gx * width) // size
            x1 = max(x0 + 1, ((gx + 1) * width) // size)
            x1 = min(width, x1)
            total = 0
            count = 0
            for y in range(y0, y1):
                base = y * width
                for x in range(x0, x1):
                    total += smooth[base + x]
                    count += 1
            sig.append(total / count if count else 0.0)
    mean = sum(sig) / len(sig)
    centered = [v - mean for v in sig]
    norm = math.sqrt(sum(v * v for v in centered))
    if norm <= 1e-9:
        return [0.0] * len(centered)
    return [v / norm for v in centered]


def signature_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Distance cosinus (0 = signatures identiques, 1 = orthogonales, 2 = opposees)."""
    if not a or len(a) != len(b):
        return 1.0
    na = math.sqrt(sum(v * v for v in a))
    nb = math.sqrt(sum(v * v for v in b))
    if na <= 1e-9 or nb <= 1e-9:
        return 1.0
    dot = sum(x * y for x, y in zip(a, b))
    cos = max(-1.0, min(1.0, dot / (na * nb)))
    return max(0.0, 1.0 - cos)


def check_repeated_shots(
    media: MediaContext,
    events_path: Path | str,
    *,
    every: float = motion_audit.AUDIT_EVERY_S,
    width: int = FRAME_W,
    height: int = FRAME_H,
    size: int = SIGNATURE_SIZE,
    threshold: float = REPEAT_SIGNATURE_MAX_DIST,
    mode: str = DEFAULT_MODE,
) -> dict[str, Any]:
    """Signale en warn deux plans consecutifs quasi identiques malgre un leger zoom."""
    events_path = Path(events_path)
    duration = float(getattr(media, "duration", 0.0) or 0.0)
    shots = motion_audit.load_shots(events_path, duration) if duration > 0 else []
    result: dict[str, Any] = {
        "checked": False,
        "mode": mode,
        "threshold": threshold,
        "shots": len(shots),
        "pairs": [],
        "repeats": [],
        "warnings": [],
        "reason": "",
    }
    if not shots or duration <= 0:
        result["reason"] = "events.json sans 'shot' ou duree inconnue"
        return result
    frames = media.frames_gray(every=every, width=width, height=height)
    if not frames:
        result["reason"] = "aucune image decodee"
        return result
    sigs: list[tuple[int, float, list[float]]] = []
    for k, (a, b) in enumerate(shots):
        mid = (a + b) / 2.0
        idx = max(0, min(len(frames) - 1, int(round(mid / max(0.02, every)))))
        sigs.append((k + 1, round(mid, 2), frame_signature(frames[idx], width, height, size=size)))
    result["checked"] = True
    for (s1, m1, sig1), (s2, m2, sig2) in zip(sigs, sigs[1:]):
        dist = round(signature_distance(sig1, sig2), 4)
        pair = {"pair": [s1, s2], "t": [m1, m2], "distance": dist}
        result["pairs"].append(pair)
        if dist <= threshold:
            result["repeats"].append(pair)
            result["warnings"].append(
                f"critique visuelle : plans consecutifs quasi identiques S{s1} (t={m1:.1f}s) et "
                f"S{s2} (t={m2:.1f}s), distance signature {dist:.3f} <= {threshold} — change cadrage, "
                "angle ou sujet (un leger zoom ne fait pas un nouveau plan)"
            )
    return result


def _coerce_box(raw: Any) -> dict[str, Any] | None:
    """Normalise une boite readcheck {x0, y0, x1, y1} (ou bbox [x0,y0,x1,y1])."""
    if not isinstance(raw, dict):
        return None
    box = raw
    if all(k not in raw for k in ("x0", "x1")) and isinstance(raw.get("bbox"), (list, tuple)):
        vals = raw["bbox"]
        if len(vals) != 4:
            return None
        box = {**raw, "x0": vals[0], "y0": vals[1], "x1": vals[2], "y1": vals[3]}
    try:
        x0, y0, x1, y1 = float(box["x0"]), float(box["y0"]), float(box["x1"]), float(box["y1"])
    except (KeyError, TypeError, ValueError):
        return None
    out: dict[str, Any] = {
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "text": str(box.get("text") or ""),
        "id": str(box.get("id") or ""),
    }
    if box.get("t") is not None:
        try:
            out["t"] = float(box["t"])
        except (TypeError, ValueError):
            pass
    return out


def _iter_raw_boxes(data: Any) -> Iterable[Any]:
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and ("x0" in item or "bbox" in item):
                yield item
            elif isinstance(item, dict) and isinstance(item.get("texts"), list):
                base_t = item.get("t")
                for sub in item["texts"]:
                    if isinstance(sub, dict):
                        merged = dict(sub)
                        if base_t is not None and "t" not in merged:
                            merged["t"] = base_t
                        yield merged
    elif isinstance(data, dict):
        for key in ("boxes", "texts", "items"):
            if isinstance(data.get(key), list):
                base_t = data.get("t")
                for sub in data[key]:
                    if isinstance(sub, dict):
                        merged = dict(sub)
                        if base_t is not None and "t" not in merged:
                            merged["t"] = base_t
                        yield merged
                return


def load_readcheck_boxes(source: Any) -> list[dict[str, Any]]:
    """Charge des boites readcheck depuis un JSON (liste, {boxes:[...]}, {t,texts:[...]}) ou une liste."""
    if source is None:
        return []
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.is_file():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return []
    elif isinstance(source, (list, tuple, set)):
        data = list(source)
    elif isinstance(source, Iterable) and not isinstance(source, (dict, bytes, str)):
        data = list(source)
    else:
        data = source
    boxes: list[dict[str, Any]] = []
    for raw in _iter_raw_boxes(data):
        box = _coerce_box(raw)
        if box is not None:
            boxes.append(box)
    return boxes


def find_readcheck_boxes(film_dir: Path | str | None) -> tuple[list[dict[str, Any]], str]:
    """Cherche un fichier de boites readcheck dans film/out/ ; retourne ([], '') si absent."""
    if film_dir is None:
        return [], ""
    out = Path(film_dir) / "out"
    for name in READCHECK_BOX_FILENAMES:
        cand = out / name
        if cand.is_file():
            boxes = load_readcheck_boxes(cand)
            if boxes:
                return boxes, str(cand)
    return [], ""


def check_safe_zones(
    boxes: Iterable[Any] | None,
    *,
    width: int = 1080,
    height: int = 1920,
    bottom_ratio: float = SHORTS_BOTTOM_RATIO,
    right_px: int = SHORTS_RIGHT_PX,
    mode: str = DEFAULT_MODE,
) -> dict[str, Any]:
    """Signale les boites texte/etiquette entrant dans les 22 % du bas ou les 140 px de droite."""
    normalized = [b for b in (load_readcheck_boxes(boxes) if boxes is not None else []) if b]
    bottom_y = height * (1.0 - bottom_ratio)
    right_x = width - right_px
    result: dict[str, Any] = {
        "checked": boxes is not None,
        "mode": mode,
        "boxes": len(normalized),
        "limits": {"bottom_y": round(bottom_y, 1), "right_x": round(right_x, 1)},
        "violations": [],
        "warnings": [],
        "reason": "",
    }
    if boxes is None:
        result["reason"] = "bounding boxes readcheck indisponibles"
        return result
    for box in normalized:
        hits: list[str] = []
        if box["y1"] > bottom_y:
            hits.append(f"22 % du bas (y1={box['y1']:.0f} > {bottom_y:.0f})")
        if box["x1"] > right_x:
            hits.append(f"140 px de droite (x1={box['x1']:.0f} > {right_x:.0f})")
        if not hits:
            continue
        label = box["text"][:40] or box["id"] or "boite"
        entry = {"id": box["id"], "text": box["text"], "t": box.get("t"), "hits": hits}
        result["violations"].append(entry)
        t_txt = f" a t={box['t']:.1f}s" if box.get("t") is not None else ""
        result["warnings"].append(
            f"safe zone Shorts : texte/etiquette {label!r}{t_txt} entre dans " + " et ".join(hits)
        )
    return result


def critique_run(
    media: MediaContext,
    events_path: Path | str,
    *,
    film_dir: Path | str | None = None,
    boxes: Iterable[Any] | None = None,
    every: float = motion_audit.AUDIT_EVERY_S,
    width: int = FRAME_W,
    height: int = FRAME_H,
    threshold: float = REPEAT_SIGNATURE_MAX_DIST,
    mode: str = DEFAULT_MODE,
    video_width: int = 1080,
    video_height: int = 1920,
) -> dict[str, Any]:
    """Critique complete (repetition de plans + safe zones), mode avertissement par defaut."""
    repeats = check_repeated_shots(
        media, events_path, every=every, width=width, height=height, threshold=threshold, mode=mode
    )
    box_list: list[dict[str, Any]] | None
    box_source = ""
    if boxes is not None:
        box_list = load_readcheck_boxes(boxes)
    else:
        if film_dir is not None:
            box_list, box_source = find_readcheck_boxes(film_dir)
            if not box_list:
                box_list = None
        else:
            box_list = None
    safe = check_safe_zones(box_list, width=video_width, height=video_height, mode=mode)
    warnings = [*repeats.get("warnings", []), *safe.get("warnings", [])]
    summary = {
        "mode": mode,
        "checked": bool(repeats.get("checked")),
        "repeated_shots": len(repeats.get("repeats", [])),
        "repeats": repeats.get("repeats", []),
        "signature_threshold": threshold,
        "safe_zones_checked": bool(safe.get("checked")),
        "safe_zone_violations": len(safe.get("violations", [])),
        "safe_zone_source": box_source,
        "warnings": len(warnings),
    }
    return {
        "checked": bool(repeats.get("checked")) or bool(safe.get("checked")),
        "mode": mode,
        "warnings": warnings,
        "repeated_shots": repeats,
        "safe_zones": safe,
        "summary": summary,
    }
