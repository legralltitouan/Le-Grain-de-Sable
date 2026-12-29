# Kit CI — `crayon-book` (spec P3)

Objectif : ramener le temps de rendu CI de **~13m34 × 2 rendus** (mesuré sur `#40` en 1 worker) vers **< 3 min**, tout en respectant le contrat `assets/kits/_base/KIT_SPEC.md` (parité visuelle **SSIM ≥ 0,97**, **PSNR ≥ 30 dB** via `parity_check.py`).

## Planches bakeables une fois par film
1. **`paper-grain.png`** (`1080×1920`) : grain papier vergé + fibres courtes généré de façon déterministe (graine fixe) via `assets/kits/_base/paper.js` et `cache.js`.
2. **`wax-hatch-tile.png`** (`512×512` sans couture) : hachures de crayon cire en 3 densités (ombre légère, moyenne, dense) — réutilisées en motif `CanvasPattern` au lieu de redessiner des milliers de segments à chaque frame.
3. **`vignette-deckle.png`** (`1080×1920`) : bordure album jeunesse dessinée une seule fois.

## Règles de performance (4 vCPU, sans GPU)
- Utiliser **2 à 4 workers** uniquement après bake unique de la planche papier.
- Remplacer les filtres SVG `feTurbulence` animés par un léger décalage `transform` (graine fixe `#boil` ou rotation entre 3 tuiles pré-générées).
- Capturer les 5 images de contrôle `video_qc.py` directement pendant la passe `video.mjs` (supprime le 2e boot Chromium).

## Validation CI
1. Générer les frames de référence sans kit puis avec kit à `t = 0, 12, 24, 36, 46 s`.
2. Vérifier `parity_check.py --ssim-min 0.97 --psnr-min 30`.
3. Vérifier `render_budget --film <film>` → `BUDGET RENDU : OK` (≤ 45 min).
