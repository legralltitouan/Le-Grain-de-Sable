#!/usr/bin/env python3
"""Pilote le CLI Freebuff (TUI interactive) dans une session tmux, en CI.

Pourquoi tmux : le CLI Freebuff n'a pas de mode headless. On le lance donc dans un
terminal virtuel, on force le raisonnement au niveau Max (commande /reasoning ; si le
modele n'offre pas Max, on prend le plus haut niveau de son echelle), on envoie une
consigne courte qui pointe sur <run_dir>/TASK.md (le brief complet reste sur disque : un
collage de 20 Ko n'est pas pris en compte par la zone de saisie du CLI), puis on attend
que l'agent ecrive <run_dir>/DONE (ou <run_dir>/FAILED). Si l'agent s'arrete sans DONE
(fin de tour, session d'une heure expiree...), le pilote le relance. Des captures
regulieres du terminal sont archivees.

Usage :
  python3 scripts/freebuff_ci.py --repo . --run-dir work/<run_id> --task work/<run_id>/TASK.md

Variables utiles :
  FREEBUFF_BIN (defaut: freebuff)      FREEBUFF_EXTRA_ARGS (defaut: vide)
  AGENT_TIMEOUT_SEC (defaut: 6600)     FREEBUFF_REQUIRE_EFFORT (defaut: 0)
  FREEBUFF_EFFORT (defaut: Max)        FREEBUFF_MODEL_PREFER (defaut: vide)
  FREEBUFF_SESSION (defaut: fb-<run_id>)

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
# Ordre de repli quand le niveau demande n'existe pas dans l'echelle du modele courant.
EFFORT_FALLBACK = ["Max", "Ultra", "Extra high", "High", "Balanced", "Low", "Minimal", "Instant"]
DEFAULT_EFFORT = "Max"
ROW_RE = re.compile(r"^[›>]?\s*(" + "|".join(re.escape(x) for x in EFFORT_LABELS) + r")\b")
EFFORT_FOOTER_RES = {e: re.compile(r"•\s*" + re.escape(e) + r"\b", re.IGNORECASE) for e in EFFORT_LABELS}
FLASH_RE = re.compile(r"DeepSeek V4\.1 Flash(?!\s*(?:Fast|Slow|Efficient))")

# Libelles d'interface du CLI Freebuff (verifies dans le bundle 0.2.39) : barre de statut,
# zone de saisie et panneau de questions.
BUSY_RE = re.compile(
    r"\u25a0\s*Esc\b|high demand \u2014 in line|Can't reach Freebuff's servers|Press Ctrl-C again to exit"
)
IDLE_SESSION_RE = re.compile(r"\u2715\s*End session\b")
IDLE_WELCOME_RE = re.compile(r"Enter a coding task")
ASK_USER_MARK = "Some questions for you"
ADMISSION_RE = re.compile(
    r"Enter: (?:confirm and send|retry|take over|choose another model|change model)"
)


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

    def type_literal(self, text: str, chunk: int = 80, delay: float = 0.06) -> None:
        """Tape le texte comme des touches (sans Entree), par petits blocs."""
        for i in range(0, len(text), chunk):
            subprocess.run(
                ["tmux", "send-keys", "-t", self.session, "-l", "--", text[i:i + chunk]],
                capture_output=True, check=False,
            )
            time.sleep(delay)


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
        if "•" in line and ("/model to change" in line or any(("• " + e) in line for e in EFFORT_LABELS)):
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


def pick_effort_label(labels: list[str], target: str) -> tuple[str | None, bool]:
    """Choisit le libelle de raisonnement a cocher dans l'echelle du modele.

    Retourne (libelle, exact) : le niveau demande s'il existe, sinon le plus haut niveau
    disponible selon EFFORT_FALLBACK.
    """
    if target in labels:
        return target, True
    for label in EFFORT_FALLBACK:
        if label in labels:
            return label, False
    return None, False


def select_reasoning(tui: TUI, log: Log, target: str) -> tuple[str, bool]:
    """Dans le picker ouvert, deplace le curseur sur le niveau vise puis valide."""
    desired: str | None = None
    for _ in range(len(EFFORT_LABELS) + 2):
        pane = tui.capture()
        rows = reasoning_rows(pane)
        if not rows:
            break
        labels = [r[0] for r in rows]
        if desired is None:
            desired, exact = pick_effort_label(labels, target)
            if desired is None:
                log(f"echelle de raisonnement sans niveau exploitable : {labels}")
                tui.keys("Escape")
                time.sleep(0.6)
                return "", False
            if not exact:
                log(f"niveau '{target}' absent de l'echelle {labels} -> choix du plus haut niveau : {desired}")
        selected = next((r[0] for r in rows if r[1]), None)
        if selected == desired:
            tui.keys("Enter")
            time.sleep(1.0)
            return desired, desired == target
        tui.keys("Down")
        time.sleep(0.35)
    tui.keys("Escape")
    return "", False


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


def force_effort(tui: TUI, log: Log, require: bool, prefer_model: str, target: str = DEFAULT_EFFORT) -> None:
    """Force le niveau de raisonnement vise (Max par defaut, ou le plus haut niveau du modele)."""
    if prefer_model:
        if pick_model(tui, log, prefer_model):
            log(f"modele impose : {prefer_model}")
        else:
            log(f"modele '{prefer_model}' introuvable dans /model, on garde le modele courant")

    state = open_reasoning(tui, log)
    if state == "picker":
        label, exact = select_reasoning(tui, log, target)
        if label:
            rx = EFFORT_FOOTER_RES.get(label) or re.compile(r"•\s*" + re.escape(label) + r"\b", re.IGNORECASE)
            shown = _wait_for(tui, lambda p: bool(rx.search(p)), timeout=4.0, interval=0.5)
            line = footer_line(tui.capture())
            log(f"pied de page : {line}")
            if shown:
                suffix = "" if exact else f" ('{target}' indisponible pour ce modele)"
                log(f"raisonnement force : {label}{suffix}")
                return
            log(f"{label} selectionne mais le pied de page ne l'affiche pas encore")
        state = "unknown"

    if state == "fixed":
        pane = tui.capture()
        line = footer_line(pane)
        log(f"ce modele n'offre pas de reglage de raisonnement (defaut catalogue) : {line}")
        if require:
            raise RuntimeError(
                f"FREEBUFF_REQUIRE_EFFORT=1 mais le modele courant n'offre pas le choix '{target}'. "
                "Definis FREEBUFF_MODEL_PREFER (ex. 'DeepSeek V4.1 Flash Fast') pour un modele a echelle de raisonnement."
            )
        return

    pane = tui.capture()
    log.snapshot("raisonnement incertain", pane)
    if require:
        raise RuntimeError(f"impossible de confirmer le raisonnement {target} (pied de page sans '{target}').")
    log(f"ATTENTION : raisonnement {target} non confirme, on continue (FREEBUFF_REQUIRE_EFFORT=0).")


def _norm(text: str) -> str:
    return " ".join(text.split())


def pane_contains(pane: str, text: str) -> bool:
    return _norm(text) in _norm(pane)


def prompt_marker(prompt: str) -> str:
    """Fragment de fin du message : reste visible meme si la zone de saisie defile."""
    return _norm(prompt)[-32:]


def pane_is_busy(pane: str) -> bool:
    return bool(BUSY_RE.search(pane))


def pane_session_idle(pane: str) -> bool:
    return bool(IDLE_SESSION_RE.search(pane))


def pane_input_empty(pane: str) -> bool:
    """Vrai si la zone de saisie affiche son texte d'aide (donc aucun texte en cours)."""
    return any(s in pane for s in ("Enter a coding task", "Add to the current task",
                                   "Ctrl-C to cancel queued messages"))


def pane_asks_user(pane: str) -> bool:
    return ASK_USER_MARK in pane


def pane_admission(pane: str) -> str:
    for label in ("Enter: confirm and send", "Enter: retry", "Enter: take over",
                  "Enter: choose another model", "Enter: change model"):
        if label in pane:
            return label
    return ""


def pane_turn_ended(pane: str) -> bool:
    """Vrai quand le CLI est revenu a l'arret (fin de tour, session expiree)."""
    if pane_is_busy(pane) or pane_asks_user(pane):
        return False
    return pane_session_idle(pane) or bool(IDLE_WELCOME_RE.search(pane))


def _rel(path: Path, repo: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def build_kickoff(run_dir: Path, task: Path, repo: Path) -> str:
    """Consigne courte (ASCII) : le brief complet reste dans TASK.md sur disque."""
    rel_run, rel_task = _rel(run_dir, repo), _rel(task, repo)
    return (
        f"Mission de production (run {run_dir.name}). Lis le fichier {rel_task} dans ce depot "
        f"et execute-le completement, seul, sans poser de question et sans t'arreter avant la fin. "
        f"Tous les livrables vont dans {rel_run}/deliverable/. "
        f"Derniere action obligatoire : creer {rel_run}/DONE (ou {rel_run}/FAILED avec la raison "
        f"si c'est impossible). Commence maintenant."
    )


def build_nudge(run_dir: Path, task: Path, repo: Path) -> str:
    rel_run, rel_task = _rel(run_dir, repo), _rel(task, repo)
    return (
        f"La mission n'est pas terminee : le fichier {rel_run}/DONE n'existe pas encore et tu ne dois pas t'arreter. "
        f"Reprends le travail deja fait dans {rel_run}/ et poursuis la mission de {rel_task} jusqu'au bout. "
        f"Verifie que les livrables sont dans {rel_run}/deliverable/ et que scripts/validate_deliverable.py affiche PASS, "
        f"puis cree {rel_run}/DONE (ou {rel_run}/FAILED avec la raison si c'est impossible). Ne pose aucune question."
    )


def _wait_for(tui: TUI, predicate, timeout: float, interval: float = 0.5) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if predicate(tui.capture()):
            return True
        time.sleep(interval)
    return False


def _turn_started(pane: str) -> bool:
    """Signe que le message envoye a bien lance un tour (et non un Entree sans effet)."""
    return pane_is_busy(pane) or pane_asks_user(pane) or bool(pane_admission(pane))


def submit_prompt(tui: TUI, log: Log, prompt: str) -> None:
    """Saisit un message court, verifie qu'il est dans la saisie, puis l'envoie.

    Un collage trop gros est ignore sans message par le CLI : on n'envoie qu'une consigne
    courte. Si le collage entre crochets n'apparait pas dans la saisie, on retape le texte
    avec send-keys -l. Apres Entree, on attend un signe de demarrage (barre de statut
    occupee, question, admission) ou une saisie videe pour ne pas attendre DONE dans le vide.
    """
    marker = prompt_marker(prompt)
    for attempt in range(1, 5):
        tui.keys("C-u")
        time.sleep(0.3)
        if attempt % 2 == 1:
            tui.paste(prompt)
            mode = "collage"
        else:
            tui.type_literal(prompt)
            mode = "frappe"
        in_input = lambda p: pane_contains(p, marker) and not pane_input_empty(p)
        if not _wait_for(tui, in_input, timeout=8.0):
            log(f"soumission essai {attempt} ({mode}) : le texte n'apparait pas dans la saisie")
            continue
        log(f"soumission essai {attempt} ({mode}) : texte visible dans la saisie, appui sur Entree")
        tui.keys("Enter")
        if _wait_for(tui, _turn_started, timeout=20.0):
            log.snapshot("message envoye", tui.capture())
            return
        pane = tui.capture()
        if pane_input_empty(pane):
            log("message accepte (la saisie s'est videe)")
            log.snapshot("message envoye", pane)
            return
        log(f"soumission essai {attempt} ({mode}) : Entree sans effet, nouvel essai")
    log.snapshot("soumission impossible", tui.capture())
    raise RuntimeError("impossible de soumettre la consigne au CLI Freebuff (texte non pris en compte)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--session", default="")
    ap.add_argument("--timeout", type=int, default=int(os.environ.get("AGENT_TIMEOUT_SEC", "6600")))
    ap.add_argument("--full-prompt", action="store_true",
                    help="coller tout le contenu de TASK.md au lieu de la consigne courte (deconseille)")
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
        require_effort = os.environ.get(
            "FREEBUFF_REQUIRE_EFFORT", os.environ.get("FREEBUFF_REQUIRE_HIGH", "0")) == "1"
        effort = os.environ.get("FREEBUFF_EFFORT", DEFAULT_EFFORT).strip() or DEFAULT_EFFORT
        force_effort(tui, log, require=require_effort,
                     prefer_model=os.environ.get("FREEBUFF_MODEL_PREFER", "").strip(), target=effort)

        full = args.full_prompt or os.environ.get("FREEBUFF_FULL_PROMPT", "0") == "1"
        message = task.read_text(encoding="utf-8") if full else build_kickoff(run_dir, task, repo)
        log(f"envoi de la consigne ({len(message)} caracteres, "
            f"{'brief complet' if full else 'consigne courte vers TASK.md'}) ...")
        submit_prompt(tui, log, message)

        deadline = started + args.timeout
        last_snap = 0.0
        retries = 0
        nudges = 0
        max_nudges = int(os.environ.get("FREEBUFF_MAX_NUDGES", "4"))
        idle_since: float | None = None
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
                extra = f", relances {nudges}/{max_nudges}" if nudges else ""
                log(f"suivi : +{int(now - started)}s, {int(deadline - now)}s restantes{extra}")
                last_snap = now

            admission = pane_admission(pane)
            if admission in ("Enter: confirm and send", "Enter: retry"):
                if admission == "Enter: retry":
                    retries += 1
                    if retries > 6:
                        raise RuntimeError("admission de session refusee apres 6 tentatives")
                    time.sleep(2.0 * min(retries, 3))
                    tui.keys("Enter")
                    log(f"boite d'admission : nouvelle tentative {retries}/6")
                else:
                    tui.keys("Enter")
                    log("boite d'admission : confirmation (Entree)")
                idle_since = None
                time.sleep(1.5)
                continue
            if admission:
                log.snapshot("admission bloquante", pane)
                if admission == "Enter: take over":
                    raise RuntimeError("session deja active sur le compte (boite 'take over') — relance le workflow")
                raise RuntimeError("le modele choisi n'est pas disponible pour ce compte (voir /model)")
            if any(s in pane for s in ("Press ENTER to login", "Please open the URL", "Open this URL to log in")):
                raise RuntimeError("session Freebuff expiree (login demande)")

            if pane_asks_user(pane):
                log("l'agent pose une question : reponse vide (Echap = Skip)")
                log.snapshot("question de l'agent", pane)
                tui.keys("Escape")
                idle_since = None
                time.sleep(2.0)
                continue

            if pane_is_busy(pane):
                idle_since = None
            elif pane_turn_ended(pane):
                if idle_since is None:
                    idle_since = now
                    log("l'agent semble a l'arret (fin de tour ou session expiree) : verification ...")
                elif now - idle_since >= 8.0:
                    idle_since = None
                    if nudges >= max_nudges:
                        log.snapshot("agent a l'arret sans DONE", pane)
                        raise RuntimeError(f"l'agent s'est arrete sans creer DONE (apres {nudges} relances)")
                    nudges += 1
                    log(f"aucun DONE et l'agent est a l'arret : relance {nudges}/{max_nudges}")
                    log.snapshot("relance de l'agent", pane)
                    submit_prompt(tui, log, build_nudge(run_dir, task, repo))
                    last_snap = time.time()
            else:
                idle_since = None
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
