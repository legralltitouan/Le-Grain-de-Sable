#!/usr/bin/env bash
# Installe (ou met a jour) la bibliotheque Lemo-Opuscar dans $LEMO_LIB (defaut ~/lemo-opuscar),
# au commit exact epingle dans config/versions.lock.env ($LEMO_OPUSCAR_SHA),
# ses dependances coeur (npm, Chromium headless, venv Python), les sources des demos des styles
# de la rotation (moteur, sous-titres, score, foley, mix) et les banques d'echantillons qu'elles
# utilisent (core/audio/sampler.py). Utilise par le workflow CI.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK_FILE="$REPO_ROOT/config/versions.lock.env"
LIB="${LEMO_LIB:-$HOME/lemo-opuscar}"
REPO="${LEMO_OPUSCAR_REPO:-https://github.com/lemomo-ai/lemo-opuscar.git}"
SAMPLE_PACKS=( vsco2ce vcsl karoryfer freepats )

if [ ! -f "$LOCK_FILE" ]; then
  echo "setup_lemo_ci: $LOCK_FILE introuvable (SHA Lemo-Opuscar requis)." >&2
  exit 1
fi
set -a
# shellcheck source=/dev/null
. "$LOCK_FILE"
set +a
if [ -z "${LEMO_OPUSCAR_SHA:-}" ]; then
  echo "setup_lemo_ci: LEMO_OPUSCAR_SHA absent de $LOCK_FILE." >&2
  exit 1
fi

# Styles de la rotation (lecture stricte : aucune erreur avalee).
STYLES="$(python3 - "$REPO_ROOT/config/channel.json" <<'PY'
import json
import sys

cfg = json.load(open(sys.argv[1], encoding="utf-8"))
rotation = cfg.get("style_rotation") or ([cfg["style"]] if cfg.get("style") else [])
for slug in rotation:
    slug = str(slug).strip()
    if slug:
        print(slug)
PY
)"
if [ -z "$STYLES" ]; then
  echo "setup_lemo_ci: style_rotation vide ou illisible dans config/channel.json." >&2
  exit 1
fi

PATTERNS=('/*' '!/styles/*/demo/' '!/styleboard/' '!/docs/readme/' '!/docs/cover.jpg' '!/styles/*/poster.jpg')
while IFS= read -r slug; do
  slug="${slug%$'\r'}"
  [ -n "$slug" ] || continue
  PATTERNS+=("/styles/$slug/demo/")
done <<< "$STYLES"

if [ ! -d "$LIB/.git" ]; then
  if [ -d "$LIB" ] && [ -n "$(ls -A "$LIB" 2>/dev/null)" ]; then
    echo "setup_lemo_ci: $LIB existe mais n'est pas la bibliotheque Lemo-Opuscar." >&2
    exit 1
  fi
  echo "Clonage de Lemo-Opuscar dans $LIB (commit ${LEMO_OPUSCAR_SHA}) ..."
  rm -rf "$LIB"
  git clone --quiet --filter=blob:none --no-checkout "$REPO" "$LIB"
fi

cd "$LIB"
git remote set-url origin "$REPO"
if ! git cat-file -e "${LEMO_OPUSCAR_SHA}^{commit}" 2>/dev/null; then
  git fetch --quiet --filter=blob:none --depth 1 origin "$LEMO_OPUSCAR_SHA"
fi
MSYS_NO_PATHCONV=1 git sparse-checkout set --no-cone "${PATTERNS[@]}"
git checkout --quiet --detach --force "$LEMO_OPUSCAR_SHA"
# Le clone CI reste epingle : setup.sh ne doit pas le remettre a jour vers main.
git config lemo.managed false

while IFS= read -r slug; do
  slug="${slug%$'\r'}"
  [ -n "$slug" ] || continue
  if [ ! -f "$LIB/styles/$slug/STYLE.md" ]; then
    echo "setup_lemo_ci: style '$slug' introuvable dans Lemo-Opuscar (commit ${LEMO_OPUSCAR_SHA})." >&2
    exit 1
  fi
  if [ ! -d "$LIB/styles/$slug/demo" ]; then
    echo "setup_lemo_ci: demo du style '$slug' absent de la bibliotheque (commit ${LEMO_OPUSCAR_SHA})." >&2
    exit 1
  fi
done <<< "$STYLES"

# setup.sh installe les paquets npm, Chromium headless et le venv Python (sans toucher au commit epingle).
LEMO_OPUSCAR_HOME="$LIB" sh "$LIB/plugin/skills/lemo-opuscar/scripts/setup.sh" deps

# Banques d'echantillons des musiques (telechargees une fois, puis gardees par le cache Actions de $LIB)
for pack in "${SAMPLE_PACKS[@]}"; do
  if [ ! -d "$LIB/core/audio/instruments/$pack" ]; then
    echo "Banque d'echantillons Lemo : $pack ..."
    ( cd "$LIB" && sh tools/fetch.sh instruments "$pack" )
  fi
done
echo "LEMO_LIB=$LIB"
