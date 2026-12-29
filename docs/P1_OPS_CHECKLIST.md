# P1 — Checklist opérationnelle (commandes prêtes à exécuter sur ton poste / GitHub)

## 1. Créer la branche `AIproposition` sans jamais toucher `main`
```sh
git fetch origin
git checkout -b AIproposition origin/main
# Copier uniquement les fichiers voulus depuis l'export AI Studio :
#   .github/workflows/{shorts,analytics,ci,auth-check,pages}.yml
#   config/{pronunciation_fr,topic_backlog,resilience}.json
#   assets/kits/{crayon-book,rubber-hose}/**
#   assets/kits/impasto/PERF_AUDIT.md
#   assets/kits/_base/video_qc_capture.mjs
#   .agents/skills/lemo-opuscar/references/examples.md
#   site/**, scripts/build_dashboard_data.mjs, scripts/test_dashboard_leak.mjs
#   proposals/**
git status
git push -u origin AIproposition
```

## 2. Nettoyer les vieilles branches & `%TEMP%\deps` (1,3 Go)
```sh
git branch -r | grep -E 'origin/(refactor/vague-|feat/voice-showroom-v2)'
# Après vérification :
# git push origin --delete refactor/vague-1 feat/voice-showroom-v2
```
Sous Windows (PowerShell) :
```powershell
Remove-Item -Recurse -Force "$env:TEMP\deps"
```

## 3. Configurer `cron-job.org` (gratuit) en renfort des crons GitHub
Créer **3 jobs** sur fuseau `Europe/Paris` (`07:00`, `11:00`, `14:00`) :
- **Méthode** : `POST`
- **URL** : `https://api.github.com/repos/legralltitouan/Le-Grain-de-Sable/actions/workflows/shorts.yml/dispatches`
- **Headers** :
  - `Accept: application/vnd.github+json`
  - `Authorization: Bearer <PAT_FINE_GRAINED_ACTIONS_WRITE>`
  - `Content-Type: application/json`
- **Body** :
```json
{"ref":"main","inputs":{"style":"auto","schedule_mode":"demain-16h","dry_run":"false"}}
```

## 4. Vérifications YouTube Studio (30/12 à 16:00 CET)
1. YouTube Studio → Paramètres → Chaîne → Éligibilité des fonctionnalités → *Fonctionnalités intermédiaires* (téléphone validé pour miniatures custom).
2. Vérifier le passage automatique en `public` de `piMrXDr6Htg` (#39) à 16:00 CET (confirme que le projet Google Cloud non audité ne bloque pas la visibilité `public`).
3. Vérifier visuellement la miniature custom sur le prochain run réel.
