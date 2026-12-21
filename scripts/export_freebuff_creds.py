#!/usr/bin/env python3
"""Exporte les identifiants Freebuff locaux vers un fichier JSON pret pour le secret GitHub
FREEBUFF_CREDENTIALS_JSON.

Usage :
  python scripts/export_freebuff_creds.py [--out .secrets/freebuff-credentials.json] [--check]

Lit ~/.config/manicode/credentials.json (ou $FREEBUFF_CONFIG_DIR). Si le jeton est dans le
trousseau du systeme (tokenStore=keychain, cas de Freebuff Desktop), tente de le lire via
Bun.secrets (Windows/macOS avec bun), security (macOS) ou secret-tool (Linux).
Le jeton n'est JAMAIS affiche. Le fichier de sortie est dans .secrets/ (gitignore).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_keychain(cred_path: Path) -> str | None:
    candidates = [str(cred_path), str(cred_path.resolve()), cred_path.as_posix()]
    # 1. Bun.secrets (Freebuff Desktop embarque bun)
    bun = os.environ.get("FREEBUFF_BUN") or shutil.which("bun")
    if bun:
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "get.mjs"
            script.write_text(
                "const names = process.argv.slice(2);\n"
                "for (const name of names) {\n"
                "  try {\n"
                "    const v = await Bun.secrets.get({ service: 'freebuff-cli', name });\n"
                "    if (v) { process.stdout.write(v); process.exit(0); }\n"
                "  } catch (e) {}\n"
                "}\n"
                "process.exit(1);\n",
                encoding="utf-8",
            )
            try:
                p = subprocess.run([bun, str(script), *candidates], capture_output=True, text=True, timeout=30)
                if p.returncode == 0 and p.stdout.strip():
                    return p.stdout.strip()
            except Exception:
                pass
    # 2. macOS
    if sys.platform == "darwin" and shutil.which("security"):
        for name in candidates:
            p = subprocess.run(["security", "find-generic-password", "-s", "freebuff-cli", "-a", name, "-w"],
                               capture_output=True, text=True)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip()
    # 3. Linux (Secret Service)
    if sys.platform.startswith("linux") and shutil.which("secret-tool"):
        for name in candidates:
            p = subprocess.run(["secret-tool", "lookup", "service", "freebuff-cli", "username", name],
                               capture_output=True, text=True)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip()
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / ".secrets" / "freebuff-credentials.json"))
    ap.add_argument("--check", action="store_true", help="verifie seulement que le jeton est lisible")
    args = ap.parse_args()

    conf = Path(os.environ["FREEBUFF_CONFIG_DIR"]) if os.environ.get("FREEBUFF_CONFIG_DIR") else Path.home() / ".config" / "manicode"
    cred_path = conf / "credentials.json"
    if not cred_path.is_file():
        sys.exit(f"credentials.json introuvable : {cred_path}\n  Connecte-toi d'abord dans Freebuff Desktop ou avec `freebuff login`.")
    data = json.loads(cred_path.read_text(encoding="utf-8"))
    profile = data.get("default") or data
    token = profile.get("authToken") or ""
    source = "credentials.json"
    if not token:
        token = read_keychain(cred_path) or ""
        source = "trousseau systeme"
    if not token:
        sys.exit(
            "Impossible de lire le jeton Freebuff automatiquement.\n"
            "  Option 1 : `freebuff login` dans un terminal (Linux/WSL) puis relance ce script.\n"
            "  Option 2 : renseigne le secret GitHub FREEBUFF_AUTH_TOKEN a la main (jeton de session Freebuff)."
        )
    if args.check:
        print(f"OK : jeton Freebuff lisible ({source}, {len(token)} caracteres).")
        return 0
    clean = {
        "default": {
            "id": profile.get("id", ""),
            "name": profile.get("name", ""),
            "email": profile.get("email", ""),
            "authToken": token,
            "fingerprintId": profile.get("fingerprintId", ""),
            "fingerprintHash": profile.get("fingerprintHash", ""),
        }
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    print(f"Identifiants Freebuff exportes ({source}) -> {out}")
    print("Copie tout le contenu de ce fichier dans le secret GitHub FREEBUFF_CREDENTIALS_JSON. Ne le commit jamais.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
