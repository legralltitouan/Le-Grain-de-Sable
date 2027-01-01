"""Juge vision independant (P2, opt-in) : API HTTP compatible OpenAI Vision.

Entrees : planches contact de ``film/out/revue_video/``, ``film/voice/lines.json`` horodate
(enrichi par ``narration.json`` si present) et ``deliverable/thumbnail.jpg``.

Variables d'environnement :
  - ``VISION_CRITIC_API_KEY`` (obligatoire pour agir) ;
  - ``VISION_CRITIC_BASE_URL`` (defaut ``https://api.openai.com/v1``) ;
  - ``VISION_CRITIC_MODEL`` (defaut ``gpt-4o-mini``).

Sans ``VISION_CRITIC_API_KEY`` : retourne ``{"status": "skipped", "reason": "no_api_key"}``
sans aucune erreur, aucun appel reseau et aucun impact sur les crons. Reponse attendue du
modele : JSON strict ``{"pass": bool, "issues": [{"t": float, "shot": str,
"severity": "low|medium|high", "reason": str}]}``. Tout JSON invalide ou erreur HTTP est
capture proprement (``status = "invalid_json"`` ou ``"error"``).

CLI : ``gds vision-check --run-dir work/<run_id>`` (code 0 si skipped ou pass, 1 si le
juge refuse le film ou detecte une issue ``high``, 2 si erreur d'appel / JSON invalide).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT_S = 120.0
MAX_CONTACT_SHEETS = 6  # limite le nombre d'images envoyees
SEVERITIES = ("low", "medium", "high")

SYSTEM_PROMPT = (
    "Tu es un critique visuel de courts metrages d'animation verticale (YouTube Shorts 1080x1920). "
    "Analyse les planches contact horodatees, les lignes de voix horodatees et la miniature. "
    "Verifie : anatomie, proportions, objets flottants, trous de dessin ; faux raccords inter-plans ; "
    "coherence voix <-> image ; lisibilite et ambiguite des polices (1948/1998, I/l) ; repetition de "
    "cadrages ; safe zones Shorts (22 % du bas, 140 px de droite). "
    "Reponds uniquement par un JSON strict de la forme "
    '{"pass": true|false, "issues": [{"t": 0.0, "shot": "S01", "severity": "low|medium|high", '
    '"reason": "..."}]}. Aucun texte autour du JSON.'
)


class VisionCriticError(RuntimeError):
    """Erreur d'appel ou de format du juge vision."""


def config_from_env(env: dict[str, str] | None = None) -> dict[str, str]:
    src = os.environ if env is None else env
    return {
        "api_key": str(src.get("VISION_CRITIC_API_KEY") or "").strip(),
        "base_url": str(src.get("VISION_CRITIC_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/"),
        "model": str(src.get("VISION_CRITIC_MODEL") or DEFAULT_MODEL).strip(),
    }


def _load_lines(film: Path) -> list[dict[str, Any]]:
    voice = film / "voice"
    lines_path = voice / "lines.json"
    if not lines_path.is_file():
        return []
    try:
        raw = json.loads(lines_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(raw, list):
        return []
    timings: dict[str, dict[str, Any]] = {}
    narration = voice / "narration.json"
    if narration.is_file():
        try:
            data = json.loads(narration.read_text(encoding="utf-8"))
            for entry in data.get("lines", []) if isinstance(data, dict) else []:
                if isinstance(entry, dict) and entry.get("id") is not None:
                    timings[str(entry["id"])] = entry
        except Exception:  # noqa: BLE001
            timings = {}
    out: list[dict[str, Any]] = []
    for ln in raw:
        if not isinstance(ln, dict) or ln.get("id") is None:
            continue
        lid = str(ln["id"])
        row: dict[str, Any] = {"id": lid, "text": str(ln.get("text") or ln.get("say") or "")}
        tm = timings.get(lid, {})
        for key in ("start", "end"):
            val = ln.get(key, tm.get(key))
            if val is not None:
                try:
                    row[key] = round(float(val), 2)
                except (TypeError, ValueError):
                    pass
        out.append(row)
    return out


def collect_payload(run_dir: Path | str) -> dict[str, Any]:
    """Rassemble planches contact, lignes horodatees et miniature d'un run."""
    run = Path(run_dir)
    deliver = run / "deliverable"
    film = deliver / "film"
    revue = film / "out" / "revue_video"
    sheets = sorted(revue.glob("*.jpg"))[:MAX_CONTACT_SHEETS] if revue.is_dir() else []
    thumb = deliver / "thumbnail.jpg"
    images = [*sheets, *([thumb] if thumb.is_file() else [])]
    return {
        "images": images,
        "lines": _load_lines(film),
        "has_thumbnail": thumb.is_file(),
        "sheets": len(sheets),
    }


def _data_url(path: Path) -> str:
    suffix = path.suffix.lower()
    mime = "image/png" if suffix == ".png" else "image/jpeg"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def build_request(payload: dict[str, Any], model: str) -> dict[str, Any]:
    """Construit la requete chat/completions compatible OpenAI Vision."""
    lines_txt = json.dumps(payload.get("lines", []), ensure_ascii=False)
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                "Lignes de voix horodatees (voice/lines.json) : "
                + lines_txt
                + f"\nImages fournies : {len(payload.get('images', []))} (planches contact + miniature)."
            ),
        }
    ]
    for img in payload.get("images", []):
        content.append({"type": "image_url", "image_url": {"url": _data_url(Path(img))}})
    return {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    }


def _http_post(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (URL configurable par l'operateur)
        raw = resp.read().decode("utf-8", errors="replace")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise VisionCriticError("reponse HTTP non objet")
    return parsed


def parse_verdict(content: str) -> dict[str, Any]:
    """Valide le JSON strict du juge : {"pass": bool, "issues": [...]}."""
    if not isinstance(content, str) or not content.strip():
        raise VisionCriticError("reponse vide")
    text = content.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise VisionCriticError(f"JSON invalide : {exc}") from exc
    if not isinstance(data, dict):
        raise VisionCriticError("verdict non objet")
    if not isinstance(data.get("pass"), bool):
        raise VisionCriticError("champ 'pass' booleen manquant")
    raw_issues = data.get("issues")
    if not isinstance(raw_issues, list):
        raise VisionCriticError("champ 'issues' liste manquant")
    issues: list[dict[str, Any]] = []
    for i, item in enumerate(raw_issues):
        if not isinstance(item, dict):
            raise VisionCriticError(f"issues[{i}] non objet")
        try:
            t_val = float(item["t"])
        except (KeyError, TypeError, ValueError) as exc:
            raise VisionCriticError(f"issues[{i}].t numerique manquant") from exc
        severity = str(item.get("severity") or "").strip().lower()
        if severity not in SEVERITIES:
            raise VisionCriticError(f"issues[{i}].severity invalide ({severity!r})")
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise VisionCriticError(f"issues[{i}].reason manquant")
        issues.append(
            {
                "t": round(t_val, 2),
                "shot": str(item.get("shot") or ""),
                "severity": severity,
                "reason": reason.strip(),
            }
        )
    return {"pass": data["pass"], "issues": issues}


def _skipped(reason: str) -> dict[str, Any]:
    return {
        "status": "skipped",
        "reason": reason,
        "pass": None,
        "issues": [],
        "high_issues": [],
        "warnings": [],
        "skipped": True,
    }


def check_run(
    run_dir: Path | str,
    *,
    env: dict[str, str] | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]] | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Lance le juge vision sur un run ; skipped propre sans cle API, aucune exception levee."""
    cfg = config_from_env(env)
    if not cfg["api_key"]:
        return _skipped("no_api_key")
    try:
        payload = collect_payload(run_dir)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "reason": f"lecture du run impossible : {exc}",
            "pass": None,
            "issues": [],
            "high_issues": [],
            "warnings": [],
            "skipped": False,
        }
    if not payload["images"]:
        return _skipped("no_images")
    request = build_request(payload, cfg["model"])
    url = f"{cfg['base_url']}/chat/completions"
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    post = http_post or _http_post
    try:
        response = post(url, headers, request, timeout)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "reason": f"appel HTTP impossible : {exc}",
            "pass": None,
            "issues": [],
            "high_issues": [],
            "warnings": [],
            "skipped": False,
            "model": cfg["model"],
            "images": len(payload["images"]),
        }
    content: Any = ""
    try:
        choices = response.get("choices") or []
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    except (IndexError, AttributeError, TypeError):
        content = ""
    try:
        verdict = parse_verdict(str(content or ""))
    except VisionCriticError as exc:
        return {
            "status": "invalid_json",
            "reason": str(exc),
            "pass": None,
            "issues": [],
            "high_issues": [],
            "warnings": [],
            "skipped": False,
            "model": cfg["model"],
            "images": len(payload["images"]),
            "raw": str(content or "")[:500],
        }
    issues = verdict["issues"]
    high = [i for i in issues if i["severity"] == "high"]
    warnings = [f"juge vision ({i['severity']}) {i['shot'] or '?'} t={i['t']:.1f}s : {i['reason']}" for i in issues]
    return {
        "status": "ok",
        "pass": verdict["pass"],
        "issues": issues,
        "high_issues": high,
        "high_count": len(high),
        "warnings": warnings,
        "skipped": False,
        "model": cfg["model"],
        "images": len(payload["images"]),
        "sheets": payload["sheets"],
        "has_thumbnail": payload["has_thumbnail"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", required=True, help="dossier work/<run_id>")
    args = ap.parse_args(argv)
    res = check_run(Path(args.run_dir))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    status = res.get("status")
    if status == "skipped":
        print(f"VISION: SKIPPED ({res.get('reason')})")
        return 0
    if status != "ok":
        print(f"VISION: ERROR ({res.get('reason')})", file=sys.stderr)
        return 2
    if res.get("pass") and not res.get("high_issues"):
        print("VISION: PASS")
        return 0
    print("VISION: FAIL", file=sys.stderr)
    for msg in res.get("warnings", []):
        print(f"  - {msg}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
