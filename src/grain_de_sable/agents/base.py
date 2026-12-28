"""Abstraction des fournisseurs d'agent de production (Lot 7).

Codes de sortie distincts : 0 = DONE, 1 = FAILED/CRASH, 42 = QUOTA, 43 = TIMEOUT.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EXIT_DONE = 0
EXIT_FAILED = 1
EXIT_QUOTA = 42
EXIT_TIMEOUT = 43


class AgentError(RuntimeError):
    """Erreur d'agent avec code de sortie distinct."""

    exit_code = EXIT_FAILED

    def __init__(self, message: str, *, exit_code: int | None = None) -> None:
        super().__init__(message)
        if exit_code is not None:
            self.exit_code = exit_code


class QuotaExhaustedError(AgentError):
    exit_code = EXIT_QUOTA

    def __init__(self, message: str = "quota Freebuff epuise") -> None:
        super().__init__(message, exit_code=EXIT_QUOTA)


class AgentTimeoutError(AgentError):
    exit_code = EXIT_TIMEOUT

    def __init__(self, message: str = "timeout agent") -> None:
        super().__init__(message, exit_code=EXIT_TIMEOUT)


class AgentFailedError(AgentError):
    exit_code = EXIT_FAILED


@dataclass
class AgentResult:
    provider: str
    ok: bool
    exit_code: int = EXIT_DONE
    message: str = ""
    duration_s: float = 0.0
    output_path: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.ok:
            self.exit_code = EXIT_DONE
        elif self.exit_code == EXIT_DONE:
            self.exit_code = EXIT_FAILED


def run_status(run_dir: Path) -> str:
    """'done' si DONE existe, 'failed' si FAILED existe, sinon 'running'."""
    if (Path(run_dir) / "DONE").exists():
        return "done"
    if (Path(run_dir) / "FAILED").exists():
        return "failed"
    return "running"


def failed_reason(run_dir: Path) -> str:
    try:
        return (Path(run_dir) / "FAILED").read_text(encoding="utf-8", errors="replace").strip()[:600]
    except OSError:
        return ""


def default_timeout() -> int:
    raw = os.environ.get("AGENT_TIMEOUT_SEC", "").strip()
    try:
        return int(raw) if raw else 18000
    except ValueError:
        return 18000


def build_short_prompt(run_dir: Path, task: Path, repo: Path) -> str:
    """Consigne courte (ASCII) pour TOUS les providers : pointe sur TASK.md, jamais 40 Ko en argv."""
    try:
        rel_run = run_dir.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        rel_run = run_dir.resolve().as_posix()
    try:
        rel_task = task.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        rel_task = task.resolve().as_posix()
    return (
        f"Mission de production (run {run_dir.name}). Lis le fichier {rel_task} dans ce depot "
        f"et execute-le completement, seul, sans poser de question et sans t'arreter avant la fin. "
        f"Tous les livrables vont dans {rel_run}/deliverable/. Validation finale obligatoire : "
        f"`gds qc --run-dir {rel_run}` doit afficher PASS. Derniere action obligatoire : creer "
        f"{rel_run}/DONE (ou {rel_run}/FAILED avec la raison si c'est impossible). Commence maintenant."
    )


class AgentProvider(ABC):
    """Interface commune freebuff / opencode / kilo."""

    name = "base"

    @abstractmethod
    def available(self) -> bool:
        """Vrai si le binaire requis est present localement."""

    @abstractmethod
    def run(self, run_dir: Path, repo: Path, task: Path, timeout: int | None = None) -> AgentResult:
        """Execute l'agent sur un run et retourne un AgentResult."""

    def build_prompt(self, run_dir: Path, task: Path, repo: Path) -> str:
        return build_short_prompt(run_dir, task, repo)
