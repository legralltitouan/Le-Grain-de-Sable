# Configurer YouTube (une seule fois)

Le pipeline utilise l'API YouTube Data v3 avec un **refresh token OAuth** (pas de mot de passe).
Le scope demande est minimal : `https://www.googleapis.com/auth/youtube.upload`
(upload de la video + miniature).

## 1. Google Cloud Console

1. Va sur https://console.cloud.google.com/ et cree un projet (ex. `shorts-factory`).
2. **APIs et services -> Bibliotheque** : active **YouTube Data API v3**.
3. **Ecran de consentement OAuth** :
   - Type d'utilisateur : **Externe** (ou Interne si tu as Google Workspace).
   - Ajoute ton compte Google (celui de la chaine YouTube) dans **Utilisateurs test**.
   - Publie l'application ou laisse-la en mode test (le refresh token peut expirer en mode test
     apres 7 jours : passe l'app en « Production » ou ajoute-toi comme utilisateur de test et
     relance le script si l'upload renvoie `invalid_grant`).
4. **Identifiants -> Creer des identifiants -> ID client OAuth** :
   - Type d'application : **Application de bureau**.
   - Telecharge le JSON (`client_secret_xxxx.json`).

## 2. Obtenir les 3 secrets

Sur ta machine (Python avec `pip install -r requirements.txt`) :

```sh
python scripts/youtube_oauth.py --client-secrets chemin/vers/client_secret_xxxx.json
```

Une page s'ouvre, connecte-toi avec le compte de la chaine, accepte l'autorisation.
Le script ecrit `.secrets/youtube.env` (gitignore) :

```
YOUTUBE_CLIENT_ID=...
YOUTUBE_CLIENT_SECRET=...
YOUTUBE_REFRESH_TOKEN=...
```

Recopie ces 3 valeurs dans GitHub -> Settings -> Secrets and variables -> Actions :

- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`

## 3. Points de vigilance

- **Chaine verifiee** : les miniatures personnalisees (`thumbnails.set`) exigent une chaine
  verifiee (telephone). Si l'API refuse, l'upload continue et l'avertissement est dans
  `deliverable/upload_result.json` ; ajoute `--require-thumbnail` a `pipeline.py publish` pour
  rendre l'echec bloquant.
- **Limite d'upload** : une chaine neuve peut etre limitee a ~15–20 videos/jour ; 1 short/jour
  passe sans probleme. Les videos peuvent etre mises en « non repertoriees » le temps de roder
  le format (`privacy=unlisted`).
- **Contenu genere par IA** : YouTube demande de declarer le contenu synthetique realiste dans
  Studio (option « Contenu modifie ou genere par IA »). Une voix TTS sur un texte redige n'est
  generalement pas concernee, mais verifie la politique en vigueur pour ton format.
- **Short** : vertical 1080x1920, <= 3 min (ici ~60 s), `#Shorts` dans le titre/la description.
- **Erreurs utiles** : `invalid_grant` = refresh token expire/revoque (relance `youtube_oauth.py`) ;
  `quotaExceeded` = quota journalier atteint (reessaie le lendemain) ; `403 forbidden` sur la
  miniature = chaine non verifiee.
- **Test a blanc** : `python scripts/upload_youtube.py --file ... --thumbnail ... --meta ... --dry-run`
  n'envoie aucune requete et affiche le payload exact.
