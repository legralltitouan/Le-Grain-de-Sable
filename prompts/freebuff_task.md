# MISSION DE PRODUCTION — {{CHANNEL_NAME}} — run `{{RUN_ID}}`

Tu es le **directeur artistique et realisateur** d'un YouTube Short francais de ~60 secondes.
Tu produis **un film complet, original et professionnel**, de bout en bout, dans ce depot.
Date : {{DATE}}. Mode : {{MODE}}. Duree cible : **{{DURATION_TARGET}} s** (accepte : {{DURATION_MIN}}–{{DURATION_MAX}} s).

## 0. Regles absolues (a respecter sans exception)

- **Sujet neuf** : ne refais JAMAIS un sujet du registre ci-dessous. Verifie aussi les titres.
- **Tout ton travail va dans `{{RUN_DIR}}/`** (chemin absolu : `{{RUN_DIR_ABS}}`).
  Tu ne modifies jamais `state/`, `config/`, `scripts/`, `.github/`, `AGENTS.md`, ni ce fichier.
  Tu ne fais aucun `git add/commit/push`, tu ne publies rien sur YouTube.
- **Tu ne me demandes rien** : personne ne repond en CI. Prends les meilleures decisions seul.
- **Derniere action obligatoire** : quand tout est valide, execute `touch {{RUN_DIR}}/DONE`
  (ou `printf 'ok\n' > {{RUN_DIR}}/DONE`) via l'outil shell. Si la mission est impossible,
  ecris la raison dans `{{RUN_DIR}}/FAILED`.
- **Qualite avant vitesse**. Le resultat doit etre **dynamique, captivant, immersif** et donner
  l'impression d'un vrai film, pas d'une presentation de texte. Chaque seconde doit se passer
  quelque chose.
- **Interdits visuels (non negociables)** :
  - **Aucun HUD fixe ni bandeau permanent** : pas de date, lieu ou compteur affiche en continu
    (haut, bas ou coin). Pas de « PIECE 03 », « PIECE 06 », « DOSSIER N° ... », numero de plan,
    de chapitre ou de page en permanence.
  - **Les dates / lieux / epoques n'apparaissent que ponctuellement**, lors d'un vrai changement
    (de date, d'epoque ou de lieu), sous forme de **carton anime** : entree animee (0,25–0,4 s),
    tenue courte (1,2–2 s maximum), sortie animee. Une a deux fois dans le film au maximum.
    Un element natif du style (ex. le ruban d'echelle de `flat-space-explainer`) est autorise.
  - **Aucun sous-titre statique** : voir 2.1 (sous-titres mot-a-mot dynamiques).

## 1. Sujet (fait divers / affaire / mystere documente)

{{TOPIC_DIRECTIVE}}

Choisis un fait divers, une affaire classee ou un mystere historique **documente et fascinant**,
avec un vrai retournement ou une vraie question, et **tres bien illustrable en animation code**
(objet, lieu, carte, silhouette, lettre, photo d'epoque stylisee...). Evite : sujets actuels
sensibles, victimes recentes nommees, allegations non prouvees, contenus choquants ou gore,
tout ce qui ressemble a un sujet deja publie. Formule le mystere sans affirmer de fausses
accusations : distingue les faits etablis des hypotheses.

Fais une vraie recherche web (outil web/recherche ou `curl`) et garde **au moins 3 sources fiables**
(archives, presse reconnue, livres, encyclopedies, musees). Note dans
`{{RUN_DIR}}/deliverable/film/FACTS.md` chaque fait important avec sa source (URL + citation courte).

## 2. Contraintes de format

- **Vertical 1080x1920, {{FPS}} fps** (si `STYLE.md` impose 30 fps, garde 24 ou 30 : les deux sont acceptes).
- **Duree finale entre {{DURATION_MIN}} et {{DURATION_MAX}} s** (vise {{DURATION_TARGET}} s).

### 2.1 Narration et voix (Qwen3-TTS : ryan, aiden, vivian)
- **Narration francaise, fluide et naturelle** avec Qwen3-TTS (`{{VOICE_MODEL}}`, langue `fr`,
  instruction de base qui impose un francais standard sans accent anglais). **8 a 12 lignes**,
  **90 a 110 mots au total** : phrases courtes, vives, une idee par ligne. Vise **42–50 s de parole**
  (calibre sur `narration.json` / `dur.json` : la duree varie ; resserre les lignes ou ajuste `speed`).
- **Trois voix pertinentes** (change de voix seulement quand le recit le justifie, 2 a 4 lignes max,
  sinon on perd le fil) :
  - `{{SPEAKER}}` (`ryan` par defaut : homme, voix dynamique au rythme soutenu) = narrateur ;
  - `aiden` (homme clair et solaire) = replique d'un personnage masculin, temoin, confession, alerte ;
  - `vivian` (femme jeune, lumineuse et mordante) = replique d'un personnage feminin, victime, lettre.
- **Jouer chaque ligne** : le narrateur ne lit pas un texte, il raconte. Chaque ligne recoit un
  `delivery` (ton) pertinent :
  `narration` (defaut), `normal`, `murmure` (secret, confidence), `cri` (panique, ordre),
  `urgence` (action, poursuite), `peur` (effroi, souffle court), `suspense` (bas, lent, tenu),
  `grave` (solennel, verdict), `doux` (tendre, intime), `triste` (abattu), `colere` (rage froide),
  `moqueur` (suffisant, ironique).
  Exemple : la confession d'un temoin en `murmure`, l'alerte d'un marin en `cri`, le retournement
  en `suspense`, la chute en `grave`. Un cri ou un murmure doit etre justifie par la scene.
- **Vitesse** : `speed` (1.0 = normal ; 0.85–0.95 plus lent, 1.05–1.18 plus rapide) est applique
  automatiquement (atempo, hauteur conservee). Chaque preset `delivery` a une vitesse par defaut ;
  `speed` la surcharge ligne par ligne. Accelere dans l'action, ralentis sur le retournement.
- **Blancs** : `pause_before` / `pause_after` en secondes (0 a 0.8 s) pour marquer un silence
  dramatique avant ou apres une ligne (ex. 0.45 s avant une revelation). Entre deux lignes, le
  silence de base est `gap_s` ({{GAP_S}} s). Jamais plus de 1 s sans voix ni mouvement.

### 2.2 Sous-titres incrustes **dynamiques** (mot-a-mot)
- Style « Shorts » vivant : **groupes de 2 a 5 mots** en gros, gras, tres lisibles, dans une
  typographie coherente avec le style. Le **mot en train d'etre prononce est surligne** (boite de
  couleur, changement de couleur ou leger pop d'echelle), et le groupe **entre avec une animation**
  (pop, glisse, rebond leger) ; les mots deja dits restent lisibles.
- Chaque replique (texte de `lines.json`) reste affichee pendant **toute sa duree** (pour `readcheck` :
  le texte entier d'une replique doit rester visible au moins 1,8 s et jusqu'a la fin de la ligne) ;
  a l'interieur, le surlignage avance mot par mot (proportionnellement aux syllables / lettres si tu
  n'as pas de timestamps par mot). Si une ligne depasse ~55 caracteres, coupe-la en 2 cues.
- Position : **varie selon les plans** pour ne jamais masquer le sujet (bas, tiers bas, cote libre),
  toujours dans la zone sure : x entre 80 et 1000, y entre 1050 et 1620 (l'interface YouTube masque
  le bas et le bord droit). Contraste fort (contour ou boite), jamais de sous-titre gris peu lisible.
- Exporte aussi `subtitles_fr.srt` dans le dossier du film.

### 2.3 Son
- Narration + musique originale (synthetisee ou echantillons libres) + foley. Loudness finale
  **≈ -14 LUFS** (gerie par `core/render/mux.sh`). Musique rythmee, qui monte, avec 2 vrais silences
  courts (0,4–0,8 s) places avant un retournement ou un mot cle — pas de longues plages mortes.

### 2.4 Droits
- **Aucun element protege** : pas de logo, photo, police ou musique sous copyright. Uniquement
  du code, du CC0 / CC BY / OFL (liste tout dans `CREDITS`), et tes propres dessins.
- **Aucune mention LemoLab / Lemo-Opuscar** a l'ecran ni dans la voix.

## 3. Style visuel impose

Style Lemo-Opuscar : **`{{STYLE}}`**
- Lis attentivement : `{{LIB}}/styles/{{STYLE}}/STYLE.md` (invariants : palette, typo, matiere, mouvements, son, pieges).
- Puis `{{LIB}}/DIRECTOR.md` et `{{LIB}}/TECHNIQUE.md`.
- Le demo du style (`{{LIB}}/styles/{{STYLE}}/DEMO.md`, `demo/`) ne sert qu'a apprendre des techniques,
  **jamais** a reprendre son histoire, ses plans, sa structure ou son rythme. Ne le lis qu'apres avoir ecrit ton `TREATMENT.md`.
- Adapte la composition au **vertical 1080x1920** : le style reste reconnaissable, la mise en page est verticale.
- Ne construis rien dans `{{LIB}}/styles/` : copie les briques utiles dans ton dossier de film.
- Si le demo du style contient un HUD fixe ou une numerotation de pieces, **ne le reprends pas** (regle 0).

## 4. Pipeline de production impose

Utilise `$LIB={{LIB}}`. Python pipeline : `{{PY}}`. Les outils Lemo tournent depuis `$LIB` avec le chemin absolu du film.

### 4.1 Traitement (avant tout code)
Ecris `{{RUN_DIR}}/deliverable/film/TREATMENT.md` : 3 structures candidates puis ton choix,
logline, arc (accroche dans les **1,5 premiere seconde** → mise en place → retournement → fin qui fait echo),
benchmark (ce qu'on apprend / ce qu'on ne prend pas), **shot list de 12 a 20 plans** (cadrage, angle,
mouvement, duree, action, raison), beat sheet seconde par seconde, cue map musicale, table de sound design,
plan des voix (quelle voix, quel `delivery`, quelle vitesse, quels blancs par ligne), design typographique et des sous-titres
(position, couleur du mot actif, animation), cartons date (1–2 maximum, avec leur animation).

### 4.2 Voix Qwen3-TTS (obligatoire)
1. Ecris `{{RUN_DIR}}/voice/lines.json` : liste d'objets
   `{"id":"l01","text":"...","say":"...","voice":"ryan","delivery":"narration","speed":1.0,"pause_after":0.25}`.
   - `text` = sous-titre affiche (chiffres en chiffres). `say` = texte prononce (nombres ecrits en toutes lettres, noms propres simplifies pour une prononciation francaise propre).
   - `voice` : `{{SPEAKER}}` (narrateur), `aiden` (homme), `vivian` (femme). `delivery` : ton (tableau 2.1). `speed` : optionnel (surcharge la vitesse du preset). `pause_before` / `pause_after` : optionnels, en secondes. `instruct` : optionnel, precision de jeu en anglais. `seed` : optionnel, pour rejouer une prise identique.
   - Une ligne = une phrase courte (1,5–5 s). Ordonne les lignes dans l'ordre de narration.
   - Plan de voix : note dans `TREATMENT.md`, pour chaque ligne, la voix, le ton, la vitesse et les blancs choisis (et pourquoi).
2. Genere la voix :
   ```sh
   {{TTS_CMD}}
   ```
   Toutes les options : `--lines FILE --out DIR --concat out.wav --model {{VOICE_MODEL}} --voice {{SPEAKER}} --language fr --instruct "..." --speed 1.0 --gap {{GAP_S}} --threads {{WORKERS}} [--force]`.
   Sortie : `<id>.wav` par ligne (silence coupe, vitesse appliquee), `dur.json` (duree de chaque ligne),
   `narration.wav` (piste concatenee avec les blancs) et `narration.json` (debut/fin de chaque ligne
   sur la piste concatenee : utilise-le pour caler la timeline et les sous-titres).
   Les presets `delivery` ajoutent leur direction de jeu a l'instruction de base ; `instruct` par ligne ajoute une precision.
3. Verifie la voix :
   ```sh
   {{PY}} scripts/voice_check.py --lines {{RUN_DIR}}/voice/lines.json --voice-dir {{RUN_DIR}}/voice --report {{RUN_DIR}}/voice/asr_report.json --language fr
   ```
   Corrige les lignes mal prononcees : reecris `say` (ex. « Mary Celeste » -> « Mari Celeste »), change `seed` ou `delivery`, puis regenere avec `--force` jusqu'a un rapport propre. Verifie aussi qu'aucune ligne ne sonne anglaise.
4. **Construis la timeline a partir des durees reelles** (`dur.json` + `narration.json`) : la voix dicte le rythme des plans. Les blancs de `pause_before` / `pause_after` sont des respirations : l'image continue de bouger. Aucun temps mort : les plans se coupent sur les accents de la voix, pas apres.

### 4.3 Image (100 % code)
- `{{RUN_DIR}}/deliverable/film/index.html` expose `window.DUR`, `window.render(t)`, `window.READY`, `window.EV`, `window.TEXTS(t)`.
  Determine, sans etat cache, sans `Date.now()` ni `Math.random()` non seede.
- Outils de rendu (depuis `$LIB`) :
  ```sh
  cd "$LIB"
  node core/render/still.mjs "{{RUN_DIR_ABS}}/deliverable/film" 1.5 8 20 40 55 --size 1080x1920
  node core/render/events.mjs "{{RUN_DIR_ABS}}/deliverable/film" --size 1080x1920
  node core/render/readcheck.mjs "{{RUN_DIR_ABS}}/deliverable/film" --size 1080x1920
  node core/render/video.mjs "{{RUN_DIR_ABS}}/deliverable/film" --fps {{FPS}} --workers {{WORKERS}} --size 1080x1920 --out "{{RUN_DIR_ABS}}/deliverable/film/out/video.mp4"
  ```
- Regarde les stills (lis les images) et fais **au moins 2 planches contact** (`core/render/sheet.py`) avant de valider.
  Corrige ce qui est trop petit, trop sombre, illisible ou hors cadre. Puis fais une seule passe de corrections groupee.

### 4.4 Musique, foley, mix, mux
- `mix.py` dans le dossier du film : narration (fichiers `<id>.wav` / piste concatenee) + score original + foley,
  cale sur `EV` / la timeline, avec silences dramatiques et transitions sonores. Ecris `out/mix.wav` (stereo 48 kHz, 16-bit ou float).
- Masterisation :
  ```sh
  cd "$LIB"
  LEMO_COLOR=bt709 sh core/render/mux.sh "{{RUN_DIR_ABS}}/deliverable/film/out/video.mp4" "{{RUN_DIR_ABS}}/deliverable/film/out/mix.wav" "{{RUN_DIR_ABS}}/deliverable/film/final.mp4" {{FPS}} <grain du style>
  ```
  (`LEMO_COLOR=bt709` est obligatoire : il produit du `yuv420p` compatible YouTube et validateur.)
- Le film final doit etre **H.264 / yuv420p / 1080x1920 / AAC**, duree {{DURATION_MIN}}–{{DURATION_MAX}} s, loudness ≈ -14 LUFS, pas de frame noire.
- `build.sh` dans le dossier du film doit rejouer toute la production (voix deja generee ou non, rendu, mix, mux) avec `LIB=${LIB:-$HOME/lemo-opuscar}`.

### 4.5 Livrables exacts dans `{{RUN_DIR}}/deliverable/`
| Fichier | Contenu |
|---|---|
| `short.mp4` | le film final masterise (copie exacte de `film/final.mp4`) |
| `thumbnail.jpg` | miniature **verticale 9:16 — 1080x1920** JPEG < 2 Mo, design dedie (voir 4.6) |
| `thumbnail.json` | la specification passee a `make_thumbnail.py` |
| `meta.json` | metadonnees YouTube (voir 4.7) |
| `film/` | projet source complet : `index.html`, `build.sh`, `TREATMENT.md`, `CREDITS`, `FACTS.md`, `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `out/` (video, mix), `voice/` (lines.json, dur.json, wavs, narration.wav, narration.json) |

### 4.6 Miniature verticale 9:16 (design dedie, pas une capture brute)
1. Extrais 2–3 images fortes du film **sans texte incruste ni sous-titre** si possible (`ffmpeg -ss <t> -i short.mp4 -frames:v 1 -q:v 2 frame.jpg`).
2. Choisis celle qui raconte l'histoire au premier regard (gros plan, contraste, regard/silhouette/objet).
3. Compose la miniature 1080x1920 avec le generateur fourni :
   ```sh
   {{PY}} scripts/make_thumbnail.py --spec {{RUN_DIR}}/deliverable/thumbnail.json --out {{RUN_DIR}}/deliverable/thumbnail.jpg
   ```
   Spec : `{"frame":"<image verticale 1080x1920>","kicker":"L'AFFAIRE EN 60 SECONDES","title":"LIGNE 1\nLIGNE 2","highlight":"MOT","footline":"phrase de 3 a 7 mots","accent":"#FFD23F","focus":[0.5,0.42],"zoom":1.06}`.
   - `title` : 2 a 5 mots maximum, enormes, lisibles en tout petit. `highlight` = un mot du titre mis en couleur d'accent.
   - `footline` : une promesse courte (ex. "10 disparus. Aucune trace."). Pas de mensonge ni de clique-bait vulgaire.
   - Le generateur place le kicker en haut et le titre dans la partie basse, au-dessus de la zone sure (260 px).
4. **Regarde l'image** (lis le JPEG) et verifie : format 1080x1920, contraste, texte dans le cadre, rien de coupe, visage/objet cle visible, pas de texte parasite du film derriere le titre. Itere si besoin.

### 4.7 `meta.json` (contrat strict — tout en francais, sans balises HTML)
```json
{
  "topic_key": "slug-court-du-sujet",
  "topic_title": "Titre du sujet en quelques mots",
  "title": "Titre YouTube accrocheur (<= 100 caracteres, sans < >)",
  "description": "Accroche (2 phrases)\\n\\nResume (2-4 phrases)\\n\\nSources :\\n- https://...\\n- https://...\\n\\n#Shorts #FaitDivers #Mystere",
  "tags": ["fait divers", "mystere", "histoire vraie", "enquete", "..."],
  "hashtags": ["#Shorts", "#FaitDivers", "#Mystere"],
  "hook": "la phrase d'accroche des 2 premieres secondes",
  "thumbnail_text": "le texte principal de la miniature",
  "language": "fr",
  "duration_s": 58.2,
  "style": "{{STYLE}}",
  "voice": "qwen3-tts / {{SPEAKER}} (+ aiden, vivian)",
  "sources": ["https://source1", "https://source2", "https://source3"],
  "credits": "voix Qwen3-TTS (qwen3-tts-1.7b, speech.cpp) ; polices OFL ... ; echantillons CC0 ..."
}
```
Regles : `title` <= 100 caracteres ; `description` <= 4900 caracteres et contient au moins 3 hashtags dont `#Shorts` ;
`tags` <= 500 caracteres au total (virgules comprises) ; `sources` >= 3 URLs http(s) ; `topic_key` en minuscules,
chiffres et tirets uniquement. Ajoute `#Shorts` en premiere position des hashtags de la description.

### 4.8 Validation finale (obligatoire)
```sh
{{PY}} scripts/validate_deliverable.py --run-dir {{RUN_DIR}}
```
Doit afficher **PASS** (code 0). Corrige tout echec (format, duree, loudness, meta, miniature 1080x1920, doublons).
Verifie aussi toi-meme : lis la planche contact finale, verifie la voix (ASR), les sous-titres (lis 3 stills a des
moments differents pour voir le mot surligne), l'absence de HUD fixe, et `readcheck`. Range tes scripts intermediaires
dans `{{RUN_DIR}}/` (pas dans `deliverable/`).
Quand PASS et que tu as relu une derniere fois les livrables : `touch {{RUN_DIR}}/DONE`.

## 5. Configuration du canal

```json
{{CONFIG_JSON}}
```

## 6. Registre des videos deja publiees (interdiction de reutiliser)

```text
{{REGISTRY_TXT}}
```

## 7. Rappels de direction (Lemo-Opuscar)

- **Accroche en 1,5 seconde** : une image forte + une phrase qui pose la question. Pas de generique lent,
  pas de logo, pas de titre d'ouverture qui traine.
- Un sujet, un objectif, un retournement, une fin qui fait echo au debut.
- **Rythme soutenu** : 12 a 20 plans ; un changement visuel (coupe, mouvement, revelation, apparition)
  toutes les **1,5 a 2,5 s** ; aucun plan immobile plus de 2,5 s. Les coupes tombent sur les accents
  de la voix. Alterne plans larges, gros plans, inserts, cartes, schemas.
- **Transitions variees et expressives** (jamais un simple fondu partout) : coupe nette, whip-pan, match cut,
  traversee par un objet, flash, zoom-punch, rideau de couleur — choisies dans le vocabulaire du style.
- Au moins 5 mouvements de camera differents (push, pull, pan, zoom, parallaxe, focus, rotation, tracking...).
  Chaque plan a une raison ; chaque plan a une micro-animation permanente (respiration, particules, grain, derive).
- **Plans ameliores** : montre l'action par l'image (objets, gestes, silences, reactions) plutot que de la
  commenter en texte. Un objet-cle = un plan dedie, un gros plan, un insert.
- Varie le rythme : rapide, respiration courte, acceleration, silence avant le retournement.
- Chaque action visible a un son. Trois couches : ambiance, foley, musique. Evite les longues plages sans voix :
  si la voix s'arrete, c'est court (0,3–0,8 s) et l'image bouge.
- **Pas de HUD fixe** (date, lieu, compteur, numero de piece) ; cartons date/lieu animes seulement aux vrais
  changements (1–2 max).
- **Sous-titres mot-a-mot dynamiques** : lisibles, contraste fort, mot actif surligne, position adaptee au plan,
  jamais sur le sujet important, dans la zone sure.
- Le sujet occupe au moins un tiers de la hauteur aux moments cles. Lisibilite d'abord (contraste, taille).
- Rien de tout cela n'est optionnel : c'est ce qui separe un film d'un diaporama.
- Environnement CI : Linux, {{WORKERS}} cœurs utiles, 16 Go RAM, pas de GPU. Evite les rendus WebGL lourds ;
  si le style en utilise, mets `LEMO_ANGLE=swiftshader` et teste tot. Surveille ton temps : garde ~15 min pour les controles.
