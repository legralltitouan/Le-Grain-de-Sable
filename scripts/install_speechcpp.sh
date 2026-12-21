#!/usr/bin/env bash
# Installe speech.cpp (Qwen3-TTS / Qwen3-ASR hors-ligne) dans ~/.local/bin/speech.
# Linux x64 (CPU) et macOS arm64 (Metal). Version epinglee + SHA-256 verifie.
# Usage : bash scripts/install_speechcpp.sh [--pull "qwen3-tts-1.7b qwen3-asr-0.6b"]
set -euo pipefail

VERSION="${SPEECHCPP_VERSION:-0.20.0}"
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
    sha="656efca32843612ef119de566b90fbe0599b9d451b647144cdb102903b2ac7e9" ;;
  Darwin-arm64)
    asset="speech-${VERSION}-macos-arm64-metal.zip"
    sha="51a42cc2b0ad5e084de9f82d9d382af9b777bfeb4f7f058c7fcbc1607940be3a" ;;
  *)
    echo "speech.cpp : plateforme ${os}-${arch} non geree par ce script." >&2
    echo "  Windows : telecharge speech-${VERSION}-windows-x64-vulkan.zip depuis" >&2
    echo "  https://github.com/nyosegawa/speech.cpp/releases et definis SPEECH_BIN." >&2
    exit 1 ;;
esac

url="https://github.com/nyosegawa/speech.cpp/releases/download/v${VERSION}/${asset}"
mkdir -p "${BIN_DIR}" "${OPT_DIR}"

if [ -x "${OPT_DIR}/speech" ] && "${OPT_DIR}/speech" --version 2>/dev/null | grep -q "speech.cpp ${VERSION}"; then
  echo "speech.cpp ${VERSION} deja installe."
else
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "Telechargement de ${asset} ..."
  curl -fsSL --retry 3 -o "${tmp}/${asset}" "${url}"
  echo "${sha}  ${tmp}/${asset}" | sha256sum -c - >/dev/null
  rm -rf "${OPT_DIR:?}"/*
  unzip -q -o "${tmp}/${asset}" -d "${OPT_DIR}"
  chmod +x "${OPT_DIR}/speech"
  echo "speech.cpp ${VERSION} installe dans ${OPT_DIR}."
fi

ln -sf "${OPT_DIR}/speech" "${BIN_DIR}/speech"
if [ -n "${GITHUB_PATH:-}" ]; then echo "${BIN_DIR}" >> "${GITHUB_PATH}"; fi
export PATH="${BIN_DIR}:${PATH}"
"${BIN_DIR}/speech" --version | head -1

if [ -n "${PULL}" ]; then
  for model in ${PULL}; do
    echo "Modele ${model} ..."
    "${BIN_DIR}/speech" pull "${model}"
  done
fi
