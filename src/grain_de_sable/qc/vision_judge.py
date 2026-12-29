"""P2 — Juge vision multimodal independant (1 appel API separe apres gds qc).

Lit les planches contact + la miniature 1080x1920 + voice/lines.json horodate,
retourne un verdict JSON strict {pass, issues: [{t, shot, severity, category, reason, fix_hint}]}.
En cas de `severity == "high"`, genere `vision_fix_brief.md` pour une unique passe
de correction ciblee avant publication.

Variables d'environnement :
  VISION_JUDGE_API_KEY   (obligatoire pour l'appel reseau)
  VISION_JUDGE_BASE_URL  (defaut : https://generativelanguage.googleapis.com/v1beta/openai)
  VISION_JUDGE_MODEL     (defaut : gemini-2.5-flash)
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ALLOWED_SEVERITIES = {"high", "medium", "low"}
ALLOWED_CATEGORIES = {
    "anatomy_proportion",
    "floating_object",
    "drawing_gap",
    "scale_mismatch",
    "continuity_break",
    "voice_image_mismatch",
    "ambiguous_font",
    "text_overlap",
    "repeated_framing",
}

SYSTEM_PROMPT = """Tu es un juge vision independant pour des YouTube Shorts documentaires (1080x1920, francais).
Controle systematiquement :
- anatomie / proportions cassees, mains ou objets flottants, trous de dessin, echelles incoherentes ;
- faux raccords entre plans consecutifs et contradictions voix <-> image ;
- polices ambigues en petit (ex. 1948 vs 1998, I vs l) et textes chevauches ou coupes ;
- repetition visuelle de cadrages consecutifs ;
- presence de texte parasite ou voile sombre sur la miniature.

Reponds EXCLUSIVEMENT en JSON strict :
{
  "pass": boolean,
  "issues": [
    {
      "t": number,
      "shot": integer,
      "severity": "high" | "medium" | "low",
      "category": "anatomy_proportion" | "floating_object" | "drawing_gap" | "scale_mismatch" | "continuity_break" | "voice_image_mismatch" | "ambiguous_font" | "text_overlap" | "repeated_framing",
      "reason": string,
      "fix_hint": string
    }
  ]
}
Regle : pass = true uniquement s'il n'y a AUCUNE issue de severite "high"."""


def validate_verdict(raw: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(raw, dict):
        return {"valid": False, "errors": ["verdict must be a JSON object"], "high_issues": [], "needs_fix": False}
    if not isinstance(raw.get("pass"), bool):
        errors.append("missing boolean 'pass'")
    issues = raw.get("issues")
    if not isinstance(issues, list):
        errors.append("missing list 'issues'")
        return {"valid": False, "errors": errors, "high_issues": [], "needs_fix": False}

    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(issues):
        if not isinstance(item, dict):
            errors.append(f"issues[{idx}] must be an object")
            continue
        t = item.get("t")
        shot = item.get("shot")
        sev = item.get("severity")
        cat = item.get("category", "continuity_break")
        reason = item.get("reason")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or t < 0:
            errors.append(f"issues[{idx}].t invalid")
        if not isinstance(shot, int) or isinstance(shot, bool) or shot < 0:
            errors.append(f"issues[{idx}].shot invalid")
        if sev not in ALLOWED_SEVERITIES:
            errors.append(f"issues[{idx}].severity invalid")
        if cat not in ALLOWED_CATEGORIES:
            errors.append(f"issues[{idx}].category invalid ({cat})")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"issues[{idx}].reason missing")
        else:
            cleaned.append(
                {
                    "t": float(t) if isinstance(t, (int, float)) else 0.0,
                    "shot": int(shot) if isinstance(shot, int) else 0,
                    "severity": sev,
                    "category": cat,
                    "reason": reason.strip(),
                    "fix_hint": str(item.get("fix_hint") or "").strip(),
                }
            )

    high_issues = [i for i in cleaned if i["severity"] == "high"]
    if raw.get("pass") is True and high_issues:
        errors.append("incoherent verdict: pass=true while severity='high' issues exist")

    return {
        "valid": not errors,
        "verdict": {"pass": bool(raw.get("pass")), "issues": cleaned} if not errors else None,
        "high_issues": high_issues,
        "needs_fix": bool(high_issues),
        "errors": errors,
    }


def render_fix_brief(high_issues: list[dict[str, Any]]) -> str:
    lines = [
        "# Passe de correction ciblee (juge vision independant)",
        "",
        "Corrige UNIQUEMENT les defauts critiques ci-dessous puis re-rends et relance `gds qc` :",
        "",
    ]
    for idx, it in enumerate(high_issues, start=1):
        hint = f" -> {it['fix_hint']}" if it.get("fix_hint") else ""
        lines.append(f"{idx}. [plan {it['shot']} @ {it['t']:.2f}s | {it['category']}] {it['reason']}{hint}")
    lines.append("")
    return "\n".join(lines)


def _encode_image(path: Path) -> dict[str, Any]:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def build_multimodal_payload(
    sheets: list[Path],
    thumbnail: Path | None,
    lines_json: list[dict[str, Any]],
    model: str,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": "voice/lines.json horodate :\n" + json.dumps(lines_json, ensure_ascii=False, indent=2),
        }
    ]
    for sheet in sheets:
        content.append({"type": "text", "text": f"Planche contact : {sheet.name}"})
        content.append(_encode_image(sheet))
    if thumbnail and thumbnail.is_file():
        content.append({"type": "text", "text": "Miniature 1080x1920 (sans texte ni assombrissement) :"})
        content.append(_encode_image(thumbnail))
    return {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    }


def _strip_json_fences(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


def call_vision_judge(
    payload: dict[str, Any],
    *,
    api_key: str,
    base_url: str,
    timeout_s: float = 90.0,
    max_attempts: int = 2,
) -> dict[str, Any]:
    import time
    import urllib.error

    url = base_url.rstrip("/") + "/chat/completions"
    data = json.dumps(payload).encode("utf-8")
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
                body = json.loads(resp.read().decode("utf-8"))
            raw_text = _strip_json_fences(str(body["choices"][0]["message"]["content"]))
            return json.loads(raw_text)
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt < max_attempts:
                time.sleep(2.0 * attempt)
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < max_attempts:
                time.sleep(2.0 * attempt)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--fix-brief", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="Valide le chargement sans appeler l'API")
    args = ap.parse_args(argv)

    run_dir: Path = args.run_dir
    film_dir = run_dir / "deliverable" / "film"
    sheets = sorted((film_dir / "out" / "revue_video").glob("*.jpg"))
    thumb = run_dir / "deliverable" / "thumbnail.jpg"
    lines_path = film_dir / "voice" / "lines.json"
    lines_data = json.loads(lines_path.read_text(encoding="utf-8")) if lines_path.is_file() else []

    if not args.dry_run and not sheets:
        print("Aucune planche contact trouvee dans film/out/revue_video/ : juge vision annule.", file=sys.stderr)
        return 2

    model = os.environ.get("VISION_JUDGE_MODEL", "gemini-2.5-flash")
    payload = build_multimodal_payload(sheets, thumb if thumb.is_file() else None, lines_data, model)
    if args.dry_run:
        print(json.dumps({"ok": True, "sheets": len(sheets), "has_thumbnail": thumb.is_file(), "lines": len(lines_data)}))
        return 0

    api_key = os.environ.get("VISION_JUDGE_API_KEY", "").strip()
    if not api_key:
        print("VISION_JUDGE_API_KEY manquant : impossible d'appeler le juge vision.", file=sys.stderr)
        return 2
    base_url = os.environ.get("VISION_JUDGE_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    raw_verdict = call_vision_judge(payload, api_key=api_key, base_url=base_url)
    checked = validate_verdict(raw_verdict)
    out_path = args.out or (film_dir / "out" / "vision_verdict.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(checked, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if checked["needs_fix"]:
        brief_path = args.fix_brief or (film_dir / "out" / "vision_fix_brief.md")
        brief_path.write_text(render_fix_brief(checked["high_issues"]), encoding="utf-8")
        return 1
    return 0 if checked["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
