---
name: lemo-opuscar
description: Direct and produce a short film made entirely in code in one of the Lemo-Opuscar styles (vertical 1080x1920 YouTube Short, French voice). Use for any short video production run in this repository.
---

# Lemo-Opuscar (raccourci CI)

La bibliotheque est **deja installee** dans `$HOME/lemo-opuscar` (variable `LEMO_LIB`, defaut
`$HOME/lemo-opuscar`). Toutes ses dependances coeur (npm, Chromium headless, venv Python) sont
installees par le workflow. Ne relance pas l'installation.

1. Lis `$HOME/lemo-opuscar/AGENTS.md` (regles de production), puis `DIRECTOR.md` et `TECHNIQUE.md`.
2. Le style du run est dans `$HOME/lemo-opuscar/styles/<style>/STYLE.md` : c'est le contrat visuel,
   il est fixe. Le demo (`DEMO.md`, `demo/`) s'ouvre APRES avoir ecrit `TREATMENT.md`, pour apprendre
   des techniques et **reprendre ses briques techniques** (moteur de dessin, sous-titres, transitions,
   `audio/score.py`, `audio/foley.py`, `audio/mix.py`), jamais pour reprendre son histoire ou ses plans.
   Les sources des demos des styles de la rotation et les banques d'echantillons (`core/audio/instruments/`)
   sont deja installees dans `$HOME/lemo-opuscar`.
3. Le brief complet, le contrat de sortie et le registre des sujets deja publies sont dans
   `work/<run_id>/TASK.md` (fichier `TASK.md` a la racine du run).
4. Outils du depot : `gds voice` (voix Qwen3-TTS : `ryan` narrateur, `vivian` pour un vrai dialogue/citation ;
   jamais `aiden` ; presets valides uniquement (liste blanche par voix, `doc_dynamique`, `hook_choc`...) ;
   `--takes 3`, `--max-pause 1.5`, `--max-speed 1.28`, `--rate 0`), `python -m grain_de_sable.voice.asr_check`,
   `gds qc --run-dir work/<run_id>`, `gds thumb --spec <thumbnail.json> --out <thumbnail.jpg>` (miniature =
   image peinte dediee du sujet dans le style, 1080x1920, sans texte ni assombrissement : `thumbnail.json`
   avec `art`), `python -m grain_de_sable.qc.render_budget --film <film>`,
   `python -m grain_de_sable.orchestration.schedule` (creneau de publication).
5. **Meme process qu'en local** : `TREATMENT.md` d'abord, puis look (3 images de style / planche de modele
   regardees), puis images cles `film/out/keys/passe1/` (>= 12) > regardees > `film/out/REVIEW.md` > corrigees >
   `film/out/keys/passe2/` (>= 4, reellement re-rendues) > relues > rendu complet > passe 3 (`python -m grain_de_sable.qc.review_sheets`) >
   `VERDICT: OK`. Note chaque etape dans `work/<run_id>/JOURNAL.md`.
6. Livre `work/<run_id>/deliverable/` puis ecris `work/<run_id>/DONE` (derniere action).

## Styles de la rotation (11 styles 100 % code)

Tous existent dans la bibliotheque (`$HOME/lemo-opuscar/styles/<slug>/STYLE.md`) et se produisent
en code, sans generateur d'images externe :

| Style | Slug | Particularite |
|---|---|---|
| Urban Sketch · Pen & Wash | `urban-sketch` | carnet de croquis, encre sepia, aquarelle |
| Impasto Oil Painting | `impasto` | peinture epaisse au couteau |
| Halftone Dossier | `halftone-dossier` | dossier d'archives, trame d'imprimerie |
| Scale Zoom Explainer | `flat-space-explainer` | formes plates a l'echelle, bleu nuit |
| Crayon Picture Book | `crayon-book` | livre illustre aux crayons de cire |
| Paper-cut Lightbox | `paper-lantern` | theatre de papier decoupe en profondeur (30 fps) |
| Silkscreen Travel Poster | `silkscreen-poster` | affiche serigraphie en aplats |
| Vintage Engraving Collage | `vintage-collage` | collage de gravures et coupures anciennes |
| 60s Spy Title Sequence | `spy-titles` | generique d'espionnage des annees 60 |
| Assembly-Line Diagram | `assembly-line-diagram` | schema de chaine de montage |
| 1930s Rubber Hose Cartoon | `rubber-hose` | cartoon des annees 30, gants blancs |

Le style impose du run est dans `run.json` (`style`) et `TASK.md`. La rotation complete est dans
`config/channel.json` (`style_rotation`).
