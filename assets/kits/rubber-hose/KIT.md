# Kit rubber-hose pour la CI (overlay de pellicule pre-bake)

Kit du contrat [`assets/kits/_base/KIT_SPEC.md`](../_base/KIT_SPEC.md). Le demo `rubber-hose` peint deja ses
deux fonds une seule fois au chargement (`bg.js`) ; le cout par image vient surtout du post-traitement
« pellicule 1930 » de `film.js` : clip arrondi, `filter = blur(0.55px) contrast(1.14)` sur la scene, flicker,
rayures, poussiere, cheveu, vignette radiale et ombre de bord floue 6 px. Le kit :

- **bake une seule fois au chargement** un overlay 1920x1080 (`bakeOverlay`) contenant le noir hors du cadre
  arrondi, la vignette radiale et l'ombre de bord floue (meme `roundRect`, memes couleurs, meme `blur(6px)`) ;
- **conserve le filtre de contraste seul** (`contrast(1.14)`) sur `drawImage(scene, wx, wy)` et retire le
  `blur(0.55px)` (sous-pixel, ecart mesure negligeable) ;
- garde a l'identique le gate weave, le flicker, les rayures, la poussiere, le cheveu et le `jump` aux coupes.

## Mise en place

```sh
mkdir -p <film>/engine
cp <racine du depot>/assets/kits/rubber-hose/engine/film.js <film>/engine/film.js
```

Dans le film, remplacer `film.js` du demo par celui du kit : `main.js`, `bg.js`, `scenes.js`, `toon.js`,
`chars.js`, `story.js` et `events.js` restent identiques. `makeFilm(main)` expose le meme `{ g, scene, sg }`
(plus `overlay`) et `post(F, t, o)` garde la meme signature. Aucune modification du scenario, des sous-titres
ni des evenements n'est necessaire.

## Contrat KIT_SPEC

- **Determinisme** (KIT_SPEC §3) : aucun `Math.random()`, `Date.now()` ni `performance.now()` ; l'overlay est
  calcule une fois avec des parametres fixes (meme rendu a chaque chargement), et le post par image ne depend
  que de `t`, de `F.scene` et de `o.jump`/`o.clean`.
- **Parite visuelle** (KIT_SPEC §4) : 5 images cles du demo horizontal 1920x1080 (8 %, 25 %, 45 %, 65 %, 85 %
  de 50 s), comparees au rendu natif avec `assets/kits/_base/parity_check.py` (**SSIM >= 0,97**, **PSNR >= 30 dB**).
- **Gain** (KIT_SPEC §5) : consigne ci-dessous, mesure avec `python -m grain_de_sable.qc.render_budget` sous
  `LEMO_ANGLE=swiftshader`, en 1920x1080 (demo horizontal).

## Cout mesure et parite

Mesures `render_budget` (1200 images, 50 s a 24 i/s, SwiftShader, 1920x1080) :

| Version | Mediane nette | Chargement (fonds peints) | Estimation complete (4 workers) |
|---|---:|---:|---:|
| Demo sans kit | 284 ms/image | ~72 s | 3,8 min |
| Kit `rubber-hose` | **116 ms/image** | ~69 s | **2,4 min** (fourchette 2,4–3,6 min) |

Gain par image : **~2,45x** (284 -> 116 ms) ; estimation complete : 3,8 -> 2,4 min. Le chargement reste
domine par la peinture unique des fonds du demo (`paintKitchen`/`paintCupboard`, inchangee).

Parite sur les 5 images cles (`parity_check.py`, reference = rendu natif sans kit) :

| Image | SSIM | PSNR |
|---|---:|---:|
| `frame_4.jpg` | 0,9986 | 52,77 dB |
| `frame_12.5.jpg` | 0,9993 | 54,62 dB |
| `frame_22.5.jpg` | 0,9990 | 54,19 dB |
| `frame_32.5.jpg` | 0,9995 | 56,55 dB |
| `frame_42.5.jpg` | 0,9994 | 54,09 dB |

Toutes les images sont au-dessus des seuils (SSIM >= 0,97, PSNR >= 30 dB) : **kit valide**.

## Reglages et limites

- **Overlay** : un seul canvas 1920x1080 supplementaire, cree dans `makeFilm` au chargement ; il n'est jamais
  redessine (un seul `drawImage` par image). L'overlay contient aussi le noir hors cadre : le `fillRect` noir
  plein cadre du debut de `post` reste present pour effacer l'image precedente mais pourrait etre retire si
  besoin (les coins arrondis sont deja noirs dans l'overlay).
- **Filtre** : `contrast(1.14)` est conserve ; le `blur(0.55px)` est retire. Pour le remettre, une ligne dans
  `post` (`g.filter = 'blur(0.55px) contrast(1.14)'`) ; la parite reste valide (~55–61 dB) mais le cout remonte.
- **Chargement** : les fonds du demo restent peints au chargement (~69 s sur un runner CI sans GPU) ; le kit
  n'y touche pas pour preserver exactement les images de reference.
- **Retour arriere** (KIT_SPEC §6) : remettre `film.js` du demo.
