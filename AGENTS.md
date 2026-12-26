# AGENTS.md — Shorts Factory

Ce depot produit automatiquement un YouTube Short par execution (~60 s, vertical, francais).
Tout agent lance dans ce depot (Freebuff en CI, OpenCode, Kilo Code, ou un agent local)
suit les regles ci-dessous.

## Regles absolues

1. **Lis d'abord `TASK.md` du run** (chemin donne dans le message, ou `work/<run_id>/TASK.md`).
   Il contient le brief complet, le style (choisi par la rotation `style_rotation` de
   `config/channel.json`, curseur `state/rotation.json`), le registre des sujets deja publies et le
   contrat de sortie.
2. **Ne publie rien, ne fais aucun commit, ne modifie jamais** `state/`, `config/`, `scripts/`, `.github/`.
   Tu travailles uniquement dans `work/<run_id>/`.
3. **Ne refais jamais un sujet** liste dans `state/published.json` (resume genere dans
   `work/<run_id>/published_summary.txt`). Le pipeline rejette toute ressemblance (cle, titre,
   entites/annee/lieu, empreinte video).
4. **Bibliotheque Lemo-Opuscar** : `$HOME/lemo-opuscar` (ou `$LEMO_LIB`).
   Lis `$LEMO_LIB/AGENTS.md`, `$LEMO_LIB/DIRECTOR.md`, `$LEMO_LIB/TECHNIQUE.md` et
   `$LEMO_LIB/styles/<style>/STYLE.md` avant de produire.
5. **Sortie** dans `work/<run_id>/deliverable/` :
   `short.mp4`, `thumbnail.jpg` (verticale 1080x1920), `meta.json`, et le projet source dans `film/`
   (`index.html`, `TREATMENT.md`, `CREDITS`, `FACTS.md`, `build.sh`, sous-titres).
   Puis `python3 scripts/validate_deliverable.py --run-dir work/<run_id>` doit afficher PASS.
   **Boucle de revue visuelle (comme en local)** : `film/out/REVIEW.md` (2 passes : `# Revue visuelle — passe 1`,
   `# Revue visuelle — passe 2`, puis `# Revue visuelle — passe 3 (revue video)` + `## Test du spectateur` + `VERDICT: OK`),
   images cles REGARDEES dans `film/out/keys/passe1/` (>= 12 jpg), `film/out/keys/passe2/` (>= 4 jpg re-rendues),
   images de la video dans `film/out/keys/passe3/` (>= 6 jpg) et planches horodatees dans `film/out/revue_video/`
   (>= 3 jpg, generees par `scripts/review_sheets.py`), + journal `work/<run_id>/JOURNAL.md`.
   La passe 3 regarde le film RENDU (planches contact + arrets sur image) : mouvement, transitions, plans vides,
   cadrage, objets qui sortent du cadre ; chaque defaut est corrige, re-rendu et re-regarde (passe 4, 5...) jusqu'a
   une passe sans defaut. Ne jamais ecrire « corrige » sans avoir re-regarde l'image re-rendue.
   Le validateur mesure aussi le mouvement du mp4 (`motion_audit.audit_motion`, bande sous-titre y > 0.72*H masquee) : plans quasi fixes (> 25 %),
   plages fixes (>= 2,5 s ou > 12 % du film) et images quasi unies = echec (run 14 : 10 plans sur 12 sans
   mouvement, 96 % du film en plage fixe). Chaque plan = un tableau different qui bouge (pas de meme planche
   qui glisse sur 8 plans) ; revue honnete obligatoire (images reellement ouvertes, jamais de `REVIEW.md`
   « plausible » pour cocher les compteurs).
6. **Fin de mission** : ecris `work/<run_id>/DONE` (derniere action, via un outil de shell).
   En cas de blocage impossible a resoudre : `work/<run_id>/FAILED` avec la raison.
   Pendant le run, note chaque etape dans `work/<run_id>/JOURNAL.md` (heure UTC, etape, resultat) :
   le journal est relu apres coup avec `logs/freebuff-transcript.log` (activite de l'agent + boites d'admission).

## Regles de mise en scene (resume du brief)

- **Rythme rapide** : 12–20 plans, changement visuel toutes les 1,5–2,5 s, accroche en 1,5 s,
  transitions variees, 5 mouvements de camera minimum, micro-animations permanentes.
- **Aucun HUD fixe** : pas de date/lieu/compteur permanent, pas de « PIECE 06 » ni de numero de dossier.
  Les dates/lieux n'apparaissent qu'en carton anime, 1–2 fois, lors d'un vrai changement. Instrument
  natif du style (ex. ruban d'echelle) : tolere seulement s'il est clair (titre en francais, valeur
  reelle + comparaison), vrai d'un plan a l'autre et bref (2,5–3 s a chaque changement d'echelle, pas
  en continu, jamais sur les plans abstraits) ; sinon on ne l'affiche pas.
- **Pertinence et lisibilite** : l'image montre ce que la voix dit ; schemas legendes (>= 30 px) ou
  remplaces par un dessin concret ; textes >= 28 px, orthographe et termes exacts, un personnage =
  un visage/une tenue.
- **Sous-titres mot-a-mot dynamiques** : design du demo du style (s'il n'a pas de surlignage, on n'en
  invente pas), mot actif par couleur ou fin trait (jamais de boite translucide), >= 44 px, position
  adaptee au plan, jamais sur un objet cle ni un visage, dans la zone sure (x 80–1000, y 1050–1620),
  chaque replique visible >= 1,8 s.
- **Voix** : Qwen3-TTS (`ryan` narrateur ; `vivian` femme, 2 a 4 repliques courtes quand une femme parle ;
  jamais `aiden` ni d'autre voix), francais naturel et expressif : **une phrase ou deux phrases courtes par
  ligne** (1,5–5 s, max 6 s), **virgules et points conserves** (pauses naturelles de 0,2–0,8 s, style des
  echantillons valides), pas de calage force (`--rate 0`), `--max-speed` 1.28 max (refus au-dela de x1.32).
  Alterne voix et tons selon le contexte (au moins 3–4 tons distincts par film : suspense pour un lieu calme
  ou un secret, cri pour un eclat, triste, colere, moqueur, narration, normal ; vivian : doux, murmure, peur, cri).
  **Modes interdits avec `ryan` : `grave`, `murmure`, `peur`, `urgence`** (trop lents/robotiques, retour du
  25/12 ; `grave` et `urgence` retires, `murmure`/`peur` reserves a `vivian` ; `qwen_tts.py` et le validateur
  refusent). Chaque ligne porte un `delivery` (les tons poses ralentissent seuls : suspense/murmure/doux x0.96,
  triste x0.95), un `speed` optionnel (0.9–1.25) et des `pause_before` / `pause_after`. `qwen_tts.py` genere jusqu'a
  3 prises (`--takes 3`), normalise le francais parle (`prepare_french_tts_text`), garde la prise la plus
  naturelle (proche du preset), mieux notee par ASR et sans trou de parole >= 1,5 s
  (`film/voice/pause_report.json` ; toute ligne `choppy` est coupee en deux).
- **Son** : voix > musique > foley (musique >= 12 dB sous la voix pendant les lignes, <= voix - 9 dB
  dans les pauses, foley >= 5 dB sous la musique), jamais de coupure totale, fin 1,5–2,5 s apres la
  derniere ligne. **Bruitages de transition : rares et varies** (au plus 1 transition sur 3 avec un
  bruit, jamais le meme son deux fois de suite, RMS <= musique des pauses + 3 dB, pic <= pic de la voix
  - 6 dB ; `shot` dans `events.json`, `voice_peak_db` + `foley_events` dans `mix_report.json`, verifies
  par `audio_qc.py` et le validateur). `mix.py` ecrit `out/mix_report.json` (verifie par le validateur).
- **Animation** : personnages complets et colores des le premier plan (pas de figure blanche),
  poses credibles (chute = pose au sol dediee), figurants dessines proprement (jamais de
  bonshommes-batons), transitions qui atterrissent sur la premiere image du plan suivant. Chaque plan est
  lisible des sa premiere image (pas de papier nu au debut : l'element principal est en place a t0).
- **Rien dans le vide, rien en morceaux** : chaque objet est pose, accroche ou tenu (pas de meuble sans
  plateau, de pieds dans le vide, de bateau au-dessus de la ligne d'eau, de rayon qui ne part pas de sa
  lampe, de forme coloree orpheline) ; un objet-cle montre sa silhouette complete (corps + poignee +
  attaches) et reste lisible sur fond sombre (support papier clair ou liseré >= 6 px) ; aucun element cle
  coupe par le bord (marge >= 60 px, zoom max compris) ; un lieu recurrent garde la meme silhouette ;
  un mot une seule fois par plan. Une partie mobile (couvercle, battant, volet, tiroir, cadre) reste
  attachee a son objet, un objet tenu touche la main, rien ne flotte ni ne disparait en l'air, aucune
  plaque/etiquette ne recouvre un autre tableau ni un visage (>= 30 px), un personnage n'est pas a
  moitie cache derriere une caisse, un accessoire de temps ne recule jamais, aucun pan de papier nu
  > 0,3 s (surtout en pullback/panoramique), et sur la carte finale la carte reste entiere au-dessus
  de la zone du sous-titre (un pin par station) ; un bras/tuyau/jambe sort par le bord du cadre ou
  reste cache (aucun bout sous le sous-titre) ; deux mains sur un meme objet ne se superposent pas ;
  un doigt qui pointe garde >= 20 px ; le contenu d'une bulle reste dans son contour ; aucun texte
  avec des lettres collees (police de titre sous 48 px : interlettrage ou police de texte lisible) ;
  les pages volantes ne passent pas devant un carton date.
- **Jamais de diaporama** : le mp4 est le rendu image par image de `window.render(t)` par `video.mjs`
  (24/30 i/s). Interdit : images cles fixes, `-loop 1`, zoom/pan ffmpeg, sous-titres figes par plan.
  Le validateur compare 5 images du mp4 au rendu HTML aux memes instants et rejette tout ecart.
- **Sous-titres = rendu du demo** : police, taille, contour, position du demo (pas de bandeau encadre
  si le demo n'en a pas) ; mot actif par couleur ou fin trait, qui avance mot par mot ; jamais de
  boite/tache translucide derriere le mot ; hauteur stable en bas du cadre (y ≈ 1440–1500) sur
  toutes les repliques, jamais au milieu du cadre : si un sujet occupe la zone basse, change le
  cadrage.
- **Revue visuelle exigeante** : 12–16 images cles (une par plan) + 2 passes + revue de la video rendue
  (passe 3+) + section « Test du spectateur » dans `out/REVIEW.md` ; releve de l'instrument/HUD ; 12 jpg en
  passe 1, 4 en passe 2, 6 en passe 3 (extraites du mp4), 3 planches `out/revue_video/`, 2 dans `out/look/`
  (bloquant dans le validateur). Le validateur refuse aussi un film lent / fixe / vide (mouvement par plan,
  plages fixes, images quasi unies — `motion_audit.audit_motion`) et une revue fabriquee.
- **Budget de rendu CI** : `python3 scripts/render_budget.py --film <film>` (mesure 1 image seule + un
  sondage parallele, recommande `--workers 1` si les workers n'accelerent pas, ex. styles WebGL sous
  SwiftShader) doit afficher BUDGET RENDU : OK (<= 45 min) avant `video.mjs` ; rendre les planches fixes
  une fois (cache) ; style impasto : `assets/kits/impasto/` (planches bakees). Lancer le rendu complet en
  arriere-plan des T+100 min (budget agent 5 h, job 6 h ; CI publique = 4 vCPU, 16 Go RAM, pas de GPU).
  Pendant le rendu, le pilote affiche la progression de `logs/video.log` dans le journal du run.
- **Miniature** (retour du run 15, 26/12) : **image peinte dediee du sujet dans le style**, 1080x1920 (9:16),
  **sans aucun texte ni assombrissement** (pas de titre, pas de voile/vignette, pas de capture du film).
  Source gardee dans `film/thumb/` (`thumbnail_art.png` + `thumb.js`), finalisee par `scripts/make_thumbnail.py` ;
  `thumbnail.json` = `art`, `style`, `subject`, `scene` (le validateur refuse texte, filtre sombre, art absent
  ou trop petit, miniature quasi unie).
- **Styles en rotation (11 styles 100 % code)** :
  `urban-sketch`, `impasto`, `halftone-dossier`, `flat-space-explainer`, `crayon-book`, `paper-lantern`,
  `silkscreen-poster`, `vintage-collage`, `spy-titles`, `assembly-line-diagram`, `rubber-hose`.

## Outils fournis

- `scripts/qwen_tts.py` : voix hors-ligne Qwen3-TTS via speech.cpp (`qwen3-tts-1.7b` ; voix
  `ryan`, `vivian` ; jamais `aiden`). Une WAV par ligne (silence coupe, vitesse appliquee) + `dur.json`
  + piste concatenee `narration.wav` + `narration.json` + `pause_report.json` (trous de parole internes).
  Chaque ligne est generee en 3 prises (`--takes 3`) : le script garde la prise la plus naturelle
  (vitesse proche de x1.0), la mieux notee par Qwen3-ASR (>= 0.93) et sans trou de parole >= 0,38 s
  (`--max-pause`) ; acceleration plafonnee a x1.28 (`--max-speed`). Surcharges par ligne : `voice`,
  `delivery`, `speed`, `pause_before`, `pause_after`, `instruct`, `seed`.
- `scripts/review_sheets.py` : revue de la video rendue — images toutes les 0,5 s en planches contact
  horodatees (`--video`, `--out`, `--every`, `--stills`, `--stills-dir`), alertes images quasi vides et
  plans fixes (`report.json`). Base de la passe 3 du `REVIEW.md`. L'audit dur est dans `motion_audit.py`
  (`audit_motion()`, bande sous-titre y > 0.72*H masquee, echec si aucun `shot`) : appele par
  `validate_deliverable.py` (mouvement debut/fin de chaque plan, plages fixes, images quasi unies).
- `scripts/voice_check.py` : verification de la voix (Qwen3-ASR) et rapport de similarite.
- `scripts/make_thumbnail.py` : miniature verticale 1080x1920 : finalise l'image peinte du sujet (art
  1080x1920, sans texte ni assombrissement) en JPEG < 2 Mo ; le validateur refuse texte, filtre sombre,
  image peinte trop petite ou absente.
- `scripts/validate_deliverable.py` : controle final (format, duree, son, meta, miniature, doublons,
  conformite du mp4 au film HTML via `scripts/video_qc.py`).
- `scripts/render_budget.py` : estime le temps de rendu en mode CI (SwiftShader) : image seule +
  sondage parallele, fourchette, workers recommandes ; code 0 = budget OK, 1 = trop lent, 2 = erreur.
- `assets/kits/impasto/` : moteur impasto du demo + planches en cache (`bake`/`drawBaked`) pour la CI.
- `$LEMO_LIB/core/` : rendu headless (still/video/events/readcheck), mix/mux, sampler, sfx, srt.
  Toujours masteriser avec `LEMO_COLOR=bt709 sh core/render/mux.sh ...` (sortie yuv420p/bt709 exigee).
  La CI n'a pas de GPU (`LEMO_ANGLE=swiftshader`) : mesurer avec `scripts/render_budget.py` avant un
  rendu complet.

## Style de travail

- Scenario d'abord : `TREATMENT.md` (3 structures candidates, choix, shot list, cue map, sound design)
  AVANT d'ouvrir le demo du style.
- Images du film : 100 % code (HTML/CSS/Canvas/SVG/three.js), deterministe, 1080x1920.
- Voix : Qwen3-TTS (francais d'abord ; jamais de voix anglaise). Musique et foley : synthese ou
  echantillons libres listes dans `CREDITS`.
- Controle : stills de style, 2 planches contact, controle de lecture, ASR obligatoire
  (`film/voice/asr_report.json` propre, bloquant pour le validateur), loudness -14 LUFS,
  aucune image noire.
- Faits verifies et sources citees dans `FACTS.md` et `meta.json`. Pas de logos, photos ou musiques protegees.
- Aucune mention LemoLab / Lemo-Opuscar a l'ecran.
