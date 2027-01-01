"""Workflows et CLI : commandes gds valides, aides rc=0, IDs uniques, hashes, #Shorts."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

from grain_de_sable import __main__ as cli
from grain_de_sable.common import subprocess_utils
from grain_de_sable.common.fs import sha256_file
from grain_de_sable.publish import youtube_client
from grain_de_sable.qc import audio_qc, deliverable, review_sheets
from grain_de_sable.voice import tts

ROOT = Path(__file__).resolve().parents[2]
CLI_COMMANDS = {m.group(1) for m in re.finditer(r"(?m)^\s{2}([a-z][a-z-]*)\s+", cli.HELP)}
GDS_MD_RE = re.compile(r"\bgds[ \t]+([a-z][a-z0-9-]*)(?:[ \t]+([a-z][a-z0-9-]*))?")
ARRAY_RE = re.compile(r"(?m)^[ \t]*([A-Za-z_][A-Za-z0-9_]*)(\+?)=\(([^)]*)\)")
GDS_LINE_RE = re.compile(r"^[ \t]*gds[ \t]+(.+)$")
ARG_REF_RE = re.compile(r"^\$\{?([A-Za-z_][A-Za-z0-9_]*)(?:\[@\])?\}?$")


def _split_shell_words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _scan_workflow(text: str) -> tuple[list[str], list[str]]:
    """Commandes gds d'un workflow, avec expansion des tableaux shell `args=(...)` / `args+=(...)`."""
    arrays: dict[str, list[str]] = {}
    for m in ARRAY_RE.finditer(text):
        name, plus, body = m.group(1), m.group(2), m.group(3)
        words = _split_shell_words(body)
        if plus:
            arrays.setdefault(name, []).extend(words)
        else:
            arrays[name] = words
    cmds: list[str] = []
    dups: list[str] = []
    for line in text.splitlines():
        call = GDS_LINE_RE.match(line)
        if not call:
            continue
        tokens = _split_shell_words(call.group(1))
        expanded: list[str] = []
        for tok in tokens:
            am = ARG_REF_RE.match(tok)
            if am and am.group(1) in arrays:
                expanded.extend(arrays[am.group(1)])
            else:
                expanded.append(tok)
        if not expanded or expanded[0].startswith("-"):
            continue
        cmd = expanded[0]
        cmds.append(cmd)
        if len(expanded) >= 2 and expanded[1] == cmd:
            dups.append(f"gds {cmd} {cmd}")
    return cmds, dups


def _scan_markdown(text: str) -> tuple[list[str], list[str]]:
    cmds: list[str] = []
    dups: list[str] = []
    for m in GDS_MD_RE.finditer(text):
        cmd, second = m.group(1), m.group(2)
        cmds.append(cmd)
        if second == cmd:
            dups.append(f"gds {cmd} {cmd}")
    return cmds, dups


def test_gds_commands_unique_and_declared_in_cli_main() -> None:
    expected = {
        "prepare",
        "publish",
        "produce",
        "qc",
        "voice",
        "thumb",
        "status",
        "doctor",
        "analytics",
        "vision-check",
        "site",
    }
    assert expected <= CLI_COMMANDS
    sources: list[tuple[str, list[str], list[str]]] = []
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        cmds, dups = _scan_workflow(wf.read_text(encoding="utf-8"))
        sources.append((str(wf.relative_to(ROOT)), cmds, dups))
    for md in (ROOT / "AGENTS.md", ROOT / "prompts" / "freebuff_task.md"):
        cmds, dups = _scan_markdown(md.read_text(encoding="utf-8"))
        sources.append((str(md.relative_to(ROOT)), cmds, dups))
    assert any(cmds for _, cmds, _ in sources)
    for origin, cmds, dups in sources:
        assert not dups, f"{origin} : commande gds dupliquee {dups}"
        for cmd in cmds:
            assert cmd in CLI_COMMANDS, f"{origin} : commande gds inconnue '{cmd}'"
    shorts_cmds = {cmd for origin, cmds, _ in sources if origin.endswith("shorts.yml") for cmd in cmds}
    assert {"prepare", "produce", "publish"} <= shorts_cmds


def test_scanner_detects_duplicate_subcommand_via_args_array() -> None:
    bad = 'args=(prepare --mode ci)\ngds prepare "${args[@]}"\n'
    cmds, dups = _scan_workflow(bad)
    assert cmds == ["prepare"]
    assert dups == ["gds prepare prepare"]
    good = 'args=(--mode ci)\ngds prepare "${args[@]}"\n'
    cmds, dups = _scan_workflow(good)
    assert cmds == ["prepare"]
    assert dups == []
    cmds_md, dups_md = _scan_markdown("lancer `gds qc qc --run-dir work/r1` puis `gds status`")
    assert cmds_md == ["qc", "status"]
    assert dups_md == ["gds qc qc"]


def test_shorts_workflow_fixes_duplicate_args_and_guard_alert() -> None:
    text = (ROOT / ".github" / "workflows" / "shorts.yml").read_text(encoding="utf-8")
    assert "args=(--mode ci)" in text
    assert 'args=(--run-dir "${{ steps.prep.outputs.run_dir }}")' in text
    assert "args=(prepare " not in text
    assert "args=(publish " not in text
    assert "GUARD_RESULT: ${{ needs.guard.result }}" in text
    assert "echec du job guard" in text


@pytest.mark.parametrize(
    "cmd",
    ["prepare", "publish", "produce", "qc", "voice", "thumb", "status", "doctor", "analytics", "vision-check", "site"],
)
def test_gds_help_returns_zero(cmd: str) -> None:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + existing if existing else "")
    proc = subprocess.run(
        [sys.executable, "-m", "grain_de_sable", cmd, "--help"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"gds {cmd} --help a echoue : {proc.stderr[-500:]}"
    assert "usage" in (proc.stdout + proc.stderr).lower()


def test_tts_refuses_duplicate_ids(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = tmp_path / "lines.json"
    lines.write_text(
        json.dumps([{"id": "l01", "text": "Bonjour."}, {"id": "l01", "text": "Salut."}]),
        encoding="utf-8",
    )
    out = tmp_path / "voice"
    monkeypatch.setattr(sys, "argv", ["gds voice", "--lines", str(lines), "--out", str(out)])
    with pytest.raises(SystemExit) as excinfo:
        tts.main()
    assert "ids en double" in str(excinfo.value)
    assert "l01" in str(excinfo.value)
    assert not out.exists()


def _write_voice(tmp_path: Path) -> Path:
    voice = tmp_path / "voice"
    voice.mkdir()
    lines = [
        {"id": "l01", "text": "bonjour", "voice": "ryan", "delivery": "doc_dynamique"},
        {"id": "l02", "text": "salut", "voice": "ryan", "delivery": "hook_choc"},
    ]
    (voice / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
    for lid in ("l01", "l02"):
        (voice / f"{lid}.wav").write_bytes(b"wav-" + lid.encode())
    return voice


def test_pause_report_freshness_uses_hashes_not_mtime(tmp_path: Path) -> None:
    voice = _write_voice(tmp_path)
    records = [
        {
            "id": lid,
            "choppy": False,
            "max_pause_s": 0.2,
            "speed": 1.0,
            "wav_sha256": sha256_file(voice / f"{lid}.wav"),
        }
        for lid in ("l01", "l02")
    ]
    report: dict[str, object] = {
        "threshold_s": 1.5,
        "deliveries_used": ["doc_dynamique", "hook_choc", "cri_bref"],
        "lines_sha256": sha256_file(voice / "lines.json"),
        "lines": records,
    }
    pr = voice / "pause_report.json"
    pr.write_text(json.dumps(report), encoding="utf-8")
    now = time.time()
    # Rapport tres ancien et dependances plus recentes (ex. cp sans -p) : les hashes valides suffisent.
    os.utime(pr, (now - 7200, now - 7200))
    os.utime(voice / "lines.json", (now, now))
    res = deliverable.check_pause_report(pr, voice / "lines.json", voice)
    assert not any("perime" in e for e in res["errors"])

    # lines.json modifie : lines_sha256 ne correspond plus -> perime, meme si le mtime est favorable.
    lines_path = voice / "lines.json"
    lines_path.write_text(lines_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    os.utime(pr, (now + 60, now + 60))
    res2 = deliverable.check_pause_report(pr, lines_path, voice)
    assert any("lines.json modifie" in e for e in res2["errors"])

    # WAV modifie : wav_sha256 different -> perime.
    report["lines_sha256"] = sha256_file(lines_path)
    pr.write_text(json.dumps(report), encoding="utf-8")
    (voice / "l01.wav").write_bytes(b"wav-modifie")
    res3 = deliverable.check_pause_report(pr, lines_path, voice)
    assert any("hash WAV different" in e and "l01" in e for e in res3["errors"])


def test_truncate_description_keeps_shorts_hashtag() -> None:
    text = ("Une description longue et lisible pour YouTube. " * 40).strip() + "\n\n#Shorts #Histoire"
    out = youtube_client.truncate_description(text, 200)
    assert len(out) <= 200
    assert out.endswith("#Shorts #Histoire")
    assert out.startswith("Une description longue")
    tiny = youtube_client.truncate_description(("corps " * 50) + "#Shorts", 20)
    assert len(tiny) <= 20
    assert tiny.endswith("#Shorts")


def test_ffmpeg_ffprobe_env_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ffmpeg = tmp_path / "mon-ffmpeg"
    fake_ffmpeg.write_bytes(b"")
    fake_ffprobe = tmp_path / "mon-ffprobe"
    fake_ffprobe.write_bytes(b"")
    monkeypatch.setenv("FFMPEG", str(fake_ffmpeg))
    monkeypatch.setenv("FFPROBE", str(fake_ffprobe))
    assert review_sheets._bin("ffmpeg") == str(fake_ffmpeg)
    assert review_sheets._bin("ffprobe") == str(fake_ffprobe)

    seen: list[list[str]] = []
    reply = {"stdout": "12.5"}

    def fake_run_cmd(cmd: list[str], timeout: int = 0) -> subprocess.CompletedProcess[str]:
        seen.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, reply["stdout"], "")

    monkeypatch.setattr(subprocess_utils, "run_cmd", fake_run_cmd)
    assert subprocess_utils.probe_duration(tmp_path / "x.mp4") == 12.5
    assert seen[-1][0] == str(fake_ffprobe)
    reply["stdout"] = '{"format": {}}'
    assert subprocess_utils.ffprobe_json(tmp_path / "x.mp4") == {"format": {}}
    assert seen[-1][0] == str(fake_ffprobe)

    seen_ff: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_ff.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "mean_volume: -18.0 dB\n")

    monkeypatch.setattr(audio_qc.subprocess, "run", fake_run)
    assert audio_qc.mean_volume_db(tmp_path / "x.wav", 0.0, 1.0) == -18.0
    assert seen_ff[-1][0] == str(fake_ffmpeg)


def test_agents_documents_analytics_and_dense_pacing() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "gds prepare | produce | publish | status | qc | voice | thumb | analytics | doctor" in agents
    assert "40–55 s" in agents
    assert "3,8 syll/s" in agents and "2,6 syll/s" in agents
    assert "0,35–0,70 s" in agents


def test_qc_help_lists_preflight_frames(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["gds qc", "--help"])
    with pytest.raises(SystemExit) as excinfo:
        deliverable.main()
    assert excinfo.value.code == 0
    assert "--preflight-frames" in capsys.readouterr().out


def test_install_speechcpp_logs_actual_sha_on_mismatch() -> None:
    script = (ROOT / "scripts" / "install_speechcpp.sh").read_text(encoding="utf-8")
    assert "SHA-256 invalide pour ${asset}" in script
    assert 'sha256sum "${tmp}/${asset}"' in script
    assert "obtenu" in script
