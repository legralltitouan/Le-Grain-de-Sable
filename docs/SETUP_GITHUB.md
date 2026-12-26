# GitHub — depot, secrets et premier run

Depot : <https://github.com/legralltitouan/Le-Grain-de-Sable> (branche `main`).

Le depot local est deja initialise, l'identite git est reglee (`Titouan` / `legralltitouan@gmail.com`),
`origin` pointe vers `https://github.com/legralltitouan/Le-Grain-de-Sable.git`, et `.secrets/`,
`work/`, `.venv/` sont ignores par git.

Tout se fait depuis **Git Bash** dans le dossier du projet :

```sh
cd "/c/Users/Utilisateur/.config/freebuff-desktop/local-projects/5e5e93d6-06a0-4be4-9570-83c4db689cc8"
```

## Etape 1 — Verifier ce qui sera envoye

```sh
git status --short          # liste les fichiers a committer (aucun secret ne doit apparaitre)
git check-ignore -v .secrets/freebuff-credentials.json   # doit afficher .gitignore -> ignore
```

## Etape 2 — Commit et push

```sh
git add .
git commit -m "feat: voix Qwen3-TTS (aiden/ryan/vivian) et 11 styles en rotation"
git push -u origin main
```

Au premier push, Git Credential Manager ouvre une fenetre : **Sign in with your browser**,
puis autorise. Le mot de passe n'est jamais stocke en clair ; le jeton reste dans le
gestionnaire d'identifiants Windows. Les push suivants passent sans redemander de connexion.

Si tu preferes ne pas pousser depuis cet assistant, lance simplement `git push` toi-meme dans
Git Bash apres chaque commit.

> Pour un autre poste ou un collaborateur : Settings -> Collaborators -> Add people, ou un jeton
> classique (Settings -> Developer settings -> Personal access tokens -> Fine-grained, droit
> `Contents: write` sur ce seul depot). Ne mets jamais de jeton dans le code.

## Etape 3 — Secrets du depot (Settings -> Secrets and variables -> Actions -> Secrets)

A creer un par un avec **New repository secret** :

| Secret | Comment l'obtenir |
|---|---|
| `FREEBUFF_CREDENTIALS_JSON` | copie le contenu de `.secrets/freebuff-credentials.json` (deja genere : `python scripts/export_freebuff_creds.py`) |
| `YOUTUBE_CLIENT_ID` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_CLIENT_SECRET` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_REFRESH_TOKEN` | `python scripts/youtube_oauth.py --client-secrets client_secret.json` |

Avec [GitHub CLI](https://cli.github.com/) (`winget install --id GitHub.cli -e`, puis `gh auth login`) :

```sh
gh secret set FREEBUFF_CREDENTIALS_JSON < .secrets/freebuff-credentials.json
gh secret set YOUTUBE_CLIENT_ID
gh secret set YOUTUBE_CLIENT_SECRET
gh secret set YOUTUBE_REFRESH_TOKEN
```

Alternative a `FREEBUFF_CREDENTIALS_JSON` : `FREEBUFF_AUTH_TOKEN` (le jeton seul) +
`FREEBUFF_FINGERPRINT_ID` / `FREEBUFF_FINGERPRINT_HASH` si le CLI les demande.

## Etape 4 — Variables du depot (onglet Variables ; toutes optionnelles)

| Variable | Defaut | Role |
|---|---|---|
| `SHORTS_DRY_RUN` | vide | `1` = tous les runs simulent, aucune publication |
| `FREEBUFF_EFFORT` | `Max` | niveau de raisonnement vise via `/reasoning` (repli sur le plus haut niveau du modele) |
| `FREEBUFF_REQUIRE_EFFORT` | `0` | `1` = echec du run si le pied de page Freebuff n'affiche pas ce niveau |
| `FREEBUFF_MODEL_PREFER` | `DeepSeek V4\.1 Flash(?!\s*Efficient)` | regex du modele attendu (pied de page du chat et cartes `/model`) |
| `FREEBUFF_REQUIRE_MODEL` | `1` | `1` = le run s'arrete si le modele actif n'est pas celui attendu (ex. `Beam 1.0`, sans lecture d'images) |
| `AGENT_PROVIDER` | `freebuff` | `freebuff`, `auto`, `opencode` ou `kilo` |
| `OPENCODE_MODEL` / `KILO_MODEL` | vide / `kilo-auto/free` | modele de l'agent secondaire |

Commande `gh` equivalente : `gh variable set FREEBUFF_REQUIRE_EFFORT --body 0`.

## Etape 5 — Activer et tester le cron

- Le workflow `.github/workflows/shorts.yml` tourne chaque jour à **07:00, 11:00 et 14:00 UTC** (~08h, 12h et 15h Paris en hiver ; les deux derniers sont des **filets de sécurité** qui s'arrêtent immédiatement si un short a déjà été publié/programmé dans la journée).
- La publication YouTube cible toujours **demain à 16:00 Europe/Paris** (calculé exactement avec `ZoneInfo("Europe/Paris")` par `scripts/schedule_helper.py`).
- Onglet **Actions** -> **Shorts Factory** -> **Run workflow** :
  1. `style` : `auto` (prochain style de la rotation) ou choix dans la liste des **11 styles** ;
  2. `dry_run = true` (simulation : genere, valide, ne publie pas, registre inchange) ;
  3. `schedule_mode` : `demain-16h` ou `immediat` ;
  4. `force_run` : forcer le run même si une vidéo existe déjà pour aujourd'hui.
- Le run depose un artefact `short-<run_id>` (video, miniature, meta, sources, logs, transcript Freebuff).
- Quand le resultat te plait : relance avec `dry_run = false`, ou laisse le cron travailler.

## Etape 6 — Rotation des styles

- `config/channel.json` -> `style_rotation` :

  ```json
  ["urban-sketch", "impasto", "halftone-dossier", "flat-space-explainer", "crayon-book",
   "paper-lantern", "silkscreen-poster", "vintage-collage", "spy-titles",
   "assembly-line-diagram", "rubber-hose"]
  ```

- Le style du prochain short suit le **curseur `state/rotation.json`** (`cursor` = position dans
  `style_rotation`, `history` = 40 derniers runs). Apres chaque run **valide** (controle PASS,
  `dry_run` compris), le curseur avance apres le style qui vient d'etre produit : les tests
  successifs passent donc bien par tous les styles dans l'ordre (`urban-sketch` -> `impasto` ->
  `halftone-dossier` -> ... -> `rubber-hose` -> retour au debut).
- Un run echoue avant validation ne fait pas avancer le curseur. Le registre anti-doublon
  (`state/published.*`), lui, n'enregistre que les videos reellement publiees (pas les `dry_run`).
- Le workflow commite `state/rotation.json` (et `state/published.*` si publication) a la fin de
  chaque run valide. En local : `python scripts/pipeline.py publish --run-dir work/<id> --dry-run`
  met aussi le curseur a jour.
- Pour rejouer un style deja fait : champ `style` du workflow ou `--style <slug>` (le curseur se
  place ensuite apres ce style).
- Tous ces styles existent dans la bibliotheque Lemo-Opuscar
  (`LEMO_LIB/styles/<slug>/STYLE.md`) et se produisent en code, sans generateur d'images externe.
  `paper-lantern` demande 30 fps (le format accepte 24 ou 30 fps).
- Pour ajouter un style plus tard : ajoute son slug au tableau (verifie que
  `LEMO_LIB/styles/<slug>/STYLE.md` existe). Pour forcer un style sur un run : champ `style` du
  workflow, ou `python scripts/pipeline.py prepare --style <slug>`.
- `python scripts/pipeline.py status` affiche la rotation et le prochain style.
- Apercus : `docs/style-previews/` (planches des 4 pilotes, bandes demo verticales des 7 autres styles
  `demo-<slug>.jpg`, affiches des 11 styles).

## Etape 7 — Voix

- Voix par defaut : **Qwen3-TTS** (`qwen3-tts-1.7b` via speech.cpp), langue `fr`, instruction de
  base qui impose un francais standard sans accent anglais (`Speak fluent standard French with a natural
  French accent, clear articulation, expressive film narration. Never speak English.`). Deux voix :
  `ryan` (narrateur), `vivian` (femme, 2–4 repliques courtes quand une femme parle) ; `aiden` est ecarte.
  Reglages dans `config/channel.json` -> `voice` (`speed` 1.0, `rate` 0 = rythme naturel, `gap_s` 0.3 ;
  `--takes 3`, `--max-pause 1.5`, `--max-speed 1.28`) ; jeu par ligne dans `voice/lines.json`
  (`delivery`, `speed` entre 0.9 et 1.25, `pause_before` / `pause_after`). Les presets posés ralentissent
  seuls (suspense/murmure/doux x0.96, triste x0.95) et les virgules/points donnent des pauses naturelles ;
  modes interdits avec `ryan` : `grave`, `murmure`, `peur`, `urgence` (`grave` et `urgence` retires,
  `murmure`/`peur` reserves a `vivian`) ; le validateur refuse une voix trop lente (debit median < 3,0 syll/s,
  ligne < 1,6 syll/s ou > 6,0 s).
- Les modeles Qwen sont telecharges par `scripts/install_speechcpp.sh --pull "qwen3-tts-1.7b qwen3-asr-0.6b"`
  et mis en cache (`~/.cache/speech.cpp`).

## Etape 8 — Registre anti-doublon

- `state/published.json` = source unique de verite ; `work/<run_id>/published_summary.txt` = version lisible generee par `gds prepare` pour le brief.
- Apres publication, le workflow commit et pousse `state/` sur `main` avec `GITHUB_TOKEN`.
- Si le push echoue (protection de branche, concurrence), la video est deja en ligne : relance le job
  ou commite `state/published.json` depuis l'artefact.

## Couts et limites

- GitHub Actions : ~40–70 min par run (agent inclus). Depot prive = quota de minutes mensuel ;
  depot public = minutes illimitees (mais ne mets jamais de secret dans le code, seulement dans Secrets).
- Freebuff : gratuit ; le CLI est interactif, le workflow le pilote dans **tmux** et force
  `/reasoning` -> **Max** (ou le plus haut niveau du modele) quand le modele offre l'echelle.
- Qwen3-TTS / Qwen3-ASR (speech.cpp) : local, gratuit ; GPU si disponible, sinon CPU (plus lent).
- YouTube Data API : quota par defaut 10 000 unites/jour ; un upload + miniature ≈ 2 000 unites.
