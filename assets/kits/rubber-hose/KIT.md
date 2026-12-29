# Kit CI — `rubber-hose` (spec P3)

Objectif : réduire le temps de rendu CI historique (**~132 min**) à **< 15 min** tout en conservant la parité visuelle **SSIM ≥ 0,97** et **PSNR ≥ 30 dB** (`assets/kits/_base/KIT_SPEC.md`).

## Planches bakeables une fois par film
1. **`vintage-paper-bg.png`** (`1080×1920`) : grain cellulose 1930s + légères rayures verticales sépia via `assets/kits/_base/paper.js` et `textures.js`.
2. **`halftone-dots.png`** (`256×256` sans couture) : trame de points d'ombre pré-rendue en `CanvasPattern`.
3. **`film-scratches-sprite.png`** (4 variantes côte à côte) : évite de recalculer des particules aléatoires seedées à chaque frame.

## Optimisations moteur
- Mettre en cache les décors fixes d'arrière-plan (`OffscreenCanvas` / `canvas` statique par plan) : seuls les personnages rubber-hose (membres en courbes Bézier quadratiques) sont redessinés à 24 i/s.
- Désactiver les ombres floues `ctx.shadowBlur` coûteuses sous SwiftShader au profit de silhouettes décalées pleines (`#1c1814`, alpha 0.25).
- Capturer les 5 images `video_qc.py` durant `video.mjs` pour éviter un second boot Chromium.

## Validation CI
- Comparer 5 frames avec/sans kit via `parity_check.py` (SSIM ≥ 0,97, PSNR ≥ 30 dB).
- Mesurer le budget avec `python -m grain_de_sable.qc.render_budget --film <film>`.
