# Kit impasto pour la CI (planches en cache)

Kit de référence du contrat [`assets/kits/_base/KIT_SPEC.md`](../_base/KIT_SPEC.md).

Moteur du demo `styles/impasto/demo/engine/impasto.js` + `plate.js`, avec **planches fixes peintes une seule fois**
puis reutilisees a chaque image (`bake` / `drawBaked`). Meme rendu que le demo (coups de couteau, lumiere rasante,
etalonnage), mais ~8x plus rapide sans GPU — c'est ce qui permet de rendre un film impasto **image par image a
24 i/s** sur les 4 vCPU de la CI.

## Mise en place

```sh
mkdir -p <film>/engine
cp <racine du depot>/assets/kits/impasto/engine/impasto.js <film>/engine/impasto.js
cp <racine du depot>/assets/kits/impasto/engine/plate.js   <film>/engine/plate.js
```

Dans `film.js` :

```js
import { Impasto, Strokes, KNIFE, DAB, hex } from './engine/impasto.js';

// ss: 1 pour l'image (la qualite 2x vient du bake des planches) ; bakeSS: 2 comme le demo
const E = new Impasto(canvas, { W: 1080, H: 1920, ss: 1, bakeSS: 2 });

// --- au chargement : chaque planche fixe est peinte UNE fois (Ref + paintRef comme le demo) ---
// b = { ref, strokes } renvoye par le constructeur de planche (Ref(w,h,scale) + paintRef)
const up = (b) => E.bake(E.batch(b.strokes.data()), { tex: E.texture(b.ref.ctx.canvas), w: b.ref.w, h: b.ref.h });
const P = { sea: up(buildSeaBg()), ship: up(buildShip()), title: up(buildText(...)) };

// --- a chaque image (window.render(t)) ---
function frame(t) {
  E.begin();
  E.drawBaked(P.sea, { cam, t });                                   // planche plein cadre + camera
  E.drawBaked(P.ship, { cam, M: place(x, y, s, rot, 300, 320), t }); // sprite place par matrice M
  // coups de couteau ANIMES (ecume, faisceaux, personnages, pluie, reflets...) : inchanges
  E.drawNow(dyn.data(), { t, cam, grey: 0, reveal: -1e6, run: .5 });
  E.finish({ /* post comme le demo */ });
}
```

`up()` remplace le `{b: E.batch(...), tex: E.texture(...), w, h}` du demo : la planche est bakee (couleur + hauteur
en cache 1x) au lieu d'etre redessinee a chaque image. `plate(pl, o)` du demo devient :

```js
function plate(pl, o) {
  const ua = o.appear === undefined ? 1 : seg(o.t, o.appear + 0.5, o.appear + 1.0);
  if (ua <= 0) return;
  E.drawBaked(pl, { ...o, M: o.M || [1, 0, 0, 1, 0, 0], alpha: (o.alpha ?? 1) * ua });
}
```

## Contrat KIT_SPEC

- **API de bake** (KIT_SPEC §2.1) : `E.bake(batch, { tex, w, h })` renvoie `{ tc, th, w, h }` ; `E.drawBaked(bk, o)`
  dessine le cache avec `cam`, `M`, `alpha`, `grey`, `t`, `reveal`, `revDur`, `revC`, `tint` ; les coups animes
  passent par `drawNow` / `draw`.
- **Determinisme** (KIT_SPEC §3) : aucun `Math.random()` dans le moteur ; la graine de repli de `Strokes.push`
  est derivee de l'index du coup (`(n * 37.719) % 100`). Memes coups + meme graine = meme planche.
- **Invalidation** : le cache de planches est en memoire de page (`bake()` une fois au chargement, puis
  `drawBaked()`) ; toute planche modifiee est re-bakee au chargement suivant. Une cle de cache stable peut etre
  derivee avec `plateKey('impasto', nom, params)` de `assets/kits/_base/cache.js`.
- **Parite visuelle** (KIT_SPEC §4) : comparer 5 images cles (8 %, 25 %, 45 %, 65 %, 85 % de la duree) du film
  avec et sans kit via `python3 assets/kits/_base/parity_check.py --ref <sans_kit> --kit <avec_kit>` :
  **SSIM ≥ 0,97** et **PSNR ≥ 30 dB** sur chaque image.
- **Gain** (KIT_SPEC §5) : consigner le cout mesure avant/apres avec `python -m grain_de_sable.qc.render_budget` sous
  `LEMO_ANGLE=swiftshader`.

## Reglages et limites

- **Planches** : prendre le meme format que le demo/pilote (`Ref(SW, SH, 1)` avec `SW, SH = 1280, 2200`, plus grand que
  le cadre pour que la camera puisse bouger dedans), `paintRef(R, { R: [48, 24, 12, 6], T: 16, ... })`, puis ajouter
  les details explicites (ecume, reflets, etoiles) comme dans le demo. Les planches bakees gardent toute leur
  matiere : c'est la qualite du demo.
- **Pas de `appear` par coup ni de `reveal` par coup sur une planche bakee** : pour les transitions, utiliser
  `alpha` (fondu), le voile radial `reveal` (approx.) ou des coups dynamiques par-dessus. Les titres/notations qui
  apparaissent se dessinent tres bien en coups dynamiques (`drawNow`) ou par `alpha`.
- **Cout** (mesure sur le film pilote, SwiftShader, 1080x1920) : moteur du demo 1,3 s/image ; ce kit 0,17 s/image.
  En CI (4 vCPU) : ~1,5-2 s/image sur 1 worker (SwiftShader sature deja le CPU) -> 1312 images, plus ~3-5 min de
  bake au chargement (~2x moins sur le runner public a 4 vCPU, `--workers 4` si le sondage montre un gain).
  Si le temps manque : `bakeSS: 1` (bake ~3x plus rapide, planches un peu moins lisses) ou moins de planches.
- **Toujours mesurer avant de lancer le rendu complet** :
  `python3 -m grain_de_sable.qc.render_budget --film <film>` (3 images en mode CI + estimation en minutes).
- **Retour arriere** (KIT_SPEC §6) : repasser `film.js` sur le moteur du demo sans `bake`/`drawBaked`.
