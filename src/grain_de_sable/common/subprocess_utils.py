"""Execution de commandes externes (UTF-8, timeouts) et sondages ffprobe."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from .paths import MissingBinaryError, find_bin


def run_cmd(
    cmd: Sequence[str],
    timeout: int | float = 600,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=str(cwd) if cwd is not None else None,
        env=dict(env) if env is not None else None,
    )


def probe_duration(path: Path | str, timeout: int = 120) -> float:
    """Duree (s) d'un fichier media via ffprobe ; 0.0 si illisible ou ffprobe absent."""
    try:
        cmd = [
            find_bin("ffprobe", "ffprobe.exe", env_var="FFPROBE"),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ]
        p = run_cmd(cmd, timeout=timeout)
    except (MissingBinaryError, OSError, subprocess.SubprocessError):
        return 0.0
    try:
        return float((p.stdout or "").strip())
    except ValueError:
        return 0.0


def ffprobe_json(path: Path | str, timeout: int = 120) -> dict:
    """Metadonnees ffprobe (format + flux) en JSON ; leve RuntimeError si ffprobe echoue."""
    cmd = [
        find_bin("ffprobe", "ffprobe.exe", env_var="FFPROBE"),
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(path),
    ]
    p = run_cmd(cmd, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe a echoue sur {Path(path).name}: {(p.stderr or '').strip()[:300]}")
    data: dict = json.loads(p.stdout or "{}")
    return data
