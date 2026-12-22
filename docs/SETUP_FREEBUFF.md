# Freebuff dans GitHub Actions

## Pourquoi tmux ?

Le CLI Freebuff (`npm install -g freebuff`) est **interactif uniquement** : pas de mode
`--headless`, pas de `--print`, pas de prompt en argument (verifie sur le depot upstream et la
doc officielle). La seule facon fiable de l'automatiser aujourd'hui est de le piloter dans un
terminal virtuel. Le pipeline utilise donc **tmux** :

1. `scripts/seed_freebuff_ci.py` ecrit `~/.config/manicode/credentials.json` depuis le secret
   `FREEBUFF_CREDENTIALS_JSON` et `settings.json` (onboarding deja vu).
2. `freebuff --cwd <repo> --trust-agents` est lance dans une session tmux 220x50.
3. Le pilote attend l'ecran de chat (`for history`), envoie `/reasoning` et selectionne **Max**
   (fleches + Entree) quand le modele propose l'echelle de raisonnement ; si le modele n'offre pas
   `Max`, il prend le plus haut niveau de son echelle (`Ultra`, `Extra high`, `High`...) et le note
   dans le log. Il verifie le pied de page (`<Modele> • Max`). Si le modele n'offre pas de reglage
   (defaut catalogue), il le note et continue — mets `FREEBUFF_REQUIRE_EFFORT=1` pour rendre ce cas
   bloquant, `FREEBUFF_EFFORT` pour viser un autre niveau, et `FREEBUFF_MODEL_PREFER` pour imposer
   un modele via `/model`.
4. Le pilote envoie une **consigne courte** (ASCII, ~400 caracteres) qui demande a l'agent de
   lire `work/<run>/TASK.md` : un collage de 20 Ko est ignore sans message par la zone de saisie
   du CLI. Il verifie que le texte apparait bien dans la saisie (sinon il le retape touche par
   touche) avant d'appuyer sur Entree, puis attend un signe de demarrage (barre de statut
   occupee, boite d'admission).
5. Le pilote repond aux boites d'admission (`Enter: confirm and send`, `Enter: retry`), archive
   des captures du terminal toutes les 30 s, et attend le fichier `work/<run>/DONE`
   (ou `FAILED`). Si le CLI affiche un panneau de questions, il repond vide (Echap = Skip).
   Si l'agent s'arrete sans `DONE` (fin de tour, session d'une heure expiree), il le relance
   jusqu'a 4 fois (`FREEBUFF_MAX_NUDGES`). A la fin il envoie `/end-session` puis `/exit`.

Limite : si le CLI change de libelles d'interface, ajuste les chaines dans `scripts/freebuff_ci.py`
(`wait_boot`, `reasoning_rows`, `force_effort`). Le transcript complet du dernier run est dans
l'artefact GitHub (`work/<run_id>/logs/freebuff-transcript.log`).

## Recuperer le jeton Freebuff

Le compte Freebuff stocke le jeton de session dans le trousseau du systeme (Windows Credential
Manager / Keychain / Secret Service), pas en clair dans `credentials.json`. Le script
`scripts/export_freebuff_creds.py` :

- lit `~/.config/manicode/credentials.json` ;
- si `tokenStore=keychain`, lit le jeton via `Bun.secrets` (bun livre avec Freebuff Desktop),
  `security` (macOS) ou `secret-tool` (Linux) ;
- ecrit `.secrets/freebuff-credentials.json` (gitignore), sans jamais afficher le jeton.

```sh
python scripts/export_freebuff_creds.py          # ecrit .secrets/freebuff-credentials.json
python scripts/export_freebuff_creds.py --check  # verifie seulement
```

Copie **tout le contenu** du fichier dans le secret GitHub `FREEBUFF_CREDENTIALS_JSON`.

> Le jeton est un jeton de session de ton compte : il donne acces a ton quota Freebuff.
> Ne le partage pas, ne le commit jamais. S'il fuit, deconnecte-toi de Freebuff
> (`/logout` dans le CLI ou deconnexion dans l'app) et regenere-le.

## Bon a savoir

- **Pays** : Freebuff fonctionne partout ; hors pays « full access » le mode est limite. Les
  runners GitHub sont aux Etats-Unis, generalement en acces complet.
- **Premier envoi** : une boite peut demander `Enter: confirm and send` (admission de session) :
  le pilote appuie sur Entree.
- **Un run = une session** : a la fin, `/end-session` libere la session backend.
- **Session d'une heure** : d'apres le CLI, une session Freebuff se termine seule au bout d'une
  heure. Sur un run plus long, l'agent s'arrete ; le pilote envoie une relance qui demarre une
  nouvelle session et le travail continue (les fichiers produits restent sur disque).
- **Fiabilite** : le workflow a `concurrency: shorts-publish` (pas deux runs en parallele) et
  un timeout agent de 110 min (job 150 min).
- **Autres fournisseurs** : `scripts/agent_run.sh` accepte `AGENT_PROVIDER=opencode`
  (`opencode run --standalone --model ...`) ou `kilo` (`kilo run --auto --model kilo-auto/free`),
  et `auto` essaie Freebuff puis ces deux-là. Les deux ecrivent le meme contrat `DONE` /
  `deliverable/` : tu peux ainsi combiner les quotas gratuits.
