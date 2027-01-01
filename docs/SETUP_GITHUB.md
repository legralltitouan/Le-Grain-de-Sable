# GitHub — depot, secrets et premier run

Depot : <https://github.com/legralltitouan/Le-Grain-de-Sable> (branche `main`).

Le depot local est deja initialise, l'identite git est reglee (`Titouan` / `<ton-email>`),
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
git commit -m "feat: voix Qwen3-TTS (ryan/vivian) et 11 styles en rotation"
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
| `FREEBUFF_CREDENTIALS_JSON` | copie le contenu de `.secrets/freebuff-credentials.json` (déjà généré : `python -m grain_de_sable.agents.freebuff_creds export`) |
| `YOUTUBE_CLIENT_ID` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_CLIENT_SECRET` | voir `docs/SETUP_YOUTUBE.md` |
| `YOUTUBE_REFRESH_TOKEN` | `python scripts/cli/youtube_oauth.py --client-secrets client_secret.json` (ajouter `--with-readonly` pour `youtube.readonly` + `yt-analytics.readonly`) |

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
| `SHORTS_DRY_RUN` | vide | `1` = tous les runs simulent, aucune publication ; garder vide ou `0` pour que les crons publient réellement |
| `FREEBUFF_EFFORT` | `Max` | niveau de raisonnement vise via `/reasoning` (repli sur le plus haut niveau du modele) |
| `FREEBUFF_REQUIRE_EFFORT` | `0` | `1` = echec du run si le pied de page Freebuff n'affiche pas ce niveau |
| `FREEBUFF_MODEL_PREFER` | `DeepSeek V4\.1 Flash(?!\s*Efficient)` | regex du modele attendu (pied de page du chat et cartes `/model`) |
| `FREEBUFF_REQUIRE_MODEL` | `1` | `1` = le run s'arrete si le modele actif n'est pas celui attendu (ex. `Beam 1.0`, sans lecture d'images) |
| `AGENT_PROVIDER` | `freebuff` | `freebuff`, `auto`, `opencode` ou `kilo` |
| `OPENCODE_MODEL` / `KILO_MODEL` | vide / `kilo-auto/free` | modele de l'agent secondaire |

Commande `gh` equivalente : `gh variable set FREEBUFF_REQUIRE_EFFORT --body 0`.

## Etape 5 — Tester le workflow (crons actifs)

- **État actuel** : les crons sont **actifs** dans `.github/workflows/shorts.yml` (06:17 / 10:23 / 13:19 UTC, minute décalée hors de `:00` pour limiter les retards de file GitHub Actions) ; le workflow reste déclenchable manuellement en `workflow_dispatch` (`Run workflow`).

  | Cron UTC | Paris hiver (CET, UTC+1) | Paris été (CEST, UTC+2) | Rôle |
  |---|---|---|---|
  | `17 6 * * *` | 07:17 | 08:17 | lancement principal → publication J+1 16:00 Paris |
  | `23 10 * * *` | 11:23 | 12:23 | filet de sécurité n°1 (s'arrête si un short est déjà publié/programmé aujourd'hui) |
  | `19 13 * * *` | 14:19 | 15:19 | filet de sécurité n°2 (démarre toujours avant 16:00 Paris) |

  GitHub Actions cron est en UTC : l'heure de Paris décale d'une heure entre l'hiver et l'été (DST).

> **Secours 100 % fiable : cron-job.org (heure de Paris).**
> GitHub Actions peut retarder un cron de plusieurs minutes, voire le sauter en cas de forte charge.
> Pour garantir 3 déclenchements par jour, crée 3 jobs sur [cron-job.org](https://cron-job.org) réglés sur le
> fuseau `Europe/Paris` : **07:00**, **11:00** et **14:00**. Chaque job fait un `POST` vers l'API GitHub :
>
> - URL : `https://api.github.com/repos/legralltitouan/Le-Grain-de-Sable/actions/workflows/shorts.yml/dispatches`
> - Méthode : `POST` ; corps (body) : `{"ref":"main"}`
> - En-têtes : `Authorization: Bearer <TOKEN_GITHUB>`, `Accept: application/vnd.github+json`,
>   `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`
>
> Équivalent en ligne de commande (réponse HTTP 204 = run lancé) :
>
> ```sh
> curl -X POST \
>   -H "Authorization: Bearer <TOKEN_GITHUB>" \
>   -H "Accept: application/vnd.github+json" \
>   -H "X-GitHub-Api-Version: 2022-11-28" \
>   https://api.github.com/repos/legralltitouan/Le-Grain-de-Sable/actions/workflows/shorts.yml/dispatches \
>   -d '{"ref":"main"}'
> ```
>
> `<TOKEN_GITHUB>` = jeton fine-grained avec le droit `Actions: write` sur ce seul dépôt (ou jeton
> classique avec le scope `workflow`). Le job `guard` ignore le déclenchement si un short est déjà
> publié le jour même : des déclenchements en double sont sans risque.
- Pour que les crons publient réellement, garder `SHORTS_DRY_RUN` absent ou à `0` (avec `1`, tous les runs, crons compris, restent en simulation).
- La publication YouTube cible toujours **demain à 16:00 Europe/Paris** (calculé exactement avec `ZoneInfo("Europe/Paris")` par `python -m grain_de_sable.orchestration.schedule`, sans décalage DST).
- Onglet **Actions** -> **Shorts Factory** -> **Run workflow** :
  1. `style` : `auto` (prochain style de la rotation) ou choix dans la liste des **11 styles** ;
  2. `dry_run = true` (simulation : genere, valide, ne publie pas, registre inchange) ;
  3. `schedule_mode` : `demain-16h` ou `immediat` ;
  4. `force_run` : forcer le run même si une vidéo existe déjà pour aujourd'hui.
- Le run dépose un artefact `short-<run_id>` (vidéo, miniature, méta, sources, logs ; transcript Freebuff brut exclu, journal expurgé).
- Les codes de sortie de `gds produce` sont distingués dans `$GITHUB_STEP_SUMMARY` et l'issue `pipeline-alert` : `42` = quota Freebuff épuisé, `43` = timeout agent, `1` = échec/validation.
- Quand le résultat te plaît : relance avec `dry_run = false`.

## Etape 6 — Rotation des styles

- `config/channel.json` -> `style_rotation` :

  ```json
  ["urban-sketch", "impasto", "halftone-dossier", "flat-space-explainer", "crayon-book",
   "paper-lantern", "silkscreen-poster", "vintage-collage", "spy-titles",
   "assembly-line-diagram", "rubber-hose"]
  ```

- Le style du prochain short suit le **curseur `state/rotation.json`** (`cursor` = position dans
  `style_rotation`, `history` = 40 derniers runs). Apres chaque run **valide** (controle PASS),
  le curseur avance apres le style qui vient d'etre produit : les tests
  successifs passent donc bien par tous les styles dans l'ordre (`urban-sketch` -> `impasto` ->
  `halftone-dossier` -> ... -> `rubber-hose` -> retour au debut).
- Un run echoue avant validation ne fait pas avancer le curseur. Le registre anti-doublon
  (`state/published.json`), lui, n'enregistre que les videos reellement publiees (pas les `dry_run`).
- Le workflow commite `state/rotation.json` (et `state/published.json` si publication) à la fin de
  chaque run validé (jamais en `dry_run`). En local : `gds publish --run-dir work/<id> --dry-run`
  valide sans avancer le curseur (`--advance-rotation` pour l'avancer explicitement).
- Pour rejouer un style deja fait : champ `style` du workflow ou `--style <slug>` (le curseur se
  place ensuite apres ce style).
- Tous ces styles existent dans la bibliotheque Lemo-Opuscar
  (`LEMO_LIB/styles/<slug>/STYLE.md`) et se produisent en code, sans generateur d'images externe.
  `paper-lantern` demande 30 fps (le format accepte 24 ou 30 fps).
- Pour ajouter un style plus tard : ajoute son slug au tableau (verifie que
  `LEMO_LIB/styles/<slug>/STYLE.md` existe). Pour forcer un style sur un run : champ `style` du
  workflow, ou `gds prepare --style <slug>`.
- `gds status` affiche la rotation et le prochain style.
- Aperçus : `docs/style-previews/INDEX.md` — `current/style-<slug>.jpg` (affiches des 11 styles) et
  `archive/` (planches des pilotes, bandes démo verticales, planches d'exploration).

## Etape 7 — Voix

- Voix par defaut : **Qwen3-TTS** (`qwen3-tts-1.7b` via speech.cpp), langue `fr`, instruction de
  base qui impose un francais standard sans accent anglais (`Speak fluent standard French with a natural
  French accent, clear articulation, expressive film narration. Never speak English.`). Deux voix
  validees au showroom : `ryan` (narrateur), `vivian` (femme, dialogue/citation explicite seulement) ;
  `aiden` et les autres voix sont ecartees. Reglages dans `config/channel.json` -> `voice` (`speed` 1.1,
  `rate` 0 = rythme naturel, `gap_s` 0.3 ; `--takes 3`, `--max-pause 1.5`, `--max-speed 1.28`) ; jeu par
  ligne dans `voice/lines.json` (presets valides en liste blanche par voix : `doc_dynamique` x1.12,
  `hook_choc` x1.15, `conteur_captivant`, `tension_propre`, `curieux`, `sceptique`, `cri_bref` ; `vivian` :
  `hook_choc`, `doc_dynamique` ; presets bannis : `grave`, `murmure`, `peur`, `urgence`, `suspense`, `triste`
  et anciens tons ; `speed` entre 1.05 et 1.25, `pause_before` / `pause_after`). Noms propres/villes
  anglophones : phonetique FR dans `say` + `asr` (`config/pronunciation_fr.json`, ex. Seattle -> Siateul) ;
  le validateur refuse une voix trop lente (debit median < 3,8 syll/s, cible 4,2–4,8 ; ligne < 2,6 syll/s ou > 6,0 s) ou des pauses inter-lignes trop longues (mediane > 0,35 s, max > 0,80 s).
- Les modeles Qwen sont telecharges par `scripts/install_speechcpp.sh --pull "qwen3-tts-1.7b qwen3-asr-0.6b"`
  et mis en cache (`~/.cache/speech.cpp`).

## Etape 8 — Registre anti-doublon

- `state/published.json` = source unique de verite ; `work/<run_id>/published_summary.txt` = version lisible generee par `gds prepare` pour le brief.
- Apres publication, le workflow commit et pousse `state/` sur `main` avec `GITHUB_TOKEN`.
- Si le push echoue (protection de branche, concurrence), la video est deja en ligne : relance le job
  ou commite `state/published.json` depuis l'artefact.

## Analytics (lecture seule)

- `.github/workflows/analytics.yml` tourne chaque lundi 06:27 UTC (07:27 Paris en hiver, 08:27 en été) et en
  `workflow_dispatch`. Il utilise uniquement `yt-analytics.readonly` (aucune écriture YouTube, aucun commit)
  et écrit `state/analytics/latest.json` (agrégat public sans message brut) + un tableau dans
  `$GITHUB_STEP_SUMMARY` (artefact de nom fixe `analytics-latest`, 30 jours). En fin de job, il déclenche
  `pages.yml` (`actions: write` uniquement pour cela) afin que le dashboard récupère cet agrégat public.
- **Auth Health Check** : `.github/workflows/auth-check.yml` teste chaque 1er du mois le refresh token OAuth
  (`oauth2.googleapis.com/token`, sans aucun upload) et alerte via une issue `pipeline-alert` en cas d'échec.
- **Non bloquant** : sans scope Analytics sur le refresh token, le job reste vert avec `status: scope_missing`.
  Pour l'activer : `python scripts/cli/youtube_oauth.py --client-secrets ... --with-readonly` puis mettre à jour
  `YOUTUBE_REFRESH_TOKEN`.

## Coûts et limites

- GitHub Actions : ~40–70 min par run (agent inclus). Depot prive = quota de minutes mensuel ;
  depot public = minutes illimitees (mais ne mets jamais de secret dans le code, seulement dans Secrets).
- Freebuff : gratuit ; le CLI est interactif, le workflow le pilote dans **tmux** et force
  `/reasoning` -> **Max** (ou le plus haut niveau du modele) quand le modele offre l'echelle.
- Qwen3-TTS / Qwen3-ASR (speech.cpp) : local, gratuit ; GPU si disponible, sinon CPU (plus lent).
- YouTube Data API : quota par defaut 10 000 unites/jour ; un upload + miniature ≈ 2 000 unites.

## Dashboard GitHub Pages

Le dossier `site/` contient une application statique (HTML/CSS/JS sans framework) generee par `gds site`
et deployee par `.github/workflows/pages.yml` sur GitHub Pages.

**Deux reglages manuels a faire une seule fois dans Settings du depot :**

1. **Activer Pages** : `Settings -> Pages -> Build and deployment -> Source: GitHub Actions`
   (ne pas choisir « Deploy from a branch »).
2. **Chiffrer le dashboard (recommande)** : `Settings -> Secrets and variables -> Actions -> New repository secret`
   avec le nom **`DASHBOARD_PASSWORD`** et un mot de passe solide de ton choix. Sans ce secret, le site est
   publie en mode public : `gds site` l'indique clairement dans le build (`DASHBOARD: public (...)`) et
   l'interface s'affiche sans ecran de deverrouillage. Avec le secret, le build affiche
   `DASHBOARD: chiffre (...)` et seul `data/dashboard.enc.json` est publie (AES-256-GCM + PBKDF2-SHA256,
   200 000 iterations, sel 16 octets et IV 12 octets aleatoires a chaque build, dechiffrement local Web Crypto).
   Le mot de passe n'est jamais ecrit dans le site ni affiche dans les logs.

Declencheurs du workflow : `workflow_dispatch` manuel (avec `analytics_run_id` optionnel) et push sur `main`
modifiant `state/**`, `site/**`, `config/channel.json`, `src/grain_de_sable/site/**` ou `pages.yml`. Avant le build,
`pages.yml` tente de télécharger l'artefact `analytics-latest` du dernier run Analytics réussi (permission
`actions: read`) dans `state/analytics/` ; l'absence ou l'échec est non bloquant et le dashboard affiche l'état
`scope_missing` tant que `yt-analytics.readonly` n'est pas activé.

Commandes utiles :

```sh
# build local en mode public (ecrit site/data/dashboard.json et site/assets/styles/)
gds site --out site

# build local verifie avec un mot de passe factice de test
DASHBOARD_PASSWORD='mot-de-passe-factice' gds site --out /tmp/site_test
```

`site/data/` et `site/assets/styles/` sont generes au build et ignores par git ; seuls `site/index.html`,
`site/styles.css` et `site/app.js` sont versionnes.

**Lanceur manuel dans l'interface** : le formulaire « Lancer / programmer une video » appelle
`workflow_dispatch` sur `shorts.yml` (`ref: main`). Le jeton GitHub personnel (PAT fine-grained limite a ce
depot, droits `Actions: read/write` et `Contents: read`) se saisit dans le formulaire et reste stocke
**uniquement dans le `localStorage` du navigateur** (bouton « Oublier le token » pour l'effacer). Aucun PAT
n'est present dans le code, le build ou le site. Sans jeton, le bouton « Ouvrir shorts.yml sur GitHub »
ouvre directement la page Actions du workflow.

**Runs et alertes** : l'interface interroge l'API GitHub publique en lecture seule (`workflow_runs` de
`shorts.yml` et issues `pipeline-alert`). Sur un depot prive sans jeton, l'API publique ne renvoie rien :
les sections affichent un etat explicatif avec le lien vers GitHub Actions.
