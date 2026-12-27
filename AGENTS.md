# AGENTS.md — Le Grain de Sable

Ce depot produit automatiquement un YouTube Short dense par run (40–55 s, vertical 1080x1920, francais).
Ce fichier donne les **invariants durs**. Le brief operationnel du run est `work/<run_id>/TASK.md`
(genere depuis `prompts/freebuff_task.md`) ; l'historique des retours est dans `docs/POSTMORTEMS.md`.

## Regles absolues

1. **Lis d'abord `work/<run_id>/TASK.md`** (chemin donne dans le message, ou `work/<run_id>/TASK.md`).
2. **Ne publie rien, ne fais aucun commit, ne modifie jamais** `state/`, `config/`, `scripts/`, `.github/`,
   `AGENTS.md` ni le brief. Tu travailles uniquement dans `work/<run_id>/` (jamais de `git add/commit/push`).
3. **Sujet neuf** : lis `work/<run_id>/published_summary.txt` (genere par `gds prepare` depuis
   `state/published.json`). Le pipeline rejette cle, titre, entites/annee/lieu ou empreinte video similaires.
4. **Bibliotheque Lemo-Opuscar** : `$HOME/lemo-opuscar` (ou `$LEMO_LIB`). Lis `$LEMO_LIB/AGENTS.md`,
   `DIRECTOR.md`, `TECHNIQUE.md` et `$LEMO_LIB/styles/<style>/STYLE.md` avant de produire. Le demo
   (`DEMO.md`, `demo/`) s'etudie apres `TREATMENT.md`, pour en reprendre les briques techniques.
5. **Sortie** dans `work/<run_id>/deliverable/` : `short.mp4`, `thumbnail.jpg` (1080x1920), `meta.json`,
   `thumbnail.json`, et `film/` (`index.html`, `TREATMENT.md`, `CREDITS`, `FACTS.md`, `build.sh`,
   `events.json`, `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `out/`, `voice/`, `thumb/`).
   Puis `gds qc --run-dir work/<run_id>` doit afficher **PASS**.
6. **Revue visuelle obligatoire** : `film/out/REVIEW.md` avec `# Revue visuelle — passe 1`,
   `# Revue visuelle — passe 2`, `# Revue visuelle — passe 3 (revue video)`, `## Test du spectateur` et
   `VERDICT: OK` apres la derniere passe ; images cles **regardees** dans `film/out/keys/passe1/` (>= 12 jpg),
   `passe2/` (>= 4 jpg re-rendues), `passe3/` (>= 6 jpg extraits du mp4), planches `film/out/revue_video/`
   (>= 3 jpg) et `film/out/look/` (>= 2 jpg) ; journal `work/<run_id>/JOURNAL.md` (>= 6 lignes).
   La passe 3 regarde le film rendu : mouvement, transitions, plans vides, cadrage, objets coupes ; chaque
   defaut est corrige, re-rendu et re-regarde (passe 4, 5...) jusqu'a une passe sans defaut.
   L'audit mouvement du mp4 masque la bande sous-titre `y > 0.72 * H` et refuse : plans quasi fixes > 25 %,
   plages fixes >= 2,5 s ou > 12 % du film, images quasi unies (ecart-type < 11), absence de `shot`.
   Revue honnete obligatoire : images reellement ouvertes, jamais de `REVIEW.md` fabrique.
7. **Fin de mission** : ecris `work/<run_id>/DONE` en **derniere action** (outil shell). Blocage
   impossible a resoudre : `work/<run_id>/FAILED` avec la raison. Note chaque etape dans
   `work/<run_id>/JOURNAL.md` (heure UTC, etape, resultat).

## Outils (`gds`, ex-`scripts/*.py`)

- `gds prepare | produce | publish | status | qc | voice | thumb | analytics | doctor` (`gds --help`).
- `gds qc --run-dir work/<run_id>` : validation finale bloquante (format, duree, `bt709`, loudness
  `[-15.5, -12.5]` LUFS, true peak `<= -1.0` dBTP, son, voix, ASR/pauses a jour par hash, mix, mouvement,
  revue, meta, miniature, doublons, conformite mp4/HTML).
- `gds voice ... --takes 3 --max-speed 1.28` ; `gds thumb --spec ... --out ...`.
- `python -m grain_de_sable.qc.review_sheets` (planches contact + stills) ;
  `python -m grain_de_sable.qc.render_budget --film <film>` ; `python -m grain_de_sable.qc.audio_qc --run-dir ...` ;
  `python -m grain_de_sable.voice.asr_check --lines ... --voice-dir ... --report ...`.
- `$LEMO_LIB/core/` : rendu headless (`still.mjs`, `events.mjs`, `readcheck.mjs`, `video.mjs`), `mux.sh`.
  Toujours masteriser avec `LEMO_COLOR=bt709 sh core/render/mux.sh ...` (sortie `yuv420p`/`bt709` exigee).
- Kit impasto : `assets/kits/impasto/` (planches bakees, voir `KIT.md`). Contrat des kits : `assets/kits/_base/KIT_SPEC.md`.

## Regles de mise en scene

- **Rythme rapide et accroche immediate** : duree dense 40–55 s, 12–20 plans, changement visuel toutes les
  1,5–2,5 s, transitions variees, >= 5 mouvements de camera, micro-animations permanentes. Titre **complet**
  visible des `t = 0.0 s` (jamais mot par mot sur 1 s), voix des 0,05–0,15 s, phrase choc en <= 2,5 s, impact
  visuel et sonore immediat. Chaque plan = un tableau different qui bouge (>= 10 tableaux distincts) ; film
  lisible des la premiere image (`t0`) ; dis a l'oral les chiffres/faits chocs affiches a l'ecran.
- **Aucun HUD fixe** : pas de date/lieu/compteur permanent ni « PIECE 06 ». Dates/lieux seulement en cartons
  animes, 1–2 fois. Instrument natif du style tolere s'il est clair (titre en francais, valeur reelle +
  comparaison), vrai d'un plan a l'autre et bref (2,5–3 s a chaque changement d'echelle) ; sinon absent.
- **Pertinence et lisibilite** : l'image montre ce que la voix dit ; schemas legendes (>= 30 px) ou remplaces
  par un dessin concret ; textes >= 28 px (tags >= 22 px), orthographe et termes exacts, aucune lettre collee
  (police de titre sous 48 px : interlettrage >= 0,08 em ou police de texte lisible) ; un personnage = un
  visage/une tenue.
- **Sous-titres mot-a-mot dynamiques** : design exact du demo (pas de surlignage invente), mot actif par
  couleur ou fin trait (jamais de boite translucide), >= 44 px, zone sure x 80–1000 / y 1050–1620, ligne de
  base stable y ≈ 1440–1500 (+/- 30 px), jamais au milieu, chaque replique visible >= 1,8 s.
- **Voix Qwen3-TTS** : une seule voix principale coherente par Short (`ryan` narrateur ; `vivian` ponctuelle
  pour 1–2 repliques ciblees si dialogue/citation/contraste narratif, jamais une phrase isolee gratuite) ; voix autorisees : `ryan`, `vivian`
  (jamais `aiden`). Presets valides (liste blanche par voix) : `ryan` = `doc_dynamique` (x1.12), `hook_choc`
  (x1.15), `conteur_captivant`, `tension_propre`, `curieux`, `sceptique` (x1.10), `cri_bref` (x1.12) ;
  `vivian` = `hook_choc`, `doc_dynamique`. Presets bannis : `grave`, `murmure`, `peur`, `urgence`, `suspense`,
  `triste`, anciens tons (`narration`, `normal`, `cri`, `doux`, `colere`, `moqueur`) et presets showroom non
  retenus (`journal_tv`, `twist_sec`, `indigne`, `boucle_finale`, `confident_calme`). 1–2 phrases courtes par
  ligne (1,5–5 s, max 6 s), virgules/points conserves, `--rate 0`, vitesse par defaut 1.10 (`speed` 1,05–1,25,
  plafond 1,28, refus > 1.32). Noms propres/villes anglophones : phonetique FR dans `say` + `asr` (regles
  `config/pronunciation_fr.json`, ex. Seattle -> Siateul, Yale -> Yeïl). 3 prises, ASR prise >= 0.93, rapport ASR >= 0.86,
  trou >= 1,5 s = `choppy` ; prise avec rire/bruit parasite en fin d'ASR ecartee. Rapports
  `film/voice/asr_report.json` et `pause_report.json` obligatoires et a jour (hash WAV verifies). Debit median
  >= 3,8 syll/s (cible 4,2–4,8), aucune ligne < 2,6 syll/s ni > 6,0 s ; debut de voix <= 0,25 s, pauses medianes
  <= 0,35 s / max <= 0,80 s (au plus 1 > 0,50 s), voix active >= 78 % hors queue.
- **Son** : voix > musique > foley ; musique >= 12 dB sous la voix pendant les lignes (validateur >= 11 dB),
  <= voix - 9 dB dans les pauses (validateur <= -8 dB), foley >= 5 dB sous la musique (validateur <= -3 dB
  moyen). Jamais de coupure totale (< -50 dB >= 0,3 s) ; fin : coupe nette 0,35–0,70 s apres le dernier mot
  (max 0,9 s), idealement boucle vers l'accroche.
  Bruitages de transition rares et varies : <= 1 transition sur 3, jamais deux fois le meme, RMS <= musique des
  pauses + 3 dB, pic <= pic de la voix - 6 dB (`shot` dans `events.json`, `voice_peak_db` + `foley_events` dans
  `mix_report.json`). `mix.py` ecrit `out/mix_report.json`.
- **Animation** : personnages complets et colores des le premier plan (pas de figure blanche), poses credibles
  (chute = pose au sol dediee), figurants propres (jamais de bonshommes-batons). Transitions fluides du module
  `assets/kits/_base/transitions.js` (`punchCut`, `slideWipe`, `paperFlip`, `irisFocus`, `zoomMatch`, `softFade` ;
  0.14–0.28 s, zero maintien fige, jamais deux fois la meme d'affilee, zero voile plein ecran a gros pois/damier
  opaque) qui atterrissent sur la premiere image du plan suivant.
- **Rien dans le vide, rien en morceaux** : chaque objet est pose, accroche ou tenu ; silhouette complete et
  lisible (support clair ou liseré >= 6 px) ; marge >= 60 px ; lieu recurrent identique ; un mot une fois par
  plan ; partie mobile attachee ; objet tenu touche la main ; rien ne flotte ni ne disparait ; plaque/etiquette
  a >= 30 px des autres objets/visages ; personnage pas a moitie cache ; accessoire de temps ne recule pas ;
  pas de papier nu > 0,3 s ; carte finale entiere au-dessus du sous-titre ; bras/tuyau/jambe sort du cadre ou
  reste cache ; deux mains non superposees ; doigt qui pointe >= 20 px ; contenu de bulle dans son contour ;
  pages volantes derriere le carton date ; aucun reste d'annotation d'un plan sur l'autre. **Finition visuelle** :
  personnages aligns sur les portes/echelles/supports (jamais decales devant un avion) ; aucune main ni objet
  partiel flottant au bord d'un cadre ou d'une valise ; proportions credibles en exterieur/action (pas de
  silhouettes raides ou naives) ; aucun numero factice invente (ex. `L 1234 5678 A`) : libelle documentaire
  sobre (`NUMEROS FBI`) si le vrai numero n'est pas cite ; aucun tampon opaque sur un dessin/etiquette cle
  (`A/B/C`), aucun mot coupe sous une loupe, echelle coherente (pas d'objet geant sur une facade exterieure),
  formes abstraites illisibles remplacees par un dessin concret.
- **Jamais de diaporama** : le mp4 est le rendu image par image de `window.render(t)` par `video.mjs`
  (24/30 i/s). Interdit : images cles fixes, `-loop 1`, zoom/pan ffmpeg, sous-titres figes. Le validateur
  compare 5 images du mp4 au rendu HTML (ecart normalise median <= 0,20, max <= 0,35).
- **Budget de rendu CI** : `python -m grain_de_sable.qc.render_budget --film <film>` doit afficher
  `BUDGET RENDU : OK` (<= 45 min) avant `video.mjs`. CI = 4 vCPU, 16 Go RAM, sans GPU ; respecter
  `Workers recommandes` ; planches fixes bakees une fois ; impasto = `assets/kits/impasto/`. Lancer le rendu
  complet en arriere-plan au plus tard a T+100 min (budget agent 5 h, job 6 h).
- **Miniature** : image peinte dediee du sujet dans le style, 1080x1920, **sans aucun texte ni assombrissement**
  (pas de titre, voile, vignette, capture du film). Source `film/thumb/thumbnail_art.png` + `thumb.js`,
  finalisee par `gds thumb` ; `thumbnail.json` = `art`, `style`, `subject`, `scene`.
- **Contenu** : images 100 % code deterministe (pas de `Date.now()` ni `Math.random()` non seede) ; aucun logo,
  photo, police ou musique protegee (sources dans `FACTS.md`, licences dans `CREDITS`) ; aucune mention
  LemoLab / Lemo-Opuscar a l'ecran ni dans la voix.
- **Styles en rotation (11, 100 % code)** : `urban-sketch`, `impasto`, `halftone-dossier`,
  `flat-space-explainer`, `crayon-book`, `paper-lantern`, `silkscreen-poster`, `vintage-collage`, `spy-titles`,
  `assembly-line-diagram`, `rubber-hose`.
