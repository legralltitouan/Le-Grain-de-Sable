#!/usr/bin/env bash
# Installe speech.cpp (Qwen3-TTS / Qwen3-ASR hors-ligne) dans ~/.local/bin/speech.
# Linux x64 (CPU) et macOS arm64 (Metal). Version, SHA-256 des archives et SHA-256 des
# modeles GGUF lus depuis config/versions.lock.env.
# Usage : bash scripts/install_speechcpp.sh [--pull "qwen3-tts-1.7b qwen3-asr-0.6b"]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
LOCK_FILE="$ROOT/config/versions.lock.env"
if [ ! -f "$LOCK_FILE" ]; then
  echo "install_speechcpp: $LOCK_FILE introuvable (versions verrouillees requises)." >&2
  exit 1
fi
set -a
# shellcheck source=/dev/null
. "$LOCK_FILE"
set +a

VERSION="${SPEECHCPP_VERSION:?SPEECHCPP_VERSION absent de config/versions.lock.env}"
BIN_DIR="${HOME}/.local/bin"
OPT_DIR="${HOME}/.local/opt/speechcpp"
PULL="${SPEECHCPP_PULL:-}"

while [ $# -gt 0 ]; do
  case "$1" in
    --pull) PULL="$2"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

os="$(uname -s)"; arch="$(uname -m)"
case "${os}-${arch}" in
  Linux-x86_64)
    asset="speech-${VERSION}-linux-x64-cpu.zip"
    sha="${SPEECHCPP_SHA_LINUX:?SPEECHCPP_SHA_LINUX absent de config/versions.lock.env}" ;;
  Darwin-arm64)
    asset="speech-${VERSION}-macos-arm64-metal.zip"
    sha="${SPEECHCPP_SHA_MACOS:?SPEECHCPP_SHA_MACOS absent de config/versions.lock.env}" ;;
  *)
    echo "speech.cpp : plateforme ${os}-${arch} non geree par ce script." >&2
    echo "  Windows : telecharge speech-${VERSION}-windows-x64-vulkan.zip depuis" >&2
    echo "  https://github.com/nyosegawa/speech.cpp/releases et definis SPEECH_BIN." >&2
    exit 1 ;;
esac

url="https://github.com/nyosegawa/speech.cpp/releases/download/v${VERSION}/${asset}"
mkdir -p "${BIN_DIR}" "${OPT_DIR}"
stamp_file="${OPT_DIR}/.archive.sha256"

if [ -x "${OPT_DIR}/speech" ] \
  && "${OPT_DIR}/speech" --version 2>/dev/null | grep -q "speech.cpp ${VERSION}" \
  && [ "$(cat "${stamp_file}" 2>/dev/null || true)" = "${sha}" ]; then
  echo "speech.cpp ${VERSION} deja installe (archive verifiee ${sha})."
else
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "Telechargement de ${asset} ..."
  curl -fsSL --retry 3 -o "${tmp}/${asset}" "${url}"
  if ! echo "${sha}  ${tmp}/${asset}" | sha256sum -c - >/dev/null; then
    echo "install_speechcpp: SHA-256 invalide pour ${asset} :" >&2
    echo "  attendu ${sha}" >&2
    echo "  obtenu  $(sha256sum "${tmp}/${asset}" | awk '{print $1}')" >&2
    sha256sum "${tmp}/${asset}" >&2
    exit 1
  fi
  rm -rf "${OPT_DIR:?}"/*
  unzip -q -o "${tmp}/${asset}" -d "${OPT_DIR}"
  chmod +x "${OPT_DIR}/speech"
  echo "${sha}" > "${stamp_file}"
  echo "speech.cpp ${VERSION} installe dans ${OPT_DIR}."
fi

ln -sf "${OPT_DIR}/speech" "${BIN_DIR}/speech"
if [ -n "${GITHUB_PATH:-}" ]; then echo "${BIN_DIR}" >> "${GITHUB_PATH}"; fi
export PATH="${BIN_DIR}:${PATH}"
"${BIN_DIR}/speech" --version | head -1

if [ -n "${PULL}" ]; then
  for model in ${PULL}; do
    echo "Modele ${model} ..."
    model_path="$("${BIN_DIR}/speech" pull "${model}")"
    key="SPEECHCPP_MODEL_$(printf '%s' "${model}" | tr 'a-z.-' 'A-Z__')_SHA256"
    expected="${!key:-}"
    if [ -n "${expected}" ]; then
      actual="$(sha256sum "${model_path}" | awk '{print $1}')"
      if [ "${actual}" != "${expected}" ]; then
        echo "install_speechcpp: SHA-256 invalide pour ${model} (${model_path}) :" >&2
        echo "  attendu ${expected}" >&2
        echo "  obtenu  ${actual}" >&2
        exit 1
      fi
      echo "Modele ${model} verifie (SHA-256 ${actual})."
    else
      echo "Modele ${model} : aucun SHA-256 dans ${LOCK_FILE} (${key} absent), verification par speech.cpp uniquement."
    fi
  done
fi
