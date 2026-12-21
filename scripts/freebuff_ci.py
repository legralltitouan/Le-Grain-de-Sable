#!/usr/bin/env python3
"""Pilote le CLI Freebuff (TUI interactive) dans une session tmux, en CI.

Pourquoi tmux : le CLI Freebuff n'a pas de mode headless. On le lance donc dans un
terminal virtuel, on force le raisonnement (commande /reasoning -> High), on colle la
mission (collage entre crochets), puis on attend que l'agent ecrive <run_dir>/DONE
(ou <run_dir>/FAILED). Des captures regulieres du terminal sont archivees.

Usage :
  python3 scripts/freebuff_ci.py --repo . --run-dir work/<run_id> --task work/<run_id>/TASK.md

Variables utiles :
  FREEBUFF_BIN (defaut: freebuff)      FREEBUFF_EXTRA_ARGS (defaut: vide)
  AGENT_TIMEOUT_SEC (defaut: 6600)     FREEBUFF_REQUIRE_HIGH (defaut: 0)
  FREEBUFF_MODEL_PREFER (defaut: vide) FREEBUFF_SESSION (defaut: fb-<run_id>)

Codes de sortie : 0 = DONE, 1 = echec / timeout / FAILED.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

EFFORT_LABELS = ["Instant", "Minimal", "Low", "Balanced", "High", "Extra high", "Max", "Ultra"]
ROW_RE = re.compile(r"^[›>]?\s*(" + "|".join(re.escape(x) for x in EFFORT_LABELS) + r")\b")
FOOTER_HIGH_RE = re.compile(r"•\s*High\b", re.IGNORECASE)
FLASH_RE = re.compile(r"DeepSeek V4\.1 Flash(?!\s*(?:Fast|Slow|Efficient))")


class TUI:
    def __init__(self, session: str):
        self.session = session

    def _tmux(self, *args: str, check: bool = True, data: bytes | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["tmux", *args], check=check, input=data, capture_output=True)

    def alive(self) -> bool:
        return subprocess.run(["tmux", "has-session", "-t", self.session], capture_output=True).returncode == 0

    def capture(self) -> str:
        p = subprocess.run(["tmux", "capture-pane", "-t", self.session, "-p", "-J"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        return p.stdout if p.returncode == 0 else ""

    def keys(self, *keys: str) -> None:
        subprocess.run(["tmux", "send-keys", "-t", self.session, *keys], capture_output=True)

    def paste(self, text: str, buf: str = "fb-buf") -> None:
        text = text.rstrip("\n")
        # load-buffer lit sur stdin : fiable pour les textes longs, les tirets et les accents
        subprocess.run(["tmux", "load-buffer", "-b", buf, "-"], input=text.encode("utf-8"), check=True)
        subprocess.run(["tmux", "paste-buffer", "-p", "-d", "-b", buf, "-t", self.session], check=True)

    def send_line(self, text: str) -> None:
        self.keys("C-u")
        time.sleep(0.15)
        self.paste(text)
        time.sleep(0.45)
        self.keys("Enter")
        time.sleep(0.6)


class Log:
    def __init__(self, path: Path, verbose: bool = True):
        self.path = path
        self.verbose = verbose
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(path, "a", encoding="utf-8", newline="\n")

    def __call__(self, msg: str) -> None:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        if self.verbose:
            print(f"[freebuff {stamp}] {msg}", flush=True)

    def snapshot(self, title: str, pane: str) -> None:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.fh.write(f"\n===== {stamp} — {title} =====\n{pane}\n")
        self.fh.flush()

    def close(self) -> None:
        try:
            self.fh.close()
        except Exception:
            pass


def wait_boot(tui: TUI, log: Log, timeout: int = 240) -> str:
    login_signals = ["Press ENTER to login", "Open this URL", "Please open the URL"]
    ready_signals = ["for history", "/model to change", "Enter a coding task"]
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        if not tui.alive():
            raise RuntimeError("la session tmux s'est terminee pendant le demarrage")
        pane = tui.capture()
        last = pane
        if any(s in pane for s in login_signals):
            log.snapshot("login demande", pane)
            raise RuntimeError("Freebuff n'est pas connecte (ecran de login). Verifie le secret FREEBUFF_CREDENTIALS_JSON.")
        if any(s in pane for s in ready_signals):
            log.snapshot("boot ok", pane)
            return pane
        time.sleep(1.5)
    log.snapshot("boot timeout", last)
    raise RuntimeError(f"Freebuff n'a pas atteint l'ecran de chat en {timeout}s")


def footer_line(pane: str) -> str:
    for line in pane.splitlines():
        if "•" in line and ("/model to change" in line or "• High" in line or "• Low" in line or "• Max" in line):
            return line.strip()
    for line in pane.splitlines():
        if "•" in line and ("· " in line or " ·" in line):
            return line.strip()
    return ""


def reasoning_rows(pane: str):
    """Retourne (labels, selection) du sous-menu /reasoning, ou None s'il n'est pas ouvert."""
    lines = pane.splitlines()
    header = next((i for i, l in enumerate(lines) if "• Reasoning" in l), None)
    if header is None:
        return None
    rows: list[tuple[str, bool]] = []
    for line in lines[header + 1:]:
        s = line.strip()
        if not s:
            if rows:
                break
            continue
        m = ROW_RE.match(s)
        if m:
            rows.append((m.group(1), s.startswith("›") or s.startswith(">")))
            continue
        if rows:
            break
    return rows or None


def open_reasoning(tui: TUI, log: Log, timeout: int = 25):
    """Ouvre /reasoning. Retourne 'picker', 'fixed' (pas de reglage) ou 'unknown'."""
    tui.send_line("/reasoning")
    deadline = time.time() + timeout
    while time.time() < deadline:
        pane = tui.capture()
        if reasoning_rows(pane) is not None:
            return "picker"
        if "does not offer adjustable reasoning" in pane:
            return "fixed"
        time.sleep(0.5)
    return "unknown"


def select_high_reasoning(tui: TUI, log: Log) -> bool:
    """Dans le picker ouvert, deplace le curseur sur 'High' puis valide."""
    for _ in range(len(EFFORT_LABELS) + 2):
        pane = tui.capture()
        rows = reasoning_rows(pane)
        if not rows:
            break
        labels = [r[0] for r in rows]
        selected = next((r[0] for r in rows if r[1]), None)
        if selected == "High":
            tui.keys("Enter")
            time.sleep(1.0)
            return True
        if "High" not in labels:
            log(f"echelle de raisonnement sans 'High' : {labels}")
            tui.keys("Escape")
            time.sleep(0.6)
            return False
        tui.keys("Down")
        time.sleep(0.35)
    tui.keys("Escape")
    return False


def pick_model(tui: TUI, log: Log, prefer: str, timeout: int = 25) -> bool:
    """Ouvre /model et selectionne la ligne qui correspond a `prefer` (regex, insensible a la casse)."""
    try:
        rx = re.compile(prefer, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(prefer), re.IGNORECASE)
    tui.send_line("/model")
    deadline = time.time() + timeout
    saw_picker = False
    while time.time() < deadline:
        pane = tui.capture()
        if "Enter select" in pane and "Esc cancel" in pane:
            saw_picker = True
            break
        time.sleep(0.5)
    if not saw_picker:
        log("pickeur /model non detecte")
        return False
    time.sleep(1.0)
    for _ in range(40):
        pane = tui.capture()
        focused = next((l.strip() for l in pane.splitlines() if l.strip().startswith("›")), "")
        if focused and rx.search(focused):
            tui.keys("Enter")
            time.sleep(1.0)
            log(f"modele selectionne : {focused[:80]}")
            return True
        tui.keys("Down")
        time.sleep(0.35)
    tui.keys("Escape")
    return False


def force_high(tui: TUI, log: Log, require: bool, prefer_model: str) -> None:
    if prefer_model:
        if pick_model(tui, log, prefer_model):
            log(f"modele impose : {prefer_model}")
        else:
            log(f"modele '{prefer_model}' introuvable dans /model, on garde le modele courant")

    state = open_reasoning(tui, log)
    if state == "picker":
        if select_high_reasoning(tui, log):
            pane = tui.capture()
            line = footer_line(pane)
            log(f"pied de page : {line}")
            if FOOTER_HIGH_RE.search(pane):
                log("raisonnement force : High")
                return
            log("High selectionne mais le pied de page ne l'affiche pas encore")
            time.sleep(1.5)
            if FOOTER_HIGH_RE.search(tui.capture()):
                log("raisonnement force : High")
                return
        state = "unknown"

    if state == "fixed":
        pane = tui.capture()
        line = footer_line(pane)
        log(f"ce modele n'offre pas de reglage de raisonnement (defaut catalogue) : {line}")
        if require:
            raise RuntimeError(
                "FREEBUFF_REQUIRE_HIGH=1 mais le modele courant n'offre pas le choix 'High'. "
                "Definis FREEBUFF_MODEL_PREFER (ex. 'DeepSeek V4.1 Flash Fast') pour un modele a echelle de raisonnement."
            )
        return

    pane = tui.capture()
    log.snapshot("raisonnement incertain", pane)
    if require:
        raise RuntimeError("impossible de confirmer le raisonnement High (pied de page sans 'High').")
    log("ATTENTION : raisonnement High non confirme, on continue (FREEBUFF_REQUIRE_HIGH=0).")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--session", default="")
    ap.add_argument("--timeout", type=int, default=int(os.environ.get("AGENT_TIMEOUT_SEC", "6600")))
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    run_dir = Path(args.run_dir)
    if not run_dir.is_absolute():
        run_dir = (repo / run_dir).resolve()
    task = Path(args.task)
    if not task.is_absolute():
        task = (repo / task).resolve()
    if not task.is_file():
        sys.exit(f"freebuff_ci: mission introuvable : {task}")
    if not run_dir.is_dir():
        sys.exit(f"freebuff_ci: dossier de run introuvable : {run_dir}")

    freebuff_bin = os.environ.get("FREEBUFF_BIN", "freebuff")
    if shutil.which(freebuff_bin) is None and not Path(freebuff_bin).is_file():
        sys.exit(f"freebuff_ci: binaire '{freebuff_bin}' introuvable (npm install -g freebuff).")
    if shutil.which("tmux") is None:
        sys.exit("freebuff_ci: tmux est requis (apt-get install -y tmux).")

    session = args.session or os.environ.get("FREEBUFF_SESSION") or f"fb-{run_dir.name}"
    log = Log(run_dir / "logs" / "freebuff-transcript.log")
    tui = TUI(session)
    started = time.time()

    # nettoyage d'une eventuelle session homonyme
    if tui.alive():
        tui._tmux("kill-session", "-t", session, check=False)

    extra = shlex.split(os.environ.get("FREEBUFF_EXTRA_ARGS", ""))
    inner = " ".join([shlex.quote(freebuff_bin), "--cwd", shlex.quote(str(repo)), "--trust-agents", *map(shlex.quote, extra)])
    cmd = f"cd {shlex.quote(str(repo))} && exec {inner}"
    log(f"demarrage tmux (session {session}) : {inner}")
    subprocess.run(["tmux", "new-session", "-d", "-s", session, "-x", "220", "-y", "50", cmd], check=True)

    ok = False
    try:
        wait_boot(tui, log)
        log("CLI Freebuff pret.")
        force_high(tui, log, require=os.environ.get("FREEBUFF_REQUIRE_HIGH", "0") == "1",
                   prefer_model=os.environ.get("FREEBUFF_MODEL_PREFER", "").strip())

        prompt = task.read_text(encoding="utf-8")
        log(f"envoi de la mission ({len(prompt)} caracteres) ...")
        tui.keys("C-u")
        time.sleep(0.2)
        tui.paste(prompt)
        time.sleep(1.2)
        tui.keys("Enter")
        time.sleep(3.0)
        log.snapshot("mission envoyee", tui.capture())

        deadline = started + args.timeout
        last_snap = 0.0
        retries = 0
        done_path = run_dir / "DONE"
        failed_path = run_dir / "FAILED"
        while time.time() < deadline:
            if done_path.exists():
                ok = True
                break
            if failed_path.exists():
                reason = failed_path.read_text(encoding="utf-8", errors="replace")[:600]
                log.snapshot("FAILED ecrit par l'agent", tui.capture())
                raise RuntimeError(f"l'agent a ecrit FAILED : {reason}")
            if not tui.alive():
                log.snapshot("session terminee avant DONE", tui.capture())
                raise RuntimeError("la session Freebuff s'est terminee avant DONE")
            pane = tui.capture()
            now = time.time()
            if now - last_snap >= 30:
                log.snapshot(f"suivi (+{int(now - started)}s)", pane)
                log(f"suivi : +{int(now - started)}s, {int(deadline - now)}s restantes")
                last_snap = now
            if "Enter: confirm and send" in pane:
                tui.keys("Enter")
                log("boite d'admission : confirmation (Entree)")
                time.sleep(1.5)
            elif "Enter: retry" in pane:
                retries += 1
                if retries > 4:
                    raise RuntimeError("admission de session refusee apres 4 tentatives")
                time.sleep(2.0 * retries)
                tui.keys("Enter")
                log(f"boite d'admission : nouvelle tentative {retries}/4")
                time.sleep(2.0)
            elif "Enter: take over" in pane:
                raise RuntimeError("session deja active sur le compte (boite 'take over') — relance le workflow")
            elif "Enter: choose another model" in pane or "Enter: change model" in pane:
                raise RuntimeError("le modele choisi n'est pas disponible pour ce compte (voir /model)")
            elif any(s in pane for s in ("Press ENTER to login", "Please open the URL", "Open this URL to log in")):
                raise RuntimeError("session Freebuff expiree (login demande)")
            time.sleep(4.0)
        else:
            log.snapshot("timeout", tui.capture())
            raise TimeoutError(f"aucun fichier DONE apres {args.timeout}s")

        log("DONE detecte. Attente de la fin du tour ...")
        last, stable_since = None, time.time()
        for _ in range(40):
            pane = tui.capture()
            if pane != last:
                last, stable_since = pane, time.time()
            elif time.time() - stable_since >= 8:
                break
            time.sleep(4.0)
        log.snapshot("DONE", tui.capture())

        # fin propre : libere la session backend puis quitte le CLI
        tui.send_line("/end-session")
        time.sleep(4.0)
        tui.keys("C-u")
        tui.paste("/exit")
        time.sleep(0.3)
        tui.keys("Enter")
        time.sleep(3.0)
        log.snapshot("sortie", tui.capture())
    except Exception as exc:  # noqa: BLE001
        log(f"ECHEC : {exc}")
        try:
            log.snapshot("dernier ecran (echec)", tui.capture())
        except Exception:
            pass
        print(f"FREEBUFF_CI: FAIL — {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            if tui.alive():
                tui._tmux("kill-session", "-t", session, check=False)
        except Exception:
            pass
        log.close()

    print(f"FREEBUFF_CI: OK en {int(time.time() - started)}s")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
