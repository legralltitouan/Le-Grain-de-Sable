"""Fournisseur d'agent OpenCode (headless) — consigne courte pointant sur TASK.md."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from ..common.summary import redact_secrets
from .base import (
    EXIT_FAILED,
    EXIT_QUOTA,
    EXIT_TIMEOUT,
    AgentProvider,
    AgentResult,
    build_short_prompt,
    failed_reason,
    run_status,
)


class OpencodeProvider(AgentProvider):
    name = "opencode"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or os.environ.get("OPENCODE_BIN", "opencode")

    def available(self) -> bool:
        return shutil.which(self.binary) is not None or Path(self.binary).is_file()

    def build_command(self, prompt: str) -> list[str]:
        cmd = [self.binary, "run", "--standalone"]
        model = os.environ.get("OPENCODE_MODEL", "").strip()
        if model:
            cmd += ["--model", model]
        cmd.append(prompt)
        return cmd

    def run(self, run_dir: Path, repo: Path, task: Path, timeout: int | None = None) -> AgentResult:
        run_dir, repo, task = Path(run_dir), Path(repo), Path(task)
        status = run_status(run_dir)
        if status == "done":
            return AgentResult(self.name, True, message="DONE deja present")
        if status == "failed":
            return AgentResult(self.name, False, exit_code=EXIT_FAILED, message=f"FAILED : {failed_reason(run_dir)}")
        if not task.is_file():
            return AgentResult(self.name, False, exit_code=EXIT_FAILED, message=f"TASK.md introuvable : {task}")
        prompt = build_short_prompt(run_dir, task, repo)
        cmd = self.build_command(prompt)
        log_dir = run_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"agent-{self.name}.log"
        start = time.time()
        timed_out = False
        try:
            p = subprocess.run(
                cmd,
                cwd=str(repo),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            rc = p.returncode
            out = f"{p.stdout or ''}\n{p.stderr or ''}"
        except subprocess.TimeoutExpired as exc:
            rc = -9
            timed_out = True
            parts = []
            for chunk in (exc.stdout, exc.stderr):
                if isinstance(chunk, str):
                    parts.append(chunk)
                elif isinstance(chunk, bytes):
                    parts.append(chunk.decode("utf-8", errors="replace"))
            out = "\n".join(parts)
        except OSError as exc:
            rc = 127
            out = str(exc)
        log_path.write_text(redact_secrets(out), encoding="utf-8")
        elapsed = round(time.time() - start, 2)
        after = run_status(run_dir)
        if after == "done":
            return AgentResult(
                self.name,
                True,
                message=f"DONE detecte (code {rc})",
                duration_s=elapsed,
                output_path=str(log_path),
            )
        if after == "failed":
            return AgentResult(
                self.name,
                False,
                exit_code=EXIT_FAILED,
                message=f"FAILED : {failed_reason(run_dir)}",
                duration_s=elapsed,
                output_path=str(log_path),
            )
        if timed_out:
            return AgentResult(
                self.name,
                False,
                exit_code=EXIT_TIMEOUT,
                message=f"timeout apres {timeout}s",
                duration_s=elapsed,
                output_path=str(log_path),
            )
        code = EXIT_QUOTA if rc == EXIT_QUOTA else EXIT_FAILED
        return AgentResult(
            self.name,
            False,
            exit_code=code,
            message=f"aucun DONE (code {rc}) — log : {log_path}",
            duration_s=elapsed,
            output_path=str(log_path),
        )
