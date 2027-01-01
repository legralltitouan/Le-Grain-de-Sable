# Références et exemples déportés de `prompts/freebuff_task.md`

Ce fichier contient les gabarits verbeux et exemples détaillés retirés du brief `TASK.md` pour l'alléger.
Les invariants durs, les seuils injectés et les règles de production restent dans `TASK.md` et `AGENTS.md` :
ce document ne fait que donner des exemples prêts à adapter.

## Exemple minimal `voice/lines.json` (rythme Short 40–55 s)

```json
[
  {
    "id": "l01",
    "text": "En décembre 1872, un navire intact dérive au large des Açores.",
    "say": "En décembre mille huit cent soixante-douze, un navire intact dérive au large des Açores.",
    "asr": "en decembre mille huit cent soixante douze un navire intact derive au large des acores",
    "voice": "ryan",
    "delivery": "hook_choc",
    "speed": 1.12,
    "pause_after": 0.2
  },
  {
    "id": "l02",
    "text": "La cargaison est au complet, mais personne à bord.",
    "say": "La cargaison est au complet, mais personne à bord.",
    "asr": "la cargaison est au complet mais personne a bord",
    "voice": "ryan",
    "delivery": "curieux",
    "speed": 1.1,
    "pause_after": 0.25
  }
]
```

- `text` = sous-titre affiché (chiffres en chiffres) ; `say` = texte prononcé (nombres en lettres, phonétique FR
  des noms propres) ; `asr` = forme attendue par l'ASR.
- `delivery` : uniquement un preset valide de `TASK.md` (2.1) ; `speed` entre les bornes de `TASK.md`.
- Chaque ligne dure 1,5–5 s (max selon `VOICE_LINE_MAX_S`), une à deux phrases courtes.

## Exemple minimal `deliverable/meta.json`

```json
{
  "topic_key": "mary-celeste-1872",
  "topic_title": "Le mystère du Mary Celeste (1872)",
  "title": "Mary Celeste : le navire intact sans équipage",
  "description": "En décembre 1872, le Mary Celeste est retrouvé vide au large des Açores. #Shorts #FaitDivers #Mystere\n\nUn navire intact, une cargaison complète, aucun membre d'équipage. Que s'est-il passé ?\n\nSources :\n- https://en.wikipedia.org/wiki/Mary_Celeste\n- https://www.smithsonianmag.com/history/abandoned-ship-the-mary-celeste-174488104/",
  "tags": ["fait divers", "histoire vraie", "mystere", "mary celeste", "Shorts"],
  "hashtags": ["#Shorts", "#FaitDivers", "#Mystere"],
  "hook": "En 1872, un navire est retrouvé intact, sans un seul homme à bord.",
  "language": "fr",
  "duration_s": 48.2,
  "style": "urban-sketch",
  "voice": "qwen3-tts / ryan",
  "sources": [
    "https://en.wikipedia.org/wiki/Mary_Celeste",
    "https://www.smithsonianmag.com/history/abandoned-ship-the-mary-celeste-174488104/"
  ],
  "credits": "Voix Qwen3-TTS ; polices OFL ; échantillons CC0 ; animation et montage originaux (Le Grain de Sable)."
}
```

- `title` <= 100 caractères ; `description` <= 4900 caractères avec au moins 3 hashtags dont `#Shorts` en premier.
- `tags` <= 500 caractères au total (virgules comprises) ; `topic_key` en minuscules, chiffres et tirets uniquement.
- `sources` : au moins 2 URLs HTTPS uniques de 2 domaines distincts, déjà présentes dans `FACTS.md`.
- Aucun champ de texte de miniature (`thumbnail_text` interdit : la miniature ne porte aucun texte).

## Exemple minimal de `film/out/mix_report.json`

Extrait de la structure attendue (documentation ; adapter les noms de variables dans `mix.py`) :

```python
# V = voix, music = musique APRES ducking, foley = foley final, vact = masque des lignes
import json
import os

rep = {"voice_db": round(db(V[vact]), 1), "lines": []}
for e in lines:  # evenements 'line' de events.json
    i0, i1 = int(e["start"] * SR), int(e["end"] * SR)
    v, mu, fo = db(V[i0:i1]), db(music[i0:i1]), db(foley[i0:i1])
    rep["lines"].append(
        {
            "id": e["id"],
            "voice_db": round(v, 1),
            "music_db": round(mu, 1),
            "foley_db": round(fo, 1),
            "delta_vm_db": round(v - mu, 1),
        }
    )
# niveau de la musique dans les pauses ENTRE deux lignes (>= 0.2 s), compare a voice_db
segs = [
    music[int(a["end"] * SR) : int(b["start"] * SR)]
    for a, b in zip(lines, lines[1:])
    if b["start"] - a["end"] >= 0.35
]
gap = np.concatenate(segs) if segs else np.zeros(SR, dtype=np.float32)
rep["gaps"] = {
    "music_db": round(db(gap), 1),
    "voice_db": rep["voice_db"],
    "delta_vm_db": round(db(gap) - rep["voice_db"], 1),
}
rep["voice_peak_db"] = round(20 * np.log10(np.abs(V[vact]).max() + 1e-12), 1)
rep["foley_events"] = []
for e in FOL:  # FOL = liste d'evenements de foley {t, type, dur}
    i0, i1 = int(e["t"] * SR), int((e["t"] + e.get("dur", 0.3)) * SR)
    seg = foley[i0:i1]
    if len(seg) == 0:
        continue
    rep["foley_events"].append(
        {
            "t": round(e["t"], 3),
            "type": e["type"],
            "dur": round(e.get("dur", 0.3), 3),
            "rms_db": round(db(seg), 1),
            "peak_db": round(20 * np.log10(np.abs(seg).max() + 1e-12), 1),
        }
    )
json.dump(rep, open(os.path.join(OUT, "mix_report.json"), "w"), ensure_ascii=False, indent=1)
```

Les seuils exacts (delta voix/musique, musique dans les pauses, bruitages de transition) sont ceux injectés dans
`TASK.md` (sections 2.3 et 4.4). `db(x) = 20*log10(rms(x))`.

## Gabarits de `film/out/REVIEW.md`

Les compteurs minimaux (images et lignes) et les intitulés exacts des sections sont dans `TASK.md` (4.3b et 4.8).
Chaque ligne « oui » doit correspondre à une image réellement ouverte et regardée.

### Passe 1

```markdown
# Revue visuelle — passe 1
| image | regardee | verdict | defaut vu | correction |
|---|---|---|---|---|
| t_12.4.jpg | oui | defaut | figure blanche 0.4 s | lavis des le premier plan |
```

### Passe 2 et test du spectateur

```markdown
# Revue visuelle — passe 2
| image | regardee | verdict | defaut vu | correction |
|---|---|---|---|---|
| t_12.4.jpg | oui | OK | aucun defaut | — |

## Test du spectateur
| image | ce que dit la voix a cet instant | ce que l'image montre | un inconnu comprend-il ? (texte, schema, instrument) | tout est-il lisible et sans chevauchement ? | verdict |
|---|---|---|---|---|---|
| t_12.4.jpg | « ... » | ... | oui — pourquoi | oui — aucun defaut | OK |

VERDICT: OK
```

### Passe 3 (revue vidéo)

```markdown
# Revue visuelle — passe 3 (revue video)
| plan | regardee | images (t) | mouvement vu | defaut vu | correction |
|---|---|---|---|---|---|
| S01 | oui | 0.5, 1.5, 2.5 | faisceaux qui tournent, 3 silhouettes | aucun | — |
```

- Une ligne par plan (2e colonne exactement `oui`), plus une ligne par transition et pour le dernier plan.
- `VERDICT: OK` se place après la dernière passe relue, une fois tous les défauts corrigés et re-regardés.

## Zones sûres YouTube Shorts (1080×1920)

- **Marges gauche / haute** : `≥ 60 px`.
- **Colonne droite UI YouTube** : éviter `x > 940 px` (140 px réservés aux icônes).
- **Bandeau bas UI YouTube** : éviter `y > 1498 px` (22 % inférieurs) pour tout texte hors sous-titres dynamiques.
- **Sous-titres mot-à-mot** : `x ∈ [80, 1000]`, ligne de base stable `y ≈ 1440–1500`.

## Checklist contrôle visuel (avant le rendu complet)

À passer à 100 % sur les stills et planches de la passe 2 (voir `TASK.md` 4.3b) :

- Sous-titres = rendu du démo ; mot actif vérifié sur 3 stills à 0,4 s d'écart.
- Transitions qui atterrissent sur la première image du plan suivant ; aucun personnage/objet clé coupé au bord.
- **Textes** relus à 100 % : recadrage 1:1, chaque mot entier dans sa boîte, carton dimensionné sur
  `ctx.measureText` + marge, aucune étiquette tronquée, aucune cire blanche lisible avant le lavis, aucune décoration
  à < 30 px des lettres.
- **Instrument** relevé (titre, valeur, comparaison, durée) ; > 4 s ou jargon ou valeur fausse = corriger/retirer.
- **Dernier plan** sans grande zone vide (> ~25 %), aucun reste d'un autre plan (flèche, callout, cerne, étiquette qui
  resurgit au mouvement de caméra), aucun trait/cerne par-dessus un personnage, aucune main/animal laissé blanc, aucun
  plan large avec > ~25–30 % de papier vide, aucun décor coupé par le bord, sous-titre jamais sur un objet clé.
- **Pertinence**, parties mobiles attachées, objet tenu qui touche la main, rien ne flotte/disparaît, plaque >= 30 px
  des autres objets, personnage entier ou franchement derrière, accessoire de temps monotone, pas de papier nu
  > 0,3 s, carte finale au-dessus du sous-titre, aucune coupe au milieu d'une phrase.
- Un schéma sans légende lisible, un mot mal orthographié ou un sous-titre sur un visage/tampon = pas de DONE.

## Transitions (module partagé)

Module `assets/kits/_base/transitions.js` : `punchCut`, `slideWipe`, `paperFlip`, `irisFocus`, `zoomMatch`, `softFade`.

- Durée `0.14–0.28 s` (`softFade` <= `0.20 s` pour les ellipses temporelles), aucun maintien figé, jamais deux fois la
  même transition d'affilée, aucun voile plein écran à gros pois / damier opaque.
- La dernière image de la transition = exactement la première image du plan suivant (même zoom, même cadrage).
