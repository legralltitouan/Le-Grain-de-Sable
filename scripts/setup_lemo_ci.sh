#!/usr/bin/env bash
# Installe (ou met a jour) la bibliotheque Lemo-Opuscar dans $LEMO_LIB (defaut ~/lemo-opuscar),
# ses dependances coeur (npm, Chromium headless, venv Python), les sources des demos des styles
# de la rotation (moteur, sous-titres, score, foley, mix) et les banques d'echantillons qu'elles
# utilisent (core/audio/sampler.py). Utilise par le workflow CI.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB="${LEMO_LIB:-$HOME/lemo-opuscar}"
REPO="${LEMO_OPUSCAR_REPO:-https://github.com/lemomo-ai/lemo-opuscar.git}"
SAMPLE_PACKS=( vsco2ce vcsl karoryfer freepats )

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

# Sources des demos des styles de la rotation (setup.sh les conserve ensuite a chaque mise a jour).
# L'agent s'en sert pour reutiliser les briques techniques du demo (moteur, sous-titres, partition, foley, mix).
if [ -d "$LIB/.git" ]; then
  patterns=()
  while IFS= read -r slug; do
    [ -n "$slug" ] && patterns+=("/styles/$slug/demo/")
  done < <(python3 - "$REPO_ROOT/config/channel.json" <<'PY' 2>/dev/null || true
import json, sys
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
for s in cfg.get("style_rotation") or ([cfg["style"]] if cfg.get("style") else []):
    if s:
        print(str(s).strip())
PY
)
  if [ "${#patterns[@]}" -gt 0 ]; then
    echo "Sources des demos : ${patterns[*]}"
    ( cd "$LIB" && MSYS_NO_PATHCONV=1 git sparse-checkout add "${patterns[@]}" >/dev/null 2>&1 || true )
  fi
fi

# setup.sh met a jour le clone manage, installe les paquets npm, Chromium headless et le venv Python
sh "$LIB/plugin/skills/lemo-opuscar/scripts/setup.sh" deps

# Banques d'echantillons des musiques (telechargees une fois, puis gardees par le cache Actions de $LIB)
for pack in "${SAMPLE_PACKS[@]}"; do
  if [ ! -d "$LIB/core/audio/instruments/$pack" ]; then
    echo "Banque d'echantillons Lemo : $pack ..."
    ( cd "$LIB" && sh tools/fetch.sh instruments "$pack" )
  fi
done
echo "LEMO_LIB=$LIB"
