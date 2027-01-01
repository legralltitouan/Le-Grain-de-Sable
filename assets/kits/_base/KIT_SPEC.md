# KIT_SPEC — contrat commun des kits CI (`assets/kits/`)

Un **kit CI** remplace un moteur de style lent par une variante qui **peint une seule fois** les éléments
fixes (planches, fonds papier, textures) puis les réutilise à chaque image (`bake` / `drawBaked` ou cache
hors-écran). Le rendu reste celui du démo : mêmes shaders, mêmes couleurs, mêmes mouvements.

Ce document est le contrat commun. Chaque kit (`assets/kits/<style>/`) doit s'y conformer et le citer dans
son propre `KIT.md`.

## 1. Arborescence

```text
assets/kits/
├── _base/
│   ├── KIT_SPEC.md      # ce contrat
│   ├── cache.js         # hachage déterministe, cache hors-écran LRU (plateKey, OffscreenCache, sprite)
│   ├── textures.js      # bruit/hash déterministes, textures Canvas2D/WebGL
│   ├── paper.js         # fonds papier déterministes (grain, fibres, mottling)
│   ├── transitions.js   # 6 transitions Canvas 2D fluides (0.14–0.28 s, sans maintien figé)
│   ├── index.js         # export unique des helpers
│   └── parity_check.py  # contrôle SSIM/PSNR sur 5 images clés
├── impasto/             # kit validé (référence) : moteur + planches bakees
├── crayon-book/         # kit validé : cache papier WebGL2 + saut des calques vides
├── rubber-hose/         # kit validé : overlay de pellicule pre-bake
└── <style>/             # autre kit : engine/ + KIT.md (+ kit.js si helpers spécifiques)
```

Un kit contient au minimum :

- `KIT.md` : mise en place dans un film, réglages, limites, coût mesuré, résultat de parité.
- `engine/` : moteur du démo copié dans le film (le film ne dépend jamais de `assets/kits/` à l'exécution).
- éventuellement `kit.js` : helpers propres au style, qui importent `_base` par chemin relatif **au moment de la
  copie** (le film copie `engine/` et, s'il y en a, les helpers `_base` dont il a besoin dans `film/engine/`).

## 2. API de bake déterministe

Deux familles d'API, équivalentes pour le contrat :

### 2.1 Planches WebGL (référence : `impasto/engine/impasto.js`)

```js
const handle = E.bake(source, opts);      // peint la planche UNE fois, renvoie { tc, th, w, h }
E.drawBaked(handle, { cam, M, alpha, grey, t, reveal, revDur, revC, tint }); // chaque image
```

- `bake()` accepte un batch de coups (`E.batch(strokes.data())`) et/ou une texture d'appoint (`opts.tex`),
  avec `opts.w`, `opts.h` (unités de la planche) et `opts.M` optionnel.
- `drawBaked()` ne repeint jamais la planche : il la projette avec la caméra, la matrice `M`, l'alpha, le mode
  gris et le voile radial `reveal`.
- Les coups **animés** (écume, faisceaux, pluie, personnages) restent dessinés par image (`drawNow`/`draw`).

### 2.2 Cache hors-écran Canvas2D / WebGL (`_base/cache.js`, `textures.js`, `paper.js`)

```js
import { OffscreenCache, sprite, plateKey } from '../_base/index.js';

const cache = new OffscreenCache({ maxBytes: 64 * 1024 * 1024 });
// clé = hash de [KIT_SPEC_VERSION, style, nom, largeur, hauteur, paramètres] -> invalidation automatique
const tile = sprite('mon-style', 'fond-pluie', 1080, 1920, { seed: 3, palette: 'nuit' }, (ctx, w, h) => {
  // dessin déterministe du fond, une seule fois
}, cache);
ctx.drawImage(tile.canvas, x, y);
```

Helpers fournis :

| Module | Export | Rôle |
|---|---|---|
| `cache.js` | `KIT_SPEC_VERSION` | version du contrat, incluse dans toutes les clés de cache |
| `cache.js` | `hashString`, `hashParts`, `plateKey(style, name, params)` | hachage FNV-1a 32 bits stable, clé hexadécimale |
| `cache.js` | `OffscreenCache`, `sprite(style, name, w, h, params, draw, cache)` | cache LRU de canvas hors-écran, éviction par budget d'octets |
| `cache.js` | `makeCanvas(w, h)`, `mulberry32(seed)` | canvas hors-écran et RNG déterministe |
| `textures.js` | `hash2`, `valueNoise1D`, `valueNoise2D`, `makeGrainTexture`, `uploadCanvasTexture` | bruits déterministes, grain, upload WebGL |
| `paper.js` | `makePaper(w, h, opts)`, `cachedPaper(style, w, h, opts, cache)` | fond papier crème (mottling, fibres, grain), version mise en cache |
| `index.js` | tous les exports ci-dessus | point d'import unique |

### 2.3 Transitions réutilisables (`_base/transitions.js`)

Module Canvas 2D partagé (à copier dans `film/engine/` avec les helpers `_base` utilisés) : 6 transitions
propres, **durée 0,14–0,28 s**, progression monotone sans phase de maintien figée :

| Transition | Durée | Rôle |
|---|---|---|
| `punchCut` | 0,14 s | coupe franche sur le beat + micro zoom 1,04 → 1,0 |
| `slideWipe` | 0,24 s | glissement / poussée directionnelle *cubic-out* (`dir`: left/right/up/down) |
| `paperFlip` | 0,28 s | balayage page dossier avec ombre portée fine (`halftone-dossier`) |
| `irisFocus` | 0,25 s | iris circulaire doux centré sur un point d'intérêt (`fx`, `fy`) |
| `zoomMatch` | 0,22 s | plongée rapide `scale` vers l'élément suivant |
| `softFade` | 0,20 s | fondu enchaîné rapide (≤ 0,20 s), réservé aux ellipses temporelles |

```js
import { TRANSITIONS, TRANSITION_DURATIONS, transitionDuration, drawTransition } from '../_base/index.js';
const d = transitionDuration('slideWipe');             // 0.24 s (borné 0.14–0.28 s)
const p = Math.max(0, Math.min(1, (t - cut) / d));     // progression monotone, aucune phase de maintien
const prev = snapshotPlanPrecedent();                  // canvas 1080x1920 (ou fonction (ctx) => void)
const next = snapshotPlanSuivant();
drawTransition('slideWipe', ctx, p, prev, next, { w: 1080, h: 1920, dir: 'left' });
```

Contrat : `p = 0` rend le plan précédent exact, `p = 1` rend la première image du plan suivant exacte (aucun
maintien figé) ; `prev`/`next` = canvas/ImageBitmap ou fonctions `(ctx) => void` ; options `w`, `h`, `cx`,
`cy`, `dir`, `fx`/`fy`. Interdit dans les films : voiles plein écran à gros pois / damiers opaques, et deux
fois la même transition d'affilée. Estimation et contrôle : `python -m grain_de_sable.qc.render_budget`, `grain_de_sable.qc.video_qc`.

## 3. Déterminisme et invalidation par hash

Un rendu de kit doit être **reproductible octet pour octet** pour les mêmes entrées :

- **Interdit dans le chemin de rendu** : `Math.random()`, `Date.now()`, `performance.now()`, ordre de
  `Object.keys` non trié, police non chargée. Les graines sont explicites (`seed`) ou dérivées d'un compteur
  déterministe ; les polices sont attendues via `document.fonts.load(...)` + `document.fonts.ready` avant le
  premier bake.
- **Clé de cache** : `plateKey(style, name, params)` (ou équivalent pour un kit WebGL) hache
  `[KIT_SPEC_VERSION, style, nom, largeur, hauteur, bakeSS, paramètres]`. Toute modification de la planche
  (taille, palette, graine, contenu) change la clé et force la reconstruction : pas de cache périmé.
- **Bake une seule fois** : au chargement de la page (`await fonts`, construction des planches), jamais dans
  `window.render(t)` pour une planche fixe.
- **Rien d'aléatoire résiduel** : pour un moteur qui utilisait `Math.random()` comme graine par défaut
  (`impasto/engine/impasto.js`, `Strokes.push`), la graine de repli est déterministe (dérivée de l'index du
  coup).

## 4. Parité visuelle (bloquante pour valider un kit)

Un kit n'est livré que si sa **parité** avec le rendu sans kit est mesurée :

- **5 images clés** par film, réparties sur la durée : `t ≈ 8 %, 25 %, 45 %, 65 %, 85 %` (mêmes instants,
  mêmes graines, même taille `1080x1920` pour le film vertical ; `1920x1080` pour un démo horizontal).
- **Seuils** : **SSIM ≥ 0,97** et **PSNR ≥ 30 dB** sur la luminance, pour **chaque** des 5 images. Une seule
  image sous le seuil = kit non validé.
- **Mesure** :

  ```sh
  python3 assets/kits/_base/parity_check.py --ref <stills_sans_kit> --kit <stills_avec_kit> \
      --min-ssim 0.97 --min-psnr 30 --min-frames 5
  ```

  `parity_check.py` compare les images par nom de fichier (mêmes noms dans les deux dossiers), redimensionne
  en luminance 256×256 (LANCZOS) et calcule SSIM (fenêtres 8×8 uniformes, `C1=(0.01·255)²`,
  `C2=(0.03·255)²`) et PSNR. Code 0 = parité OK, 1 = écart, 2 = erreur d'entrée.

## 5. Gain mesuré

Avant de livrer un kit, mesurer sous `LEMO_ANGLE=swiftshader` avec le benchmark CI :

```sh
python3 -m grain_de_sable.qc.render_budget --film <film_sans_kit>
python3 -m grain_de_sable.qc.render_budget --film <film_avec_kit>
```

Un kit est retenu si le rendu complet passe sous le budget (≤ 45 min) ou si le coût par image est réduit
d'au moins 1,5×, **sans dégrader la parité**. Consigner le coût mesuré avant/après dans le `KIT.md` du kit.
Le style `impasto` reste la référence : ~1,3 s/image avec le moteur du démo, ~0,17 s/image avec le kit
(planches bakees à 2×).

## 6. Intégration au film et retour arrière

- Le film copie `assets/kits/<style>/engine/` dans `film/engine/` et importe le kit depuis ce dossier : le
  film reste autonome hors du dépôt.
- Le champ déclaratif `kits` de `config/channel.json` liste les styles qui disposent d'un kit validé :
  `{"impasto": "assets/kits/impasto", "crayon-book": "assets/kits/crayon-book", "rubber-hose": "assets/kits/rubber-hose"}`.
  Un style absent de `kits` se rend avec le moteur du démo.
- Pour revenir au rendu sans kit : retirer l'import du kit dans `film.js` (le moteur du démo reste la
  référence de parité). Aucune autre modification n'est nécessaire.
- Un kit ne change jamais le scénario, les sous-titres, le son ni les événements (`events.json`).

## 7. Statut des kits

| Style | Temps de run observé (§1.5 du plan) | Statut |
|---|---|---|
| `impasto` | 107–190 min | **Validé** — kit de référence (`assets/kits/impasto/`) |
| `rubber-hose` | 132 min | **Validé** — kit `assets/kits/rubber-hose/` (overlay de pellicule pré-baké) : parité SSIM ≥ 0,9986 / PSNR ≥ 52,8 dB sur 5 images ; 284 → 116 ms/image, estimation 3,8 → 2,4 min (`KIT.md`) |
| `crayon-book` | 128 min | **Validé** — kit `assets/kits/crayon-book/` (cache papier WebGL2 + calques vides sautés, line boil préservé par clé `paperCam`/`goff`) : parité SSIM ≥ 0,9969 / PSNR ≥ 46,9 dB sur 5 images ; 884 → 220 ms/image, estimation 11,3 → 3,3 min (`KIT.md`) |

Les autres styles ne dépassent pas 1 h 40 en CI : pas de kit prévu dans cette vague.

## 8. Capture opt-in des frames de référence QC

`assets/kits/_base/video_qc_capture.mjs` fournit `parseQcTimes(raw, durationS)` et
`createQcFrameRecorder({outDir, times, fps})` pour capturer les frames de référence pendant l'unique boucle Chromium
de `video.mjs` (sans second bake). Si `outDir` est vide, le recorder est inactif : aucun comportement ne change pour
les rendus existants. Le manifeste `film/out/qc_frames/qc_frames.json` produit est lu par `grain_de_sable.qc.video_qc`
uniquement quand aucune image `--ref-frames` n'est fournie explicitement et que le manifeste contient assez d'images
valides ; sinon le contrôle retombe sur le rendu HTML habituel.
