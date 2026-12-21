#!/usr/bin/env bash
# Installe (ou met a jour) la bibliotheque Lemo-Opuscar dans $LEMO_LIB (defaut ~/lemo-opuscar)
# puis ses dependances coeur (npm, Chromium headless, venv Python). Utilise par le workflow CI.
set -euo pipefail

LIB="${LEMO_LIB:-$HOME/lemo-opuscar}"
REPO="${LEMO_OPUSCAR_REPO:-https://github.com/lemomo-ai/lemo-opuscar.git}"

if [ ! -f "$LIB/AGENTS.md" ]; then
  if [ -d "$LIB" ] && [ -n "$(ls -A "$LIB" 2>/dev/null)" ]; then
    echo "setup_lemo_ci: $LIB existe mais n'est pas la bibliotheque Lemo-Opuscar." >&2
    exit 1
  fi
  echo "Clonage de Lemo-Opuscar dans $LIB ..."
  rm -rf "$LIB"
  git clone --quiet --depth 1 --filter=blob:none --sparse --branch main "$REPO" "$LIB"
  (
    cd "$LIB"
    git sparse-checkout set --no-cone '/*' '!/styles/*/demo/' '!/styleboard/' '!/docs/readme/' '!/docs/cover.jpg' '!/styles/*/poster.jpg'
    git config lemo.managed true
  )
fi

# setup.sh met a jour le clone manage, installe les paquets npm, Chromium headless et le venv Python
sh "$LIB/plugin/skills/lemo-opuscar/scripts/setup.sh" deps
echo "LEMO_LIB=$LIB"
