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
  qc        valide un livrable (format, duree, son, voix, revue, mouvement, meta, miniature)
  voice     genere la voix Qwen3-TTS (3 prises, ASR, pause_report)
  thumb     finalise la miniature 1080x1920 depuis l'image peinte
  status    affiche le registre, la rotation et les derniers runs
  doctor    preflight : config, schema, state JSON, binaires, Lemo-Opuscar
  analytics collecte YouTube Analytics en lecture seule (agrege par style/voix/duree)
  vision-check juge vision opt-in (API compatible OpenAI, VISION_CRITIC_API_KEY)
  site      construit le site statique GitHub Pages (site/data/dashboard.json ou chiffre)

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
    if cmd == "analytics":
        from .publish import analytics

        return analytics.main(rest)
    if cmd == "site":
        from .site import build_site

        return build_site.main(rest)
    if cmd == "vision-check":
        from .qc import vision_critic

        return vision_critic.main(rest)
    print(f"gds: commande inconnue '{cmd}' (voir gds --help)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
