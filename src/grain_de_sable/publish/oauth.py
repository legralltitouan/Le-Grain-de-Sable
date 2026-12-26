#!/usr/bin/env python3
"""Assistant OAuth local pour obtenir YOUTUBE_REFRESH_TOKEN (a faire une seule fois).

Prerequis (Google Cloud Console) :
  1. Creer un projet, activer "YouTube Data API v3".
  2. Ecran de consentement OAuth : type "Externe", ajouter ton compte Google en "utilisateur test".
  3. Identifiants -> Creer des identifiants -> ID client OAuth -> type "Application de bureau",
     puis telecharger le JSON.
  4. Lancer :
       python scripts/youtube_oauth.py --client-secrets chemin/vers/client_secret_xxx.json
     Une page navigateur s'ouvre, connecte-toi avec la chaine YouTube cible.
     Le script ecrit .secrets/youtube.env (gitignore) avec les 3 secrets a copier dans GitHub.

Usage CI/pipeline : variables YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..common.paths import repo_root

ROOT = repo_root()
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--client-secrets", required=True, help="client_secret_*.json telecharge depuis Google Cloud")
    ap.add_argument("--out", default=str(ROOT / ".secrets" / "youtube.env"))
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        sys.exit("Installe les dependances : pip install -r requirements.txt")
    secrets_path = Path(args.client_secrets)
    if not secrets_path.is_file():
        sys.exit(f"fichier introuvable : {secrets_path}")
    info = json.loads(secrets_path.read_text(encoding="utf-8"))
    # accepte le format {installed:{...}} ou {web:{...}}
    section = "installed" if "installed" in info else ("web" if "web" in info else None)
    if not section:
        sys.exit("client_secret JSON invalide (cle 'installed' ou 'web' attendue)")
    client_id = info[section]["client_id"]
    client_secret = info[section]["client_secret"]

    flow = InstalledAppFlow.from_client_config(info, SCOPES)
    creds = flow.run_local_server(
        port=args.port,
        access_type="offline",
        prompt="consent",
        authorization_prompt_message="Ouvre cette URL pour autoriser l'upload : {url}",
    )
    if not creds.refresh_token:
        sys.exit(
            "Aucun refresh_token recu. Reessaie en supprimant l'acces a l'app dans ton compte Google puis relance."
        )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"YOUTUBE_CLIENT_ID={client_id}\nYOUTUBE_CLIENT_SECRET={client_secret}\nYOUTUBE_REFRESH_TOKEN={creds.refresh_token}\n",
        encoding="utf-8",
    )
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    print(f"OK. Secrets ecrits dans {out} (gitignore).")
    print("Recopie ces 3 valeurs dans GitHub -> Settings -> Secrets and variables -> Actions :")
    print("  YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
