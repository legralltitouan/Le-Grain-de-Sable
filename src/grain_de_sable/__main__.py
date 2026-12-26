#!/usr/bin/env python3
"""CLI unifiee `gds` du pipeline Le Grain de Sable."""

from __future__ import annotations

import sys

from . import __version__

HELP = """usage: gds <commande> [options]

Commandes:
  prepare   prepare un run (work/<run_id>/TASK.md, run.json, published_summary.txt)
  produce   prepare (optionnel) puis lance l'agent freebuff/opencode/kilo/auto
  publish   valide le livrable puis publie sur YouTube (ou simule avec --dry-run)
  qc        valide un livrable (equivalent de scripts/validate_deliverable.py)
  voice     genere la voix Qwen3-TTS (equivalent de scripts/qwen_tts.py)
  thumb     finalise la miniature (equivalent de scripts/make_thumbnail.py)
  status    affiche le registre, la rotation et les derniers runs
  doctor    preflight : config, schema, state JSON, binaires, Lemo-Opuscar

Aide d'une commande : gds <commande> --help
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    prog = sys.argv[0] or "gds"
    if not args:
        print(HELP.strip(), file=sys.stderr)
        return 2
    if args[0] in ("-h", "--help"):
        print(HELP.strip())
        return 0
    if args[0] == "--version":
        print(f"gds {__version__}")
        return 0
    cmd, rest = args[0], args[1:]
    if cmd in ("prepare", "publish", "status", "doctor"):
        from .orchestration import pipeline

        sys.argv = [prog, cmd, *rest]
        return pipeline.main()
    if cmd == "produce":
        from .agents import runner

        return runner.main(rest)
    if cmd == "qc":
        from .qc import deliverable

        sys.argv = [prog, *rest]
        return deliverable.main()
    if cmd == "thumb":
        from .qc import thumbnail

        sys.argv = [prog, *rest]
        return thumbnail.main()
    if cmd == "voice":
        from .voice import tts

        sys.argv = [prog, *rest]
        return tts.main()
    print(f"gds: commande inconnue '{cmd}' (voir gds --help)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
