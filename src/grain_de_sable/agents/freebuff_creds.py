#!/usr/bin/env python3
"""Identifiants Freebuff : profil local (export/check) et amorcage du profil CI (seed).

Usage :
  python -m grain_de_sable.agents.freebuff_creds export [--out .secrets/freebuff-credentials.json] [--check]
  python -m grain_de_sable.agents.freebuff_creds seed

export lit ~/.config/manicode/credentials.json (ou $FREEBUFF_CONFIG_DIR). Si le jeton est dans le
trousseau du systeme (tokenStore=keychain, cas de Freebuff Desktop), tente de le lire via
Bun.secrets (Windows/macOS avec bun), security (macOS) ou secret-tool (Linux).
Le jeton n'est JAMAIS affiche. Le fichier de sortie est dans .secrets/ (gitignore).

seed prepare le profil Freebuff CLI sur la machine CI (ou locale) avant de lancer l'agent.
Sources d'identifiants (par ordre de priorite) :
  1. FREEBUFF_CREDENTIALS_JSON : contenu complet de credentials.json ({"default":{...}} ou profil seul)
  2. FREEBUFF_AUTH_TOKEN       : jeton seul (+ FREEBUFF_FINGERPRINT_ID / _HASH / _USER_ID / _EMAIL optionnels)
Ecrit dans $FREEBUFF_CONFIG_DIR (defaut ~/.config/manicode) : credentials.json (chmod 600) et
settings.json (onboarding deja vu, preferences optionnelles). N'affiche jamais le jeton.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..common.paths import repo_root

ROOT = repo_root()
CREDENTIAL_FIELDS = ("id", "name", "email", "authToken", "fingerprintId", "fingerprintHash")


def clean_profile(profile: dict) -> dict:
    """Schema partage du profil credentials.json (memes champs pour export et seed)."""
    return {key: profile.get(key, "") for key in CREDENTIAL_FIELDS}


def config_dir() -> Path:
    raw = os.environ.get("FREEBUFF_CONFIG_DIR", "").strip()
    return Path(raw) if raw else Path.home() / ".config" / "manicode"


def seed_main() -> int:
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
                "  En local : python -m grain_de_sable.agents.freebuff_creds export pour generer le JSON."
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
            "  Exporte-le avec : python -m grain_de_sable.agents.freebuff_creds export (ajoute le jeton).",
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
            parsed_efforts = json.loads(efforts)
        except json.JSONDecodeError:
            parsed_efforts = None
            print("seed_freebuff: FREEBUFF_PRESET_EFFORTS ignore (JSON invalide)", file=sys.stderr)
        if isinstance(parsed_efforts, dict):
            # B17 : settings["freebuffReasoningEfforts"] peut valoir null -> ne jamais appeler .update() dessus.
            current = settings.get("freebuffReasoningEfforts")
            if not isinstance(current, dict):
                current = {}
            current.update(parsed_efforts)
            settings["freebuffReasoningEfforts"] = current
        elif parsed_efforts is not None:
            print("seed_freebuff: FREEBUFF_PRESET_EFFORTS ignore (objet JSON attendu)", file=sys.stderr)
    settings_path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    keys = sorted(k for k in default.keys() if k != "authToken")
    print(f"seed_freebuff: profil ecrit dans {cred_path} (champs : authToken, {', '.join(keys)})")
    return 0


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
            p = subprocess.run(
                ["security", "find-generic-password", "-s", "freebuff-cli", "-a", name, "-w"],
                capture_output=True,
                text=True,
            )
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip()
    # 3. Linux (Secret Service)
    if sys.platform.startswith("linux") and shutil.which("secret-tool"):
        for name in candidates:
            p = subprocess.run(
                ["secret-tool", "lookup", "service", "freebuff-cli", "username", name], capture_output=True, text=True
            )
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip()
    return None


def export_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="export_freebuff_creds", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out", default=str(ROOT / ".secrets" / "freebuff-credentials.json"))
    ap.add_argument("--check", action="store_true", help="verifie seulement que le jeton est lisible")
    args = ap.parse_args(argv)

    conf = (
        Path(os.environ["FREEBUFF_CONFIG_DIR"])
        if os.environ.get("FREEBUFF_CONFIG_DIR")
        else Path.home() / ".config" / "manicode"
    )
    cred_path = conf / "credentials.json"
    if not cred_path.is_file():
        sys.exit(
            f"credentials.json introuvable : {cred_path}\n  Connecte-toi d'abord dans Freebuff Desktop ou avec `freebuff login`."
        )
    try:
        data = json.loads(cred_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"export_freebuff_creds: credentials.json illisible ({cred_path}) : {exc}")
    if not isinstance(data, dict):
        sys.exit(f"export_freebuff_creds: format inattendu dans {cred_path} (objet JSON attendu)")
    profile = data["default"] if "default" in data else data
    if not isinstance(profile, dict) or not any(profile.get(k) for k in ("authToken", "id", "fingerprintId")):
        sys.exit(f"export_freebuff_creds: profil 'default' vide ou invalide dans {cred_path}")
    token = str(profile.get("authToken") or "")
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
    clean = {"default": clean_profile(profile)}
    clean["default"]["authToken"] = token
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


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("usage : python -m grain_de_sable.agents.freebuff_creds {seed|export} [options]")
        return 0 if args else 2
    cmd, rest = args[0], args[1:]
    if cmd == "seed":
        return seed_main()
    if cmd == "export":
        return export_main(rest)
    print(f"commande inconnue : {cmd} (attendu : seed | export)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
