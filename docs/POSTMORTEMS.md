# POSTMORTEMS — retours des runs precedents (archive)

Ce document archive les defauts observes en production (runs 6 a 15) et les regles qui en decoulent.
Il n'est **pas** injecte dans le brief de chaque run : les regles bloquantes correspondantes sont dans
`AGENTS.md` et `prompts/freebuff_task.md`, les seuils chiffres sont dans le code (`qc/`, `voice/`) et
`config/channel.json`. A consulter pour comprendre le « pourquoi » d'une regle.

## Tableau de synthese

| Run | Style | Defauts marquants | Regles/issues |
|---|---|---|---|
| 6 | crayon-book | annotations qui resurgissent d'un plan a l'autre, trace sur un personnage, main en anneau vide, animal non lave, plans larges vides, texte rogne par sa boite, sous-titre sur objet cle, ASR saute | annotations effacees en fin de plan, aucun trait sur un personnage, mains/animaux colores, pas de >25–30 % de vide, boite dimensionnee sur `measureText`, sous-titres sur hauteur basse fixe, ASR bloquant |
| 7 | paper-lantern | lignes a 3 phrases / trous 0,5–0,7 s, replique en `aiden`, fleche qui pointe la mer, gardiens en contour seul sous le sous-titre, decor plat / plan vide, vague en arc, passe 2 identique a la passe 1, aucune revue video | 1 phrase ou 2 phrases courtes (pauses 0,2–0,8 s naturelles, `choppy` >= 1,5 s), `ryan`/`vivian` seulement, fleche qui touche l'objet, personnages pleins et au-dessus du sous-titre, matiere et cadre remplis, vague en couches, revue honnete (image re-rendue differente), revue video obligatoire |
| 8 | silkscreen-poster | meme raclette + whoosh sur les 14 transitions (RMS -22 dBFS, +8 dB au-dessus des pauses, pics -6 dBFS), plan S11 quasi vide, reste de carton qui flotte ~0,25 s | bruitages de transition rares/varies/discrets (<= 1/3, jamais 2 fois le meme, RMS <= musique pauses + 3 dB, pic <= voix - 6 dB), cadre rempli, sortie de carton part d'un bloc |
| 9 | vintage-collage | 18 `whoosh` (un par transition), debut de plan sur du papier nu 0,3–0,4 s, revue qui assume « 0,10–0,15 s » | meme regle de transitions, plan lisible des sa premiere image (t0, t0+0,1, t0+0,2 s), honnetete de la revue |
| 10 | spy-titles | objet-cle en morceaux / invisible sur fond nuit, elements coupes par le bord, decor orphelin mal pose, mot en double, lieux qui changent de silhouette, bruitages verifies en reel | silhouette complete + liseré >= 6 px, marge >= 60 px, objets poses/accroches/tenus, un mot une fois par plan, lieu recurrent identique ; 5 bruitages / 15 transitions, 5 types |
| 11 | assembly-line-diagram | parties mobiles qui flottent, plaque qui recouvre un tableau, enseigne en reste, pans de papier nu / pullback vide, carte finale masquee par le sous-titre, personnage a moitie cache, calendrier qui recule, coupe au milieu d'une phrase, film a 49,75 s | partie mobile attachee, plaque >= 30 px, une enseigne par lieu, pas de papier nu > 0,3 s, carte finale au-dessus du sous-titre, personnage entier ou franchement derriere, accessoire de temps monotone, coupe au debut d'une ligne, viser 53–60 s ; 4 bruitages / 18 transitions |
| 12 | rubber-hose | police Limelight < 48 px qui colle les lettres, sous-titre au milieu du cadre (y ≈ 1122), bras qui depassent sous le sous-titre, deux gants empiles, doigt qui touche l'objet, contenu de bulle hors contour, pages volantes devant le carton date, meubles coupes au bord, details decoratifs en forme de lettre | interlettrage >= 0,08 em ou police de texte lisible, hauteur de sous-titre basse fixe (y ≈ 1440–1500), bras/tuyau sort du cadre ou cache, une main par zone, doigt >= 20 px, contenu de bulle dans son contour (marge >= 12 px), pages volantes derriere le carton, meubles entiers ; 3 bruitages / 14 transitions |
| 13 | urban-sketch | coque du bateau au-dessus de la ligne d'eau, ile/phare/escalier coupes au bord, barque sous le sous-titre, fleches de 700 px / pointe a cote, note de sources sur la mer, tiers inferieur vide, voix pressee a x1.28 avec virgules supprimees | coque posee sur la ligne d'eau, marge >= 60 px, rien d'important sous le sous-titre, etiquette <= ~250 px et fleche <= ~300 px jusqu'a l'element exact, note de sources sur carton papier, pas de tiers inferieur vide, `--rate 0`, virgules conservees, presets poses ralentis |
| 14 | impasto (Mary Celeste) | 10/12 plans = meme planche mer + navire quasi fixe, 2 plans beiges a 6 ovales, fin bleu uni, carton date illisible a cheval sur l'horizon, sous-titres hors charte, `REVIEW.md` fabrique (horodatages hors duree), 3 h sur le mauvais modele Freebuff (`Beam 1.0`) | chaque plan = tableau different qui bouge, 10 tableaux distincts minimum, audit mouvement sur le mp4 (bande sous-titre `y > 0,72 * H` masquee), revue honnete, verification du modele actif (`DeepSeek V4.1 Flash`, jamais `Efficient`), refus des films fixes/vides |
| 15 | impasto | miniature avec texte geant + voile sombre + capture d'un plan rate (tete de platre) | miniature = image peinte dediee du sujet dans le style, 1080x1920, sans aucun texte ni assombrissement, pas une capture du film ; source `film/thumb/thumbnail_art.png` + `thumb.js`, `thumbnail.json` (art/style/subject/scene) |

## Details utiles

### Voix et modele (runs 6, 7, 13, 14, retour du 25/12)
- `aiden` (voix anglaise) a produit les lignes les plus hachees : seul `ryan` (narrateur, personnages
  masculins) et `vivian` (2 a 4 repliques feminines courtes) sont utilises.
- Presets verrouilles au showroom du 27/12/2026 (liste blanche par voix) : `ryan` = `doc_dynamique`
  (x1.12), `hook_choc` (x1.15), `conteur_captivant`, `tension_propre`, `curieux`, `sceptique` (x1.10),
  `cri_bref` (x1.12) ; `vivian` = `hook_choc`, `doc_dynamique`. Presets bannis : `grave`, `murmure`,
  `peur`, `urgence`, `suspense`, `triste`, anciens tons et presets non retenus. Le TTS et le validateur
  refusent la ligne.
- Un calage force a 4,8 syll/s a produit 6 lignes accelerees a x1.28, virgules supprimees, voix plate :
  `--rate 0` par defaut, presets calibres a 1.10–1.15 (aucun < 1.05), plafond d'acceleration x1.28
  (refus > x1.32). Une ligne trop longue se raccourcit ou se coupe en deux.
- Les trous internes >= 1,5 s sont refuses (`pause_report.json`, lignes `choppy`) ; les pauses de
  0,2–0,8 s aux virgules et aux points sont le style attendu.
- Le run 14 a tourne 3 h sur « Beam 1.0 » (modele gratuit sans lecture d'images) parce qu'une carte du
  selecteur avait ete prise pour le pied de page : le pilote verifie le modele actif et s'arrete si ce
  n'est pas `DeepSeek V4.1 Flash`.

### Son (runs 8, 9, 10, 11, 12)
- Bruit de transition unique repete sur toutes les coupes = rejete. Au plus 1 transition sur 3 avec un
  bruit, jamais deux fois de suite le meme, matiere/duree/hauteur variees.
- Mesure : tout foley a +/- 0,15 s du debut d'un plan (`shot` dans `events.json`) est un bruit de
  transition ; il doit rester RMS <= musique des pauses + 3 dB et pic <= pic de la voix - 6 dB
  (`voice_peak_db` + `foley_events` dans `mix_report.json`). Placer les bruitages d'action >= 0,2 s
  apres le debut du plan.
- Equilibre verifie : voix > musique > foley ; musique >= 12 dB sous la voix pendant les lignes
  (validateur : >= 11 dB), <= voix - 9 dB dans les pauses (validateur : <= -8 dB), foley >= 5 dB sous
  la musique (validateur : <= -3 dB en moyenne). Jamais de coupure totale (< -50 dB >= 0,3 s).

### Image et revue (runs 6–14)
- Squelette de revue : `out/REVIEW.md` avec passes 1, 2, 3 (et 4, 5... si corrections), section
  `## Test du spectateur`, `VERDICT: OK` apres la derniere passe ; `out/keys/passe1/` >= 12 jpg,
  `passe2/` >= 4 jpg, `passe3/` >= 6 jpg extraits du mp4, `out/revue_video/` >= 3 planches,
  `out/look/` >= 2 jpg, `JOURNAL.md` >= 6 lignes.
- Une revue « plausible » (lignes « oui » sans images reelles, horodatages hors duree) = run refuse.
  Ne jamais ecrire « corrige » sans avoir re-rendu et re-regarde l'image.
- Plans : 12–20 plans, 10 tableaux distincts minimum, changement visuel toutes les 1,5–2,5 s, accroche
  en 1,5 s, >= 5 mouvements de camera, micro-animation permanente. Le validateur masque la bande
  sous-titre (`y > 0,72 * H`) et refuse : > 25 % de plans quasi fixes, plages fixes >= 2,5 s ou
  > 12 % du film, images quasi unies (ecart-type < 11), absence de `shot`.
- Textes : tout texte utile >= 28 px (tags >= 22 px), schemas legendes >= 30 px, aucune lettre collee
  (police de titre sous 48 px : interlettrage >= 0,08 em ou police de texte), relecture 1:1.
- Sous-titres : design exact du demo, mot actif par couleur ou fin trait (jamais de boite translucide),
  >= 44 px, ligne de base basse stable y ≈ 1440–1500 (+/- 30 px), zone sure x 80–1000 / y 1050–1620,
  chaque replique >= 1,8 s.
- Objets : rien dans le vide ni en morceaux (poses, accroches, tenus), silhouette complete lisible,
  liseré >= 6 px sur fond sombre, marge >= 60 px, un mot une fois par plan, partie mobile attachee,
  plaque/etiquette a >= 30 px des autres objets et visages, pas de papier nu > 0,3 s, carte finale
  entiere au-dessus du sous-titre, fleche <= ~300 px qui touche l'element exact.

### Rendu et CI (runs 13, 14, 15)
- Budget CI : 4 vCPU, 16 Go RAM, sans GPU ; `python -m grain_de_sable.qc.render_budget` (image seule + sondage parallele)
  doit afficher BUDGET RENDU : OK (<= 45 min) avant `video.mjs`. SwiftShader sature les 4 vCPU : sur
  un style WebGL lourd, `--workers 1` est souvent recommande.
- Impasto : le moteur du demo en ss=2 prend ~19 s/image (impossible), ss=1 ~6–8 s/image ; le kit
  `assets/kits/impasto/` (planches bakees une fois, `bake()`/`drawBaked()`) descend a ~1,5–2 s/image.
- Anti-diaporama : le mp4 est le rendu image par image de `window.render(t)` (24/30 i/s) ; le
  validateur compare 5 images du mp4 au film HTML (ecart normalise median <= 0,20, max <= 0,35).
- Sortie masterisee avec `LEMO_COLOR=bt709` (yuv420p / bt709 exige), loudness [-15.5, -12.5] LUFS,
  true peak <= -1.0 dBTP, duree 48–63 s (cible 58 s ; seuil archive de l'epoque, remplace par 40–55 s / cible 48 s), pas de segment noir >= 1 s.
- Miniature (retour du 26/12, run 15) : image peinte dediee du sujet dans le style, 1080x1920, sans
  texte ni assombrissement, pas une capture du film ; source `film/thumb/thumbnail_art.png` +
  `thumb.js`, finalisee par `gds thumb`, decrite par `thumbnail.json` (`art`, `style`, `subject`,
  `scene`).

### Modele Freebuff et reprises
- `freebuff@0.2.39` : le collage tmux echoue en essai 1 sur le runner reel, la frappe directe
  (`send-keys -l`) reussit en essai 2 ; le pilote tente donc la frappe directe en essai 1 et le
  collage en essai 2.
- Sessions d'environ une heure : reprise automatique avec `freebuff --continue` ; journal
  `JOURNAL.md` et disque = source de verite pour reprendre sans recommencer.
