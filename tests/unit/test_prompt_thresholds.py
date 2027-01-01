"""Les seuils exposes aux prompts proviennent du code et de la config reels (Lot 10)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from grain_de_sable.orchestration import task_builder
from grain_de_sable.qc import audio_qc, deliverable, media_context, motion_audit, render_budget, sources_qc
from grain_de_sable.voice import asr_check, deliveries, tts

ROOT = Path(__file__).resolve().parents[2]
# Taille de reference au commit 5356be5 (fin Vague 2) : AGENTS.md + prompts/freebuff_task.md.
BASELINE_BYTES = 114_746


def _render(tmp_path: Path) -> str:
    cfg = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    return task_builder.render_task(
        "test-run", tmp_path / "work" / "test-run", cfg, "prod", "impasto", "Le mystere teste", root=ROOT
    )


def test_prompt_has_no_unresolved_placeholder(tmp_path: Path) -> None:
    text = _render(tmp_path)
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", text)
    assert leftover == [], f"placeholders non resolus : {sorted(set(leftover))}"


def test_thresholds_come_from_real_code_and_config(tmp_path: Path) -> None:
    text = _render(tmp_path)
    expected = {
        "{{LOUDNESS_MIN}}": f"{deliverable.LOUDNESS_MIN:g}",
        "{{LOUDNESS_MAX}}": f"{deliverable.LOUDNESS_MAX:g}",
        "{{TRUE_PEAK_MAX}}": f"{deliverable.TRUE_PEAK_MAX_DBTP:g}",
        "{{COLOR_SPACE}}": deliverable.COLOR_SPACE_EXPECTED,
        "{{MIN_KEYS_PASSE1}}": str(deliverable.MIN_KEYS_PASSE1),
        "{{MIN_KEYS_PASSE2}}": str(deliverable.MIN_KEYS_PASSE2),
        "{{MIN_KEYS_PASSE3}}": str(deliverable.MIN_KEYS_PASSE3),
        "{{MIN_ROWS_PASSE1}}": str(deliverable.MIN_ROWS_PASSE1),
        "{{MIN_ROWS_PASSE2}}": str(deliverable.MIN_ROWS_PASSE2),
        "{{MIN_ROWS_PASSE3}}": str(deliverable.MIN_ROWS_PASSE3),
        "{{MIN_JOURNAL_LINES}}": str(deliverable.MIN_JOURNAL_LINES),
        "{{MIN_DISTINCT_DELIVERIES}}": str(deliverable.MIN_DISTINCT_DELIVERIES),
        "{{MIX_MIN_DELTA_VM_DB}}": f"{deliverable.MIX_MIN_DELTA_VM_DB:g}",
        "{{MIX_MAX_FOLEY_BELOW_MUSIC_DB}}": f"{deliverable.MIX_MAX_FOLEY_BELOW_MUSIC_DB:g}",
        "{{MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB}}": f"{deliverable.MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB:g}",
        "{{ASR_MIN_SIM}}": f"{asr_check.DEFAULT_THRESHOLD:g}",
        "{{TAKE_MIN_ASR}}": f"{tts.DEFAULT_MIN_ASR:g}",
        "{{TAKES}}": str(tts.DEFAULT_TAKES),
        "{{MAX_PAUSE_S}}": f"{tts.DEFAULT_MAX_PAUSE_S:g}",
        "{{SPEED_MIN}}": f"{deliveries.SPEED_MIN:g}",
        "{{SPEED_MAX}}": f"{deliveries.SPEED_MAX:g}",
        "{{SPEED_HARD_MAX}}": f"{deliveries.SPEED_HARD_MAX:g}",
        "{{SPEED_WARN}}": f"{deliveries.SPEED_WARN:g}",
        "{{SPEED_FAIL}}": f"{deliveries.SPEED_FAIL:g}",
        "{{SPEED_DEFAULT}}": f"{deliveries.DEFAULT_SPEED:g}",
        "{{VOICES_ALLOWED}}": ", ".join(deliveries.ALLOWED_BY_VOICE),
        "{{DELIVERIES_DETAIL}}": deliveries.presets_detail(),
        "{{DELIVERIES_BANNED}}": ", ".join(deliveries.BANNED_DELIVERIES),
        "{{DEFAULT_DELIVERY}}": deliveries.DEFAULT_DELIVERY,
        "{{VOICE_MEDIAN_MIN_SPS}}": f"{audio_qc.VOICE_MIN_MEDIAN_SPS:g}",
        "{{VOICE_TARGET_MIN_SPS}}": f"{audio_qc.VOICE_TARGET_MIN_SPS:g}",
        "{{VOICE_TARGET_MAX_SPS}}": f"{audio_qc.VOICE_TARGET_MAX_SPS:g}",
        "{{VOICE_LINE_MIN_SPS}}": f"{audio_qc.VOICE_MIN_LINE_SPS:g}",
        "{{VOICE_LINE_MAX_SPS}}": f"{audio_qc.VOICE_MAX_LINE_SPS:g}",
        "{{VOICE_LINE_MAX_S}}": f"{audio_qc.VOICE_MAX_LINE_S:g}",
        "{{PAUSE_MIN_DROP_DB}}": f"{audio_qc.MIN_GAP_DROP_DB:g}",
        "{{PAUSE_MEASURE_MIN_S}}": f"{audio_qc.MIN_PAUSE_S:g}",
        "{{MAX_TAIL_S}}": f"{audio_qc.MAX_TAIL_S:g}",
        "{{TAIL_TARGET_MIN_S}}": f"{audio_qc.TAIL_TARGET_MIN_S:g}",
        "{{TAIL_TARGET_MAX_S}}": f"{audio_qc.TAIL_TARGET_MAX_S:g}",
        "{{MAX_START_DELAY_S}}": f"{audio_qc.MAX_START_DELAY_S:g}",
        "{{MAX_MEDIAN_GAP_S}}": f"{audio_qc.MAX_MEDIAN_GAP_S:g}",
        "{{MAX_GAP_S}}": f"{audio_qc.MAX_GAP_S:g}",
        "{{LONG_GAP_S}}": f"{audio_qc.LONG_GAP_S:g}",
        "{{MAX_LONG_GAPS}}": str(audio_qc.MAX_LONG_GAPS),
        "{{MIN_ACTIVE_VOICE_PCT}}": f"{round(audio_qc.MIN_ACTIVE_VOICE_RATIO * 100):g}",
        "{{TOTAL_SILENCE_DB}}": f"{audio_qc.NOISE_DB:g}",
        "{{MIN_GAP_S}}": f"{audio_qc.MIN_GAP_S:g}",
        "{{TSFX_TOL_S}}": f"{audio_qc.TRANSITION_SHOT_TOL_S:g}",
        "{{TSFX_MAX_RATIO}}": str(audio_qc.TRANSITION_MAX_RATIO),
        "{{TSFX_MAX_RMS_OVER_GAP_DB}}": f"{audio_qc.TRANSITION_MAX_RMS_OVER_GAP_DB:g}",
        "{{TSFX_MAX_PEAK_OVER_VOICE_DB}}": f"{audio_qc.TRANSITION_MAX_PEAK_OVER_VOICE_DB:g}",
        "{{SUBTITLE_MASK_RATIO}}": f"{media_context.SUBTITLE_MASK_RATIO:g}",
        "{{EMPTY_STD}}": f"{motion_audit.EMPTY_HARD_STD:g}",
        "{{MOTION_MIN_DIFF}}": f"{motion_audit.LOW_MOTION_DIFF:g}",
        "{{MAX_STATIC_SHOTS_PCT}}": f"{round((1.0 - motion_audit.MIN_MOVING_SHOTS_RATIO) * 100):g}",
        "{{STATIC_RUN_MAX_S}}": f"{motion_audit.STATIC_RUN_MAX_S:g}",
        "{{STATIC_COVER_MAX_PCT}}": f"{round(motion_audit.STATIC_COVER_MAX_RATIO * 100):g}",
        "{{MIN_SOURCE_DOMAINS}}": str(sources_qc.MIN_DOMAINS),
        "{{RENDER_BUDGET_MAX_MIN}}": f"{render_budget.DEFAULT_MAX_MIN:g}",
        "{{MIN_SOURCES}}": "2",
    }
    mapping = task_builder.threshold_mapping()
    mapping["{{MIN_SOURCES}}"] = "2"
    for placeholder, value in expected.items():
        assert mapping.get(placeholder) == value, placeholder
        assert value in text, f"valeur {value!r} de {placeholder} absente du prompt"
    # Les valeurs cles des Lots 4-8 sont bien presentes dans le prompt rendu.
    for token in (
        "bt709",
        "-15.5",
        "-12.5",
        "-1 dBTP",
        "1.32",
        "0.86",
        "0.93",
        "0.72",
        "gds qc",
        "40–55",
        "3.8",
        "2.6",
        "0.25",
        "0.8",
        "78 %",
        "preflight-frames",
        "SMIL",
        "fillRect(-200, -200, 1480, 2320)",
        "22 %",
        "140 px",
        "1 brouillon + 1 rendu final maximum",
        "portes/echelles/supports",
        "flottant au bord d'un",
        "silhouettes raides ou naives",
        "L 1234 5678 A",
        "NUMEROS FBI",
        "Siateul",
        "Niou York",
        "Portlande",
        "Rino",
        "Yale -> « Yeïl »",
        "Dé Bé Couper",
        "une seule voix principale coherente par Short",
        "1–2 repliques ciblees",
        "AVANT de lancer",
        "assets/kits/_base/transitions.js",
        "punchCut",
        "paperFlip",
        "softFade",
        "gros pois",
        "maintien",
        "tampon opaque",
        "loupe",
    ):
        assert token in text, token


def test_prompt_deliveries_and_voices_are_injected_dynamically(tmp_path: Path) -> None:
    template = (ROOT / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    for placeholder in ("{{VOICES_ALLOWED}}", "{{DELIVERIES_DETAIL}}", "{{DELIVERIES_BANNED}}", "{{DEFAULT_DELIVERY}}"):
        assert placeholder in template, placeholder
    for banned in deliveries.BANNED_DELIVERIES:
        assert f"`{banned}`" not in template, banned
    text = _render(tmp_path)
    for presets in deliveries.ALLOWED_BY_VOICE.values():
        for preset in presets:
            assert f"`{preset}`" in text, preset
    detail = deliveries.presets_detail()
    assert detail in text
    assert "x1.15" in detail and "x1.12" in detail
    assert ", ".join(deliveries.BANNED_DELIVERIES) in text
    assert deliveries.DEFAULT_DELIVERY in text


def test_pronunciation_brief_requires_say_and_asr(tmp_path: Path) -> None:
    template = (ROOT / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    rendered = _render(tmp_path)
    for token in ("`say`", "`asr`", "`asr_report.json`", "`config/pronunciation_fr.json`"):
        assert token in template, token
    for token in ("Seattle -> « Siateul »", "New York -> « Niou York »", "D. B. Cooper -> « Dé Bé Couper »"):
        assert token in rendered, token


def test_prompt_has_no_legacy_contradictory_thresholds(tmp_path: Path) -> None:
    text = _render(tmp_path)
    for legacy in ("4,2 median", "3,5", "0,38", "0,84", "0,90", "requirements.txt", "scripts/agent_run.sh"):
        assert legacy not in text, legacy


def test_agents_md_has_core_invariants() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for token in (
        "bt709",
        "[-15.5, -12.5]",
        "-1.0",
        "1.32",
        "published_summary.txt",
        "gds qc",
        "analytics",
        "40–55",
        "t = 0.0 s",
        "0,05–0,15 s",
        "3,8 syll/s",
        "2,6 syll/s",
        "0,25 s",
        "0,35 s",
        "0,80 s",
        "78 %",
        "0,35–0,70 s",
        "0,9 s",
    ):
        assert token in agents, token
    for token in (
        "asr_report.json",
        "pause_report.json",
        "0.72",
        "0.86",
        "0.93",
        "DONE",
        "FAILED",
        "transitions.js",
        "Yale -> Yeïl",
    ):
        assert token in agents, token


def test_prompts_and_agents_reduced_by_35_percent() -> None:
    total = (ROOT / "AGENTS.md").stat().st_size + (ROOT / "prompts" / "freebuff_task.md").stat().st_size
    assert total <= int(BASELINE_BYTES * 0.65), f"{total} octets > 65 % de {BASELINE_BYTES}"


def test_verbose_examples_are_detached_to_reference_file(tmp_path: Path) -> None:
    template = (ROOT / "prompts" / "freebuff_task.md").read_text(encoding="utf-8")
    ref = ROOT / ".agents" / "skills" / "lemo-opuscar" / "references" / "examples.md"
    assert ref.is_file()
    examples = ref.read_text(encoding="utf-8")
    assert ".agents/skills/lemo-opuscar/references/examples.md" in template
    for token in (
        "voice/lines.json",
        "deliverable/meta.json",
        "mix_report.json",
        "Test du spectateur",
        "Zones sûres YouTube Shorts",
        "punchCut",
    ):
        assert token in examples, token
    # Les gabarits verbeux ne sont plus dans le brief (ils vivent dans examples.md).
    assert "json.dump(rep" not in template
    assert "| image | regardee | verdict | defaut vu | correction |" not in template
    assert "| plan | regardee | images (t) |" not in template
    # Le brief reste rendu sans placeholder non resolu malgre le renvoi au fichier de references.
    rendered = _render(tmp_path)
    assert ".agents/skills/lemo-opuscar/references/examples.md" in rendered
