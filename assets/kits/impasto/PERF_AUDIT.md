# Audit de performance CI — `impasto`, `spy-titles`, `assembly-line-diagram` (P3)

## Mesures de référence connues
| Style | Durée historique | Cible après optimisation | Action prioritaire |
|---|---:|---:|---|
| `flat-space-explainer` | ~49 s | < 1 min | Référence saine |
| `crayon-book` (`#40`) | 13m34 × 2 rendus (1 worker) | < 3 min | Kit bakeable + capture 5 frames dans `video.mjs` |
| `rubber-hose` | ~132 min | < 15 min | Kit bakeable + cache décor par plan + retrait `shadowBlur` |
| `assembly-line-diagram` | ~95 min | < 15 min | Mesurer coût `feTurbulence`/lignes pointillées + cache grilles |
| `spy-titles` | ~97 min | < 15 min | Mesurer coût masques/gradients + cache tuiles géométriques |
| `impasto` (`#38`) | ~2h40 | < 25 min | Profiler le bake de touches de pinceau + supprimer 2e boot Chromium |

## Cause transverse n°1 : double boot Chromium pour `video_qc.py`
Actuellement `video_qc.py` relance un rendu HTML headless séparé pour extraire 5 images de contrôle. Sur `impasto`, cela déclenche un second bake des planches lourdes.

### Contrat proposé pour `video.mjs`
Ajouter un drapeau `--qc-frames-dir <dir> --qc-times 0,10,20,30,42` :
1. Pendant la boucle `window.render(t)` déjà chaude dans Chromium, enregistrer en PNG les 5 frames correspondant aux timecodes les plus proches (et écrire `qc_frames.json` avec les timecodes exacts).
2. `video_qc.py` lit d'abord `<run_dir>/film/out/qc_frames/` s'il existe et est plus récent que `final.mp4`, sinon retombe sur le rendu HTML classique.
3. Gain : **-1 boot Chromium et -1 bake complet par run** (jusqu'à -13 min sur `crayon-book` et -25 min sur `impasto`).

## Plan de profilage `impasto`
- Vérifier que `plate.js` est réellement partagé entre les workers via disque (`/tmp/impasto-cache`) et non recalculé par worker.
- Borner le nombre de touches par couche de fond et mettre en cache les calques de texture (`impasto.js`).
- Suivre le nombre de workers recommandé par `render_budget.py` (4 vCPU sans GPU saturés par SwiftShader).
