"""Generation de work/<run_id>/TASK.md et work/<run_id>/published_summary.txt.

Le resume du registre est ecrit a cote du TASK.md a partir de ``state/published.json`` (source
unique de verite) : le brief de l'agent y renvoie au lieu d'injecter un fichier texte versionne.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shlex
from pathlib import Path
from typing import Any

from ..common.fs import atomic_write_text
from ..common.paths import repo_root
from ..state import registry


def py_cmd() -> str:
    return "python" if os.name == "nt" else "python3"


def render_published_summary(root: Path | str | None = None) -> str:
    return registry.render_summary(registry.load_state(root))


def write_published_summary(run_dir: Path | str, root: Path | str | None = None) -> Path:
    """Ecrit work/<run_id>/published_summary.txt depuis state/published.json."""
    path = Path(run_dir) / "published_summary.txt"
    atomic_write_text(path, render_published_summary(root))
    return path


def render_task(
    run_id: str,
    run_dir: Path,
    cfg: dict[str, Any],
    mode: str,
    style: str,
    topic: str | None,
    root: Path | str | None = None,
) -> str:
    base = Path(root) if root else repo_root()
    fmt = cfg.get("format", {})
    voice = cfg.get("voice", {})
    limits = cfg.get("limits", {})
    workers = os.environ.get("PRODUCTION_WORKERS") or "4"
    lib = os.environ.get("LEMO_LIB") or str(Path.home() / "lemo-opuscar")
    engine = "qwen"
    model = str(voice.get("model") or "qwen3-tts-1.7b")
    speaker = str(voice.get("voice") or "ryan")
    if topic:
        directive = (
            f"**Sujet impose par l'operateur : « {topic} ».** Traite exactement ce sujet "
            "(verifie les faits, les dates et les sources ; ne deforme pas l'histoire)."
        )
    else:
        directive = (
            "**Choisis toi-meme un sujet neuf** (aucune contrainte d'operateur). "
            "Pose-toi la question : quel fait divers ferait un film court inoubliable ?"
        )
    run_abs = str(run_dir.resolve()).replace("\\", "/")
    tts_argv = [
        py_cmd(),
        "scripts/qwen_tts.py",
        "--lines",
        f"{run_abs}/voice/lines.json",
        "--out",
        f"{run_abs}/voice",
        "--concat",
        f"{run_abs}/voice/narration.wav",
        "--model",
        model,
        "--voice",
        speaker,
        "--language",
        str(voice.get("language", "fr")),
        "--speed",
        str(voice.get("speed", 1.0)),
        "--rate",
        str(voice.get("rate", 0)),
        "--gap",
        str(voice.get("gap_s", 0.3)),
        "--seed",
        str(voice.get("seed", 42)),
        "--threads",
        str(workers),
    ]
    instruct = voice.get("instruct")
    if instruct:
        tts_argv += ["--instruct", str(instruct)]
    if os.environ.get("SPEECH_BIN"):
        tts_argv += ["--speech-bin", os.environ["SPEECH_BIN"]]
    if os.environ.get("SPEECH_DEVICE"):
        tts_argv += ["--device", os.environ["SPEECH_DEVICE"]]
    mapping = {
        "{{RUN_ID}}": run_id,
        "{{RUN_DIR}}": f"work/{run_id}",
        "{{RUN_DIR_ABS}}": run_abs,
        "{{DATE}}": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "{{MODE}}": mode,
        "{{STYLE}}": style,
        "{{CHANNEL_NAME}}": cfg.get("channel", {}).get("name", "Shorts"),
        "{{LIB}}": lib,
        "{{PY}}": py_cmd(),
        "{{FPS}}": str(fmt.get("fps", 24)),
        "{{WORKERS}}": str(workers),
        "{{DURATION_TARGET}}": str(fmt.get("duration_target_s", 60)),
        "{{DURATION_MIN}}": str(limits.get("duration_min_s", fmt.get("duration_min_s", 48))),
        "{{DURATION_MAX}}": str(limits.get("duration_max_s", fmt.get("duration_max_s", 63))),
        "{{SPEAKER}}": speaker,
        "{{VOICE_ENGINE}}": engine,
        "{{VOICE_MODEL}}": model,
        "{{VOICE_RATE}}": str(voice.get("rate", 0)),
        "{{GAP_S}}": str(voice.get("gap_s", 0.3)),
        "{{CAST_JSON}}": json.dumps(voice.get("cast", {}), ensure_ascii=False),
        "{{TOPIC_DIRECTIVE}}": directive,
        "{{CONFIG_JSON}}": json.dumps(cfg, ensure_ascii=False, indent=2),
        "{{TTS_CMD}}": " ".join(shlex.quote(a) if " " in a or '"' in a else a for a in tts_argv),
    }
    template = (base / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    for key, value in mapping.items():
        template = template.replace(key, value)
    return template
