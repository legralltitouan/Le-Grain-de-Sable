"""Generation de work/<run_id>/TASK.md et work/<run_id>/published_summary.txt.

Le resume du registre est ecrit a cote du TASK.md a partir de ``state/published.json`` (source
unique de verite) : le brief de l'agent y renvoie au lieu d'injecter un fichier texte versionne.

Les seuils exposes au prompt (loudness, true peak, ASR, pauses, vitesse, mix, mouvement, revue,
sources, budget de rendu) sont injectes depuis le code et la configuration reels (Lot 10) : aucune
valeur numerique de seuil n'est codee en dur dans ``prompts/freebuff_task.md``.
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
from ..qc import audio_qc, deliverable, media_context, motion_audit, render_budget, sources_qc
from ..state import registry
from ..voice import asr_check, deliveries, tts


def py_cmd() -> str:
    return "python" if os.name == "nt" else "python3"


def fmt_num(value: float | int) -> str:
    """Formate un seuil numerique sans zeros inutiles (ex. -15.5, 1.32, 3)."""
    return f"{float(value):g}"


def render_published_summary(root: Path | str | None = None) -> str:
    return registry.render_summary(registry.load_state(root))


def write_published_summary(run_dir: Path | str, root: Path | str | None = None) -> Path:
    """Ecrit work/<run_id>/published_summary.txt depuis state/published.json."""
    path = Path(run_dir) / "published_summary.txt"
    atomic_write_text(path, render_published_summary(root))
    return path


def threshold_mapping() -> dict[str, str]:
    """Seuils qualite injectes dans le prompt, tous issus du code/config reel."""
    return {
        "{{LOUDNESS_MIN}}": fmt_num(deliverable.LOUDNESS_MIN),
        "{{LOUDNESS_MAX}}": fmt_num(deliverable.LOUDNESS_MAX),
        "{{TRUE_PEAK_MAX}}": fmt_num(deliverable.TRUE_PEAK_MAX_DBTP),
        "{{COLOR_SPACE}}": deliverable.COLOR_SPACE_EXPECTED,
        "{{MIN_KEYS_PASSE1}}": str(deliverable.MIN_KEYS_PASSE1),
        "{{MIN_KEYS_PASSE2}}": str(deliverable.MIN_KEYS_PASSE2),
        "{{MIN_KEYS_PASSE3}}": str(deliverable.MIN_KEYS_PASSE3),
        "{{MIN_ROWS_PASSE1}}": str(deliverable.MIN_ROWS_PASSE1),
        "{{MIN_ROWS_PASSE2}}": str(deliverable.MIN_ROWS_PASSE2),
        "{{MIN_ROWS_PASSE3}}": str(deliverable.MIN_ROWS_PASSE3),
        "{{MIN_JOURNAL_LINES}}": str(deliverable.MIN_JOURNAL_LINES),
        "{{MIN_DISTINCT_DELIVERIES}}": str(deliverable.MIN_DISTINCT_DELIVERIES),
        "{{MIX_MIN_DELTA_VM_DB}}": fmt_num(deliverable.MIX_MIN_DELTA_VM_DB),
        "{{MIX_MAX_FOLEY_BELOW_MUSIC_DB}}": fmt_num(deliverable.MIX_MAX_FOLEY_BELOW_MUSIC_DB),
        "{{MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB}}": fmt_num(deliverable.MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB),
        "{{ASR_MIN_SIM}}": fmt_num(asr_check.DEFAULT_THRESHOLD),
        "{{TAKE_MIN_ASR}}": fmt_num(tts.DEFAULT_MIN_ASR),
        "{{TAKES}}": str(tts.DEFAULT_TAKES),
        "{{MAX_PAUSE_S}}": fmt_num(tts.DEFAULT_MAX_PAUSE_S),
        "{{SPEED_MIN}}": fmt_num(deliveries.SPEED_MIN),
        "{{SPEED_MAX}}": fmt_num(deliveries.SPEED_MAX),
        "{{SPEED_WARN}}": fmt_num(deliveries.SPEED_WARN),
        "{{SPEED_HARD_MAX}}": fmt_num(deliveries.SPEED_HARD_MAX),
        "{{SPEED_FAIL}}": fmt_num(deliveries.SPEED_FAIL),
        "{{SPEED_DEFAULT}}": fmt_num(deliveries.DEFAULT_SPEED),
        "{{VOICES_ALLOWED}}": ", ".join(deliveries.ALLOWED_BY_VOICE),
        "{{DELIVERIES_DETAIL}}": deliveries.presets_detail(),
        "{{DELIVERIES_BANNED}}": ", ".join(deliveries.BANNED_DELIVERIES),
        "{{DEFAULT_DELIVERY}}": deliveries.DEFAULT_DELIVERY,
        "{{VOICE_MEDIAN_MIN_SPS}}": fmt_num(audio_qc.VOICE_MIN_MEDIAN_SPS),
        "{{VOICE_TARGET_MIN_SPS}}": fmt_num(audio_qc.VOICE_TARGET_MIN_SPS),
        "{{VOICE_TARGET_MAX_SPS}}": fmt_num(audio_qc.VOICE_TARGET_MAX_SPS),
        "{{VOICE_LINE_MIN_SPS}}": fmt_num(audio_qc.VOICE_MIN_LINE_SPS),
        "{{VOICE_LINE_MAX_SPS}}": fmt_num(audio_qc.VOICE_MAX_LINE_SPS),
        "{{VOICE_LINE_MAX_S}}": fmt_num(audio_qc.VOICE_MAX_LINE_S),
        "{{PAUSE_MIN_DROP_DB}}": fmt_num(audio_qc.MIN_GAP_DROP_DB),
        "{{PAUSE_MEASURE_MIN_S}}": fmt_num(audio_qc.MIN_PAUSE_S),
        "{{MAX_TAIL_S}}": fmt_num(audio_qc.MAX_TAIL_S),
        "{{TAIL_TARGET_MIN_S}}": fmt_num(audio_qc.TAIL_TARGET_MIN_S),
        "{{TAIL_TARGET_MAX_S}}": fmt_num(audio_qc.TAIL_TARGET_MAX_S),
        "{{MAX_START_DELAY_S}}": fmt_num(audio_qc.MAX_START_DELAY_S),
        "{{MAX_MEDIAN_GAP_S}}": fmt_num(audio_qc.MAX_MEDIAN_GAP_S),
        "{{MAX_GAP_S}}": fmt_num(audio_qc.MAX_GAP_S),
        "{{LONG_GAP_S}}": fmt_num(audio_qc.LONG_GAP_S),
        "{{MAX_LONG_GAPS}}": str(audio_qc.MAX_LONG_GAPS),
        "{{MIN_ACTIVE_VOICE_PCT}}": fmt_num(round(audio_qc.MIN_ACTIVE_VOICE_RATIO * 100)),
        "{{TOTAL_SILENCE_DB}}": fmt_num(audio_qc.NOISE_DB),
        "{{MIN_GAP_S}}": fmt_num(audio_qc.MIN_GAP_S),
        "{{TSFX_TOL_S}}": fmt_num(audio_qc.TRANSITION_SHOT_TOL_S),
        "{{TSFX_MAX_RATIO}}": str(audio_qc.TRANSITION_MAX_RATIO),
        "{{TSFX_MAX_RMS_OVER_GAP_DB}}": fmt_num(audio_qc.TRANSITION_MAX_RMS_OVER_GAP_DB),
        "{{TSFX_MAX_PEAK_OVER_VOICE_DB}}": fmt_num(audio_qc.TRANSITION_MAX_PEAK_OVER_VOICE_DB),
        "{{SUBTITLE_MASK_RATIO}}": fmt_num(media_context.SUBTITLE_MASK_RATIO),
        "{{EMPTY_STD}}": fmt_num(motion_audit.EMPTY_HARD_STD),
        "{{MOTION_MIN_DIFF}}": fmt_num(motion_audit.LOW_MOTION_DIFF),
        "{{MAX_STATIC_SHOTS_PCT}}": fmt_num(round((1.0 - motion_audit.MIN_MOVING_SHOTS_RATIO) * 100)),
        "{{STATIC_RUN_MAX_S}}": fmt_num(motion_audit.STATIC_RUN_MAX_S),
        "{{STATIC_COVER_MAX_PCT}}": fmt_num(round(motion_audit.STATIC_COVER_MAX_RATIO * 100)),
        "{{MIN_SOURCE_DOMAINS}}": str(sources_qc.MIN_DOMAINS),
        "{{RENDER_BUDGET_MAX_MIN}}": fmt_num(render_budget.DEFAULT_MAX_MIN),
    }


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
        "gds",
        "voice",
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
        str(voice.get("speed", deliveries.DEFAULT_SPEED)),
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
        "{{GDS}}": "gds",
        "{{FPS}}": str(fmt.get("fps", 24)),
        "{{WORKERS}}": str(workers),
        "{{DURATION_TARGET}}": str(fmt.get("duration_target_s", 60)),
        "{{DURATION_MIN}}": str(limits.get("duration_min_s", fmt.get("duration_min_s", 48))),
        "{{DURATION_MAX}}": str(limits.get("duration_max_s", fmt.get("duration_max_s", 63))),
        "{{MIN_SOURCES}}": str(int(limits.get("min_sources", 2))),
        "{{SPEAKER}}": speaker,
        "{{VOICE_ENGINE}}": engine,
        "{{VOICE_MODEL}}": model,
        "{{VOICE_RATE}}": str(voice.get("rate", 0)),
        "{{GAP_S}}": str(voice.get("gap_s", 0.3)),
        "{{CAST_JSON}}": json.dumps(voice.get("cast", {}), ensure_ascii=False),
        "{{TOPIC_DIRECTIVE}}": directive,
        "{{CONFIG_JSON}}": json.dumps(cfg, ensure_ascii=False, indent=2),
        "{{TTS_CMD}}": " ".join(shlex.quote(a) if " " in a or '"' in a else a for a in tts_argv),
        **threshold_mapping(),
    }
    template = (base / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    for key, value in mapping.items():
        template = template.replace(key, value)
    return template
