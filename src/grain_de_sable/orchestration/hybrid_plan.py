"""P4 — Option mode hybride : generation JSON directe (~15 s) pour la partie editoriale.

Produit FACTS.md, TREATMENT.md, voice/lines.json et deliverable/meta.json afin que
l'agent codeur (Freebuff/OpenCode/Kilo) se concentre uniquement sur la scene visuelle film/.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

REQUIRED_KEYS = {"facts_md", "treatment_md", "lines", "meta"}


def validate_hybrid_bundle(bundle: Any) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(bundle, dict):
        return False, ["bundle must be a JSON object"]
    missing = REQUIRED_KEYS - set(bundle.keys())
    if missing:
        errors.append(f"missing keys: {', '.join(sorted(missing))}")
    lines = bundle.get("lines")
    if not isinstance(lines, list) or len(lines) < 4:
        errors.append("lines must be a list of >= 4 items")
    meta = bundle.get("meta")
    if not isinstance(meta, dict):
        errors.append("meta must be an object")
    else:
        sources = meta.get("sources")
        if (
            not isinstance(sources, list)
            or len([s for s in sources if isinstance(s, str) and s.startswith("https://")]) < 2
        ):
            errors.append("meta.sources must contain >= 2 HTTPS URLs")
    return (not errors), errors


def write_hybrid_bundle(bundle: dict[str, Any], run_dir: Path) -> dict[str, str]:
    ok, errs = validate_hybrid_bundle(bundle)
    if not ok:
        raise ValueError("Invalid hybrid bundle: " + "; ".join(errs))

    film_dir = run_dir / "deliverable" / "film"
    voice_dir = film_dir / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    facts_p = film_dir / "FACTS.md"
    treatment_p = film_dir / "TREATMENT.md"
    lines_p = voice_dir / "lines.json"
    meta_p = run_dir / "deliverable" / "meta.json"

    facts_p.write_text(str(bundle["facts_md"]).rstrip() + "\n", encoding="utf-8")
    treatment_p.write_text(str(bundle["treatment_md"]).rstrip() + "\n", encoding="utf-8")
    lines_p.write_text(json.dumps(bundle["lines"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta_p.write_text(json.dumps(bundle["meta"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "facts_md": str(facts_p),
        "treatment_md": str(treatment_p),
        "lines_json": str(lines_p),
        "meta_json": str(meta_p),
    }


def fetch_hybrid_bundle(
    topic: str, style: str, *, api_key: str | None = None, base_url: str | None = None, model: str | None = None
) -> dict[str, Any]:
    key = api_key or os.environ.get("HYBRID_API_KEY", "").strip()
    if not key:
        raise RuntimeError("HYBRID_API_KEY manquant")
    url = (
        base_url or os.environ.get("HYBRID_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    ).rstrip("/") + "/chat/completions"
    mdl = model or os.environ.get("HYBRID_MODEL", "gemini-2.5-flash")
    prompt = (
        f"Prepare un dossier editorial francais verifie pour un YouTube Short de 48 s "
        f"(style={style}, sujet={topic}). Reponds en JSON strict avec les cles: "
        f"facts_md (string), treatment_md (string), lines (liste de 10-14 objets {{id,voice,delivery,speed,pause_after,say,asr}}), "
        f"meta ({{topic_key,topic_title,title,description,tags,sources,duration_s,credits}})."
    )
    payload = {
        "model": mdl,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        data = json.loads(resp.read().decode("utf-8"))
    return json.loads(data["choices"][0]["message"]["content"])
