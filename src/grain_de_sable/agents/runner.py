"""Dispatch des fournisseurs d'agent (freebuff / opencode / kilo / auto) et `gds produce`.

Remplace la logique de `scripts/agent_run.sh` :
  - consigne courte vers TASK.md pour TOUS les providers (jamais 40 Ko en argv) ;
  - arret immediat si l'agent ecrit FAILED (pas de fallback auto apres un echec explicite) ;
  - codes de sortie distincts : 0 DONE, 1 echec, 42 quota, 43 timeout.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from ..common.paths import repo_root
from .base import (
    EXIT_DONE,
    EXIT_FAILED,
    EXIT_QUOTA,
    EXIT_TIMEOUT,
    AgentProvider,
    AgentResult,
    default_timeout,
    failed_reason,
    run_status,
)
from .kilo_provider import KiloProvider
from .opencode_provider import OpencodeProvider

ROOT = repo_root()
PROVIDERS = ("freebuff", "opencode", "kilo", "auto")


class FreebuffProvider(AgentProvider):
    """Freebuff CLI pilote dans tmux (logique dans freebuff_tmux.py)."""

    name = "freebuff"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or os.environ.get("FREEBUFF_BIN", "freebuff")

    def available(self) -> bool:
        present = shutil.which(self.binary) is not None or Path(self.binary).is_file()
        return present and shutil.which("tmux") is not None

    def run(self, run_dir: Path, repo: Path, task: Path, timeout: int | None = None) -> AgentResult:
        run_dir, repo, task = Path(run_dir), Path(repo), Path(task)
        status = run_status(run_dir)
        if status == "done":
            return AgentResult(self.name, True, message="DONE deja present")
        if status == "failed":
            return AgentResult(self.name, False, exit_code=EXIT_FAILED, message=f"FAILED : {failed_reason(run_dir)}")
        if not self.available():
            return AgentResult(self.name, False, exit_code=EXIT_FAILED, message="freebuff ou tmux introuvable")
        cmd = [
            sys.executable,
            "-m",
            "grain_de_sable.agents.freebuff_tmux",
            "--repo",
            str(repo),
            "--run-dir",
            str(run_dir),
            "--task",
            str(task),
        ]
        if timeout:
            cmd += ["--timeout", str(timeout)]
        env = dict(os.environ)
        src = str(repo / "src")
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        start = time.time()
        try:
            p = subprocess.run(cmd, cwd=str(repo), env=env)
            rc = p.returncode
        except OSError as exc:
            return AgentResult(self.name, False, message=str(exc))
        elapsed = round(time.time() - start, 2)
        status = run_status(run_dir)
        if status == "done":
            return AgentResult(self.name, True, message="DONE detecte", duration_s=elapsed)
        if rc == EXIT_QUOTA:
            return AgentResult(
                self.name, False, exit_code=EXIT_QUOTA, message="quota Freebuff epuise", duration_s=elapsed
            )
        if rc == EXIT_TIMEOUT:
            return AgentResult(
                self.name, False, exit_code=EXIT_TIMEOUT, message="timeout agent Freebuff", duration_s=elapsed
            )
        if status == "failed":
            return AgentResult(
                self.name,
                False,
                exit_code=EXIT_FAILED,
                message=f"FAILED : {failed_reason(run_dir)}",
                duration_s=elapsed,
            )
        return AgentResult(
            self.name,
            False,
            exit_code=EXIT_FAILED,
            message=f"freebuff termine sans DONE (code {rc})",
            duration_s=elapsed,
        )


def provider_map() -> dict[str, AgentProvider]:
    return {
        "freebuff": FreebuffProvider(),
        "opencode": OpencodeProvider(),
        "kilo": KiloProvider(),
    }


def run_agent(
    provider: str,
    run_dir: Path | str,
    task: Path | str | None = None,
    *,
    repo: Path | str = ROOT,
    timeout: int | None = None,
    providers: dict[str, AgentProvider] | None = None,
) -> AgentResult:
    repo_p = Path(repo)
    run_p = Path(run_dir)
    if not run_p.is_absolute():
        run_p = (repo_p / run_p).resolve()
    task_p = Path(task) if task else run_p / "TASK.md"
    if not task_p.is_absolute():
        task_p = (repo_p / task_p).resolve()
    effective_timeout = default_timeout() if timeout is None else int(timeout)
    pmap = providers or provider_map()
    if provider not in (*pmap, "auto"):
        raise ValueError(f"fournisseur inconnu : {provider} (attendu : freebuff | opencode | kilo | auto)")
    order = ["freebuff", "opencode", "kilo"] if provider == "auto" else [provider]
    last = AgentResult(provider, False, message="aucun fournisseur disponible")
    for name in order:
        status = run_status(run_p)
        if status == "done":
            return AgentResult(name, True, message="DONE deja present")
        if status == "failed":
            return AgentResult(name, False, exit_code=EXIT_FAILED, message=f"FAILED : {failed_reason(run_p)}")
        prov = pmap.get(name)
        if prov is None:
            last = AgentResult(name, False, message=f"{name} indisponible")
            if provider != "auto":
                return last
            continue
        if not prov.available():
            last = AgentResult(name, False, message=f"{name} indisponible (binaire absent)")
            if provider != "auto":
                return last
            print(f"[produce] {name} indisponible, fournisseur suivant", file=sys.stderr)
            continue
        res = prov.run(run_p, repo_p, task_p, timeout=effective_timeout)
        if res.ok:
            return res
        if run_status(run_p) == "failed":
            return res  # arret immediat : l'agent a explicitement echoue
        last = res
        if provider != "auto":
            return res
        print(f"[produce] {name} en echec : {res.message}", file=sys.stderr)
    return last


def _new_run_id() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="gds produce",
        description="Prepare un run (optionnel) puis lance l'agent freebuff/opencode/kilo/auto.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--run-dir", default="", help="run existant (sinon prepare un nouveau run)")
    ap.add_argument(
        "--provider",
        choices=list(PROVIDERS),
        default=os.environ.get("AGENT_PROVIDER", "freebuff"),
        help="fournisseur d'agent (defaut: AGENT_PROVIDER ou freebuff)",
    )
    ap.add_argument("--timeout", type=int, default=None, help="timeout agent en secondes")
    ap.add_argument("--mode", choices=["ci", "local"], default="local")
    ap.add_argument("--style", default="")
    ap.add_argument("--topic", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--task", default="")
    args = ap.parse_args(argv)

    if args.run_dir:
        run_dir = Path(args.run_dir)
    else:
        from ..orchestration import pipeline

        run_id = args.run_id or _new_run_id()
        ns = argparse.Namespace(mode=args.mode, style=args.style, topic=args.topic, run_id=run_id)
        rc = pipeline.cmd_prepare(ns)
        if rc:
            return rc
        run_dir = pipeline.ROOT / "work" / run_id
    res = run_agent(
        args.provider,
        run_dir,
        task=args.task or None,
        repo=ROOT,
        timeout=args.timeout,
    )
    if res.ok:
        print(f"PRODUCE: DONE ({res.provider}, {res.duration_s:.0f}s)")
        return EXIT_DONE
    print(f"PRODUCE: FAIL ({res.provider}, code {res.exit_code}) — {res.message}", file=sys.stderr)
    return res.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
