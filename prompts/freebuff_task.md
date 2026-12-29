# TASK {{RUN_ID}} — {{CHANNEL_NAME}} (style `{{STYLE}}`)

- **Run** : `{{RUN_DIR}}` (`{{RUN_DIR_ABS}}`) | **Date** : `{{DATE}}` | **Mode** : `{{MODE}}`
- **Format** : `1080x1920` (9:16), `{{FPS}}` i/s, `{{DURATION_MIN}}–{{DURATION_MAX}} s` (cible `{{DURATION_TARGET}} s`), espace couleur `{{COLOR_SPACE}}` (`yuv420p`), `{{WORKERS}}` workers.
- **Bibliothèque** : `{{LIB}}` | **Outils** : `{{GDS}}`, `{{PY}}`
- **Exemples & gabarits JSON** : `.agents/skills/lemo-opuscar/references/examples.md`
- **Archive des retours (runs 6–15)** : `docs/POSTMORTEMS.md`

---

## 0. Règles absolues (sans exception)
1. **Sujet neuf** : lis `{{RUN_DIR}}/published_summary.txt` avant tout. Zéro doublon de clé, titre, année+lieu, entités ou sources. `{{TOPIC_DIRECTIVE}}`
2. **Faits & droits** : minimum `{{MIN_SOURCES}}` URLs HTTPS sur `{{MIN_SOURCE_DOMAINS}}` domaines distincts dans `FACTS.md` et `meta.json`. 100 % code déterministe (aucun `Date.now()`, `Math.random()` non seedé, photo, logo ou musique protégée). Aucune mention LemoLab / Lemo-Opuscar à l'écran ni à l'oral.
3. **Interdit** : balises SMIL `<animate...>` (bloquent `still.mjs`), diaporama / zoom ffmpeg (`window.render(t)` obligatoire), HUD permanent (« PIÈCE 06 », date/lieu fixe), bonshommes-bâtons, objets/mains flottants, numéros factices inventés.
4. **Rendu CI** : 4 vCPU, 16 Go RAM, sans GPU (`LEMO_ANGLE=swiftshader` si WebGL). Vérifier `render_budget --film {{RUN_DIR}}/deliverable/film` → `BUDGET RENDU : OK` (≤ `{{RENDER_BUDGET_MAX_MIN}}` min) avant `video.mjs`.
5. **Revue honnête obligatoire** : toutes les images clés doivent être réellement regardées avant d'écrire `REVIEW.md` (`VERDICT: OK`). `JOURNAL.md` ≥ `{{MIN_JOURNAL_LINES}}` lignes UTC.
6. **Validation & fin** : `gds qc --run-dir {{RUN_DIR}}` → **PASS**, puis écrire `{{RUN_DIR}}/DONE`.

---

## 1. Direction artistique & rythme Short
- **Accroche immédiate** : titre **complet** visible dès `t = 0.0 s` (jamais mot par mot), voix dès `0,05–0,15 s` (max `{{MAX_START_DELAY_S}}` s), phrase choc en ≤ `2,5 s`, impact visuel et sonore immédiat.
- **Rythme** : 12 à 20 plans ; changement visuel toutes les **1,5–2,5 s** ; ≥ 10 tableaux distincts ; au moins 5 mouvements de caméra variés ; micro-animation permanente sur chaque plan.
- **Transitions variées** (`assets/kits/_base/transitions.js` : `punchCut`, `slideWipe`, `paperFlip`, `irisFocus`, `zoomMatch`, `softFade`) : `0.14–0.28 s`, zéro maintien figé, jamais deux fois la même d'affilée, zéro voile opaque à gros pois/damier.
- **Clarté & cadrage** : sujet occupant ≥ 1/3 de la hauteur aux moments clés ; marge ≥ 60 px ; zones sûres YouTube Shorts (bas 22 % `y > 1498` hors sous-titres, colonne droite 140 px `x > 940`) ; textes ≥ 28 px (tags ≥ 22 px) ; aucune lettre collée ni chevauchement ; chaque objet posé, accroché ou tenu ; lieu récurrent identique ; personnages complets et colorés dès le 1er plan.
- **Finition visuelle** : personnages alignés sur portes/echelles/supports (jamais décalés devant un avion) ; aucune main ni objet partiel flottant au bord d'un cadre ou d'une valise ; proportions crédibles (pas de silhouettes raides ou naives) ; aucun numéro factice inventé (ex. `L 1234 5678 A`) — préférer un libellé sobre (`NUMEROS FBI`) ; aucun tampon opaque sur un dessin/étiquette clé ni mot coupé sous une loupe.
- **Impasto** (si style `impasto`) : utiliser `assets/kits/impasto/` (planches bakées une fois), format `Ref(1280, 2200, 1)`, fond étendu `fillRect(-200, -200, 1480, 2320)`, `paintRef(R, { R: [48, 24, 12, 6], T: 16 })` + détails explicites (écume, reflets, étoiles). Zéro grand a-plat lisse.

---

## 2. Voix Qwen3-TTS (`{{VOICE_ENGINE}}` / `{{VOICE_MODEL}}`)
- **Cast** : `{{CAST_JSON}}` — une seule voix principale coherente par Short (`{{SPEAKER}}`, autorisées : `{{VOICES_ALLOWED}}`). `vivian` uniquement pour 1–2 repliques ciblees (dialogue/citation), jamais une phrase isolée gratuite.
- **Presets valides** : `{{DELIVERIES_DETAIL}}` (défaut `{{DEFAULT_DELIVERY}}`, ≥ `{{MIN_DISTINCT_DELIVERIES}}` tons distincts si ≥ 6 lignes).
- **Bannis** : `{{DELIVERIES_BANNED}}`.
- **Vitesse** : défaut `{{SPEED_DEFAULT}}` (plage `[{{SPEED_MIN}}, {{SPEED_MAX}}]`, avertissement `{{SPEED_WARN}}`, plafond `{{SPEED_HARD_MAX}}`, refus `> {{SPEED_FAIL}}`).
- **Qualité, `say`/`asr` & prononciation** : `--rate {{VOICE_RATE}}`, pause cible `{{GAP_S}}` s (max `{{MAX_PAUSE_S}}` s), `{{TAKES}}` prises/ligne, ASR prise ≥ `{{TAKE_MIN_ASR}}`, ASR rapport `asr_report.json` ≥ `{{ASR_MIN_SIM}}`. Écarter toute prise dont l'ASR finit par un rire/bruit parasite. Remplir `say` et `asr` en phonétique FR selon `config/pronunciation_fr.json` (ex. Seattle -> « Siateul », New York -> « Niou York », Portland -> « Portlande », Reno -> « Rino », Yale -> « Yeïl », D. B. Cooper -> « Dé Bé Couper », Carl Webb -> « Karl Wèb »).
- **Débit & densité** : médiane ≥ `{{VOICE_MEDIAN_MIN_SPS}}` syl/s (cible `{{VOICE_TARGET_MIN_SPS}}–{{VOICE_TARGET_MAX_SPS}}`), ligne `[{{VOICE_LINE_MIN_SPS}}, {{VOICE_LINE_MAX_SPS}}]` syl/s et ≤ `{{VOICE_LINE_MAX_S}}` s ; pause médiane ≤ `{{MAX_MEDIAN_GAP_S}}` s, max `{{MAX_GAP_S}}` s (au plus `{{MAX_LONG_GAPS}}` > `{{LONG_GAP_S}}` s) ; voix active ≥ {{MIN_ACTIVE_VOICE_PCT}} % ; queue finale ≤ `{{MAX_TAIL_S}}` s (cible `{{TAIL_TARGET_MIN_S}}–{{TAIL_TARGET_MAX_S}}` s).

```sh
{{TTS_CMD}}
```

---

## 3. Sous-titres incrustés dynamiques (mot-à-mot)
- Copier exactement le design du démo du style (ne jamais inventer de surlignage ni de boîte translucide).
- Mot actif par couleur d'accent ou fin trait dessous ; vérifier sur 3 stills à `0,4 s` d'écart que le mot actif avance.
- Charger les polices (`await document.fonts.load(...)` puis `document.fonts.ready`) avant toute mesure.
- Zone sûre `x 80–1000 / y 1050–1620`, ligne de base stable `y ≈ 1440–1500` (± 30 px), texte ≥ `44 px`, 2 lignes max, chaque réplique visible ≥ `1,8 s` (couper si > 55 caractères).
- Ne passe jamais sur un visage, un tampon ou un titre. Exporter aussi `subtitles_fr.srt`.

---

## 4. Son, mixage & mastering (`bt709`)
- **3 couches distinctes** reprises du démo : voix > musique > foley/ambiance.
- **Loudness & crête** : `[{{LOUDNESS_MIN}}, {{LOUDNESS_MAX}}]` LUFS, true peak ≤ {{TRUE_PEAK_MAX}} dBTP.
- **Balance** : voix − musique ≥ `{{MIX_MIN_DELTA_VM_DB}}` dB pendant les lignes ; musique des pauses ≤ voix `{{MIX_MAX_GAP_MUSIC_BELOW_VOICE_DB}}` dB (chute ≥ `{{PAUSE_MIN_DROP_DB}}` dB sur pauses ≥ `{{PAUSE_MEASURE_MIN_S}}` s) ; foley ≤ musique `{{MIX_MAX_FOLEY_BELOW_MUSIC_DB}}` dB.
- **Zéro coupure numérique** : pas de `< {{TOTAL_SILENCE_DB}}` dB pendant ≥ `{{MIN_GAP_S}}` s.
- **Bruitages de transition** : tolérance `{{TSFX_TOL_S}}` s autour de `shot`, ≤ 1 transition sur `{{TSFX_MAX_RATIO}}`, jamais deux fois le même, RMS ≤ musique pauses + `{{TSFX_MAX_RMS_OVER_GAP_DB}}` dB, pic ≤ pic voix `{{TSFX_MAX_PEAK_OVER_VOICE_DB}}` dB.
- Masteriser avec `LEMO_COLOR={{COLOR_SPACE}} sh core/render/mux.sh ...`. Écrire `out/mix_report.json`.

---

## 5. Boucle de revue visuelle & audit mouvement
- **Budget de rendu** : 1 brouillon + 1 rendu final maximum ; vérifier `render_budget` AVANT de lancer `video.mjs`.
- **Prouver le look avant d'animer tout le film** : générer ≥ 2 stills dans `film/out/look/` et comparer au démo du style.
- **Preflight 4 bordures** : `gds qc --preflight-frames <dir>` avant le 1er rendu vidéo.
- **Audit mouvement** (bande sous-titre `y > {{SUBTITLE_MASK_RATIO}} * H` masquée) : écart-type ≥ `{{EMPTY_STD}}`, diff ≥ `{{MOTION_MIN_DIFF}}`, plans quasi fixes ≤ `{{MAX_STATIC_SHOTS_PCT}}` %, plage fixe ≤ `{{STATIC_RUN_MAX_S}}` s et ≤ `{{STATIC_COVER_MAX_PCT}}` % du film.
- **`film/out/REVIEW.md`** obligatoire :
  - `# Revue visuelle — passe 1` (≥ `{{MIN_KEYS_PASSE1}}` images dans `keys/passe1/`, ≥ `{{MIN_ROWS_PASSE1}}` lignes),
  - `# Revue visuelle — passe 2` (≥ `{{MIN_KEYS_PASSE2}}` images corrigées dans `keys/passe2/`, ≥ `{{MIN_ROWS_PASSE2}}` lignes),
  - `# Revue visuelle — passe 3 (revue video)` (≥ `{{MIN_KEYS_PASSE3}}` images extraites du mp4, ≥ `{{MIN_ROWS_PASSE3}}` lignes `oui`, ≥ 3 planches dans `revue_video/`),
  - `## Test du spectateur`,
  - `VERDICT: OK`.
- **Passe juge vision indépendant** (si `VISION_JUDGE_API_KEY` présent) : `python3 -m grain_de_sable.qc.vision_judge --run-dir {{RUN_DIR}}` — si `severity: "high"`, appliquer 1 seule passe de correction ciblée puis relancer `gds qc`.

---

## 6. Miniature, `meta.json` & livrables (`{{RUN_DIR}}/deliverable/`)
- **Miniature** : `thumbnail.jpg` `1080x1920` JPEG < 2 Mo — **illustration peinte dédiée du sujet dans le style, sans aucun texte, titre, voile ni assombrissement** (source `film/thumb/thumbnail_art.png` + `thumb.js` → `gds thumb` + `thumbnail.json`).
- **`meta.json`** : tout en français sans HTML (`topic_key`, `topic_title`, `title` ≤ 100 c., `description` ≤ 4900 c. avec ≥ 3 hashtags dont `#Shorts`, `tags` ≤ 500 c., `sources` ≥ `{{MIN_SOURCES}}` URLs HTTPS / ≥ `{{MIN_SOURCE_DOMAINS}}` domaines, `credits`, `duration_s`).
- **Arborescence** : `short.mp4`, `thumbnail.jpg`, `meta.json`, `thumbnail.json`, `film/` (`index.html`, `TREATMENT.md`, `CREDITS`, `FACTS.md`, `build.sh`, `events.json`, `subtitles_fr.srt`, `final.mp4`, `poster.jpg`, `out/`, `voice/`, `thumb/`).
- **Contrôle final** : `gds qc --run-dir {{RUN_DIR}}` → **PASS**.

## Configuration active
```json
{{CONFIG_JSON}}
```
