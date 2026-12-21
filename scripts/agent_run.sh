#!/usr/bin/env bash
# Lance l'agent de production sur un run. Fournisseur choisi par AGENT_PROVIDER :
#   freebuff (defaut) : CLI Freebuff pilote dans tmux (raisonnement High)
#   opencode          : opencode run --standalone (modele OPENCODE_MODEL, cle OPENCODE_API_KEY ou modele gratuit)
#   kilo              : kilo run --auto (modele KILO_MODEL, defaut kilo-auto/free)
#   auto              : freebuff, puis opencode, puis kilo en secours (si l'agent precedent echoue)
# Usage : bash scripts/agent_run.sh work/<run_id>
set -uo pipefail

RUN_DIR="${1:?usage: agent_run.sh <run_dir>}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"
RUN_DIR_ABS="$REPO/$RUN_DIR"
TASK="$RUN_DIR_ABS/TASK.md"
LOG_DIR="$RUN_DIR_ABS/logs"
mkdir -p "$LOG_DIR"
TIMEOUT="${AGENT_TIMEOUT_SEC:-6600}"
PROVIDER="${AGENT_PROVIDER:-freebuff}"
export PATH="$HOME/.local/bin:$PATH"

log() { echo "[agent_run] $*" >&2; }

run_freebuff() {
  log "fournisseur : freebuff (tmux, raisonnement high)"
  python3 "$REPO/scripts/freebuff_ci.py" --repo "$REPO" --run-dir "$RUN_DIR_ABS" --task "$TASK"
}

run_opencode() {
  command -v opencode >/dev/null || { log "opencode introuvable (npm install -g @opencode/cli)"; return 127; }
  log "fournisseur : opencode (headless)"
  local args=(run --standalone)
  [ -n "${OPENCODE_MODEL:-}" ] && args+=(--model "$OPENCODE_MODEL")
  timeout "$TIMEOUT" opencode "${args[@]}" "$(cat "$TASK")" > "$LOG_DIR/agent-opencode.log" 2>&1
  local rc=$?
  [ -f "$RUN_DIR_ABS/DONE" ] && return 0
  log "opencode termine sans DONE (code $rc), log : $LOG_DIR/agent-opencode.log"
  return 1
}

run_kilo() {
  command -v kilo >/dev/null || { log "kilo introuvable (npm install -g @kilocode/cli)"; return 127; }
  log "fournisseur : kilo (headless)"
  local model="${KILO_MODEL:-kilo-auto/free}"
  timeout "$TIMEOUT" kilo run --auto --model "$model" "$(cat "$TASK")" > "$LOG_DIR/agent-kilo.log" 2>&1
  local rc=$?
  [ -f "$RUN_DIR_ABS/DONE" ] && return 0
  log "kilo termine sans DONE (code $rc), log : $LOG_DIR/agent-kilo.log"
  return 1
}

if [ -f "$RUN_DIR_ABS/DONE" ]; then log "DONE deja present, rien a lancer"; exit 0; fi

case "$PROVIDER" in
  freebuff) run_freebuff ;;
  opencode) run_opencode ;;
  kilo) run_kilo ;;
  auto)
    run_freebuff && exit 0
    log "freebuff a echoue -> tentative opencode"
    command -v opencode >/dev/null && run_opencode && exit 0
    log "opencode indisponible ou en echec -> tentative kilo"
    command -v kilo >/dev/null && run_kilo && exit 0
    log "aucun fournisseur n'a produit DONE"
    exit 1 ;;
  *) log "AGENT_PROVIDER inconnu : $PROVIDER"; exit 2 ;;
esac
