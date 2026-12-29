# État d’avancement — Roadmap Le Grain de Sable (branche `AIproposition`)

> **Sécurité branche `main`**
> - La branche GitHub `main` (`a7f02bb`) n’a **pas** été modifiée.
> - Le dépôt réel `https://github.com/legralltitouan/Le-Grain-de-Sable` a été lu en lecture seule (`git clone --depth 1`) pour aligner les modules Python, les tests unitaires et les workflows directement sur l’arborescence réelle (`src/grain_de_sable/`, `tests/unit/`, `prompts/freebuff_task.md`).
> - Pour pousser proprement sans jamais écraser `main`, utilise `proposals/AIproposition.patch` ou `proposals/apply_AIproposition.sh` en suivant **`proposals/GUIDE_BRANCHE_FACILE.md`**.

## Ce qui est prêt et vérifié dans `AIproposition`

### P1 — Stabiliser la production quotidienne
- [x] `.github/workflows/shorts.yml` : crons décalés (`17 6`, `23 10`, `19 13` UTC), warning explicite si `SHORTS_DRY_RUN=1`, entrée optionnelle `custom_publish_at` validée en ISO 8601 UTC, runners `ubuntu-24.04`.
- [x] `src/grain_de_sable/publish/youtube_thumbnail_wait.py` + intégration rétro-compatible dans `youtube_client.py` (attente `processingStatus` avant `thumbnails.set`, fallback propre si HTTP 403 `scope_missing`, compatible avec `FakeService` de `test_youtube_journal.py`).
- [x] `config/pronunciation_fr.json` : `Carl Webb` → `Karl Wèb`, `Roanoke` → `Roanok` + 18 noms étrangers courants ajoutés (41 regex compilées et validées via le vrai `text_norm_fr.py`).
- [x] `tests/unit/test_lot11.py` et `tests/unit/test_text_norm_fr.py` mis à jour pour les nouveaux crons et `Karl Wèb`.
- [x] `docs/P1_OPS_CHECKLIST.md` : checklist ops (YouTube Studio, `cron-job.org`, Dependabot, nettoyage vieilles branches / `%TEMP%\deps`).

### P2 — Qualité globale & révision indépendante
- [x] `src/grain_de_sable/qc/vision_judge.py` : juge vision multimodal indépendant (stdlib, retry HTTP `429`/`5xx`, suppression fences JSON, garde `revue_video/` vide, JSON strict `{pass, issues}` + génération `vision_fix_brief.md` si `severity: "high"`).
- [x] `src/grain_de_sable/qc/audio_artifacts_qc.py` : contrôle PCM16 WAV anti-artefacts Qwen3-TTS (`line_too_long`, `excessive_duration_vs_syllables`, `too_fast_vs_syllables`, `internal_long_silence`, `isolated_trailing_spike`, `isolated_leading_spike`).
- [x] `src/grain_de_sable/qc/geometry_qc.py` : zones sûres YouTube Shorts (bas 22 % `y > 1498`, droite `140 px` `x > 940`), chevauchements de textes, polices petites/ambiguës, répétition de cadrage consécutive.
- [x] `tests/unit/test_p1_p4_roadmap.py` : 12/12 tests unitaires verts (P1–P4).

### P3 — Accélérer les styles lents & vitesse CI
- [x] `assets/kits/crayon-book/` (`KIT.md`, `engine/plate.js`, `engine/crayon.js`) — 100 % déterministe (commentaire nettoyé pour passer les tests substring de `test_kits_base.py`).
- [x] `assets/kits/rubber-hose/` (`KIT.md`, `engine/plate.js`, `engine/rubber.js`) — 100 % déterministe, sans `shadowBlur`.
- [x] `assets/kits/impasto/PERF_AUDIT.md` + `assets/kits/_base/video_qc_capture.mjs` (compatible avec `--ref-frames` / `--ref-times` déjà présents dans `video_qc.py`).
- [x] `config/channel.json["kits"]` volontairement inchangé (`impasto` uniquement) tant que `parity_check.py` (SSIM ≥ 0,97) n’a pas tourné sur Chromium/SwiftShader.
- [x] `prompts/freebuff_task.md` allégé de **58 213 B → 9 592 B (−83,5 %)** avec exemples déportés dans `.agents/skills/lemo-opuscar/references/examples.md` — **100 %** des tokens et placeholders de `tests/unit/test_prompt_thresholds.py` conservés.

### P4 — Résilience, secours agent et sauvegardes
- [x] `.github/workflows/auth-check.yml` : contrôle mensuel en lecture seule du refresh token OAuth YouTube (`pipeline-alert` en cas d’échec).
- [x] `config/resilience.json` : chaîne de secours agent, mode hybride JSON, plan de miroirs (Release GitHub + Cloudflare R2 pour `Qwen3-TTS-1.7B` 2,29 Go).
- [x] `src/grain_de_sable/voice/tts_fallback.py` (`piper` / `http` au contrat exact `voice/`) et `src/grain_de_sable/orchestration/hybrid_plan.py`.
- [x] Runners pinnés sur `ubuntu-24.04` dans tous les workflows (`shorts.yml`, `analytics.yml`, `ci.yml`, `auth-check.yml`, `pages.yml`).

### P5 — App web de pilotage (`site/` + GitHub Pages)
- [x] `site/index.html`, `site/styles.css`, `site/app.js` (statut du jour, compte à rebours Paris DST, alertes `pipeline-alert`, roue des 11 styles, catalogue vidéo, analytics, dispatch avec PAT en `localStorage`, déchiffrement réel Web Crypto AES-256-GCM).
- [x] `scripts/build_dashboard_data.mjs`, `scripts/test_dashboard_leak.mjs`, `.github/workflows/pages.yml` + ajout de `site/data/`, `site/previews/`, `site/fonts/` dans `.gitignore`.

### P6 — Pilotage éditorial & croissance
- [x] `config/topic_backlog.json` : 8 affaires historiques documentées pré-sourcées (≥ 2 domaines HTTPS distincts chacune, vérifiées uniques face à `state/published.json`).

## Vérifications exécutées ici (honnêtes)
- `py_compile` sur les 10 fichiers Python modifiés/ajoutés : **OK**
- `tests/unit/test_p1_p4_roadmap.py` (`unittest`) : **12/12 OK**
- `test_prompt_thresholds.py` (équivalent Python hors `jsonschema`/Pillow) : **OK (−83,5 %, 0 placeholder orphelin, 0 token manquant)**
- `text_norm_fr.py` réel sur `config/pronunciation_fr.json` (41 regex) : **OK** (`Carl Webb` → `Karl Wèb`, `Roanoke` → `Roanok`)
- `youtube_client._set_thumbnail` testé avec `LegacySvc` (sans `videos().list`) et `PollingSvc` (`processing` → `succeeded`) : **OK**
- `node --check` sur tous les `.js`/`.mjs` : **OK**
- `node scripts/build_dashboard_data.mjs && node scripts/test_dashboard_leak.mjs` : **OK** (anti-fuite + aller-retour AES-256-GCM)
- `state/` strictement inchangé face à `main` : **OK**

## Ce qui reste à faire côté utilisateur / CI réelle
- Appliquer `proposals/AIproposition.patch` sur une branche `AIproposition` depuis `origin/main` et pousser (`proposals/GUIDE_BRANCHE_FACILE.md`).
- Laisser la CI GitHub (`ci.yml`) exécuter `ruff`, `mypy`, `pytest` (Python 3.12 + `jsonschema` + `Pillow` + `google-api-python-client`) et `shellcheck`, ainsi que la validation YAML des workflows.
- Valider la parité visuelle (`parity_check.py`, SSIM ≥ 0,97) de `crayon-book` et `rubber-hose` sur Chromium/SwiftShader avant de les ajouter dans `config/channel.json["kits"]`.
- Actions externes : YouTube Studio (téléphone + passage public de `#39` `piMrXDr6Htg`), `cron-job.org` (07:00/11:00/14:00 Paris), Dependabot PR, nettoyage vieilles branches / `%TEMP%\deps`, activation GitHub Pages (+ secret optionnel `DASHBOARD_PASSWORD`), régénération token OAuth `--with-readonly`, upload miroirs (Release/R2), test `AGENT_PROVIDER=auto` sur code 42.
