# Freebuff dans GitHub Actions

## Pourquoi tmux ?

Le CLI Freebuff (`npm install -g freebuff`) est **interactif uniquement** : pas de mode
`--headless`, pas de `--print`, pas de prompt en argument (verifie sur le depot upstream et la
doc officielle). La seule facon fiable de l'automatiser aujourd'hui est de le piloter dans un
terminal virtuel. Le pipeline utilise donc **tmux** :

1. `python -m grain_de_sable.agents.freebuff_creds seed` écrit `~/.config/manicode/credentials.json` depuis le
   secret `FREEBUFF_CREDENTIALS_JSON` et `settings.json` (onboarding déjà vu).
2. `freebuff --cwd <repo> --trust-agents` est lance dans une session tmux 220x50.
3. Le pilote attend l'écran de chat (`for history`) et lit le **pied de page du chat** (la ligne
   `<Modele> • <effort> · ... · /model to change · Chat: ...` ; les cartes du selecteur de modeles,
   du type `GPT-6 Luna • High ...` ou `Beam 1.0 · ...`, sont ignorees). Le modele attendu par defaut
   est **DeepSeek V4.1 Flash** (jamais la variante `Efficient`) ; `FREEBUFF_MODEL_PREFER` (regex)
   le surcharge. Si le pied de page ne correspond pas, le pilote ouvre `/model` et ne valide qu'une
   carte dont le titre correspond, puis relit le pied de page. Avec `FREEBUFF_REQUIRE_MODEL=1`
   (defaut), le run s'arrete si le modele actif n'est pas le bon : le 25/12, le CLI avait lance le
   run 14 sur « Beam 1.0 » (modele gratuit sans lecture d'images) parce que l'ancien pilote avait
   pris une carte du selecteur pour le pied de page — 3 h pour un film refuse. Le pilote envoie
   ensuite `/reasoning` pour viser **Max** : si le CLI ouvre son echelle de raisonnement, il
   selectionne Max (ou le plus haut niveau) ; si `/reasoning` ouvre le selecteur de modeles, il ne
   valide que la carte « DeepSeek V4.1 Flash ... • Max » si elle existe, sinon Echap (modele
   inchange, note dans le log). `FREEBUFF_REQUIRE_EFFORT=1` rend l'absence de Max bloquante,
   `FREEBUFF_EFFORT` vise un autre niveau, `FREEBUFF_REQUIRE_MODEL=0` desactive le controle de modele.
4. Le pilote envoie une **consigne courte** (~400 caractères) qui demande à l'agent de lire
   `work/<run>/TASK.md` : un collage de 20 Ko est ignoré sans message par la zone de saisie du CLI.
   Sur le runner CI réel (`freebuff@0.2.39`), le collage tmux échoue en essai 1 et la frappe directe
   (`send-keys -l`) réussit en essai 2 : le pilote tente donc la **frappe directe en essai 1** puis le
   **collage en essai 2**. Il vérifie que le texte apparaît bien dans la saisie avant d'appuyer sur
   Entrée, puis attend un signe de démarrage (barre de statut occupée, boîte d'admission).
5. Le pilote repond aux **boites d'admission** et journalise leur texte complet :
   - `Enter: confirm and send` : Entree (demarrage normal) ;
   - `Enter: retry` : Entree, puis attentes croissantes (4 s -> 30 s max) entre les tentatives ;
     si la boite reste impossible apres `FREEBUFF_ADMISSION_GIVEUP_SEC` (900 s), le run s'arrete
     avec une erreur explicite (pas d'attente jusqu'au timeout) ;
   - `Enter: choose another model` (limite de sessions / freebucks) : le modele ne change PAS ;
     Echap, pause (`FREEBUFF_RATE_WAIT_SECS`, defaut 180,420,900 s) puis nouvel envoi de la consigne ;
   - `Enter: take over` (session deja active sur le compte) : attente `FREEBUFF_TAKEOVER_WAIT`
     (45 s) que l'autre session se libere, puis prise en main (Entree).
   Si le CLI affiche un panneau de questions, il repond vide (Echap = Skip).
6. **Reprise avec `--continue`** : si l'agent s'arrete sans `DONE` (fin de tour, session Freebuff
   terminee ou expiree, session tmux morte), le pilote quitte le CLI puis le relance avec
   `freebuff --continue --cwd <repo> --trust-agents` : la conversation precedente est restauree et
   l'agent repart du travail deja fait sur disque. Jusqu'a `FREEBUFF_MAX_RESUMES` (12) reprises.
   Un ecran non reconnu (ni occupe, ni a l'arret, ni admission) est relance de la meme facon apres 2 min.
7. **Journal** : chaque message du pilote, chaque boite d'admission (texte), une ligne
   `activite : ...` toutes les 60 s (ce que fait l'agent a l'ecran) et une capture du terminal
   toutes les 30 s sont ecrites dans `logs/freebuff-transcript.log` (stdout du workflow + artefact).
   A la fin, le pilote envoie `/end-session` puis `/exit`.

Limite : si le CLI change de libellés d'interface, ajuste les chaînes dans
`src/grain_de_sable/agents/freebuff_tmux.py` et `src/grain_de_sable/agents/freebuff_patterns.json`
(`wait_boot`, `reasoning_rows`, `force_effort`, `admission_box`). Le transcript complet du dernier run
reste local (`work/<run_id>/logs/freebuff-transcript.log`, expurgé et exclu de l'artefact GitHub).

## Recuperer le jeton Freebuff

Le compte Freebuff stocke le jeton de session dans le trousseau du systeme (Windows Credential
Manager / Keychain / Secret Service), pas en clair dans `credentials.json`. Le script
`python -m grain_de_sable.agents.freebuff_creds export` (ou `scripts/cli/export_freebuff_creds.py`) :

- lit `~/.config/manicode/credentials.json` ;
- si `tokenStore=keychain`, lit le jeton via `Bun.secrets` (bun livre avec Freebuff Desktop),
  `security` (macOS) ou `secret-tool` (Linux) ;
- ecrit `.secrets/freebuff-credentials.json` (gitignore), sans jamais afficher le jeton.

```sh
python -m grain_de_sable.agents.freebuff_creds export          # écrit .secrets/freebuff-credentials.json
python -m grain_de_sable.agents.freebuff_creds export --check  # vérifie seulement
```

Copie **tout le contenu** du fichier dans le secret GitHub `FREEBUFF_CREDENTIALS_JSON`.

> Le jeton est un jeton de session de ton compte : il donne acces a ton quota Freebuff.
> Ne le partage pas, ne le commit jamais. S'il fuit, deconnecte-toi de Freebuff
> (`/logout` dans le CLI ou deconnexion dans l'app) et regenere-le.

## Bon a savoir

- **Pays** : Freebuff fonctionne partout ; hors pays « full access » le mode est limite. Les
  runners GitHub sont aux Etats-Unis, generalement en acces complet.
- **Boites d'admission** : elles apparaissent quand la session precedente n'est plus active
  (session d'environ une heure terminee, limite de sessions atteinte, ou erreur de demarrage
  cote Freebuff). Le message exact est dans le journal (`boite d'admission [...] : ...`).
- **Un run = une session (ou plusieurs)** : a la fin, `/end-session` libere la session backend.
- **Session d'une heure** : d'apres le CLI, une session Freebuff se termine seule au bout d'une
  heure (observe : ~35–50 min). Sur un run plus long (5 h de budget), l'agent s'arrete ; le pilote
  le reprend avec `freebuff --continue` (conversation restauree, travail repris sur disque).
- **Compte partage CLI / Desktop** : le secret `FREEBUFF_CREDENTIALS_JSON` est le jeton de ton
  compte. Si tu utilises Freebuff Desktop en meme temps que le run, la boite `take over` peut
  apparaitre : le pilote attend 45 s puis prend la main (cela coupe l'autre session).
- **Fiabilite** : le workflow a `concurrency: shorts-publish` (pas deux runs en parallele), un
  budget agent de 5 h (job 6 h max) et le depot est public (4 vCPU, 16 Go RAM, minutes Actions
  illimitees ; aucun secret dans le code, seulement dans Secrets).
- **Autres fournisseurs** : `gds produce` accepte `--provider opencode` (`opencode run --standalone
  --model ...`) ou `kilo` (`kilo run --auto --model kilo-auto/free`), et `auto` essaie Freebuff puis ces
  deux-là. Les deux écrivent le même contrat `DONE` / `FAILED` / `deliverable/` : tu peux ainsi combiner
  les quotas gratuits.
- **Codes de sortie** : `0` DONE, `1` échec/validation, `42` quota Freebuff épuisé, `43` timeout agent.
  Dans `shorts.yml`, ils sont distingués dans `$GITHUB_STEP_SUMMARY` et l'issue `pipeline-alert`.
