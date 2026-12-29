# Références & exemples déportés de `prompts/freebuff_task.md` (P3)

Ce fichier regroupe les gabarits verbeux et exemples détaillés afin de permettre d'alléger `prompts/freebuff_task.md` (~53 Ko → cible ~25 Ko) sans perdre les règles métier.

## Exemple minimal `voice/lines.json` (rythme Short 40–55 s)
```json
[
  {
    "id": "01",
    "voice": "ryan",
    "delivery": "hook_choc",
    "speed": 1.15,
    "pause_after": 0.2,
    "say": "En décembre mille huit cent soixante-douze, un navire intact dérive au large des Açores.",
    "asr": "en decembre mille huit cent soixante douze un navire intact derive au large des acores"
  },
  {
    "id": "02",
    "voice": "ryan",
    "delivery": "curieux",
    "speed": 1.10,
    "pause_after": 0.25,
    "say": "La cargaison est au complet, mais personne à bord.",
    "asr": "la cargaison est au complet mais personne a bord"
  }
]
```

## Exemple minimal `deliverable/meta.json`
```json
{
  "topic_key": "mary-celeste-1872",
  "topic_title": "Le mystère du Mary Celeste (1872)",
  "title": "Mary Celeste : le navire intact sans équipage",
  "description": "En décembre 1872, le Mary Celeste est retrouvé vide au large des Açores. #mystere #histoirevraie #Shorts",
  "tags": ["fait divers", "histoire vraie", "mystere", "mary celeste", "Shorts"],
  "sources": [
    "https://en.wikipedia.org/wiki/Mary_Celeste",
    "https://www.smithsonianmag.com/history/abandoned-ship-the-mary-celeste-174488104/"
  ],
  "duration_s": 48.0,
  "credits": "Script, animation et montage originaux (Le Grain de Sable)."
}
```

## Zones sûres YouTube Shorts (1080×1920)
- **Marge gauche / haute** : `≥ 60 px`
- **Colonne droite UI YouTube** : éviter `x > 940 px` (140 px réservés aux icônes)
- **Bandeau bas UI YouTube** : éviter `y > 1498 px` (22 % inférieurs) pour tout texte hors sous-titres dynamiques
- **Sous-titres mot-à-mot** : `x ∈ [80, 1000]`, ligne de base stable `y ≈ 1440–1500`
