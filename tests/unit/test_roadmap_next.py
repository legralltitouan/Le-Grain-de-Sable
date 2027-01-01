"""Ameliorations roadmap : auth-check, backlog, exemples deportes, capture video_qc, analytics/pages."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import pytest

from grain_de_sable.orchestration import task_builder
from grain_de_sable.state import dedup, registry

ROOT = Path(__file__).resolve().parents[2]


def test_auth_check_workflow_tests_refresh_token_without_upload_and_alerts_issue() -> None:
    text = (ROOT / ".github" / "workflows" / "auth-check.yml").read_text(encoding="utf-8")
    assert 'cron: "11 5 1 * *"' in text
    assert "workflow_dispatch:" in text
    assert "contents: read" in text
    assert "issues: write" in text
    assert "https://oauth2.googleapis.com/token" in text
    assert "grant_type=refresh_token" in text
    assert "YOUTUBE_REFRESH_TOKEN" in text
    assert "youtube.readonly" in text and "yt-analytics.readonly" in text
    assert "pipeline-alert" in text
    assert "gh issue comment" in text and "gh issue create" in text
    # Aucune ecriture YouTube ni upload.
    assert "youtube.upload" not in text
    assert "youtube/v3" not in text
    assert "googleapis.com/upload" not in text


def test_topic_backlog_is_pre_sourced_valid_and_never_duplicates_published() -> None:
    backlog = json.loads((ROOT / "config" / "topic_backlog.json").read_text(encoding="utf-8"))
    cfg = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    state = registry.load_state(ROOT)
    assert backlog["version"] == 1
    topics = backlog["topics"]
    assert isinstance(topics, list) and len(topics) >= 5
    keys = [str(t.get("topic_key")) for t in topics]
    assert len(keys) == len(set(keys))
    # Le sujet deja publie (phare de Flannan) ne doit pas etre dans le backlog.
    assert "iles-flannan-1900" not in keys
    required = {
        "topic_key",
        "topic_title",
        "year",
        "place",
        "entities",
        "recommended_style",
        "hook_angle",
        "sources",
        "status",
    }
    styles = set(cfg["style_rotation"])
    for topic in topics:
        assert required <= set(topic), topic.get("topic_key")
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", topic["topic_key"])
        assert topic["status"] == "ready"
        assert topic["recommended_style"] in styles
        assert isinstance(topic["entities"], list) and len(topic["entities"]) >= 2
        sources = topic["sources"]
        assert isinstance(sources, list) and len(sources) >= 2
        assert all(isinstance(u, str) and u.startswith("https://") for u in sources)
        domains = {urlparse(u).hostname for u in sources}
        assert len({d.removeprefix("www.") if d else d for d in domains}) >= 2, topic["topic_key"]
        dup = dedup.find_duplicate(
            state,
            topic_key=topic["topic_key"],
            topic_title=topic["topic_title"],
            title=topic["topic_title"],
            entities=topic["entities"],
            place=topic["place"],
            year=topic["year"],
            sources=sources,
        )
        assert dup is None, f"{topic['topic_key']} en doublon : {dup['reason'] if dup else ''}"


def test_topic_backlog_stays_compatible_with_task_builder(tmp_path: Path) -> None:
    backlog = json.loads((ROOT / "config" / "topic_backlog.json").read_text(encoding="utf-8"))
    cfg = json.loads((ROOT / "config" / "channel.json").read_text(encoding="utf-8"))
    topic = backlog["topics"][0]
    text = task_builder.render_task(
        "backlog-test",
        tmp_path / "work" / "backlog-test",
        cfg,
        "prod",
        topic["recommended_style"],
        topic["topic_title"],
        root=ROOT,
    )
    assert "{{" not in text
    assert topic["topic_title"] in text


@pytest.mark.skipif(shutil.which("node") is None, reason="node absent")
def test_video_qc_capture_helper_writes_frames_and_manifest(tmp_path: Path) -> None:
    script = r"""
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const mod = await import(pathToFileURL(process.env.QC_CAPTURE_MODULE).href);
const sorted = mod.parseQcTimes('12.5, 2, 8.25', 48);
if (JSON.stringify(sorted) !== JSON.stringify([2, 8.25, 12.5])) {
  throw new Error(`parseQcTimes tri: ${JSON.stringify(sorted)}`);
}
const defaults = mod.parseQcTimes('', 48);
if (defaults.length !== 5 || defaults[0] !== 0 || defaults[4] !== 47.5) {
  throw new Error(`parseQcTimes defaut: ${JSON.stringify(defaults)}`);
}
const disabled = mod.createQcFrameRecorder({ outDir: '', times: defaults, fps: 24 });
if (disabled.shouldCapture(0) !== null || disabled.writeManifest() !== null) {
  throw new Error('recorder sans outDir doit etre inactif (opt-in)');
}

const outDir = process.env.QC_CAPTURE_OUT;
const rec = mod.createQcFrameRecorder({ outDir, times: sorted, fps: 24 });
const captured = [];
for (let f = 0; f < 24 * 15; f++) {
  const t = f / 24;
  const match = rec.shouldCapture(t);
  if (match) captured.push(rec.recordBuffer(match, t, Buffer.from('png')));
}
if (captured.length !== sorted.length) {
  throw new Error(`frames capturees ${captured.length} != ${sorted.length}`);
}
const manifestPath = rec.writeManifest();
const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf-8'));
if (manifest.version !== 1 || manifest.count !== 3 || manifest.frames.length !== 3) {
  throw new Error(`manifest invalide: ${JSON.stringify(manifest)}`);
}
for (const frame of manifest.frames) {
  if (!fs.existsSync(path.join(outDir, frame.file))) {
    throw new Error(`frame manquante: ${frame.file}`);
  }
  if (typeof frame.actual_t !== 'number' || typeof frame.target_t !== 'number') {
    throw new Error(`temps invalides: ${JSON.stringify(frame)}`);
  }
}
console.log(JSON.stringify(manifest));
"""
    out_dir = tmp_path / "qc_frames"
    env = dict(os.environ)
    env["QC_CAPTURE_MODULE"] = str(ROOT / "assets" / "kits" / "_base" / "video_qc_capture.mjs")
    env["QC_CAPTURE_OUT"] = str(out_dir)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    manifest = json.loads(proc.stdout)
    assert manifest["count"] == 3
    assert sorted((out_dir).glob("qc_*.png")) == [
        out_dir / "qc_01.png",
        out_dir / "qc_02.png",
        out_dir / "qc_03.png",
    ]
