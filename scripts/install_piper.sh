#!/usr/bin/env bash
# Installe les voix francaises Piper (rhasspy/piper-voices, fr_FR) dans le cache.
# Usage : bash scripts/install_piper.sh            (telecharge si absent)
#         PIPER_VOICES_DIR=/chemin bash scripts/install_piper.sh
set -euo pipefail

if [ -n "${PIPER_VOICES_DIR:-}" ]; then
  DIR="${PIPER_VOICES_DIR}"
elif [ -n "${LOCALAPPDATA:-}" ]; then
  DIR="${LOCALAPPDATA}/piper/voices"
else
  DIR="${HOME}/.cache/piper/voices"
fi
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR"
mkdir -p "${DIR}"

fetch() {
  local rel="$1" name="$2"
  if [ -s "${DIR}/${name}.onnx" ] && [ -s "${DIR}/${name}.onnx.json" ]; then
    echo "voix ${name} deja presente."
    return 0
  fi
  echo "Telechargement de la voix ${name} ..."
  curl -fsSL --retry 3 -o "${DIR}/${name}.onnx" "${BASE}/${rel}.onnx"
  curl -fsSL --retry 3 -o "${DIR}/${name}.onnx.json" "${BASE}/${rel}.onnx.json"
}

fetch "tom/medium/fr_FR-tom-medium" "fr_FR-tom-medium"
fetch "upmc/medium/fr_FR-upmc-medium" "fr_FR-upmc-medium"
fetch "siwis/medium/fr_FR-siwis-medium" "fr_FR-siwis-medium"

echo "Voix Piper pretes dans ${DIR} :"
ls -1 "${DIR}" | grep -E '\.onnx$' || true
