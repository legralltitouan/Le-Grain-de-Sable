#!/usr/bin/env python3
"""Pilote le CLI Freebuff (TUI interactive) dans une session tmux, en CI.

Pourquoi tmux : le CLI Freebuff n'a pas de mode headless. On le lance donc dans un
terminal virtuel, on force le raisonnement au niveau Max (commande /reasoning ; si le
modele n'offre pas Max, on prend le plus haut niveau de son echelle), on envoie une
consigne courte qui pointe sur <run_dir>/TASK.md (le brief complet reste sur disque : un
collage de 20 Ko n'est pas pris en compte par la zone de saisie du CLI), puis on attend
que l'agent ecrive <run_dir>/DONE (ou <run_dir>/FAILED).

Quand l'agent s'arrete sans DONE (fin de tour, session Freebuff terminee ou expiree), le
pilote quitte le CLI puis le relance avec `freebuff --continue` : la conversation
precedente est restauree, l'agent repart du travail deja fait sur disque au lieu de tout
relancer. Si `--continue` echoue, il relance une session neuve.

Boites d'admission : quand la session precedente n'est plus active, le CLI affiche une
boite (message + `Enter: confirm and send` / `Enter: retry` / `Enter: choose another
model` / `Enter: take over`). Le texte de la boite est ecrit dans le journal, puis :
  - `confirm and send` : Entree (demarrage normal) ;
  - `retry` : Entree, puis attentes croissantes (4 s -> 30 s max) entre les tentatives ;
    abandon explicite (erreur, pas d'attente jusqu'au timeout) apres FREEBUFF_ADMISSION_GIVEUP_SEC ;
  - `choose another model` (limite de sessions) : on NE change PAS de modele ; Echap,
    pause (FREEBUFF_RATE_WAIT_SECS, defaut 180,420,900 s) puis nouvel envoi de la consigne ;
  - `take over` : attente FREEBUFF_TAKEOVER_WAIT (defaut 45 s) que l'autre session se
    libere, puis prise en main (Entree) — c'est en general la session du run lui-meme.

Quota : si le panneau d'accueil affiche 0:00 d'heures restantes (quota journalier Freebuff
epuise, 4 h/jour sur les IP VPN/proxy des runners), le pilote s'arrete tout de suite avec un
message explicite (QUOTA_MSG) au lieu de tenter 4 soumissions vouees a l'echec.

Journal : chaque message du pilote, chaque boite d'admission (texte complet), une ligne
`activite : ...` toutes les FREEBUFF_ACTIVITY_SEC (ce que fait l'agent a l'ecran) et une
capture du terminal toutes les FREEBUFF_SNAPSHOT_SEC sont ecrits dans
<run_dir>/logs/freebuff-transcript.log (stdout du workflow + artefact).

Budget : AGENT_TIMEOUT_SEC=18000 (5 h) par defaut ; le job GitHub Actions peut durer 6 h.

Usage :
  python3 -m grain_de_sable.agents.freebuff_tmux --repo . --run-dir work/<run_id> --task work/<run_id>/TASK.md

Variables utiles :
  FREEBUFF_BIN (defaut: freebuff)        FREEBUFF_EXTRA_ARGS (defaut: vide)
  AGENT_TIMEOUT_SEC (defaut: 18000)      FREEBUFF_REQUIRE_EFFORT (defaut: 0)
  FREEBUFF_EFFORT (defaut: Max)          FREEBUFF_MODEL_PREFER (defaut: DeepSeek V4.1 Flash hors Efficient)
  FREEBUFF_REQUIRE_MODEL (defaut: 1)     1 = arret si le modele actif n'est pas celui attendu
  FREEBUFF_SESSION (defaut: fb-<run_id>)
  FREEBUFF_CONTINUE (defaut: 1)          1 = reprendre la conversation avec --continue
  FREEBUFF_MAX_RESUMES (defaut: 12)      nombre max de reprises (--continue) par run
  FREEBUFF_IDLE_GRACE_SEC (defaut: 20)   attente avant de reprendre un agent immobile
  FREEBUFF_TAKEOVER_WAIT (defaut: 45)    secondes d'attente avant de prendre la main
  FREEBUFF_RATE_WAIT_SECS (defaut: 180,420,900)  pauses apres une limite de sessions
  FREEBUFF_ADMISSION_GIVEUP_SEC (defaut: 900)    abandon si l'admission echoue encore
  FREEBUFF_ADMISSION_START_SEC (defaut: 150)     demarrage de session bloque
  FREEBUFF_SNAPSHOT_SEC (defaut: 30)     FREEBUFF_ACTIVITY_SEC (defaut: 60)

Codes de sortie : 0 = DONE, 1 = echec (FAILED ou livrable refuse), 42 = quota Freebuff epuise,
43 = timeout agent.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..common.summary import redact_secrets
from .base import (
    EXIT_FAILED,
    EXIT_TIMEOUT,
    AgentError,
    AgentTimeoutError,
    QuotaExhaustedError,
)

PATTERNS_PATH = Path(__file__).with_name("freebuff_patterns.json")


def load_patterns(path: Path | None = None) -> dict:
    """Charge les regex/libelles d'interface Freebuff (externalises dans freebuff_patterns.json)."""
    return json.loads((path or PATTERNS_PATH).read_text(encoding="utf-8"))


PATTERNS = load_patterns()
EFFORT_LABELS = list(PATTERNS["effort_labels"])
# Ordre de repli quand le niveau demande n'existe pas dans l'echelle du modele courant.
EFFORT_FALLBACK = list(PATTERNS["effort_fallback"])
DEFAULT_EFFORT = str(PATTERNS["default_effort"])
ROW_RE = re.compile(str(PATTERNS["effort_row_re"]))
EFFORT_FOOTER_RES = {e: re.compile(r"•\s*" + re.escape(e) + r"\b", re.IGNORECASE) for e in EFFORT_LABELS}
# Modele attendu (regex sur le pied de page et les cartes /model) : DeepSeek V4.1 Flash, jamais la
# variante "Efficient". Le modele actif est verifie au demarrage, a chaque reprise et apres l'envoi.
DEFAULT_MODEL_PREFER = str(PATTERNS["model_prefer"])
# Quota Freebuff epuise : le panneau d'accueil affiche "0:00/4:00 hours remaining" (ou 00:00).
# Regex stricte : 0:09 (9 minutes restantes) n'est PAS un quota epuise (B15).
QUOTA_RE = re.compile(str(PATTERNS["quota_re"]), re.IGNORECASE)
QUOTA_MSG = (
    "quota Freebuff epuise (0:00 d'heures restantes pour cette IP ; 4 h/jour sur les runners VPN) : "
    "relance le workflow quand le quota est revenu (reset quotidien)"
)

# Libelles d'interface du CLI Freebuff (verifies dans le bundle 0.2.39) : barre de statut,
# zone de saisie et panneau de questions.
BUSY_RE = re.compile(str(PATTERNS["busy_re"]))
IDLE_SESSION_RE = re.compile(str(PATTERNS["idle_session_re"]))
IDLE_WELCOME_RE = re.compile(str(PATTERNS["idle_welcome_re"]))
ASK_USER_MARK = str(PATTERNS["ask_user_mark"])
ADMISSION_RE = re.compile(str(PATTERNS["admission_re"]))
ADMISSION_LABELS = tuple(PATTERNS["admission_labels"])
BOOT_READY = tuple(PATTERNS["boot_ready"])
BOOT_LOGIN = tuple(PATTERNS["boot_login"])
AD_BANNERS = tuple(PATTERNS["ad_banners"])
INPUT_EMPTY = tuple(PATTERNS["input_empty"])


def is_ad_banner(line: str) -> bool:
    """Vrai si la ligne vient d'une banniere publicitaire du CLI (a filtrer des captures)."""
    low = (line or "").lower()
    return any(marker.lower() in low for marker in AD_BANNERS)


class TUI:
    def __init__(self, session: str):
        self.session = session

    def _tmux(self, *args: str, check: bool = True, data: bytes | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["tmux", *args], check=check, input=data, capture_output=True)

    def _tmux_text(self, *args: str) -> str:
        p = self._tmux(*args, check=False)
        if p.returncode != 0:
            return ""
        out = p.stdout
        if isinstance(out, bytes):
            return out.decode("utf-8", errors="replace")
        return out or ""

    def alive(self) -> bool:
        return self._tmux("has-session", "-t", self.session, check=False).returncode == 0

    def capture(self) -> str:
        return self._tmux_text("capture-pane", "-t", self.session, "-p", "-J")

    def keys(self, *keys: str) -> None:
        self._tmux("send-keys", "-t", self.session, *keys, check=False)

    def paste(self, text: str, buf: str = "fb-buf") -> None:
        text = text.rstrip("\n")
        # load-buffer lit sur stdin : fiable pour les textes longs, les tirets et les accents
        self._tmux("load-buffer", "-b", buf, "-", data=text.encode("utf-8"))
        self._tmux("paste-buffer", "-p", "-d", "-b", buf, "-t", self.session)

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
            self._tmux("send-keys", "-t", self.session, "-l", "--", text[i : i + chunk], check=False)
            time.sleep(delay)


def _env_secrets() -> tuple[str, ...]:
    found: list[str] = []
    for name in (
        "FREEBUFF_AUTH_TOKEN",
        "OPENCODE_API_KEY",
        "OPENROUTER_API_KEY",
        "YOUTUBE_CLIENT_SECRET",
        "YOUTUBE_REFRESH_TOKEN",
    ):
        val = os.environ.get(name, "").strip()
        if val:
            found.append(val)
    raw = os.environ.get("FREEBUFF_CREDENTIALS_JSON", "").strip()
    if raw:
        try:
            data = json.loads(raw)
            profile = data.get("default", data) if isinstance(data, dict) else {}
            token = profile.get("authToken") if isinstance(profile, dict) else None
            if isinstance(token, str) and token:
                found.append(token)
        except Exception:  # noqa: BLE001
            pass
    return tuple(found)


class Log:
    def __init__(self, path: Path, verbose: bool = True):
        self.path = path
        self.verbose = verbose
        self._secrets = _env_secrets()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(path, "a", encoding="utf-8", newline="\n")

    def _redact(self, text: str) -> str:
        return redact_secrets(text, self._secrets)

    def __call__(self, msg: str) -> None:
        msg = self._redact(str(msg))
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        if self.verbose:
            print(f"[freebuff {stamp}] {msg}", flush=True)
        try:
            self.fh.write(f"[{stamp}] {msg}\n")
            self.fh.flush()
        except Exception:
            pass

    def snapshot(self, title: str, pane: str) -> None:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        safe_pane = self._redact(pane)
        safe_title = self._redact(title)
        self.fh.write(f"\n===== {stamp} — {safe_title} =====\n{safe_pane}\n")
        self.fh.flush()

    def close(self) -> None:
        try:
            self.fh.close()
        except Exception:
            pass


def quota_exhausted(pane: str) -> bool:
    """Vrai quand le panneau Freebuff affiche 0:00 d'heures restantes (quota du jour epuise)."""
    return bool(QUOTA_RE.search(pane))


def wait_boot(tui: TUI, log: Log, timeout: int = 240) -> str:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        if not tui.alive():
            raise RuntimeError("la session tmux s'est terminee pendant le demarrage")
        pane = tui.capture()
        last = pane
        if any(s in pane for s in BOOT_LOGIN):
            log.snapshot("login demande", pane)
            raise RuntimeError(
                "Freebuff n'est pas connecte (ecran de login). Verifie le secret FREEBUFF_CREDENTIALS_JSON."
            )
        if any(s in pane for s in BOOT_READY):
            log.snapshot("boot ok", pane)
            if quota_exhausted(pane):
                log(f"ECHEC : {QUOTA_MSG}")
                raise QuotaExhaustedError(QUOTA_MSG)
            return pane
        time.sleep(1.5)
    log.snapshot("boot timeout", last)
    raise RuntimeError(f"Freebuff n'a pas atteint l'ecran de chat en {timeout}s")


def _box_text(line: str) -> str:
    """Texte d'une ligne encadree par le CLI ('│ ... │' -> '...')."""
    return line.strip().strip("│┃║").strip()


def footer_line(pane: str) -> str:
    """Pied de page du chat seulement : '<Modele> • <effort> · <cwd> · /model to change · Chat: ...'.

    Les cartes du selecteur de modeles ('GPT-6 Luna • High ...', 'Beam 1.0 · ...') n'ont jamais
    '/model to change' : elles sont ignorees. (Run 14 : l'ancien footer_line() prenait une carte
    du selecteur pour le pied de page et annoncait un raisonnement Max qui n'existait pas.)
    """
    for line in pane.splitlines():
        s = _box_text(line)
        if not s or s.startswith(("›", ">", "▍")):
            continue
        if "/model to change" in s and "Chat:" in s:
            return s
    return ""


def chat_footer(pane: str) -> dict:
    """{'raw', 'model', 'effort', 'head'} du pied de page du chat (champs vides si absent)."""
    raw = footer_line(pane)
    if not raw:
        return {"raw": "", "model": "", "effort": "", "head": ""}
    head = raw.split(" · /model to change")[0]
    first = head.split(" · ")[0].strip()
    if " • " in first:
        model, effort = first.split(" • ", 1)
    else:
        model, effort = first, ""
    model, effort = model.strip(), effort.strip()
    return {"raw": raw, "model": model, "effort": effort, "head": model + (f" • {effort}" if effort else "")}


def model_match(text: str, prefer: str) -> bool:
    """Vrai si `text` (modele + effort) correspond a la regex `prefer`."""
    if not text or not prefer:
        return False
    try:
        rx = re.compile(prefer, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(prefer), re.IGNORECASE)
    return bool(rx.search(text))


RESUME_NEW_CHAT_MARK = "Chat: New chat"
RESUME_READY_TIMEOUT_S = 15.0
RESUME_SETTLE_S = 3.0
_FAST_SUFFIX_RE = re.compile(r"\s+Fast\s*$", re.IGNORECASE)
_DATE_SUFFIX_RE = re.compile(r"\s+\d{1,2}/\d{1,2}\s*$")


_FLASH_FAMILY = "deepseek v4.1 flash"
_FLASH_FAMILY_RE = re.compile(r"^deepseek v4\.1 flash(?:\s|$)", re.IGNORECASE)


def canonical_model(name: str) -> str:
    """Nom canonique d'un modele, sans suffixe de variante 'Fast' ni suffixe de date 'MM/DD'.

    Les suffixes 'Fast' et '10/17' ne sont retires que pour la famille 'DeepSeek V4.1 Flash' hors
    'Efficient' (Flash Fast et Flash 10/17 designent le meme modele pendant la restauration).
    """
    s = (name or "").strip()
    low = s.casefold()
    if "efficient" in low or not _FLASH_FAMILY_RE.match(low):
        return _FAST_SUFFIX_RE.sub("", s).strip()
    while True:
        t = _DATE_SUFFIX_RE.sub("", _FAST_SUFFIX_RE.sub("", s).strip()).strip()
        if t == s:
            return s
        s = t


def same_model(a: str, b: str) -> bool:
    """Vrai si deux libelles designent le meme modele.

    L'equivalence 'Flash' <-> 'Flash Fast' et les suffixes de date ('Flash 10/17') ne sont toleres
    que pour la famille 'DeepSeek V4.1 Flash' hors 'Efficient' (jamais pour 'Efficient', ni pour un
    autre modele suffixe 'Fast' ou date).
    """
    ra, rb = (a or "").strip(), (b or "").strip()
    if not ra or not rb:
        return False
    la, lb = ra.casefold(), rb.casefold()
    if la == lb:
        return True
    if "efficient" in la or "efficient" in lb:
        return False
    ca, cb = canonical_model(ra).casefold(), canonical_model(rb).casefold()
    return ca == _FLASH_FAMILY and cb == _FLASH_FAMILY


def wait_resume_ready(
    tui: TUI,
    log: Log,
    timeout: float = RESUME_READY_TIMEOUT_S,
    settle: float = RESUME_SETTLE_S,
    interval: float = 0.5,
) -> str:
    """Apres `freebuff --continue`, attend la fin de restauration avant de lire le modele actif.

    Pendant la restauration d'une conversation existante, le pied de page passe par l'onglet
    transitoire `Chat: New chat (...)` avec le modele/effort par defaut (`DeepSeek V4.1 Flash -> High`)
    avant d'afficher le vrai chat (`Chat: <titre> (...)`) et le modele courant de la session
    (`DeepSeek V4.1 Flash Fast -> Max`). Lire le modele pendant cet etat transitoire fait croire a
    un changement de modele au reglage du raisonnement. On attend donc que le pied de page quitte
    `Chat: New chat` ; s'il y reste apres `timeout` (session sans titre), on attend encore `settle`
    secondes qu'il se stabilise avant de poursuivre.
    """
    deadline = time.time() + max(0.0, timeout)
    pane = tui.capture()
    while time.time() < deadline:
        raw = footer_line(pane)
        if raw and RESUME_NEW_CHAT_MARK not in raw:
            log(f"reprise : pied de page restaure ({raw})")
            return pane
        time.sleep(interval)
        pane = tui.capture()
    raw = footer_line(pane)
    if raw and RESUME_NEW_CHAT_MARK not in raw:
        log(f"reprise : pied de page restaure ({raw})")
        return pane
    log(f"reprise : pied de page encore sur 'New chat' apres {timeout:g}s, stabilisation ({settle:g}s)")
    end = time.time() + max(0.0, settle)
    while time.time() < end:
        time.sleep(interval)
        pane = tui.capture()
        raw = footer_line(pane)
        if raw and RESUME_NEW_CHAT_MARK not in raw:
            log(f"reprise : pied de page restaure ({raw})")
            return pane
    log(f"reprise : pied de page stabilise : {raw or '(introuvable)'}")
    return pane


def verify_model(tui: TUI, log: Log, prefer_model: str, require_model: bool, when: str) -> dict:
    """Verifie le modele actif dans le pied de page, le journalise, et echoue si ce n'est pas le bon."""
    foot = chat_footer(tui.capture())
    log(f"modele actif ({when}) : {foot['raw'] or '(pied de page introuvable)'}")
    if not prefer_model:
        return foot
    if foot["model"] and model_match(foot["head"], prefer_model):
        return foot
    if require_model:
        raise RuntimeError(
            f"modele Freebuff non conforme ({when}) : attendu '{prefer_model}', pied de page = "
            f"'{foot['raw'] or '(vide)'}'. Le CLI a garde son modele par defaut (souvent un modele "
            "gratuit sans lecture d'images) : relance quand DeepSeek V4.1 Flash est disponible, "
            "ou definis FREEBUFF_MODEL_PREFER / FREEBUFF_REQUIRE_MODEL=0."
        )
    return foot


def is_model_picker(pane: str) -> bool:
    """Vrai quand le selecteur de modeles (/model, ou /reasoning detourne) est affiche."""
    if "choose model" in pane:
        return True
    return (
        "Enter select" in pane
        and "Esc cancel" in pane
        and ("Paid plan" in pane or "· Free" in pane or "STANDARD" in pane)
    )


def picker_cards(pane: str) -> list[tuple[str, bool]]:
    """Cartes (titre, selectionnee) du selecteur de modeles."""
    cards: list[tuple[str, bool]] = []
    for line in pane.splitlines():
        raw = line.strip()
        if not raw.startswith(("│", "┃", "║")):
            continue
        t = _box_text(raw)
        if not t or set(t) <= BOX_FRAME:
            continue
        sel = t.startswith(("›", ">"))
        title = t.lstrip("›> ").strip()
        if title in ("Paid plan", "Free") or title.startswith(
            ("May use data", "STANDARD", "PREMIUM", "↑↓", "Enter select", "Esc cancel")
        ):
            continue
        if " • " in title or " · " in title:
            cards.append((title, sel))
    return cards


def picker_selected(pane: str) -> str:
    for title, sel in picker_cards(pane):
        if sel:
            return title
    return ""


def reasoning_rows(pane: str):
    """Retourne (labels, selection) du sous-menu /reasoning, ou None s'il n'est pas ouvert."""
    lines = pane.splitlines()
    header = next((i for i, line in enumerate(lines) if "• Reasoning" in _box_text(line)), None)
    if header is None:
        return None
    rows: list[tuple[str, bool]] = []
    for line in lines[header + 1 :]:
        s = _box_text(line)
        if "choose model" in s or s in ("Paid plan", "Free"):
            return None  # c'est le selecteur de modeles, pas l'echelle de raisonnement
        if not s or set(s) <= set("─═ "):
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
        if is_model_picker(pane):  # /reasoning a ouvert le choix de modele : on ne valide rien
            tui.keys("Escape")
            time.sleep(0.6)
            log("le choix du raisonnement a ouvert la liste des modeles : Echap, rien de change")
            return "", False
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


def open_model_picker(tui: TUI, log: Log, timeout: float = 25.0) -> str:
    """Ouvre /model ; retourne le pane du selecteur ou ''."""
    tui.keys("Escape")
    time.sleep(0.3)
    tui.keys("C-u")
    time.sleep(0.2)
    tui.send_line("/model")
    deadline = time.time() + timeout
    while time.time() < deadline:
        pane = tui.capture()
        if is_model_picker(pane):
            return pane
        time.sleep(0.5)
    return ""


def choose_card(tui: TUI, log: Log, matches, max_steps: int = 30) -> str:
    """Parcourt le selecteur ouvert et valide (Entree) la 1re carte qui `matches(titre)`.

    Ne valide JAMAIS une autre carte : si aucune ne correspond, Echap et retourne ''. (Run 14 :
    l'ancien select_reasoning() pressait Entree sur une carte au hasard, le curseur etant tombe sur
    'Beam 1.0' au lieu du modele attendu.) La liste est parcourue vers le bas puis vers le haut
    (le defilement ne boucle pas toujours).
    """

    def current() -> str:
        pane = tui.capture()
        if not is_model_picker(pane):
            return ""
        return picker_selected(pane)

    def accept(title: str) -> str:
        tui.keys("Enter")
        time.sleep(1.5)
        log(f"carte choisie : {title[:90]}")
        return title

    for key in ("Down", "Up"):
        seen: set[str] = set()
        for _ in range(max_steps):
            title = current()
            if not title:
                break
            if matches(title):
                return accept(title)
            if title in seen:
                break
            seen.add(title)
            tui.keys(key)
            time.sleep(0.3)
    tui.keys("Escape")
    time.sleep(0.6)
    return ""


def pick_model(tui: TUI, log: Log, prefer: str, effort: str = "") -> str:
    """Selectionne dans /model une carte qui correspond a `prefer` (et a `effort` si fourni)."""

    def matches(title: str) -> bool:
        if not model_match(title, prefer):
            return False
        if effort and not re.search(r"•\s*" + re.escape(effort) + r"\b", title, re.IGNORECASE):
            return False
        return True

    if not open_model_picker(tui, log):
        log("pickeur /model non detecte")
        tui.keys("Escape")
        time.sleep(0.4)
        return ""
    chosen = choose_card(tui, log, matches)
    if chosen:
        log(f"modele selectionne : {chosen[:90]}")
    else:
        log(
            f"aucune carte /model ne correspond a '{prefer}'"
            + (f" + '{effort}'" if effort else "")
            + " : modele inchange"
        )
    return chosen


def force_effort(
    tui: TUI, log: Log, require: bool, prefer_model: str, target: str = DEFAULT_EFFORT, require_model: bool = False
) -> None:
    """Impose le modele prefere (si besoin) puis le niveau de raisonnement vise.

    - Le modele n'est change que si le pied de page du chat ne correspond deja pas a `prefer_model`.
    - /reasoning ouvre parfois le selecteur de modeles : on ne valide alors une carte que si elle
      porte a la fois le modele prefere et le niveau vise ; sinon Echap (modele inchange).
    """
    foot = verify_model(tui, log, prefer_model, False, "avant reglage")
    if prefer_model and not (foot["model"] and model_match(foot["head"], prefer_model)):
        pick_model(tui, log, prefer_model)
        time.sleep(0.5)
    foot = verify_model(tui, log, prefer_model, require_model, "avant reglage")
    if foot["effort"] and re.search(r"\b" + re.escape(target) + r"\b", foot["effort"], re.IGNORECASE):
        log(f"raisonnement deja au niveau {foot['effort']}")
        return

    before_model = foot["model"]
    if is_model_picker(tui.capture()):
        tui.keys("Escape")
        time.sleep(0.5)
    tui.keys("C-u")
    time.sleep(0.2)
    tui.send_line("/reasoning")
    state = "unknown"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        pane = tui.capture()
        if is_model_picker(pane):
            state = "cards"
            break
        if reasoning_rows(pane) is not None:
            state = "picker"
            break
        if "does not offer adjustable reasoning" in pane:
            state = "fixed"
            break
        time.sleep(0.4)

    if state == "picker":
        label, exact = select_reasoning(tui, log, target)
        if label:
            rx = EFFORT_FOOTER_RES.get(label) or re.compile(r"•\s*" + re.escape(label) + r"\b", re.IGNORECASE)
            shown = _wait_for(tui, lambda p: bool(rx.search(footer_line(p))), timeout=4.0, interval=0.5)
            foot = chat_footer(tui.capture())
            log(f"pied de page : {foot['raw'] or '(introuvable)'}")
            if before_model and foot["model"]:
                if not same_model(before_model, foot["model"]):
                    raise RuntimeError(
                        f"le choix du raisonnement a change le modele ({before_model} -> {foot['model']}) — arret"
                    )
                if before_model.strip() != foot["model"].strip():
                    log(
                        f"libelle de modele mis a jour pour le meme modele : "
                        f"{before_model} -> {foot['model']} (meme modele canonique)"
                    )
            if shown:
                suffix = "" if exact else f" ('{target}' indisponible pour ce modele)"
                log(f"raisonnement force : {label}{suffix}")
                return
            log(f"{label} selectionne mais le pied de page ne l'affiche pas encore")
        state = "unknown"

    elif state == "cards":
        chosen = ""
        if prefer_model:

            def matches(title: str) -> bool:
                return (
                    model_match(title, prefer_model)
                    and re.search(r"•\s*" + re.escape(target) + r"\b", title, re.IGNORECASE) is not None
                )

            chosen = choose_card(tui, log, matches)
        else:
            tui.keys("Escape")
            time.sleep(0.6)
        foot = chat_footer(tui.capture())
        if chosen:
            log(f"pied de page : {foot['raw'] or '(introuvable)'}")
            if foot["effort"] and re.search(r"\b" + re.escape(target) + r"\b", foot["effort"], re.IGNORECASE):
                log(f"raisonnement force : {target} (carte '{chosen[:70]}')")
                verify_model(tui, log, prefer_model, require_model, "apres raisonnement")
                return
        log(
            "pas de reglage de raisonnement confirme (/reasoning ouvre le choix de modele) : modele conserve, "
            f"pied de page = {foot['raw'] or '(vide)'}"
        )
        state = "fixed"

    if state == "fixed":
        foot = chat_footer(tui.capture())
        log(f"raisonnement {target} non confirme (pied de page : {foot['raw'] or '(vide)'})")
        if require:
            raise RuntimeError(
                f"FREEBUFF_REQUIRE_EFFORT=1 mais le raisonnement '{target}' n'a pas ete confirme. "
                "Definis FREEBUFF_MODEL_PREFER pour un modele a echelle de raisonnement."
            )
        verify_model(tui, log, prefer_model, require_model, "apres raisonnement")
        return

    log.snapshot("raisonnement incertain", tui.capture())
    if require:
        raise RuntimeError(f"impossible de confirmer le raisonnement {target} (pied de page sans '{target}').")
    log(f"ATTENTION : raisonnement {target} non confirme, on continue (FREEBUFF_REQUIRE_EFFORT=0).")
    verify_model(tui, log, prefer_model, require_model, "apres raisonnement")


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
    return any(s in pane for s in INPUT_EMPTY)


def pane_asks_user(pane: str) -> bool:
    return ASK_USER_MARK in pane


BOX_TOP = ("╭", "┌", "╔", "┏")
BOX_FRAME = set("─╭╮╰╯┌┐└┘╔╗╚╝║┃│ ")


def pane_admission(pane: str) -> str:
    for label in ADMISSION_LABELS:
        if label in pane:
            return label
    return ""


def _clean_box_line(line: str) -> str:
    return " ".join(line.strip().strip("│║┃").split())


def admission_box(pane: str) -> dict:
    """Boite d'admission affichee dans le terminal : {label, text, starting}.

    label = action affichee ("Enter: ...") ou "" ; text = message de la boite (journalise) ;
    starting = True quand la boite affiche seulement "Starting your model session...".
    """
    lines = pane.splitlines()
    label, idx = "", -1
    for i, line in enumerate(lines):
        lab = pane_admission(line)
        if lab:
            label, idx = lab, i
            break
    if idx < 0:
        for line in reversed(lines):
            if "Starting your model session" in line or "Your message is saved" in line:
                return {"label": "", "text": _clean_box_line(line), "starting": True}
        return {"label": "", "text": "", "starting": False}
    top = max(0, idx - 14)
    for j in range(idx - 1, max(-1, idx - 15), -1):
        if lines[j].strip().startswith(BOX_TOP):
            top = j + 1
            break
    parts: list[str] = []
    for line in lines[top:idx]:
        s = _clean_box_line(line)
        if not s or set(s) <= BOX_FRAME:
            continue
        if s.startswith(("←", "▍", "›", ">")) or "for history" in s or "/model to change" in s:
            continue
        parts.append(s)
    text = " ".join(parts).strip()
    if len(text) > 600:
        text = text[:597] + "..."
    return {"label": label, "text": text, "starting": False}


def pane_activity(pane: str) -> str:
    """Derniere action lisible de l'agent (titre d'outil + debut de phrase) pour le journal."""
    lines = [line.rstrip() for line in pane.splitlines()]
    junk_keys = (
        "← for history",
        "/model to change",
        "for help",
        "Add to the current task",
        "Enter a coding task",
        "working...",
        "Ctrl-C to cancel",
        "Esc to interrupt",
        "thinking ...",
        "Starting your model session",
        "Esc: back to draft",
        "Enter: ",
    )

    def junk(s: str) -> bool:
        t = s.strip()
        if not t or t[0] in "╭╰│╮╯─┌└┐┘▍✓✗✕═":
            return True
        if is_ad_banner(t):
            return True
        if set(t) <= set("─═ "):
            return True
        return any(k in t for k in junk_keys)

    header = ""
    for line in reversed(lines):
        t = line.strip()
        if t.startswith("• "):
            header = t
            break
    content = ""
    for line in reversed(lines):
        t = line.strip()
        if junk(t) or t.startswith("• "):
            continue
        content = t
        break
    msg = " ".join(" | ".join(x for x in (header, content) if x).split())
    return msg[:240]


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
        f"Validation finale obligatoire : `gds qc --run-dir {rel_run}` doit afficher PASS. "
        f"Derniere action obligatoire : creer {rel_run}/DONE (ou {rel_run}/FAILED avec la raison "
        f"si c'est impossible). Commence maintenant."
    )


def build_nudge(run_dir: Path, task: Path, repo: Path) -> str:
    rel_run, rel_task = _rel(run_dir, repo), _rel(task, repo)
    return (
        f"La mission n'est pas terminee : le fichier {rel_run}/DONE n'existe pas encore et tu ne dois pas t'arreter. "
        f"Reprends le travail deja fait dans {rel_run}/ et poursuis la mission de {rel_task} jusqu'au bout. "
        f"Verifie que les livrables sont dans {rel_run}/deliverable/ et que `gds qc --run-dir {rel_run}` affiche PASS, "
        f"puis cree {rel_run}/DONE (ou {rel_run}/FAILED avec la raison si c'est impossible). Ne pose aucune question."
    )


def build_resume(run_dir: Path, task: Path, repo: Path, n: int) -> str:
    rel_run, rel_task = _rel(run_dir, repo), _rel(task, repo)
    return (
        f"Reprise de session ({n}) : tu continues la mission du run {run_dir.name} deja commencee (conversation restauree). "
        f"Ne recommence pas de zero : appuie-toi sur ce qui existe deja dans {rel_run}/ (JOURNAL.md, deliverable/film/, "
        f"images cles, sorties deja rendues) et poursuis {rel_task} jusqu'au bout. Si un rendu video.mjs detache "
        f"tourne encore (logs/video.log avance), ne le relance pas : attends-le. En suivant la boucle de revue visuelle "
        f"(images cles regardees, REVIEW.md, passes 1 et 2) puis la revue de la video rendue (passe 3 : "
        f"python3 -m grain_de_sable.qc.review_sheets, planches contact horodatees regardees, corrections, re-rendu ; "
        f"passe 4, 5... jusqu'a une passe sans defaut) et le budget de rendu. "
        f"Verifie que {rel_run}/deliverable/ est complet et que `gds qc --run-dir {rel_run}` affiche PASS, "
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
    courte. Sur le runner CI reel (freebuff@0.2.39), le collage tmux echoue en essai 1 et la
    frappe directe (send-keys -l) reussit en essai 2 : on tente donc la frappe directe en
    essai 1, puis le collage en essai 2. Si le texte n'apparait pas dans la saisie, l'essai
    suivant utilise l'autre methode. Apres Entree, on attend un signe de demarrage (barre de
    statut occupee, question, admission) ou une saisie videe pour ne pas attendre DONE dans le vide.
    """
    marker = prompt_marker(prompt)
    for attempt in range(1, 5):
        pane_now = tui.capture()
        if quota_exhausted(pane_now):
            log.snapshot("quota epuise", pane_now)
            raise QuotaExhaustedError(QUOTA_MSG)
        tui.keys("C-u")
        time.sleep(0.3)
        if attempt % 2 == 1:
            tui.type_literal(prompt)
            mode = "frappe"
        else:
            tui.paste(prompt)
            mode = "collage"

        def in_input(p: str) -> bool:
            return pane_contains(p, marker) and not pane_input_empty(p)

        if not _wait_for(tui, in_input, timeout=8.0):
            log(f"soumission essai {attempt} ({mode}) : le texte n'apparait pas dans la saisie")
            pane_now = tui.capture()
            if quota_exhausted(pane_now):
                log.snapshot("quota epuise", pane_now)
                raise QuotaExhaustedError(QUOTA_MSG)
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
    ap.add_argument("--timeout", type=int, default=int(os.environ.get("AGENT_TIMEOUT_SEC", "18000")))
    ap.add_argument(
        "--full-prompt",
        action="store_true",
        help="coller tout le contenu de TASK.md au lieu de la consigne courte (deconseille)",
    )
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

    def env_float(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name, "") or default)
        except ValueError:
            return default

    def env_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, "") or default)
        except ValueError:
            return default

    session = args.session or os.environ.get("FREEBUFF_SESSION") or f"fb-{run_dir.name}"
    log = Log(run_dir / "logs" / "freebuff-transcript.log")
    tui = TUI(session)
    started = time.time()
    deadline = started + args.timeout

    extra_args = shlex.split(os.environ.get("FREEBUFF_EXTRA_ARGS", ""))
    require_effort = os.environ.get("FREEBUFF_REQUIRE_EFFORT", os.environ.get("FREEBUFF_REQUIRE_HIGH", "0")) == "1"
    effort = os.environ.get("FREEBUFF_EFFORT", DEFAULT_EFFORT).strip() or DEFAULT_EFFORT
    prefer_model = os.environ.get("FREEBUFF_MODEL_PREFER", "").strip() or DEFAULT_MODEL_PREFER
    require_model = os.environ.get("FREEBUFF_REQUIRE_MODEL", "1").strip() != "0"
    use_continue = os.environ.get("FREEBUFF_CONTINUE", "1") != "0"
    max_resumes = env_int("FREEBUFF_MAX_RESUMES", 12)
    takeover_wait = env_float("FREEBUFF_TAKEOVER_WAIT", 45.0)
    admit_giveup = env_float("FREEBUFF_ADMISSION_GIVEUP_SEC", 900.0)
    admit_start_timeout = env_float("FREEBUFF_ADMISSION_START_SEC", 150.0)
    snap_sec = env_float("FREEBUFF_SNAPSHOT_SEC", 30.0)
    act_sec = env_float("FREEBUFF_ACTIVITY_SEC", 60.0)
    idle_grace = env_float("FREEBUFF_IDLE_GRACE_SEC", 20.0)
    unknown_esc_sec = env_float("FREEBUFF_UNKNOWN_ESC_SEC", 75.0)
    unknown_resume_sec = env_float("FREEBUFF_UNKNOWN_RESUME_SEC", 120.0)
    try:
        rate_waits = [
            float(x) for x in os.environ.get("FREEBUFF_RATE_WAIT_SECS", "180,420,900").split(",") if x.strip()
        ]
    except ValueError:
        rate_waits = [180.0, 420.0, 900.0]
    if not rate_waits:
        rate_waits = [180.0, 420.0, 900.0]

    def launch_and_boot(do_continue: bool) -> str:
        if tui.alive():
            tui._tmux("kill-session", "-t", session, check=False)
        parts = [
            shlex.quote(freebuff_bin),
            "--cwd",
            shlex.quote(str(repo)),
            "--trust-agents",
            *map(shlex.quote, extra_args),
        ]
        if do_continue:
            parts.append("--continue")
        inner = " ".join(parts)
        cmd = f"cd {shlex.quote(str(repo))} && exec {inner}"
        log(f"demarrage tmux (session {session}) : {inner}")
        tui._tmux("new-session", "-d", "-s", session, "-x", "220", "-y", "50", cmd, check=True)
        wait_boot(tui, log)
        log("CLI Freebuff pret.")
        return inner

    def graceful_exit(end_session: bool) -> None:
        try:
            if not tui.alive():
                return
            if end_session:
                tui.send_line("/end-session")
                time.sleep(4.0)
            if not tui.alive():
                return
            tui.keys("C-u")
            time.sleep(0.2)
            tui.paste("/exit")
            time.sleep(0.3)
            if tui.alive():
                tui.keys("Enter")
                time.sleep(3.0)
        except Exception:
            pass

    full = args.full_prompt or os.environ.get("FREEBUFF_FULL_PROMPT", "0") == "1"
    kickoff = task.read_text(encoding="utf-8") if full else build_kickoff(run_dir, task, repo)

    ok = False
    try:
        launch_and_boot(False)
        force_effort(
            tui, log, require=require_effort, prefer_model=prefer_model, target=effort, require_model=require_model
        )
        log(
            f"envoi de la consigne ({len(kickoff)} caracteres, "
            f"{'brief complet' if full else 'consigne courte vers TASK.md'}) ..."
        )
        submit_prompt(tui, log, kickoff)
        verify_model(tui, log, prefer_model, require_model, "apres envoi")
        last_sent_text = kickoff

        done_path = run_dir / "DONE"
        failed_path = run_dir / "FAILED"
        last_snap = time.time()
        last_act = time.time()
        idle_since: float | None = None
        unknown_since: float | None = None
        unknown_esc_done = False
        adm_active = False
        adm_label = ""
        adm_text = ""
        adm_since = 0.0
        adm_next = 0.0
        adm_tries = 0
        adm_giveup_at = 0.0
        adm_rate_cycle = 0
        adm_starting_since = 0.0
        pending_resend_at = 0.0
        pending_text = ""
        resumes = 0
        last_vid = ""
        last_vid_at = 0.0
        last_vid_change = 0.0

        def reset_ui_state() -> None:
            nonlocal last_snap, last_act, idle_since, unknown_since, unknown_esc_done, adm_active
            nonlocal adm_label, adm_text, adm_since, adm_next, adm_tries, adm_giveup_at
            nonlocal last_vid, last_vid_at, last_vid_change
            last_snap = time.time()
            last_act = time.time()
            last_vid = ""
            last_vid_at = 0.0
            last_vid_change = 0.0
            idle_since = None
            unknown_since = None
            unknown_esc_done = False
            adm_active = False
            adm_label = ""
            adm_text = ""
            adm_since = 0.0
            adm_next = 0.0
            adm_tries = 0
            adm_giveup_at = 0.0

        def resume_session(why: str) -> None:
            """Quitte le CLI et le relance avec --continue pour repartir du travail deja fait."""
            nonlocal resumes, adm_starting_since, pending_resend_at, pending_text, last_sent_text
            resumes += 1
            if resumes > max_resumes:
                raise RuntimeError(f"{why} : plus de reprises disponibles ({max_resumes})")
            log(f"{why} : reprise {resumes}/{max_resumes} de la session avec --continue ...")
            try:
                log.snapshot("reprise de la session", tui.capture() if tui.alive() else "")
            except Exception:
                pass
            graceful_exit(end_session=False)
            if tui.alive():
                tui._tmux("kill-session", "-t", session, check=False)
                time.sleep(1.5)
            do_continue = use_continue
            try:
                launch_and_boot(do_continue)
            except Exception as exc:  # noqa: BLE001
                if not do_continue:
                    raise
                log(f"reprise avec --continue impossible ({exc}) — relance d'une session neuve")
                do_continue = False
                launch_and_boot(False)
            if do_continue:
                # Attendre la fin de la restauration (pied de page hors 'Chat: New chat') avant de
                # capturer le modele actif et de verifier que /reasoning ne l'a pas change.
                wait_resume_ready(tui, log)
                log("conversation precedente restauree (freebuff --continue)")
            foot = chat_footer(tui.capture())
            log(f"pied de page : {foot['raw'] or '(introuvable)'}")
            if (
                foot["model"]
                and model_match(foot["head"], prefer_model)
                and re.search(r"\b" + re.escape(effort) + r"\b", foot["effort"] or "", re.IGNORECASE)
            ):
                log(f"modele et raisonnement {effort} conserves a la reprise")
            else:
                force_effort(
                    tui,
                    log,
                    require=require_effort,
                    prefer_model=prefer_model,
                    target=effort,
                    require_model=require_model,
                )
            msg = build_resume(run_dir, task, repo, resumes)
            log(f"envoi de la consigne de reprise ({len(msg)} caracteres) ...")
            submit_prompt(tui, log, msg)
            verify_model(tui, log, prefer_model, require_model, f"apres reprise {resumes}")
            last_sent_text = msg
            adm_starting_since = 0.0
            pending_resend_at = 0.0
            pending_text = ""
            reset_ui_state()

        while time.time() < deadline:
            if done_path.exists():
                ok = True
                break
            if failed_path.exists():
                reason = failed_path.read_text(encoding="utf-8", errors="replace")[:600]
                if tui.alive():
                    log.snapshot("FAILED ecrit par l'agent", tui.capture())
                raise RuntimeError(f"l'agent a ecrit FAILED : {reason}")
            if not tui.alive():
                log("la session tmux s'est terminee avant DONE")
                resume_session("session Freebuff terminee")
                continue

            pane = tui.capture()
            now = time.time()

            if now - last_snap >= snap_sec:
                log.snapshot(f"suivi (+{int(now - started)}s)", pane)
                extra_txt = f", reprises {resumes}/{max_resumes}" if resumes else ""
                log(f"suivi : +{int(now - started)}s, {int(deadline - now)}s restantes{extra_txt}")
                last_snap = now
            if now - last_act >= act_sec:
                act = pane_activity(pane)
                if act:
                    pct = ""
                    journal_p = run_dir / "JOURNAL.md"
                    if journal_p.is_file():
                        try:
                            jlines = [
                                x.strip()
                                for x in journal_p.read_text(encoding="utf-8", errors="replace").splitlines()
                                if x.strip()
                            ]
                            if jlines:
                                pct = f" | dernier journal: {jlines[-1][:90]}"
                        except OSError:
                            pass
                    log(f"activite : {act}{pct}")
                last_act = now

            # progression du rendu complet (logs/video.log) : le journal la montre meme quand
            # l'agent attend en silence (une attente longue ne doit pas ressembler a une boucle).
            vlog = run_dir / "logs" / "video.log"
            if vlog.is_file():
                try:
                    fresh = now - vlog.stat().st_mtime <= 300
                    vline = ""
                    if fresh:
                        vlines = [
                            x.strip()
                            for x in vlog.read_text(encoding="utf-8", errors="replace").splitlines()
                            if x.strip()
                        ]
                        vline = vlines[-1][:160] if vlines else ""
                except OSError:
                    vline = ""
                if vline and vline != last_vid:
                    last_vid = vline
                    last_vid_at = now
                    last_vid_change = now
                    log(f"rendu : {vline}")
                elif vline and now - last_vid_at >= 120:
                    last_vid_at = now
                    log(f"rendu : (inchange depuis {int(now - last_vid_change)}s) {vline}")

            # ---- boite d'admission (message + action) ------------------------------
            box = admission_box(pane)
            label, text = box["label"], box["text"]
            if label:
                idle_since = None
                unknown_since = None
                unknown_esc_done = False
                adm_starting_since = 0.0
                if not adm_active or label != adm_label:
                    adm_active = True
                    adm_label = label
                    adm_text = text
                    adm_since = now
                    adm_next = now
                    adm_tries = 0
                    adm_giveup_at = now + admit_giveup
                    log(f"boite d'admission [{label}] : {text or '(texte non detecte)'}")
                    log.snapshot(f"boite d'admission ({label})", pane)
                elif text != adm_text:
                    adm_text = text
                    log(f"boite d'admission [{label}] (nouveau texte) : {text or '(texte non detecte)'}")
                    log.snapshot(f"boite d'admission ({label})", pane)
                if label == "Enter: take over":
                    if now - adm_since >= takeover_wait and now >= adm_next:
                        tui.keys("Enter")
                        log(f"admission : autre session active depuis {int(now - adm_since)}s — prise en main (Entree)")
                        adm_next = now + 8.0
                elif now >= adm_next:
                    if label == "Enter: confirm and send":
                        tui.keys("Enter")
                        log("admission : confirmation (Entree), demarrage de la session")
                        adm_next = now + 8.0
                    elif label == "Enter: retry":
                        adm_tries += 1
                        tui.keys("Enter")
                        delay = min(4.0 + 4.0 * adm_tries, 30.0)
                        adm_next = now + delay
                        log(
                            f"admission : tentative {adm_tries} (Entree), prochain essai dans {int(delay)}s si la boite reste"
                        )
                    elif label == "Enter: choose another model":
                        wait = rate_waits[min(adm_rate_cycle, len(rate_waits) - 1)]
                        adm_rate_cycle += 1
                        tui.keys("Escape")
                        log(
                            f"admission : limite atteinte, le modele reste inchange — Echap ; pause {int(wait)}s "
                            f"puis nouvel envoi (pause {adm_rate_cycle}) : {text[:200]}"
                        )
                        if now + wait >= deadline - 90:
                            raise RuntimeError(
                                f"limite de sessions Freebuff ({text[:160]}) : pas assez de temps pour attendre la reprise"
                            )
                        pending_resend_at = now + wait
                        pending_text = last_sent_text or build_nudge(run_dir, task, repo)
                        adm_active = False
                        adm_label = ""
                    else:
                        log("admission : changement de modele demande — Echap (le modele ne change pas)")
                        tui.keys("Escape")
                        adm_next = now + 20.0
                if adm_active and label in ("Enter: retry", "Enter: change model") and now >= adm_giveup_at:
                    log.snapshot("admission impossible", pane)
                    raise RuntimeError(f"admission de session impossible apres {int(admit_giveup)}s : {text[:240]}")
                time.sleep(2.0)
                continue
            adm_active = False
            adm_label = ""

            # ---- pause apres une limite de sessions, puis nouvel envoi -------------
            if pending_resend_at:
                if now >= pending_resend_at:
                    pending_resend_at = 0.0
                    log("admission : fin de la pause — nouvel envoi de la consigne")
                    submit_prompt(tui, log, pending_text or build_nudge(run_dir, task, repo))
                    last_sent_text = pending_text or last_sent_text
                    reset_ui_state()
                    continue
                time.sleep(min(5.0, max(0.5, pending_resend_at - now)))
                continue

            # ---- demarrage de session en cours (boite sans bouton) -----------------
            if box["starting"]:
                idle_since = None
                if not adm_starting_since:
                    adm_starting_since = now
                    log(f"admission : demarrage de session en cours ({text[:120]})")
                elif now - adm_starting_since > admit_start_timeout:
                    log(
                        f"admission : demarrage bloque depuis {int(now - adm_starting_since)}s — Echap puis nouvel envoi"
                    )
                    tui.keys("Escape")
                    time.sleep(1.5)
                    adm_starting_since = 0.0
                    submit_prompt(tui, log, last_sent_text or build_nudge(run_dir, task, repo))
                    reset_ui_state()
                time.sleep(2.0)
                continue
            adm_starting_since = 0.0

            if any(s in pane for s in ("Press ENTER to login", "Please open the URL", "Open this URL to log in")):
                log.snapshot("login demande", pane)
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
                unknown_since = None
                unknown_esc_done = False
            elif pane_turn_ended(pane):
                unknown_since = None
                unknown_esc_done = False
                if idle_since is None:
                    idle_since = now
                    log("l'agent semble a l'arret (fin de tour ou session expiree) : verification ...")
                elif now - idle_since >= idle_grace:
                    idle_since = None
                    resume_session("agent a l'arret sans DONE")
                    continue
            else:
                idle_since = None
                if unknown_since is None:
                    unknown_since = now
                elif not unknown_esc_done and now - unknown_since >= unknown_esc_sec:
                    unknown_esc_done = True
                    log(
                        f"ecran non reconnu depuis {int(now - unknown_since)}s (ni occupe, ni a l'arret, ni admission) : Echap"
                    )
                    log.snapshot("ecran non reconnu", pane)
                    tui.keys("Escape")
                elif unknown_esc_done and now - unknown_since >= unknown_resume_sec:
                    unknown_since = None
                    resume_session("ecran bloque (non reconnu)")
                    continue
            time.sleep(3.0)
        else:
            log.snapshot("timeout", tui.capture() if tui.alive() else "")
            raise AgentTimeoutError(f"aucun fichier DONE apres {args.timeout}s")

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
        graceful_exit(end_session=True)
        log.snapshot("sortie", tui.capture())
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, AgentError):
            code = exc.exit_code
        elif isinstance(exc, TimeoutError):
            code = EXIT_TIMEOUT
        else:
            code = EXIT_FAILED
        log(f"ECHEC (code {code}) : {exc}")
        try:
            if tui.alive():
                log.snapshot("dernier ecran (echec)", tui.capture())
        except Exception:
            pass
        print(f"FREEBUFF_CI: FAIL — {exc}", file=sys.stderr)
        return code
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
