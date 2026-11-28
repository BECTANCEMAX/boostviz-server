# StemViz — générateur automatique de vidéos musicales TikTok (2 templates)

| Template | Commande | Principe |
|---|---|---|
| **1 · stems** (défaut, figé : tag git `template1-stems`) | `python generate.py` | décomposition 0/5 → 5/5, anneaux, balle, peinture, pochette au son complet |
| **2 · breaker** | `python generate.py --template breaker` | la balle s'échappe en spirale sur la musique et casse des centaines d'anneaux, compteur → 0, pochette à la fin |

Les deux partagent l'analyse (Demucs, BPM, drop), le ciel étoilé + quart de lune et la pochette.
Les vidéos du template 2 sortent en `output/<morceau>-breaker.mp4`.

## Template 2 « Ring Breaker »

* ~100 anneaux fins visibles en dégradé (doré → rose → lavande → bleu, `breaker.ring_colors`),
  halo chaud au centre, compteur dans le disque central (`breaker.counter_start`, 2000 par défaut).
* **Calme** : la balle rebondit dans le disque (vitesse = énergie du son), le compteur est figé.
* **Cassage** (calé sur un 1ᵉʳ temps de mesure) : la balle sort pile au bon moment, part en spirale ;
  son avancée suit les coups de batterie, elle laisse un **gros coup de pinceau noir** qui gomme
  les anneaux, le compteur descend anneau par anneau. Puis les anneaux restants **se resserrent**
  vers le centre et la balle revient au bord du disque.
* Rythme des cassages selon l'énergie basse + batterie de chaque mesure : partie forte → 6 temps
  de cassage / 2 de calme, moyenne → 4 / 4, calme → la balle rebondit ; **le drop** déclenche un
  cassage plus long et plus large ; le **cassage final** vide l'écran → **0** → la pochette apparaît.
* Passage : ~13 s avant le drop + ~32 s après (`breaker.duration`, `breaker.pre_drop`).
* Ciel avec ~2,4× plus d'étoiles que le template 1.

# Template 1 — décomposition de son

Dépose une musique dans `input/`, lance **une commande**, récupère un MP4 vertical
1080×1920 @ 60 fps dans `output/` :

```
0/5  VOIX ÉTOUFFÉE   voix séparée + filtre passe-bas
1/5  VOIX            voix seule
2/5  + MÉLODIE       voix + instruments mélodiques
3/5  + BASSE         … + basse
4/5  + BATTERIE      … + batterie
5/5  SON COMPLET     morceau original + visualiseur radial
```

Une balle lumineuse rebondit dans des anneaux concentriques. Chaque anneau a une brèche
qui tourne ; quand la balle s'y échappe, l'anneau éclate en particules, un flash part,
le titre change et une nouvelle piste s'ajoute à la musique — **exactement sur le
premier temps d'une mesure**. Au 5/5, le visualiseur radial réagit au spectre réel.

## Installation

Prérequis : Python 3.10–3.13, Node.js 18+, FFmpeg dans le PATH.

**Windows (RTX 5070)** : double-clic sur `setup_windows.bat`
(installe PyTorch CUDA 12.8 — obligatoire pour les cartes RTX 50xx/Blackwell — Demucs,
librosa et Remotion). Le script affiche `CUDA: True NVIDIA GeForce RTX 5070` si le GPU est pris en charge.

**Linux / macOS / WSL** : `./setup.sh`

Le modèle Demucs (`htdemucs`, ~80 Mo) est téléchargé automatiquement au premier lancement.

## Utilisation

```bash
# Windows : generer.bat    ·  Linux/macOS : ./generer.sh   (ou python generate.py)
python generate.py                        # toutes les nouvelles musiques de input/
python generate.py "input/mon son.mp3"    # un fichier précis
python generate.py --color "#7FD1FF"      # autre couleur d'effets
python generate.py --drop 63.5            # forcer l'instant du drop (s dans le morceau)
python generate.py --duration 35          # durée cible
python generate.py --seed 3               # autre trajectoire de balle
python generate.py --all                  # régénérer même si la vidéo existe
python generate.py --no-render            # préparer les données sans rendre
```

Aperçu interactif : `cd remotion && npm run studio` (charge le dernier morceau préparé).

Tous les réglages (couleur, textes, appel à l'action, durées, coupure du filtre
« étouffé », modèle Demucs, encodeur…) sont dans **`config.yaml`**.

## Ce que fait la commande

| Étape | Outil | Détail |
|---|---|---|
| Décodage | FFmpeg | n'importe quel format → WAV 44,1 kHz stéréo |
| Séparation | **Demucs htdemucs** (GPU CUDA si dispo) | voix / mélodie (`other`) / basse / batterie, sur tout le morceau, mis en cache dans `work/` |
| Analyse | librosa | BPM, temps, 1ers temps de mesure (phase déterminée par l'énergie grave) |
| Choix du passage | `pipeline/analysis.py` | détecte les **drops** (retour brutal basse + batterie après une coupure), calés sur le temps exact ; pour chacun, cherche la répartition des étapes (en mesures entières) où **chaque étape apporte un son audible** : voix présente en permanence aux étapes 0/5 et 1/5 (jamais d'intro vide), mélodie au 2/5, basse au 3/5, batterie au 4/5 ; garde le drop le plus fort suivi de la partie la plus intense. `--drop` pour forcer |
| Mixage | numpy/scipy | gains par piste avec fondus de 40 ms pile sur les transitions, voix étouffée = passe-bas 4ᵉ ordre, normalisation −13 LUFS + limiteur doux |
| Données réactives | librosa | par image : niveau, graves/médiums/aigus, spectre 64 bandes, énergie et attaques de chaque piste |
| Physique | `pipeline/physics.py` | voir ci-dessous |
| Rendu | **Remotion** (canvas 2D + React) | 1080×1920, 60 fps, audio AAC 320k |
| Encodage | x264, ou **NVENC** si GPU NVIDIA détecté | `video_encoder: auto` |

### Synchronisation balle ↔ musique

* La vitesse de la balle suit en continu l'énergie de ce qu'on entend.
* Le trajet (points de rebond, légèrement déviés pour éviter les figures répétitives)
  est calculé, puis un facteur de vitesse par anneau est choisi pour que la balle
  touche l'anneau **exactement** à l'instant de la transition.
* La brèche tourne à vitesse constante ; sa phase est calculée pour être sous la balle
  à cet instant, et sa vitesse pour qu'**aucun rebond antérieur ne tombe dans le vide**.
  Vérifié par `tests/test_physics.py`.

### Réactivité audio (rien n'est pré-animé)

* anneau actif : épaisseur et halo pilotés par les graves et le niveau ;
* anneaux inactifs : respiration + niveau global ;
* étincelles générées sur les **attaques détectées** de chaque piste audible
  (plus nombreuses sur la batterie) ; au 5/5, sur les attaques basse/batterie ;
* éclatement de l'anneau : particules qui héritent de la rotation de l'anneau ;
* visualiseur 5/5 : spectre FFT log 64 bandes interpolé sur 300 barres symétriques,
  pulsation sur les graves.

### Effets calés sur le rythme (`beat_effects` dans config.yaml, 0 → 1.5)

* **chaque temps** : l'anneau actif pulse (épaisseur + halo), le compteur `k / 5` respire ;
* **chaque 1ᵉʳ temps de mesure** : une onde de choc part de l'anneau actif (au 5/5, du disque
  central, plus large) et les anneaux inactifs s'illuminent ;
* **montée** : pendant la dernière mesure avant chaque transition, les bords de la brèche
  s'allument et la caméra avance légèrement — puis éclatement pile sur le temps ;
* **grosse caisse** (détectée sur la batterie séparée, active dès 4/5) : punch de zoom, au 5/5
  secousse de caméra, barres du visualiseur +20 %, titre et nom du morceau qui pulsent ;
* **caisse claire** : léger flash coloré au 5/5.

Les tempos « half-time » (trap/drill ~70 BPM) sont doublés automatiquement, et le drop est
recalé sur l'entrée réelle basse + batterie (à ±2 temps près).

### Pochette au son complet

Au « SON COMPLET », la pochette apparaît au centre du visualiseur (entrée animée, pulsation sur
la grosse caisse) à la place du nom du morceau. Recherche automatique, dans cet ordre :
`--cover chemin.jpg` → une image **du même nom que la musique** dans `input/`
(ex. `L2B - CYBERTESLA.mp3` + `L2B - CYBERTESLA.png`) → la pochette intégrée au MP3 si elle est
carrée. `cover_shape: square` (pochette entière, coins arrondis, par défaut) ou `circle`.
Sans pochette trouvée, le nom du morceau s'affiche à la place.

### Balle, peinture et couleurs

* **Balle** vive (`ball_color: auto` = couleur la plus vive de la pochette, sinon cyan électrique
  `#4DF3FF`) : cœur blanc, halo coloré qui **grandit et s'intensifie à chaque anneau franchi**,
  éclair à chaque évasion, traînée plus longue au fil des étapes.
* **Peinture** : à chaque impact, la balle laisse une grosse tache irrégulière de sa couleur (avec pointes, reflet de peinture fraîche et taches satellites) collée à l'anneau
  (qui tourne avec lui et sèche doucement), une traînée, et projette des gouttelettes vers
  l'intérieur. Les taches disparaissent quand l'anneau éclate.
* **Anneaux** : plus on avance, plus les anneaux restants sont lumineux.
* **Visualiseur du son complet** : coloré avec la palette extraite de la pochette (dégradé
  haut → bas) ; une pochette noir & blanc donne des barres blanches.

### Décor

Ciel étoilé (nébuleuse douce, ~1100 étoiles, étoiles brillantes qui scintillent plus fort sur
les temps, lente dérive) et **quart de lune** qui dépasse en bas de l'écran et monte très
légèrement pendant la vidéo, avec un halo qui respire avec la musique (`remotion/src/sky.ts`).

### Anneaux élastiques

À chaque impact, l'anneau se bombe sous la balle puis rebondit (oscillation amortie), deux
ondes partent le long de l'anneau dans les deux sens, et un éclat lumineux et quelques étincelles
jaillissent au point de contact.

### Nom du morceau

Au « SON COMPLET », l'artiste et le titre apparaissent dans le disque central (taille
automatique). Ils sont lus dans le tag titre ou le nom du fichier au format `Artiste - Titre`.
Les mentions du type « (Clip officiel) », « [Official Video] » ou « Visualizer » sont retirées.
Pour forcer le nom : `--name "Jamso - Pilote"` ou `song_name:` dans config.yaml ;
pour le masquer : `show_song_name: false`.

## GPU NVIDIA

* **Demucs** tourne sur CUDA automatiquement (`device: auto`) — c'est le gros gain :
  ~5–10 s pour un morceau entier sur RTX 5070 contre ~1 min sur CPU.
* **Encodage** : avec `video_encoder: auto`, Remotion rend un intermédiaire ProRes puis
  FFmpeg encode en `h264_nvenc` (si ta version de FFmpeg le propose).
* **Chrome** : `gl: auto` active ANGLE (accélération GPU du navigateur de rendu).
* Le dessin des images est fait par Chrome/Skia ; `concurrency` règle le nombre
  d'onglets en parallèle (par défaut : la moitié des cœurs).

## Structure

```
stemviz/
├─ generate.py            # commande unique
├─ config.yaml            # réglages
├─ pipeline/              # analyse, séparation, mixage, features, physique
├─ remotion/src/          # rendu vidéo (theme.ts, draw.ts, StemViz.tsx)
├─ tests/test_physics.py
├─ input/  output/  work/ (cache)
```

## Écarts assumés par rapport aux règles « motion design » génériques

* **Fond quasi uni** (pas de mesh de couleur) : fidélité à la référence, minimaliste noir.
  Seuls un halo très discret, un disque sombre central et un grain à 2 % évitent le banding.
* **Changement de titre en coupe sèche + « pop »** (pas de sortie animée de l'ancien
  titre) : c'est le rythme de la référence, le changement doit tomber pile sur le temps.
* **Pas d'effets sonores ajoutés** : la bande-son est la musique elle-même.
* Aucun logo ni watermark ; l'écran de fin TikTok de la référence n'est pas reproduit.
