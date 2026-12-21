#!/usr/bin/env python3
"""Prepare le profil Freebuff CLI sur la machine CI (ou locale) avant de lancer l'agent.

Sources d'identifiants (par ordre de priorite) :
  1. FREEBUFF_CREDENTIALS_JSON : contenu complet de credentials.json ({"default":{...}} ou profil seul)
  2. FREEBUFF_AUTH_TOKEN       : jeton seul (+ FREEBUFF_FINGERPRINT_ID / _HASH / _USER_ID / _EMAIL optionnels)

Ecrit dans $FREEBUFF_CONFIG_DIR (defaut ~/.config/manicode) :
  - credentials.json (chmod 600)
  - settings.json (onboarding deja vu, preferences optionnelles)
N'affiche jamais le jeton.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path


def config_dir() -> Path:
    raw = os.environ.get("FREEBUFF_CONFIG_DIR", "").strip()
    return Path(raw) if raw else Path.home() / ".config" / "manicode"


def main() -> int:
    conf = config_dir()
    conf.mkdir(parents=True, exist_ok=True)
    raw = os.environ.get("FREEBUFF_CREDENTIALS_JSON", "").strip()
    token = os.environ.get("FREEBUFF_AUTH_TOKEN", "").strip()

    default = None
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            sys.exit(f"seed_freebuff: FREEBUFF_CREDENTIALS_JSON n'est pas du JSON valide : {exc}")
        default = data.get("default") if isinstance(data, dict) and "default" in data else data
        if not isinstance(default, dict):
            sys.exit("seed_freebuff: FREEBUFF_CREDENTIALS_JSON doit contenir un profil (objet 'default').")
    if not default:
        if not token:
            sys.exit(
                "seed_freebuff: aucun identifiant Freebuff fourni.\n"
                "  Ajoute le secret GitHub FREEBUFF_CREDENTIALS_JSON (recommande) ou FREEBUFF_AUTH_TOKEN.\n"
                "  En local : python scripts/export_freebuff_creds.py pour generer le JSON depuis ton compte Freebuff."
            )
        default = {
            "id": os.environ.get("FREEBUFF_USER_ID", "github-actions"),
            "name": "GitHub Actions",
            "email": os.environ.get("FREEBUFF_EMAIL", "actions@users.noreply.github.com"),
            "fingerprintId": os.environ.get("FREEBUFF_FINGERPRINT_ID", "codebuff-cli-github-actions"),
            "fingerprintHash": os.environ.get("FREEBUFF_FINGERPRINT_HASH", ""),
        }
    elif token:
        default = dict(default)

    if token:
        default["authToken"] = token
    if default.get("tokenStore") == "keychain" and not default.get("authToken"):
        print(
            "seed_freebuff: le profil fourni pointe vers le trousseau (tokenStore=keychain) sans authToken.\n"
            "  Exporte-le avec : python scripts/export_freebuff_creds.py (ajoute le jeton).",
            file=sys.stderr,
        )
        return 1
    if not default.get("authToken"):
        print("seed_freebuff: authToken absent du profil.", file=sys.stderr)
        return 1

    cred_path = conf / "credentials.json"
    cred_path.write_text(json.dumps({"default": default}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(cred_path, 0o600)
    except OSError:
        pass

    settings_path = conf / "settings.json"
    settings: dict = {}
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except Exception:
            settings = {}
    settings.setdefault("freebucksIntroSeenAt", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    settings.setdefault("hasSubmittedFirstPrompt", True)
    efforts = os.environ.get("FREEBUFF_PRESET_EFFORTS", "").strip()
    if efforts:
        # ex. FREEBUFF_PRESET_EFFORTS='{"deepseek/deepseek-v4.1-flash":"high"}'
        try:
            settings.setdefault("freebuffReasoningEfforts", {}).update(json.loads(efforts))
        except json.JSONDecodeError:
            print("seed_freebuff: FREEBUFF_PRESET_EFFORTS ignore (JSON invalide)", file=sys.stderr)
    settings_path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    keys = sorted(k for k in default.keys() if k != "authToken")
    print(f"seed_freebuff: profil ecrit dans {cred_path} (champs : authToken, {', '.join(keys)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
