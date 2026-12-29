# Le Grain de Sable — shorts YouTube automatisés (Freebuff + Lemo-Opuscar + Qwen3-TTS)

Un pipeline complet pour produire et publier **un YouTube Short par jour** (40–55 s, cible 48 s, vertical 1080x1920, en
français) sur des **faits divers et mystères documentés**, sans jamais refaire deux fois le même sujet.

Dépôt : <https://github.com/legralltitouan/Le-Grain-de-Sable>

```text
GitHub Actions — crons quotidiens 06:17 / 10:23 / 13:19 UTC (+ workflow_dispatch, voir « Planification »)
│
├─ 0. guard        python -m grain_de_sable.orchestration.schedule → filets si déjà publié aujourd'hui + J+1 16:00 Paris
├─ 1. Setup        Node 22, Python 3.12, ffmpeg 7+, tmux, Lemo-Opuscar (+ Chromium), speech.cpp (Qwen3-TTS + ASR), Freebuff CLI
├─ 2. prepare      gds prepare → style suivant de la rotation (11 styles) → work/<run>/TASK.md + published_summary.txt
├─ 3. production   gds produce → agent Freebuff piloté dans tmux (raisonnement Max), ou opencode / kilo / auto
│                    └─ l'agent réalise le film avec Lemo-Opuscar :
│                       sujet neuf → recherche → TREATMENT.md → animation code 1080x1920
│                       → voix Qwen3-TTS (ryan / vivian, tons variés, 3 prises, ASR + pause_report)
│                       → musique / foley → rendu headless → mix / mux bt709 -14 LUFS → miniature peinte sans texte
│                       → meta.json → gds qc PASS → DONE
├─ 4. publish      gds publish → gds qc (format, durée, son, voix, revue, mouvement, meta, miniature, doublons)
│                    → upload YouTube Data API v3 (programmé J+1 16:00 Paris + miniature) + journal idempotent
│                    → state/published.json (source unique)
└─ 5. state        commit de state/rotation.json et state/published.json sur la branche active (hors dry-run)
```

Workflow séparé : `.github/workflows/analytics.yml` (hebdomadaire, lundi 06:27 UTC, **lecture seule**, scope
`yt-analytics.readonly`) écrit `state/analytics/latest.json` + un tableau dans `$GITHUB_STEP_SUMMARY`
(jamais commité). Non bloquant si le scope n'est pas encore activé : statut `scope_missing`.

## Arborescence

| Chemin | Rôle |
|---|---|
| `.github/workflows/shorts.yml` | production + publication (crons quotidiens 06:17 / 10:23 / 13:19 UTC + déclenchement manuel : `dry_run`, sujet, style, visibilité, agent) |
| `.github/workflows/analytics.yml` | collecte YouTube Analytics hebdomadaire, lecture seule, non bloquante |
| `config/channel.json` | chaîne, **rotation des 11 styles**, format, voix Qwen3-TTS, miniature 9:16, options YouTube, limites, `kits` |
| `state/published.json` | **registre anti-doublon** (source unique ; résumé lisible dans `work/<run_id>/published_summary.txt`) |
| `state/rotation.json` | curseur de rotation des styles + historique des runs |
| `prompts/freebuff_task.md` | brief de production (seuils injectés depuis le code par `task_builder.py`) |
| `AGENTS.md`, `docs/POSTMORTEMS.md` | invariants durs + archive des retours des runs 6–15 (non injectée dans le brief) |
| `src/grain_de_sable/` | code du pipeline (CLI `gds` : `prepare`, `produce`, `publish`, `status`, `qc`, `voice`, `thumb`, `doctor`, `analytics`) |
| `scripts/cli/` | wrappers locaux `youtube_oauth.py` et `export_freebuff_creds.py` |
| `scripts/install_speechcpp.sh`, `setup_lemo_ci.sh` | installations CI (speech.cpp + modèles Qwen, Lemo-Opuscar + démos des styles + banques d'échantillons) |
| `assets/kits/_base/` | contrat des kits CI (`KIT_SPEC.md`, cache, bruit/grain/papier, `parity_check.py` SSIM ≥ 0,97) |
| `assets/kits/impasto/` | kit impasto CI : moteur du démo + planches en cache (~8x plus rapide, même rendu) — voir `KIT.md` |
| `docs/SETUP_*.md` | guides pas à pas : GitHub, YouTube, Freebuff/tmux |
| `docs/style-previews/` | `INDEX.md`, `current/` (affiches des 11 styles), `archive/` (pilotes et démos historiques) |
| `requirements.lock`, `pyproject.toml` | dépendances verrouillées + paquet `grain-de-sable` (commande `gds`) |
| `work/<run_id>/` | sortie d'un run (gitignore) : `TASK.md`, `published_summary.txt`, `deliverable/`, `logs/`, `DONE` |

## Démarrage rapide

Prérequis local : Python ≥ 3.12, Node, ffmpeg/ffprobe, `pip install -e .` (donne `gds`).

1. **GitHub** : `docs/SETUP_GITHUB.md` (secrets, variables, premier run `dry_run=true`).
2. **YouTube** : `docs/SETUP_YOUTUBE.md` (`python scripts/cli/youtube_oauth.py --client-secrets ...` ;
   ajouter `--with-readonly` pour autoriser `youtube.readonly` et `yt-analytics.readonly`).
3. **Freebuff** : `docs/SETUP_FREEBUFF.md` (`python -m grain_de_sable.agents.freebuff_creds export`
   puis secret `FREEBUFF_CREDENTIALS_JSON`).
4. **Styles** : le short prend le style suivant de `style_rotation` :

   `urban-sketch` → `impasto` → `halftone-dossier` → `flat-space-explainer` → `crayon-book` →
   `paper-lantern` → `silkscreen-poster` → `vintage-collage` → `spy-titles` →
   `assembly-line-diagram` → `rubber-hose` → retour au début.

   Le curseur `state/rotation.json` avance après chaque run validé (jamais en `dry_run` sans `--advance-rotation`) ;
   seules les publications réelles remplissent `state/published.json`. Aperçus :
   `docs/style-previews/INDEX.md` (`current/` = affiches des 11 styles, `archive/` = pilotes et démos).
   Pour imposer un style : champ `style` du workflow ou `gds prepare --style <slug>`.

## Production locale (tests réels, sans publication)

```sh
# 1. préparer un run (écrit work/<id>/TASK.md + published_summary.txt)
gds prepare --mode local --style halftone-dossier

# 2a. l'agent s'en charge (Freebuff CLI connecté, ou opencode / kilo) :
gds produce --run-dir work/<id> --provider freebuff

# 2b. ou tu produis toi-même avec un agent en suivant work/<id>/TASK.md

# 3. valider puis simuler la publication (aucune requête YouTube, registre inchangé)
gds publish --run-dir work/<id> --dry-run

# 4. publier pour de vrai (nécessite les 3 secrets YouTube dans l'environnement)
gds publish --run-dir work/<id> --privacy unlisted
```

Sous Windows (Git Bash), indique le binaire speech.cpp si besoin :
`export SPEECH_BIN="C:/Users/<toi>/AppData/Local/Programs/speech/speech.exe"`.

Voix et contrôles seuls :

```sh
gds voice --lines work/<id>/voice/lines.json --out work/<id>/voice \
  --concat work/<id>/voice/narration.wav --voice ryan --language fr --force
python -m grain_de_sable.voice.asr_check --lines work/<id>/voice/lines.json \
  --voice-dir work/<id>/voice --report work/<id>/voice/asr_report.json --language fr
gds qc --run-dir work/<id>
gds thumb --spec work/<id>/deliverable/thumbnail.json --out work/<id>/deliverable/thumbnail.jpg
gds status
gds doctor
gds analytics --days 7
```

## Voix (Qwen3-TTS : ryan, vivian)

- **Moteur** : [Qwen3-TTS](https://github.com/nyosegawa/speech.cpp) (`qwen3-tts-1.7b`, hors-ligne, GPU
  Vulkan si présent, sinon CPU). Deux voix : `ryan` (narrateur et personnages masculins) et `vivian`
  (2 à 4 répliques courtes quand une femme parle) ; `aiden` est écarté (accent anglais).
- **Français fluide** : `--language fr` + instruction `voice.instruct` de `config/channel.json` (français
  standard naturel, jamais d'anglais).
- **Jeu par ligne** (`voice/lines.json`) : presets verrouillés au showroom (liste blanche par voix) :
  `ryan` = `doc_dynamique` (x1.12), `hook_choc` (x1.15), `conteur_captivant`, `tension_propre`, `curieux`,
  `sceptique` (x1.10), `cri_bref` (x1.12) ; `vivian` = `hook_choc`, `doc_dynamique`. Presets bannis : `grave`,
  `murmure`, `peur`, `urgence`, `suspense`, `triste`, anciens tons (`narration`, `normal`, `cri`, `doux`,
  `colere`, `moqueur`) et presets non retenus (`journal_tv`, `twist_sec`, `indigne`, `boucle_finale`,
  `confident_calme`). `speed` : 1.05 à 1.25 (défaut : vitesse du preset ; `--speed` 1.10 la conserve).
  `pause_before`/`pause_after` : 0 à 0.8 s. Noms propres/villes anglophones : phonétique FR dans `say` +
  `asr` (règles `config/pronunciation_fr.json`, ex. Seattle -> Siateul).
- **Naturel, jamais pressé** : `--rate 0` par défaut (pas de calage forcé) ; virgules et points conservés
  (pauses naturelles 0,2–0,8 s). 3 prises par ligne (`--takes 3`), ASR prise ≥ 0,93, rapport ASR ≥ 0,86 ;
  une prise dont l'ASR finit par un rire/bruit parasite (`ha ha`, `haha`, `rire`) est écartée. Accélération
  plafonnée à x1.28 (`--max-speed`), refus au-delà de x1.32. Débit validé : médiane ≥ 3,8 syll/s (cible
  4,2–4,8), ligne ≥ 2,6 syll/s, ≤ 6,0 s ; pauses inter-lignes : médiane ≤ 0,35 s, max ≤ 0,80 s (au plus 1
  > 0,50 s) (`gds qc`).
- **Sorties** : `<id>.wav`, `dur.json`, `narration.wav`, `narration.json`, `pause_report.json` ;
  `asr_report.json` (avec SHA-256 de chaque WAV, relance après toute régénération).

## Miniature et contrat de livrable (`work/<id>/deliverable/`)

- `short.mp4` : H.264/yuv420p, **bt709**, 1080x1920, 24 ou 30 fps, AAC, **40–55 s** (cible 48 s), loudness
  **[-15.5, -12.5] LUFS** (cible -14), **true peak ≤ -1.0 dBTP**, pas de noir ≥ 1 s, aucune coupure totale
  (≥ 0,3 s sous -50 dB), dernière ligne de voix ≤ 0,9 s avant la fin (coupe nette 0,35–0,70 s visée), pauses
  inter-lignes : médiane ≤ 0,35 s, max ≤ 0,80 s (au plus 1 > 0,50 s).
- `thumbnail.jpg` : **1080x1920** JPEG < 2 Mo, **image peinte dédiée du sujet dans le style, sans texte ni
  assombrissement** (pas une capture du film) ; `thumbnail.json` = `art`, `style`, `subject`, `scene`.
  Source `film/thumb/thumbnail_art.png` + `thumb.js`, finalisée par `gds thumb`. Si l'API refuse une
  miniature verticale, l'upload fabrique une version 16:9 de secours.
- `meta.json` : `topic_key`, `topic_title`, `title` (≤ 100 c.), `description` (≤ 4900 c., ≥ 3 hashtags dont
  `#Shorts`), `tags` (≤ 500 c.), `sources` (≥ 2 URL HTTPS, ≥ 2 domaines), `credits`, `duration_s`, etc.
- `film/` : projet source (`index.html`, `build.sh`, `events.json`, `TREATMENT.md`, `CREDITS`, `FACTS.md`,
  `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `out/` avec `REVIEW.md`, `mix_report.json`, `keys/`,
  `revue_video/`, `look/`, `voice/` avec `asr_report.json` et `pause_report.json`).
- `validation.json` et `publish_preview.json` / `upload_result.json` (ajoutés par le pipeline).

## Anti-doublon

1. `gds prepare` génère `work/<run_id>/published_summary.txt` depuis `state/published.json`.
2. Avant publication, `gds qc` rejette : même `topic_key`, sujet/titre similaires (faux positifs sur slugs
   courts et anciens titres exclus), recoupement année/lieu/entités/domaines de sources, ou même SHA-256.
3. Après upload, `state/published.json` (v2, idempotent sur `run_id` et `youtube_video_id`) est mis à jour
   et commité ; le curseur `state/rotation.json` n'avance qu'après un upload réussi (jamais en `dry_run`
   sans `--advance-rotation`). Le pré-contrôle doublon 48 h côté YouTube (`youtube.precheck_duplicates`)
   reste désactivé par défaut tant que le scope `youtube.readonly` n'est pas autorisé.

## Planification (crons quotidiens et DST)

Les crons sont **actifs** dans `.github/workflows/shorts.yml` (06:17 / 10:23 / 13:19 UTC, minute
décalée hors de `:00` pour limiter les retards de file GitHub Actions) et le workflow reste
déclenchable manuellement en `workflow_dispatch` :

| Cron UTC | Paris hiver (CET, UTC+1) | Paris été (CEST, UTC+2) | Rôle |
|---|---|---|---|
| `17 6 * * *` | 07:17 | 08:17 | lancement principal → publication programmée J+1 16:00 Paris |
| `23 10 * * *` | 11:23 | 12:23 | filet de sécurité n°1 (ignore si déjà publié/programmé aujourd'hui) |
| `19 13 * * *` | 14:19 | 15:19 | filet de sécurité n°2 (démarre toujours avant 16:00 Paris) |

La programmation « demain 16:00 Paris » est toujours calculée exactement avec `ZoneInfo("Europe/Paris")`
par `python -m grain_de_sable.orchestration.schedule` (le créneau `publishAt` garde ≥ 20 min d'avance).

## Notes et limites

- **Miniature** : appliquée **après le traitement YouTube** (règle Shorts du 3 nov. 2026). Si le scope `youtube.readonly` est actif, le client poll `processingDetails` toutes les 10 s (max 300 s) jusqu'à `succeeded` ; sinon il attend 90 s par défaut (`--thumbnail-delay-s`, variable `YOUTUBE_THUMB_DELAY_S`), et journalise `thumbnail_verified` dans le résultat.
- **Freebuff CLI** : interactif uniquement → piloté dans tmux (`freebuff@0.2.39` épinglé dans
  `config/versions.lock.env`). `gds produce` renvoie des codes distincts : `0` DONE, `1` échec, `42`
  quota Freebuff épuisé, `43` timeout agent ; `shorts.yml` les distingue dans `$GITHUB_STEP_SUMMARY` et
  l'issue `pipeline-alert`. Voir `docs/SETUP_FREEBUFF.md`.
- **Soumission du prompt** : sur le runner réel, le collage tmux échoue en essai 1 et la frappe directe
  (`send-keys -l`) réussit en essai 2 ; le pilote tente donc la **frappe directe en essai 1** puis le
  **collage en essai 2**.
- **Agents secondaires** : `AGENT_PROVIDER=opencode` ou `kilo` (ou `auto` : Freebuff puis OpenCode puis
  Kilo). Même contrat de sortie (`DONE` / `FAILED` / `deliverable/`).
- **Styles** : les 11 styles de la rotation sont 100 % code. Les styles ✦ (comic-history, manga-panels,
  text-flash-cuts) demandent un générateur d'images externe et ne sont pas branchés.
- **Kits CI** : seul `impasto` est livré (`assets/kits/impasto/`). Le contrat commun est
  `assets/kits/_base/KIT_SPEC.md` (parité SSIM ≥ 0,97, PSNR ≥ 30 dB via `parity_check.py`). Les kits
  `crayon-book` et `rubber-hose` restent à valider visuellement en CI avant livraison.
- **Rendu CI** : 4 vCPU, 16 Go RAM, sans GPU ; `python -m grain_de_sable.qc.render_budget --film <film>`
  doit afficher `BUDGET RENDU : OK` (≤ 45 min) avant `video.mjs`. SwiftShader sature les 4 vCPU : sur
  WebGL lourd, suivre le nombre de workers recommandé.
- **Qualité audio** : voix > musique > foley ; musique ≥ 12 dB sous la voix pendant les lignes
  (validateur ≥ 11 dB), ≤ voix - 9 dB dans les pauses (validateur ≤ -8 dB), foley ≥ 5 dB sous la musique
  (validateur ≤ -3 dB moyen) ; bruitages de transition rares et variés (≤ 1 transition sur 3, jamais deux
  fois le même, RMS ≤ musique des pauses + 3 dB, pic ≤ voix - 6 dB). Détail des règles : `AGENTS.md` et
  `prompts/freebuff_task.md` ; historique : `docs/POSTMORTEMS.md`.
- **Anti-film fixe / anti-diaporama** : `motion_audit` masque la bande sous-titre (`y > 0.72 * H`) et
  refuse > 25 % de plans quasi fixes, plages fixes ≥ 2,5 s ou > 12 % du film, images quasi unies
  (écart-type < 11), absence de `shot`. `video_qc` compare 5 images du mp4 au rendu HTML
  (`window.render(t)`, écart normalisé médian ≤ 0,20, max ≤ 0,35).
- **Revue visuelle** : `REVIEW.md` passes 1, 2, 3+ avec >= 12 / 4 / 6 images clés et >= 12 / 4 / 12
  lignes `oui`, `## Test du spectateur`, `VERDICT: OK`, >= 3 planches `revue_video/`, >= 2 images
  `look/`, `JOURNAL.md` ≥ 6 lignes ; revue honnête obligatoire (images réellement regardées).
- **Images 100 % code** : pas de stock footage ni de génération vidéo ; contenu original, CC0/CC BY/OFL,
  sources citées dans `FACTS.md`, licences dans `CREDITS`.
- **Sécurité** : dépôt public → ne jamais committer de secrets ; logs tmux expurgés
  (`redact_secrets`), transcript brut exclu de l'artefact ; `state/analytics/` n'est pas commité.
- **OAuth Google** : passer l'app en mode « Production » dans Google Cloud (les refresh tokens en mode
  « Testing » expirent après 7 jours) ; `--with-readonly` ajoute `youtube.readonly` et
  `yt-analytics.readonly` au refresh token.
