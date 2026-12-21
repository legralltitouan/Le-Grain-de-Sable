# Shorts Factory — shorts YouTube automatises (Freebuff + Lemo-Opuscar + Piper fr + Qwen3-TTS)

Un pipeline complet, propre et optimise pour produire et publier **un YouTube Short par jour**
(~60 s, vertical 1080x1920, en francais) sur des **faits divers et mysteres documentes**,
sans jamais refaire deux fois le meme sujet.

```
GitHub Actions (cron 17:00 UTC / workflow_dispatch)
│
├─ 1. Setup        Node 22, Python 3.12, ffmpeg 7+, tmux, Lemo-Opuscar (+ Chromium), Piper fr, speech.cpp, Freebuff CLI
├─ 2. prepare      scripts/pipeline.py prepare → style suivant de la rotation → work/<run>/TASK.md
├─ 3. Production   scripts/agent_run.sh → Freebuff CLI pilote dans tmux (raisonnement High)
│                    └─ l'agent realise le film avec Lemo-Opuscar :
│                       sujet neuf → recherche → TREATMENT.md → animation code 1080x1920
│                       → voix Piper fr_FR (voix/ton par scene) → musique/foley → rendu headless → mix/mux -14 LUFS
│                       → miniature verticale 1080x1920 → meta.json (titre, description, tags, #) → DONE
├─ 4. publish      scripts/validate_deliverable.py (format, duree, son, meta, doublons)
│                    → scripts/upload_youtube.py (YouTube Data API v3, upload + miniature)
│                    → scripts/registry.py : state/published.json + state/published.txt
└─ 5. State        commit de state/published.* sur main (le registre est lu au run suivant)
```

## Arborescence

| Chemin | Role |
|---|---|
| `.github/workflows/shorts.yml` | cron + lancement manuel (dry_run, sujet impose, style, visibilite, agent) |
| `config/channel.json` | chaine, **rotation des styles**, format, voix Piper/Qwen, miniature 9:16, options YouTube, limites |
| `state/published.json` / `.txt` | **registre anti-doublon** (source de verite + version lisible par l'agent) |
| `prompts/freebuff_task.md` | brief de production complet (scenario, voix, rendu, controles, livrables) |
| `AGENTS.md`, `.agents/skills/lemo-opuscar/` | regles lues par l'agent (Freebuff, OpenCode, Kilo) |
| `scripts/pipeline.py` | orchestrateur : `prepare`, `publish` (validation + YouTube + registre), `status` |
| `scripts/agent_run.sh` | lance l'agent : Freebuff (tmux) par defaut, OpenCode / Kilo en option |
| `scripts/freebuff_ci.py` | pilote tmux du CLI Freebuff : boot, `/reasoning` High, collage du brief, suivi, DONE |
| `scripts/seed_freebuff_ci.py` | installe les identifiants Freebuff depuis les secrets GitHub |
| `scripts/qwen_tts.py` | voix hors-ligne : Piper fr_FR (defaut) ou Qwen3-TTS ; WAV par ligne + `dur.json` + piste concatenee |
| `scripts/voice_check.py` | controle de la voix avec Qwen3-ASR (similarite texte/transcription) |
| `scripts/make_thumbnail.py` | miniature verticale 1080x1920 (image du film + titre geant + accroche, polices OFL) |
| `scripts/validate_deliverable.py` | controle final bloquant avant publication |
| `scripts/upload_youtube.py` | upload resumable + miniature + metadonnees (+ `--dry-run`) |
| `scripts/youtube_oauth.py` | assistant local pour obtenir le refresh token YouTube |
| `scripts/export_freebuff_creds.py` | exporte le jeton Freebuff local vers `.secrets/` (gitignore) |
| `scripts/install_piper.sh`, `install_speechcpp.sh`, `setup_lemo_ci.sh` | installations CI (voix Piper fr, speech.cpp, Lemo-Opuscar) |
| `docs/SETUP_*.md` | guides pas a pas : GitHub, YouTube, Freebuff/tmux |
| `work/<run_id>/` | sortie d'un run (gitignore) : `TASK.md`, `deliverable/`, `logs/`, `DONE` |

## Demarrage rapide

1. **GitHub** : `docs/SETUP_GITHUB.md` (depot, secrets, premier run `dry_run=true`).
2. **YouTube** : `docs/SETUP_YOUTUBE.md` (`python scripts/youtube_oauth.py --client-secrets ...`).
3. **Freebuff** : `docs/SETUP_FREEBUFF.md` (`python scripts/export_freebuff_creds.py` puis secret
   `FREEBUFF_CREDENTIALS_JSON`).
4. **Styles** : le short prend le style suivant de `style_rotation` dans `config/channel.json`
   (`urban-sketch` -> `impasto` -> `halftone-dossier` -> `flat-space-explainer` -> retour au debut).
   Les planches sont dans `docs/style-previews/`. Pour ajouter un style : ajoute son slug au tableau.
   Pour en imposer un sur un run : champ `style` du workflow ou `--style <slug>` de `prepare`.

## Production locale (tests reels, sans publication)

```sh
# 1. preparer un run (ecrit work/<id>/TASK.md)
python scripts/pipeline.py prepare --mode local --style halftone-dossier

# 2a. soit l'agent s'en charge (Freebuff CLI connecte, ou opencode / kilo) :
AGENT_PROVIDER=freebuff bash scripts/agent_run.sh work/<id>

# 2b. soit tu produis toi-meme avec un agent (Buffy, Codex...) en suivant work/<id>/TASK.md

# 3. valider puis simuler la publication (aucune requete YouTube, registre inchange)
python scripts/pipeline.py publish --run-dir work/<id> --dry-run

# 4. publier pour de vrai (necessite les 3 secrets YouTube dans l'environnement)
python scripts/pipeline.py publish --run-dir work/<id> --privacy unlisted
```

Sous Windows (Git Bash), remplace `python` par `python` (3.10+) et indique le binaire Qwen si
besoin : `export SPEECH_BIN=/chemin/vers/speech.exe`.

## Voix (Piper fr_FR par defaut, Qwen3-TTS en option)

- **Moteur par defaut : [Piper](https://github.com/OHF-voice/piper1-gpl) 1.9.2** (paquet PyPI
  `piper-tts`, 100 % hors-ligne, CPU, ~1 s par ligne). Les voix Qwen3-TTS disponibles n'ont aucun
  locuteur francais natif (accent anglais/quebecois) ; Piper fournit des voix **francaises natives** :
  `tom` (homme, narrateur), `pierre` (homme), `jessica` (femme), `siwis` (femme).
- Modeles de voix (`rhasspy/piper-voices`, fr_FR) telecharges par `bash scripts/install_piper.sh`
  dans `~/.cache/piper/voices` (Windows : `%LOCALAPPDATA%\piper\voices`), mis en cache par le workflow.
- **Jeu et changements de voix** : dans `voice/lines.json`, chaque ligne peut porter `"voice"`
  (autre voix pour une replique de personnage) et `"length_scale"` (0.90 = rapide, 1.10 = lent)
  pour changer de ton selon la scene. Le narrateur reste `tom` par defaut (`length_scale` 0.97).
- **Option Qwen3-TTS** (`--engine qwen`) : toujours disponible via [speech.cpp](https://github.com/nyosegawa/speech.cpp)
  (`qwen3-tts-1.7b`, 9 voix, `--instruct`, `--seed` par ligne) ; dans `config/channel.json`,
  passe `voice.engine` a `"qwen"`. Le controle ASR reste Qwen3-ASR (`qwen3-asr-0.6b`) dans les deux cas.
- Sortie : `<id>.wav` mono 16 bits, silences coupes, `dur.json` (compatible Lemo-Opuscar) et piste
  concatenee (`--concat`). La timeline et les sous-titres se calent sur `dur.json`.
- Verification : `scripts/voice_check.py` transcrit chaque ligne avec `qwen3-asr-0.6b` et compare
  au texte attendu (similarite >= 0.86), puis l'agent corrige `say` si besoin.

## Anti-doublon (jamais deux fois la meme video)

1. Le brief de l'agent contient tout `state/published.txt` (sujets et titres deja publies).
2. Avant publication, `validate_deliverable.py` rejette : meme `topic_key`, sujet similaire
   (>= 0.84), titre similaire (>= 0.90), ou meme SHA-256 que la video finale.
3. Apres upload, `state/published.json` + `state/published.txt` sont mis a jour et committes.
   Un run en echec ou en `dry_run` n'ecrit rien dans le registre.

## Contrat de livrable d'un run (`work/<id>/deliverable/`)

- `short.mp4` : H.264/yuv420p, 1080x1920, 24 ou 30 fps, AAC, 48–63 s, ~-14 LUFS, pas de noir >= 1 s.
- `thumbnail.jpg` : **1080x1920 (9:16)** JPEG < 2 Mo, + `thumbnail.json` (spec du design). Si l'API
  YouTube refuse une miniature verticale, l'upload fabrique une version 16:9 de secours.
- `meta.json` : `topic_key`, `topic_title`, `title` (<= 100 c.), `description` (<= 4900 c., >= 3
  hashtags dont `#Shorts`), `tags` (<= 500 c.), `sources` (>= 2 URL), `credits`, `duration_s`...
- `film/` : projet source Lemo-Opuscar (`index.html`, `build.sh`, `TREATMENT.md`, `CREDITS`,
  `FACTS.md`, `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `voice/`).
- `validation.json` et `publish_preview.json` / `upload_result.json` (ajoutes par le pipeline).

## Notes et limites

- **Freebuff CLI** : interactif uniquement → pilote tmux. Voir `docs/SETUP_FREEBUFF.md`.
  `FREEBUFF_REQUIRE_HIGH=1` rend bloquant le fait de ne pas voir `High` dans le pied de page.
- **Agents secondaires** : `AGENT_PROVIDER=opencode` ou `kilo` (ou `auto` : Freebuff puis OpenCode
  puis Kilo). Meme contrat de sortie, donc les quotas gratuits se combinent.
- **Styles ✦** (comic-history, manga-panels...) demandent un generateur d'images externe :
  evite-les pour l'instant, ils ne sont pas branches.
- **Images 100 % code** : pas de stock footage ni de generation video ; la qualite vient du
  scenario, du style, du son et du rythme.
- **Droits** : uniquement du contenu original, CC0/CC BY/OFL, sources citees dans `FACTS.md`.
- **Rendu 3D** : si un style 3D le demande, Lemo-Opuscar fournit three.js + post-traitement
  (`core/three/`) ; sur runner sans GPU, evite les styles WebGL lourds ou utilise
  `LEMO_ANGLE=swiftshader`.
- **Regles d'edition (brief)** : rythme rapide (12–20 plans, changement visuel toutes les 1,5–2,5 s),
  aucun HUD fixe (date/lieu/numero de piece), cartons date animes uniquement aux vrais changements,
  sous-titres mot-a-mot dynamiques, miniature 9:16.
