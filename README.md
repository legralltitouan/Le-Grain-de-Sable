# Shorts Factory — shorts YouTube automatises (Freebuff + Lemo-Opuscar + Qwen3-TTS)

Un pipeline complet, propre et optimise pour produire et publier **un YouTube Short par jour**
(~60 s, vertical 1080x1920, en francais) sur des **faits divers et mysteres documentes**,
sans jamais refaire deux fois le meme sujet.

Depot : <https://github.com/legralltitouan/Le-Grain-de-Sable>

```
GitHub Actions (cron 07:00 / 11:00 / 14:00 UTC ~ 8h/12h/15h Paris + workflow_dispatch)
│
├─ 0. guard        scripts/schedule_helper.py → ignore les filets si déjà publié aujourd'hui + calcule J+1 16:00 Paris
├─ 1. Setup        Node 22, Python 3.12, ffmpeg 7+, tmux, Lemo-Opuscar (+ Chromium), speech.cpp (Qwen3-TTS + ASR), Freebuff CLI
├─ 2. prepare      scripts/pipeline.py prepare → style suivant de la rotation (11 styles) → work/<run>/TASK.md
├─ 3. Production   scripts/agent_run.sh → Freebuff CLI pilote dans tmux (raisonnement Max)
│                    └─ l'agent realise le film avec Lemo-Opuscar :
│                       sujet neuf → recherche → TREATMENT.md → animation code 1080x1920
│                       → voix Qwen3-TTS (ryan / vivian ; tons varies, pauses des virgules, sans trous >= 1,5 s)
│                       → musique/foley → rendu headless → mix/mux -14 LUFS (grain adapte)
│                       → miniature verticale 1080x1920 (image peinte du sujet, sans texte) → meta.json → DONE
├─ 4. publish      scripts/validate_deliverable.py (format, duree, son, voix, miniature, meta, doublons)
│                    → scripts/upload_youtube.py (YouTube Data API v3, upload programme J+1 16h + miniature)
│                    → scripts/registry.py : state/published.json (source unique)
└─ 5. State        commit de state/rotation.json et state/published.json sur la branche active
```

## Arborescence

| Chemin | Role |
|---|---|
| `.github/workflows/shorts.yml` | cron + lancement manuel (dry_run, sujet impose, style, visibilite, agent) |
| `config/channel.json` | chaine, **rotation des 11 styles**, format, voix Qwen3-TTS, miniature 9:16, options YouTube, limites |
| `state/published.json` | **registre anti-doublon** (source unique de verite ; resume lisible genere dans `work/<run_id>/published_summary.txt`) |
| `prompts/freebuff_task.md` | brief de production complet (scenario, voix, rendu, controles, livrables) |
| `AGENTS.md`, `.agents/skills/lemo-opuscar/` | regles lues par l'agent (Freebuff, OpenCode, Kilo) + styles de la rotation |
| `scripts/pipeline.py` | orchestrateur : `prepare`, `publish` (validation + YouTube + registre), `status` |
| `scripts/agent_run.sh` | lance l'agent : Freebuff (tmux) par defaut, OpenCode / Kilo en option |
| `scripts/freebuff_ci.py` | pilote tmux du CLI Freebuff : boot, `/reasoning` Max (ou le plus haut niveau du modele), consigne courte vers `TASK.md`, boites d'admission (texte journalise, attente + nouvel essai), reprise `--continue`, arret net si quota Freebuff epuise (0:00 heures restantes), journal + captures, DONE |
| `scripts/seed_freebuff_ci.py` | installe les identifiants Freebuff depuis les secrets GitHub |
| `scripts/qwen_tts.py` | voix hors-ligne Qwen3-TTS (`ryan`, `vivian`) : prétraitement français parlé (virgules conservées), `delivery` varié (tons posés ralentis), 3 prises (ASR + naturelle proche du preset + sans trou >= 1,5 s), `--rate 0`, `--max-speed 1.28` |
| `scripts/schedule_helper.py` | calcul du créneau YouTube **demain 16:00 Europe/Paris** et vérification du filet quotidien (crons 8h / 12h / 15h) |
| `scripts/voice_check.py` | controle de la voix avec Qwen3-ASR (similarite texte/transcription) |
| `scripts/review_sheets.py` | revue de la video rendue : planches contact horodatees (toutes les 0,5 s), arrets en pleine resolution, alertes images quasi vides et plans fixes (passe 3 du `REVIEW.md`) ; l'audit dur est dans `motion_audit.py` (`audit_motion()`, bande sous-titre y > 0.72*H masquee, echec si aucun `shot`) |
| `scripts/make_thumbnail.py` | miniature verticale 1080x1920 : finalise l'image peinte du sujet (sans texte ni assombrissement) en JPEG < 2 Mo ; refuse une source plus petite que 1080x1920 |
| `scripts/validate_deliverable.py` | controle final bloquant avant publication (format, duree, son, meta, doublons, conformite du rendu) |
| `scripts/audio_qc.py` | controle du son : coupures totales, fin trop longue sans voix, niveau des pauses, debit de la voix, bruitages de transition (repetes, identiques ou trop forts) |
| `scripts/video_qc.py` | controle anti-diaporama : compare 5 images du mp4 au rendu HTML (`window.render(t)`) aux memes instants |
| `scripts/render_budget.py` | estime le temps de rendu en mode CI (4 vCPU, SwiftShader) avant de lancer `video.mjs` |
| `assets/kits/impasto/` | kit impasto CI : moteur du demo + planches en cache (~8x plus rapide, meme rendu) — voir `KIT.md` |
| `scripts/upload_youtube.py` | upload resumable + miniature + metadonnees (+ `--dry-run`) |
| `scripts/youtube_oauth.py` | assistant local pour obtenir le refresh token YouTube |
| `scripts/export_freebuff_creds.py` | exporte le jeton Freebuff local vers `.secrets/` (gitignore) |
| `scripts/install_speechcpp.sh`, `setup_lemo_ci.sh` | installations CI (speech.cpp + modeles Qwen, Lemo-Opuscar + sources des demos des styles + banques d'echantillons) |
| `docs/SETUP_*.md` | guides pas a pas : GitHub, YouTube, Freebuff/tmux |
| `docs/style-previews/` | apercus des styles (planches des pilotes + affiches des 11 styles) |
| `work/<run_id>/` | sortie d'un run (gitignore) : `TASK.md`, `deliverable/`, `logs/`, `DONE` |

## Demarrage rapide

1. **GitHub** : `docs/SETUP_GITHUB.md` (secrets, premier run `dry_run=true`).
2. **YouTube** : `docs/SETUP_YOUTUBE.md` (`python scripts/youtube_oauth.py --client-secrets ...`).
3. **Freebuff** : `docs/SETUP_FREEBUFF.md` (`python scripts/export_freebuff_creds.py` puis secret
   `FREEBUFF_CREDENTIALS_JSON`).
4. **Styles** : le short prend le style suivant de `style_rotation` dans `config/channel.json` :

   `urban-sketch` → `impasto` → `halftone-dossier` → `flat-space-explainer` → `crayon-book` →
   `paper-lantern` → `silkscreen-poster` → `vintage-collage` → `spy-titles` →
   `assembly-line-diagram` → `rubber-hose` → retour au debut.

   La rotation suit le curseur `state/rotation.json` : apres chaque run valide (simulation
   `dry_run` comprise), le curseur avance apres le style produit — les tests successifs passent
   donc par tous les styles dans l'ordre. Seules les publications reelles remplissent le registre
   anti-doublon `state/published.*`.

   Les apercus sont dans `docs/style-previews/` : planches des 4 pilotes (`pilote-*.jpg`), bandes
   demo verticales 24–28 s des 7 autres styles (`demo-*.jpg`, sources dans `work/demo-<slug>/` en
   local) et affiches des 11 styles (`style-*.jpg`).
   Pour ajouter un style : ajoute son slug au tableau. Pour en imposer un sur un run : champ
   `style` du workflow ou `--style <slug>` de `prepare`.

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

Sous Windows (Git Bash), indique le binaire speech.cpp si besoin :
`export SPEECH_BIN="C:/Users/<toi>/AppData/Local/Programs/speech/speech.exe"`.

Voix seules (exemple) :

```sh
python scripts/qwen_tts.py --lines work/<id>/voice/lines.json --out work/<id>/voice \
  --concat work/<id>/voice/narration.wav --voice ryan --language fr --force
python scripts/voice_check.py --lines work/<id>/voice/lines.json --voice-dir work/<id>/voice \
  --report work/<id>/voice/asr_report.json --language fr
```

## Voix (Qwen3-TTS : ryan, vivian)

- **Moteur : [Qwen3-TTS](https://github.com/nyosegawa/speech.cpp)** (`qwen3-tts-1.7b`, hors-ligne,
  GPU Vulkan si present, sinon CPU). Neuf voix disponibles ; le canal en utilise deux :
  - `ryan` : narrateur par defaut (homme) et voix des personnages masculins ;
  - `vivian` : voix feminine, 2 a 4 repliques courtes quand une femme parle.
  - `aiden` est ecarte (accent anglais et pauses longues).
- **Francais fluide** : chaque ligne est generee avec `--language fr` et une instruction de base
  (`voice.instruct` dans `config/channel.json`) qui impose un francais standard naturel.
- **Jeu par ligne** dans `voice/lines.json` :
  - `delivery` : `narration`, `normal`, `cri`, `suspense`, `doux`, `triste`, `colere`, `moqueur`,
    `murmure` et `peur` (`vivian` seulement). Chaque preset ajoute une direction de jeu a l'instruction
    et donne une vitesse par defaut. **Modes interdits avec `ryan` : `grave`, `murmure`, `peur`,
    `urgence`** (trop lents/robotiques, retour du 25/12) ; `grave` et `urgence` sont retires ;
  - `speed` : vitesse appliquee apres generation par `atempo` ffmpeg (0.9 a 1.25 ; 1.0 = rythme
    du modele, 0.94–0.96 = tons poses, 1.04–1.08 = action ; hauteur conservee) ;
  - `pause_before` / `pause_after` : blancs en secondes autour de la ligne (0 a 0.8 s), ajoutes a
    `narration.wav` et reportes dans `narration.json` ;
  - `voice`, `instruct`, `seed` : surcharges optionnelles.
- Sortie : `<id>.wav` mono 16 bits (silence coupe, vitesse appliquee), `dur.json` (duree de chaque
  ligne), `narration.wav` (piste concatenee avec les blancs) et `narration.json` (debut/fin de
  chaque ligne pour caler la timeline et les sous-titres).
- Verification : `scripts/voice_check.py` transcrit chaque ligne avec `qwen3-asr-0.6b` et compare
  au texte attendu (similarite >= 0.86), puis l'agent corrige `say` ou le jeu si besoin.
- Modeles : `scripts/install_speechcpp.sh --pull "qwen3-tts-1.7b qwen3-asr-0.6b"` (mis en cache par
  le workflow dans `~/.cache/speech.cpp`).

## Anti-doublon (jamais deux fois la meme video)

1. `gds prepare` genere `work/<run_id>/published_summary.txt` depuis `state/published.json`
   (sujets et titres deja publies) et le brief de l'agent y renvoie.
2. Avant publication, `validate_deliverable.py` rejette : meme `topic_key`, sujet/titre similaires
   (faux positifs sur slugs courts et anciens titres a 1 token exclus), recoupement annee/lieu/entites/
   domaines de sources, ou meme SHA-256 que la video finale.
3. Apres upload, `state/published.json` (schema v2, idempotent sur `run_id` et `youtube_video_id`)
   est mis a jour et commite ; le curseur `state/rotation.json` n'avance qu'apres un upload reussi
   (jamais en `dry_run` sans `--advance-rotation`).

## Contrat de livrable d'un run (`work/<id>/deliverable/`)

- `short.mp4` : H.264/yuv420p, 1080x1920, 24 ou 30 fps, AAC, 48–63 s, ~-14 LUFS, pas de noir >= 1 s,
  aucune coupure totale du son (>= 0,3 s sous -50 dB), derniere ligne de voix <= 3,8 s avant la fin.
- `thumbnail.jpg` : **1080x1920 (9:16)** JPEG < 2 Mo : image peinte du sujet dans le style du film, **sans
  texte ni assombrissement** (retour du run 15), + `thumbnail.json` (`art`, `style`, `subject`, `scene`).
  Si l'API YouTube refuse une miniature verticale, l'upload fabrique une version 16:9 de secours.
- `meta.json` : `topic_key`, `topic_title`, `title` (<= 100 c.), `description` (<= 4900 c., >= 3
  hashtags dont `#Shorts`), `tags` (<= 500 c.), `sources` (>= 2 URL), `credits`, `duration_s`...
- `film/` : projet source Lemo-Opuscar (`index.html`, `build.sh`, `events.json`, `TREATMENT.md`, `CREDITS`,
  `FACTS.md`, `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `voice/`).
- `validation.json` et `publish_preview.json` / `upload_result.json` (ajoutes par le pipeline).

## Notes et limites

- **Freebuff CLI** : interactif uniquement → pilote tmux. Voir `docs/SETUP_FREEBUFF.md`.
  `FREEBUFF_EFFORT` choisit le niveau vise (defaut `Max` ; si le modele ne l'offre pas, le plus haut
  niveau de son echelle est pris) et `FREEBUFF_REQUIRE_EFFORT=1` rend bloquant le fait de ne pas voir
  ce niveau dans le pied de page.
- **Agents secondaires** : `AGENT_PROVIDER=opencode` ou `kilo` (ou `auto` : Freebuff puis OpenCode
  puis Kilo). Meme contrat de sortie, donc les quotas gratuits se combinent.
- **Styles ✦** (comic-history, manga-panels, text-flash-cuts) demandent un generateur d'images
  externe : evite-les, ils ne sont pas branches. Les 11 styles de la rotation sont 100 % code.
- **Images 100 % code** : pas de stock footage ni de generation video ; la qualite vient du
  scenario, du style, du son et du rythme.
- **Droits** : uniquement du contenu original, CC0/CC BY/OFL, sources citees dans `FACTS.md`.
- **Rendu 3D** : si un style 3D le demande, Lemo-Opuscar fournit three.js + post-traitement
  (`core/three/`) ; sur runner sans GPU, evite les styles WebGL lourds ou utilise
  `LEMO_ANGLE=swiftshader`.
- **Regles d'edition (brief)** : rythme rapide (12–20 plans, changement visuel toutes les 1,5–2,5 s),
  aucun HUD fixe (date/lieu/numero de piece), cartons date animes uniquement aux vrais changements,
  instrument natif du style seulement s'il est clair, vrai et bref, pertinence des plans (l'image
  montre ce que la voix dit) et schemas legendes, sous-titres mot-a-mot dynamiques (design du demo,
  mot actif par couleur ou fin trait, jamais de boite translucide), miniature 9:16.
- **Qualite = niveau des demos** : le brief impose de reprendre les briques techniques du demo du style
  (moteur, sous-titres, `audio/score.py`, `foley.py`, `mix.py`) ; le workflow installe les sources des
  demos des styles de la rotation et les banques d'echantillons (`core/audio/instruments/`).
  Son : musique dans la palette du style, ambiance du lieu, foley varie et discret, aucun bruit continu
  (plume en boucle), aucune coupure totale, pas de longue fin sans voix, musique >= 12 dB sous la voix
  pendant les lignes et <= voix - 9 dB dans les pauses (verifie par `audio_qc.py` + `mix_report.json`).
  **Bruitages de transition : rares et varies** (defauts runs 8 et 9 : meme raclette + whoosh sur les 14
  transitions du film au run 8 ; 18 whoosh, un par transition, au run 9, RMS −20,7 dBFS moyen et pics au
  niveau de la voix) : au plus 1 transition sur 3 avec un bruit, jamais deux
  fois le meme de suite, matiere/duree/hauteur variees, RMS <= musique des pauses + 3 dB, pic <= pic de
  la voix - 6 dB (`shot` dans `events.json`, `voice_peak_db` + `foley_events` dans `mix_report.json`,
  verifies par `audio_qc.py` et le validateur). Verifie en reel au run 10 (spy-titles) : 5 bruitages sur
  15 transitions, 5 types differents, RMS −32 dBFS (musique des pauses −33), pics <= −10,7 dBFS (voix −1,5).
  Verifie en reel au run 11 (assembly-line-diagram) : 4 bruitages sur 18 transitions, 4 types differents,
  RMS −29,4 dBFS (musique des pauses −30,1), pics <= −12,2 dBFS (voix −3,0) ; voix >= 11,8 dB au-dessus
  de la musique, pauses a −10,9 dB, foley −6,4 dB sous la musique.
  Verifie en reel au run 12 (rubber-hose) : 3 bruitages sur 14 transitions, 3 types differents,
  RMS −38,3 dBFS (musique des pauses −25,9), pics <= −21,8 dBFS (voix +3,6 dBFS) ; voix >= 13,0 dB
  au-dessus de la musique, pauses a −10,2 dB, foley tres discret.
- **Voix naturelle et expressive (echantillons valides du 21/12)** : `--rate 0` (pas de calage force),
  instruction de base `Speak fluent standard French with a natural French accent... Never speak English`
  et presets `delivery` repris des echantillons (narration, normal, cri, suspense, doux, triste, colere,
  moqueur ; `murmure` et `peur` reserves a `vivian` ; tons poses ralentis x0.95–0.96). `grave` et
  `urgence` sont retires et `murmure`/`peur` sont interdits avec `ryan`. Les virgules et les points sont
  conserves : le modele y place ses pauses naturelles (0,2–0,8 s). Le validateur refuse une voix trop lente
  (debit median < 3,0 syll/s, ligne < 1,6 syll/s ou > 6,0 s) ou un trou interne >= 1,5 s
  (`film/voice/pause_report.json`, bloquant : toute ligne `choppy` est coupee en deux). Chaque ligne est
  generee en 3 prises ; acceleration plafonnee a x1.28, refus au-dela de x1.32. Voix : `ryan` narrateur,
  `vivian` pour 2 a 4 repliques feminines courtes quand une femme parle (`aiden` ecarte : accent anglais).
- **Animation sans bug** : personnages complets et colores des le premier plan, poses credibles
  (chute = pose au sol dediee), figurants dessines proprement (jamais de batons/blobs), transitions
  qui atterrissent sur la premiere image du plan suivant ; 8 a 10 stills relus avant DONE.
- **Rien dans le vide, rien en morceaux (defauts run 10, spy-titles)** : chaque objet est pose, accroche
  ou tenu (pas de meuble sans plateau, de pieds dans le vide, de bateau au-dessus de la ligne d'eau, de
  rayon qui ne part pas de sa lampe, de forme coloree orpheline) ; un objet-cle montre sa silhouette
  complete (corps + poignee + attaches) et reste lisible sur fond sombre (support papier clair ou liseré
  >= 6 px) ; aucun element cle coupe par le bord (marge >= 60 px, zoom max compris) ; un lieu recurrent
  garde la meme silhouette ; un mot une seule fois par plan.
- **Rien dans le vide, rien en morceaux (defauts run 11, assembly-line-diagram)** : couvercle de malle
  et cadre vide flottant en l'air (S09, S04), vitre flottante qui passait sur le tableau voisin (S12),
  feuille du gendarme hors de la cellule (S07), plaque « LA VITRE » sur le tableau voisin, enseigne
  « ANTIQUITÉS » restant au-dessus de l'Uffizi (S16), antiquaire a moitie cache par une caisse (S14),
  calendrier 1911 apres 1913 (S11), pans de papier nu (S04, S07, S12), pullback de S17 sur ~1 s de papier
  nu, carte finale S18 masquee par le sous-titre, locomotive coupee par le bord du bandeau (S13), coupe
  au milieu de la ligne l13 (S16), film a 49,75 s pour une cible de 58 s. Regles ajoutees au brief :
  partie mobile attachee (charniere/pivot), objet tenu qui touche la main, rien qui flotte ni ne disparait
  en l'air, plaque >= 30 px des autres objets, un personnage entier ou franchement derriere, accessoire
  de temps monotone, pas de papier nu > 0,3 s (surtout en pullback), carte finale entiere au-dessus du
  sous-titre, coupe au debut d'une ligne, vise 53–60 s.
- **Textes lisibles et sous-titres stables (defauts run 12, rubber-hose)** : police Limelight sous
  48 px qui colle les lettres (journal S06, enseigne S10, registre S11, plaque S12, note S14, cartons
  date), sous-titre de S08 place a y ≈ 1122 au lieu de 1470, bras du journal S06 qui depassent sous
  le sous-titre, deux gants empiles et bras croises sur la machine a ecrire S15, doigt du bobby S03
  qui touche la voiture, contenu de la bulle S09 hors contour, pages volantes S10 devant le carton
  date, pied de lit S02 et anneau du fond S07/S08 coupes au bord. Regles ajoutees au brief : aucun
  mot avec des lettres collees (interlettrage ou police de texte pour les petits corps, relecture
  1:1), sous-titre a hauteur basse fixe, aucun bras/tuyau sous le sous-titre, une main par zone sur un
  objet, doigt a >= 20 px, contenu de bulle a l'interieur, pages volantes derriere le carton.
- **Meme process qu'en local (revue visuelle)** : `TREATMENT.md` d'abord, puis look (3 images de style
  ou planche de modele regardees), puis images cles `film/out/keys/passe1/` (>= 12 jpg) regardees avec
  l'outil de lecture d'images, defauts notes dans `film/out/REVIEW.md`, corriges, `film/out/keys/passe2/`
  (>= 4 jpg) relues, `VERDICT: OK`, et seulement ensuite le rendu complet. Puis **revue de la video rendue**
  (passe 3) : `review_sheets.py` extrait des images toutes les 0,5 s (planches `film/out/revue_video/`)
  et des arrets (`keys/passe3/`), l'agent les regarde, corrige, re-rend, re-extrait (passe 4, 5...) jusqu'a
  une passe sans defaut ; chaque plan doit etre lisible des sa premiere image (pas de papier nu au debut,
  defaut run 9 S06/S12). Journal `work/<run>/JOURNAL.md`.
  Le validateur exige `REVIEW.md` (passes 1, 2 et 3, section `Test du spectateur`, releve de l'instrument/HUD,
  `VERDICT: OK` apres la passe 3), `out/look/` (>= 2 jpg), `keys/passe1/` (>= 12 jpg), `keys/passe2/` (>= 4 jpg),
  `keys/passe3/` (>= 6 jpg), `revue_video/` (>= 3 planches) et le journal.
- **Anti-film fixe / vide (run 14, impasto)** : le validateur mesure aussi le `short.mp4` (`motion_audit.audit_motion`,
  bande sous-titre `y > 0.72 * H` masquee, echec si `events.json` n'a aucun `shot`) :
  il refuse un film lent (plus de 25 % des plans quasi fixes : mouvement debut/fin < 3), les plages fixes
  (>= 2,5 s ou > 12 % du film) et les images quasi unies (ecart-type < 11). Le brief interdit de reutiliser une
  meme planche avec un pan pour remplir le film (10 tableaux distincts minimum), exige un vrai mouvement et une
  matiere peinte dans chaque plan, et une revue honnete (pas de `REVIEW.md` « plausible » pour cocher les compteurs).
- **Anti-diaporama** : le mp4 doit etre le rendu image par image du film HTML par `video.mjs` (24/30 i/s).
  Le validateur re-rend 5 images du film HTML au hasard et les compare aux images du mp4 (ecart normalise
  median <= 0,20, max <= 0,35) : un diaporama d'images cles fixes + zoom/pan ffmpeg, des sous-titres figes
  ou une video etrangere sont refuses. Le brief interdit explicitement ce contournement.
- **Pilote Freebuff (CI)** : depot public = 4 vCPU, 16 Go RAM, budget agent 5 h (job 6 h max,
  `AGENT_TIMEOUT_SEC=18000`). Boites d'admission journalisees (texte) et gerees : `retry` = Entree +
  attentes croissantes, `choose another model` (limite de sessions) = Echap + pause puis nouvel envoi
  (modele inchange : DeepSeek V4.1 Flash, raisonnement Max), `take over` = attente puis prise en main.
  Le pilote lit le vrai pied de page du chat (`/model to change` + `Chat:`) et verifie le modele actif au
  demarrage, a chaque reprise et apres l'envoi : si ce n'est pas `DeepSeek V4.1 Flash` (jamais `Efficient`),
  il tente `/model` puis s'arrete (`FREEBUFF_REQUIRE_MODEL=1`, defaut) au lieu de tourner 3 h sur un modele
  gratuit sans lecture d'images (run 14 : `Beam 1.0`, 3 h pour un film refuse).
  Arret sans DONE ou session terminee = reprise avec `freebuff --continue` (conversation restauree).
- **Budget de rendu CI** : 4 vCPU sans GPU. Mesures sur runner 2 vCPU (pessimistes) : moteur impasto du
  demo ss=2 ~19 s/image (impossible), ss=1 ~6-8 s/image, kit impasto a planches bakees ~1,5-2 s/image,
  canvas 2D leger 0,1-0,5 s/image ; style WebGL lourd (crayon-book) sur SwiftShader ~2 s/image seul,
  les 4 workers n'accelerent pas (les 4 vCPU sont deja satures). L'agent lance
  `scripts/render_budget.py --film <film>` avant `video.mjs` : le script mesure une image seule puis un
  sondage parallele, affiche une fourchette et le nombre de workers recommande ; il doit afficher
  BUDGET RENDU : OK (estimation <= 45 min). Le rendu complet demarre des que le film est stable
  (au plus tard T+100 min) ; le pilote affiche la progression de `logs/video.log` dans le journal.
- **Kit impasto** : pour le style `impasto` (WebGL lourd), le brief impose `assets/kits/impasto/`
  (moteur du demo + `bake()` / `drawBaked()` : planches fixes peintes une fois en 2x, cachees, puis
  rejouees chaque image avec la camera ; coups animes via `drawNow`). Meme rendu que le demo/pilote,
  1080x1920 a 24 i/s tenable en CI.
