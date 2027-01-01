# Kit crayon-book pour la CI (cache de papier + calques vides)

Kit du contrat [`assets/kits/_base/KIT_SPEC.md`](../_base/KIT_SPEC.md). Le demo `crayon-book` est un
compositeur WebGL2 (papier granuleux, ~20 passes plein cadre 1920x1080) double de calques Canvas2D. Le kit
garde les memes shaders, les memes couleurs et le meme « line boil » (le bruit de trait depend de `BOIL.step`
et de `paperCam`), mais :

- **bake le papier une seule fois par etat de camera/offset** dans deux textures plein cadre (`RGBA16F`, repli
  `RGBA8`) : `FS_TOOTH` le calcule, `FS_CRAYON` et `FS_FINAL` l'echantillonnent au pixel pres (NEAREST + voisins) ;
- **saute les calques 2D vides** : `crayon.js` marque chaque canvas (`__dirty`) et `gl.js` n'upload ni ne
  compose un calque efface mais non redessine ;
- **synchronise le snapshot Canvas2D apres `clear()`** (`getImageData(0, 0, 1, 1)`) : sous Chromium/SwiftShader,
  un calque efface puis dessine uniquement hors ecran peut sinon etre uploade avec son ancien contenu.

## Mise en place

```sh
mkdir -p <film>/engine
cp <racine du depot>/assets/kits/crayon-book/engine/gl.js     <film>/engine/gl.js
cp <racine du depot>/assets/kits/crayon-book/engine/crayon.js <film>/engine/crayon.js
```

Dans le film, remplacer les fichiers `gl.js` et `crayon.js` du demo par ceux du kit : `main.js`, `film.js`,
`rig.js`, `world.js` et `chars.js` restent identiques et importent toujours `./gl.js` et `./crayon.js`.
Aucune modification du scenario, des sous-titres ni des evenements n'est necessaire.

## Contrat KIT_SPEC

- **Determinisme** (KIT_SPEC §3) : aucun `Math.random()`, `Date.now()` ni `performance.now()` dans le moteur.
  La cle de cache du papier est derivee de `paperCam` (`pc`), de `toothScale` et de l'offset de dessin (`goff`),
  donc le grain et le boil restent identiques image par image ; changer de camera ou de pas de boil re-bake le papier.
- **Parite visuelle** (KIT_SPEC §4) : 5 images cles du demo horizontal 1920x1080 (8 %, 25 %, 45 %, 65 %, 85 %
  de 52 s), comparees au rendu natif avec `assets/kits/_base/parity_check.py` (**SSIM >= 0,97**, **PSNR >= 30 dB**).
- **Gain** (KIT_SPEC §5) : consigne ci-dessous, mesure avec `python -m grain_de_sable.qc.render_budget` sous
  `LEMO_ANGLE=swiftshader`, en 1920x1080 (demo horizontal).

## Cout mesure et parite

Mesures `render_budget` (1248 images, 52 s a 24 i/s, SwiftShader, 1920x1080) :

| Version | Mediane nette | Estimation complete (4 workers) | Chargement |
|---|---:|---:|---:|
| Demo sans kit | 884 ms/image | 11,3 min | ~0 s |
| Kit `crayon-book` | **220 ms/image** | **3,3 min** (fourchette 3,3–4,8 min) | ~0 s |

Gain par image : **~4,0x** (884 -> 220 ms) ; estimation complete : 11,3 -> 3,3 min.
Le sondage 4 workers du kit donne 0,46–0,66 s/image sous contention (gain x1,5 vs 1 processus).

Parite sur les 5 images cles (`parity_check.py`, reference = rendu natif sans kit, une page neuve par image) :

| Image | SSIM | PSNR |
|---|---:|---:|
| `frame_4.16.jpg` | 0,9991 | 57,14 dB |
| `frame_13.jpg` | 0,9983 | 51,87 dB |
| `frame_23.4.jpg` | 0,9983 | 48,73 dB |
| `frame_33.8.jpg` | 0,9978 | 46,93 dB |
| `frame_44.2.jpg` | 0,9969 | 48,19 dB |

Toutes les images sont au-dessus des seuils (SSIM >= 0,97, PSNR >= 30 dB) : **kit valide**.

## Reglages et limites

- **Memoire** : deux textures `RGBA16F` (repli `RGBA8`) de 1920x1080 pour le cache papier, plus les canvas de
  calques du demo ; aucun budget supplementaire significatif.
- **Changement de scene** : le cache papier est indexe par `paperCam`/`toothScale`/`goff` ; une nouvelle valeur
  re-bake immediatement les deux textures, sans cache perime.
- **Calques vides** : le saut `__dirty` est sûr car `clear()` remet le drapeau a faux et toutes les methodes de
  dessin du demo (`fill`, `stroke`, `fillRect`, `strokeRect`, `fillText`, `strokeText`, `drawImage`,
  `putImageData`) sont enveloppees. Le `getImageData(0, 0, 1, 1)` apres `clear()` est volontaire (cout negligeable).
- **Retour arriere** (KIT_SPEC §6) : remettre `gl.js` et `crayon.js` du demo.
