#!/usr/bin/env bash
# Installe (ou met a jour) la bibliotheque Lemo-Opuscar dans $LEMO_LIB (defaut ~/lemo-opuscar),
# au commit exact epingle dans config/versions.lock.env ($LEMO_OPUSCAR_SHA),
# ses dependances coeur (npm, Chromium headless, venv Python), les sources des demos des styles
# de la rotation (moteur, sous-titres, score, foley, mix) et les banques d'echantillons qu'elles
# utilisent (core/audio/sampler.py). Utilise par le workflow CI.
# Le depot et les banques passent par les miroirs propres de config/versions.lock.env
# (LEMO_OPUSCAR_REPO, LEMO_SAMPLES_BASE_URL + SHA-256 par banque) ; sans miroir des banques
# (LEMO_SAMPLES_BASE_URL vide), repli sur tools/fetch.sh du depot.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK_FILE="$REPO_ROOT/config/versions.lock.env"
LIB="${LEMO_LIB:-$HOME/lemo-opuscar}"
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
REPO="${LEMO_OPUSCAR_REPO:-https://github.com/lemomo-ai/lemo-opuscar.git}"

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

# Banques d'echantillons des musiques (telechargees une fois, puis gardees par le cache Actions de $LIB).
# Meme disposition que tools/fetch.sh : archive instruments-<pack>.tar (entrees core/audio/instruments/...)
# telechargee dans $LIB/.release puis extraite dans la racine $LIB ; SHA-256 verifie avant extraction.
for pack in "${SAMPLE_PACKS[@]}"; do
  if [ -d "$LIB/core/audio/instruments/$pack" ]; then
    continue
  fi
  echo "Banque d'echantillons Lemo : $pack ..."
  if [ -n "${LEMO_SAMPLES_BASE_URL:-}" ]; then
    sha_key="LEMO_SAMPLE_$(printf '%s' "$pack" | tr '[:lower:]' '[:upper:]')_SHA256"
    expected_sha="${!sha_key:-}"
    if [ -z "$expected_sha" ]; then
      echo "setup_lemo_ci: $sha_key absent de $LOCK_FILE." >&2
      exit 1
    fi
    archive_name="instruments-$pack.tar"
    archive_url="${LEMO_SAMPLES_BASE_URL%/}/$archive_name"
    stage="$LIB/.release"
    mkdir -p "$stage"
    archive="$stage/$archive_name"
    echo "Telechargement de $archive_name depuis le miroir (SHA-256 verifie) ..."
    curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 20 -o "$archive" "$archive_url"
    if ! echo "${expected_sha}  ${archive}" | sha256sum -c -; then
      echo "setup_lemo_ci: SHA-256 invalide pour ${archive_name} (attendu ${expected_sha}, URL ${archive_url})." >&2
      echo "sha256sum reel :" >&2
      sha256sum "$archive" >&2
      rm -f "$archive"
      rmdir "$stage" 2>/dev/null || true
      exit 1
    fi
    tar -xf "$archive" -C "$LIB"
    rm -f "$archive"
    rmdir "$stage" 2>/dev/null || true
    if [ ! -d "$LIB/core/audio/instruments/$pack" ]; then
      echo "setup_lemo_ci: banque '$pack' absente de ${archive_name} apres extraction." >&2
      exit 1
    fi
  else
    ( cd "$LIB" && sh tools/fetch.sh instruments "$pack" )
  fi
done
echo "LEMO_LIB=$LIB"
