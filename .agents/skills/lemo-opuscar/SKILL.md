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
   il est fixe. Le demo (`DEMO.md`, `demo/`) ne s'ouvre qu'APRES avoir ecrit `TREATMENT.md`, et
   seulement pour apprendre des techniques (jamais pour reprendre son histoire ou ses plans).
3. Le brief complet, le contrat de sortie et le registre des sujets deja publies sont dans
   `work/<run_id>/TASK.md` (fichier `TASK.md` a la racine du run).
4. Outils du depot : `scripts/qwen_tts.py` (voix Qwen3-TTS), `scripts/voice_check.py`,
   `scripts/make_thumbnail.py`, `scripts/validate_deliverable.py`.
5. Livre `work/<run_id>/deliverable/` puis ecris `work/<run_id>/DONE` (derniere action).
