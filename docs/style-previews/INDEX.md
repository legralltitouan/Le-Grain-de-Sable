# Aperçus des styles — index

Les styles de la rotation sont tous produisibles **100 % code** dans Lemo-Opuscar (`LEMO_LIB/styles/<slug>/`).

- `current/style-<slug>.jpg` : affiche de référence des **11 styles** de la rotation (à comparer à chaque run).
- `archive/` : anciens aperçus (planches des 4 pilotes `pilote-*.jpg`, bandes démo verticales `demo-*.jpg`,
  planches d'exploration `09-quick-picks.jpg` et `polar-enquete.jpg`). Conservés pour l'historique, pas pour
  la comparaison de style.

## Rotation actuelle (ordre de `style_rotation` dans `config/channel.json`)

Temps observé = durée totale UTC des runs `dry-run` enregistrés dans `state/rotation.json` du 22 au
26/12/2026 (1 run par style, impasto = 3 runs : 107, 190 et 153 min ; médiane 153 min). Le curseur courant
et l'historique des runs sont dans `state/rotation.json` (source unique).

| # | Style | Aperçu | Temps observé (médiane) | Kit CI | Notes |
|---:|---|---|---|---|---|
| 1 | `urban-sketch` | `current/style-urban-sketch.jpg` | 79 min | — | Lavis + encre, style du pilote historique (`archive/pilote-urban-sketch.jpg`) |
| 2 | `impasto` | `current/style-impasto.jpg` | 153 min (3 runs : 107 / 153 / 190) | **`assets/kits/impasto/`** | Kit CI livré (planches bakees, `KIT.md`) ; comparer au poster du démo |
| 3 | `halftone-dossier` | `current/style-halftone-dossier.jpg` | 77 min | — | Style du pilote historique (`archive/pilote-halftone-dossier.jpg`) |
| 4 | `flat-space-explainer` | `current/style-flat-space-explainer.jpg` | 69 min | — | Canvas 2D léger |
| 5 | `crayon-book` | `current/style-crayon-book.jpg` | 128 min | **`assets/kits/crayon-book/`** | Kit CI livré (cache papier WebGL2 + calques vides sautés, `KIT.md`) ; parité SSIM ≥ 0,9969 / PSNR ≥ 46,9 dB ; 884 → 220 ms/image |
| 6 | `paper-lantern` | `current/style-paper-lantern.jpg` | 64 min | — | Exige 30 fps (accepté par le format) |
| 7 | `silkscreen-poster` | `current/style-silkscreen-poster.jpg` | 68 min | — | Sérigraphie, aplats et trame |
| 8 | `vintage-collage` | `current/style-vintage-collage.jpg` | 59 min | — | Style le plus rapide |
| 9 | `spy-titles` | `current/style-spy-titles.jpg` | 97 min | — | Générateur de titres animés |
| 10 | `assembly-line-diagram` | `current/style-assembly-line-diagram.jpg` | 95 min | — | Diagramme de chaîne |
| 11 | `rubber-hose` | `current/style-rubber-hose.jpg` | 132 min | **`assets/kits/rubber-hose/`** | Kit CI livré (overlay pellicule pré-baké, contraste seul, `KIT.md`) ; parité SSIM ≥ 0,9986 / PSNR ≥ 52,8 dB ; 284 → 116 ms/image |

## Contrat des kits

- Contrat commun : `assets/kits/_base/KIT_SPEC.md` (cache par clé FNV-1a `plateKey`, `mulberry32`
  déterministe, helpers bruit/grain/papier, vérificateur `parity_check.py` : SSIM ≥ 0,97 et PSNR ≥ 30 dB
  sur 5 images).
- Champ déclaratif : `config/channel.json` → `kits` (validé par `config/channel.schema.json`).
- Trois kits sont déclarés dans `config/channel.json` → `kits` : `impasto`, `crayon-book` et `rubber-hose`.
  Les kits `crayon-book` et `rubber-hose` sont validés localement sous Chromium/SwiftShader avec
  `parity_check.py` (SSIM ≥ 0,97 et PSNR ≥ 30 dB sur 5 images) et `render_budget` ; mesures dans leurs `KIT.md`.

## Archive (`archive/`)

| Fichier | Origine |
|---|---|
| `pilote-urban-sketch.jpg`, `pilote-urban-sketch-thumbnail.jpg` | Planche du pilote `urban-sketch` + miniature |
| `pilote-impasto.jpg`, `pilote-impasto-thumbnail.jpg` | Planche du pilote `impasto` + miniature |
| `pilote-halftone-dossier.jpg`, `pilote-halftone-dossier-thumbnail.jpg` | Planche du pilote `halftone-dossier` + miniature |
| `pilote-scale-zoom.jpg`, `pilote-scale-zoom-thumbnail.jpg` | Planche du pilote `scale-zoom` (devenu `flat-space-explainer`) |
| `demo-<style>.jpg` (7 fichiers) | Bandes démo verticales 24–28 s des 7 autres styles |
| `09-quick-picks.jpg`, `polar-enquete.jpg` | Planches d'exploration anciennes |
