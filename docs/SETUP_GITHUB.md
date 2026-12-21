# Mise en place sur GitHub — etapes et commandes

Tout se fait depuis **Git Bash** dans le dossier du projet :

```sh
cd "/c/Users/Utilisateur/.config/freebuff-desktop/local-projects/5e5e93d6-06a0-4be4-9570-83c4db689cc8"
```

Le depot local est deja initialise (`git init -b main`), l'identite git est deja reglee
(`Titouan` / `legralltitouan@gmail.com`), et `.secrets/`, `work/`, `.venv/` sont ignores par git.
Il ne manque que le commit, le depot distant et le push.

## Etape 1 — Verifier ce qui sera envoye

```sh
git status --short          # liste les fichiers a committer (aucun secret ne doit apparaitre)
git check-ignore -v .secrets/freebuff-credentials.json   # doit afficher .gitignore -> ignore
```

## Etape 2 — Commit initial

```sh
git add .
git commit -m "feat: pipeline shorts (rotation styles, voix Piper fr, upload YouTube)"
```

## Etape 3 — Creer le depot distant

### Option A — sans rien installer (page web)

1. Ouvre https://github.com/new et connecte-toi avec ton compte GitHub.
2. Nom : `shorts-factory`. Visibilite : **Private**. Ne coche **ni** README, **ni** .gitignore, **ni** licence
   (le depot doit etre vide).
3. Clique **Create repository**.
4. Copie l'URL affichee (`https://github.com/<ton-pseudo>/shorts-factory.git`).

### Option B — avec la commande `gh` (plus rapide ensuite pour les secrets)

```sh
winget install --id GitHub.cli -e        # installe GitHub CLI (rouvrir Git Bash apres)
gh auth login                            # GitHub.com -> HTTPS -> Login with a web browser
gh repo create shorts-factory --private --source . --remote origin --push
```

## Etape 4 — Lier et pousser (si tu as choisi l'option A)

```sh
git remote add origin https://github.com/<ton-pseudo>/shorts-factory.git
git push -u origin main
```

Au premier push, Git Credential Manager ouvre une fenetre : **Sign in with your browser**,
puis autorise. Le mot de passe n'est jamais stocke en clair ; le jeton reste dans le
gestionnaire d'identifiants Windows.

**Resultat :** le depot est en ligne, et comme cette machine garde la session GitHub en cache,
toutes les commandes `git push` suivantes (y compris lancees par Buffy depuis ce dossier) passent
sans redemander de connexion. Si tu preferes que Buffy n'ait pas a pousser elle-meme, dis-le :
je te donnerai a chaque fois la commande a lancer.

> Si tu veux aussi ouvrir le depot a un autre poste ou a un collaborateur :
> Settings -> Collaborators -> Add people (son compte GitHub), ou utilise un jeton classique
> (Settings -> Developer settings -> Personal access tokens -> Fine-grained, droit `Contents: write`
> sur ce seul depot) et pousse avec `git push https://<user>:<token>@github.com/...` (jamais dans le code).

## Etape 5 — Secrets du depot (Settings -> Secrets and variables -> Actions -> Secrets)

A creer un par un avec **New repository secret** (ou avec `gh` : `gh secret set NOM < fichier`) :

| Secret | Comment l'obtenir |
|---|---|
| `FREEBUFF_CREDENTIALS_JSON` | copie le contenu de `.secrets/freebuff-credentials.json` (deja genere : `python scripts/export_freebuff_creds.py`) |
| `YOUTUBE_CLIENT_ID` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_CLIENT_SECRET` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_REFRESH_TOKEN` | `python scripts/youtube_oauth.py --client-secrets client_secret.json` |

Avec `gh`, pour le secret Freebuff :

```sh
gh secret set FREEBUFF_CREDENTIALS_JSON < .secrets/freebuff-credentials.json
```

Alternative a `FREEBUFF_CREDENTIALS_JSON` : `FREEBUFF_AUTH_TOKEN` (le jeton seul) +
`FREEBUFF_FINGERPRINT_ID` / `FREEBUFF_FINGERPRINT_HASH` si le CLI les demande.

## Etape 6 — Variables du depot (onglet Variables ; toutes optionnelles)

| Variable | Defaut | Role |
|---|---|---|
| `SHORTS_DRY_RUN` | vide | `1` = tous les runs simulent, aucune publication |
| `FREEBUFF_REQUIRE_HIGH` | `0` | `1` = echec du run si le pied de page Freebuff n'affiche pas `High` |
| `FREEBUFF_MODEL_PREFER` | vide | force un modele via `/model` |
| `AGENT_PROVIDER` | `freebuff` | `freebuff`, `auto`, `opencode` ou `kilo` |
| `OPENCODE_MODEL` / `KILO_MODEL` | vide / `kilo-auto/free` | modele de l'agent secondaire |

Commande `gh` equivalente : `gh variable set FREEBUFF_REQUIRE_HIGH --body 0`.

## Etape 7 — Activer et tester le cron

- Le workflow `.github/workflows/shorts.yml` tourne chaque jour a **17:00 UTC** (18:00 Paris en hiver).
  Change la ligne `cron:` pour une autre heure ou frequence.
- Onglet **Actions** -> **Shorts Factory** -> **Run workflow** :
  1. `dry_run = true` (simulation : genere, valide, ne publie pas, registre inchange) ;
  2. `style` vide = **le style suivant de la rotation** (`style_rotation` dans `config/channel.json` :
     `urban-sketch` -> `impasto` -> `halftone-dossier` -> `flat-space-explainer` -> retour au debut) ;
  3. `agent_provider = freebuff`.
- Le run depose un artefact `short-<run_id>` (video, miniature, meta, sources, logs, transcript Freebuff).
- Quand le resultat te plait : relance avec `dry_run = false`, ou laisse le cron travailler.

## Etape 8 — Rotation des styles

- `config/channel.json` -> `"style_rotation": ["urban-sketch", "impasto", "halftone-dossier", "flat-space-explainer"]`.
- Le style du prochain short depend du **nombre de videos publiees** dans `state/published.json` :
  0 publiee -> `urban-sketch`, 1 -> `impasto`, 2 -> `halftone-dossier`, 3 -> `flat-space-explainer`, 4 -> `urban-sketch`...
- Un `dry_run` ou un run echoue ne fait pas avancer la rotation.
- Pour ajouter un style plus tard : ajoute son slug au tableau (verifie que `LEMO_LIB/styles/<slug>/STYLE.md` existe).
- Pour forcer un style sur un run : champ `style` du workflow, ou `python scripts/pipeline.py prepare --style <slug>`.
- `python scripts/pipeline.py status` affiche la rotation et le prochain style.

## Etape 9 — Registre anti-doublon

- `state/published.json` = source de verite ; `state/published.txt` = version lisible injectee dans le brief.
- Apres publication, le workflow commit et pousse `state/` sur `main` avec `GITHUB_TOKEN`.
- Si le push echoue (protection de branche, concurrence), la video est deja en ligne : relance le job
  ou commite `state/published.json` depuis l'artefact.

## Couts et limites

- GitHub Actions : ~40–70 min par run (agent inclus). Depot prive = quota de minutes mensuel ;
  depot public = minutes illimitees (mais ne mets jamais de secret dans le code, seulement dans Secrets).
- Freebuff : gratuit ; le CLI est interactif, le workflow le pilote dans **tmux** et force
  `/reasoning` -> **High** quand le modele offre l'echelle.
- Piper (voix) : local, gratuit, ~200 Mo de voix mises en cache. Qwen3-ASR : local, gratuit.
- YouTube Data API : quota par defaut 10 000 unites/jour ; un upload + miniature ≈ 2 000 unites.
