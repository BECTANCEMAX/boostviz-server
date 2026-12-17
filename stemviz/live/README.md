# StemViz LIVE — mode temps réel interactif

Le concept des vidéos (template 1 : décomposition 0/5 → 5/5, anneaux, balle, peinture, ciel + lune,
visualiseur radial, pochette) joué **en direct**, sans aucun export MP4. Les spectateurs demandent une
musique dans le chat, elle est préparée en arrière-plan puis jouée à son tour.

## Lancer

```bash
cd stemviz
python -m live                 # Windows : live.bat
```

* **Overlay** (à mettre dans OBS) : `http://127.0.0.1:8765/overlay`
  — Source navigateur, **1080 × 1920**, 60 FPS, cocher « Contrôler l'audio via OBS ».
* **Admin** (pour toi seul) : `http://127.0.0.1:8765/admin`
  — protégeable par mot de passe : `admin_token` dans `live/live.yaml` → `/admin?token=…`

## Comment ça marche

| Étape | Détail |
|---|---|
| Bibliothèque | Seuls les fichiers de `library/` et `input/` (réglable) peuvent être joués. Import possible depuis l'admin. |
| Demande | `!son titre artiste` → recherche tolérante (accents, fautes, ordre des mots) dans la bibliothèque. |
| Préparation | Processus séparé, **priorité basse** (n'impacte pas l'animation) : Demucs sur **CUDA** si dispo, correction 808, choix du drop, mixage progressif, physique — exactement le code du générateur vidéo. |
| Cache | `live_cache/tracks/<morceau>/<réglages>/` : jamais retraité. Les pistes Demucs (`work/…/stems`) sont partagées avec le générateur vidéo. |
| Lecture | L'overlay télécharge le paquet (audio + données) et le joue avec **Web Audio** ; chaque image est dessinée par le même moteur que les vidéos, cadencé sur l'horloge audio (compensation de latence). |
| Enchaînement | Carton « PROCHAIN SON · demandé par @… », préchargement du suivant, playlist de secours si la file est vide. |

Priorité de préparation : les morceaux déjà séparés passent devant (prêts en ~10 s), ceux qui demandent
Demucs suivent ; la lecture prend toujours le premier morceau prêt de la file.

## Commandes du chat

| Commande | Effet |
|---|---|
| `!son titre artiste` | demande une musique (aussi `!sr`, `!play`, `!musique`) |
| `!file` | affiche la file d'attente |
| `!next` | vote pour passer (max(3, 30 % des spectateurs actifs)) |
| `!help` | rappelle les commandes |

Anti-spam : 5 messages / 10 s max par spectateur, 20 s entre deux demandes, 2 demandes en attente max,
file limitée à 25, doublons refusés (déjà en file / en cours / joué il y a moins de 20 min).
Les réponses s'affichent en « toasts » sur l'overlay.

## Connexion au chat TikTok

* **TikFinity** (recommandé) : lancer TikFinity Desktop connecté à ton live, puis dans l'admin →
  TikFinity → Activer (URL par défaut `ws://localhost:21213/`). Chat + likes sont relayés, reconnexion
  automatique.
* **Toute autre source** : `POST /api/chat` avec `{"user": "...", "nickname": "...", "text": "!son ..."}`
  (ou `{"kind": "like", "count": 5}`), par ex. depuis une action « webhook » de TikFinity / Streamer.bot.

Le LIVE TikTok impose ses propres conditions (âge, accès au LIVE, droits musicaux) : ne mets dans
la bibliothèque que des morceaux que tu as le droit de diffuser.

## Admin

Lecture (pause, reprise, passer, volume) · file (réordonner ↑↓, retirer, ajouter) · bibliothèque
(recherche, import mp3/wav/lrc, préparer, vider le cache, désactiver un titre) · réglages (durée des
extraits, couleurs, effets rythmiques, paroles, limites anti-spam, votes, TikFinity) · simulateur
(envoyer un message en tant que n'importe qui, likes, demandes aléatoires, **spectateurs virtuels**
en continu) · erreurs · performances (FPS overlay, CPU, RAM, GPU/VRAM via nvidia-smi).

## Recherche en ligne automatique

Quand un `!son` n'est pas dans la bibliothèque, le serveur cherche **tout seul en ligne** :

| Étape | Service | Rôle | Limites |
|---|---|---|---|
| Identification | **Deezer** API (sans clé) | titre, artiste, durée, popularité, pochette, lien | quota ~50 req / 5 s ; extraits 30 s non utilisés (prévisualisation seulement) |
| | **iTunes Search** (sans clé) | confirmation, lien d'achat | ~20 req / min |
| | **MusicBrainz** (sans clé) | ISRC, type de sortie | 1 req / s, User-Agent obligatoire |
| Audio autorisé | **Audius** (sans clé) | fichier **uniquement si l'artiste a activé le téléchargement** libre (les titres « suivre l'artiste » ou payants sont ignorés) | crédit de l'artiste ; Open Music License / API Terms |
| | **Jamendo** (clé gratuite) | CC BY / BY-SA téléchargeables | API gratuite = non commercial ; live monétisé → licence Jamendo — **désactivé par défaut** |

**Jamais utilisés pour l'audio** : YouTube, Spotify, Deezer, Apple Music, convertisseurs « YouTube → MP3 »
(interdit par leurs conditions et sans droit de diffusion).

Choix de la bonne version : ressemblance titre/artiste (tolère fautes et ordre), surnoms (`online.aliases`),
consensus entre catalogues, popularité, **pénalité remix / live / sped up / slowed / instrumental…**
sauf si le spectateur les demande. Un son trouvé est téléchargé dans `library/auto/` avec une fiche de
provenance `.json` (source, licence, page), sa pochette, puis préparé et mis en file au nom du spectateur :
**la bibliothèque se construit toute seule avec les demandes**. Sinon : souhait identifié (fusionné si
plusieurs spectateurs demandent le même son), servi automatiquement dès que tu ajoutes le fichier.

## Séparation : vitesse et qualité

* seul l'**extrait joué** passe dans Demucs (`separation.excerpt_only`, ≈ 3,4× plus rapide) ;
* modèle gardé en mémoire, `cudnn.benchmark`, TF32 et **FP16** (Tensor Cores) sur carte NVIDIA ;
* benchmark sur ta machine : `python -m live.bench_separation --device cuda --precision fp32 fp16`.

## Ajouter des sons sans rien cliquer (dossier surveillé)

Dépose des fichiers dans `library/` (ou `clips/` pour les clips) **même pendant le live** : ils sont
détectés en ~10 s, indexés et préparés automatiquement. Bouton **« Tout préparer »** dans l'admin pour
préparer toute la bibliothèque d'avance (en arrière-plan, sans gêner le live).

### Demandes introuvables (liste de souhaits)

Un `!son` qui n'est pas dans la bibliothèque est noté (qui, combien de fois) dans l'admin.
Dès que tu ajoutes le fichier correspondant, la demande passe **toute seule** dans la file au nom du
premier spectateur qui l'avait demandée (« @pseudo ta demande … vient d'arriver ! »).

### Clips en fond

Un clip (`.mp4`, `.mov`, `.mkv`, `.webm`) dans `clips/` ou `library/` est associé au son du même nom
(« (Clip Officiel) », « Visualizer »… ignorés) et joué en transparence en fond, calé sur la musique.
Un clip **seul** suffit : l'audio est extrait du clip. Les sons sans clip gardent le fond étoilé.

### Découper une compilation

```bash
python -m live.split_playlist "Playlist Werenoi.mp3" --artist Werenoi
```
Coupe aux silences, reconnaît les sons déjà présents ou ayant un clip (comparaison audio), range les
inconnus dans `library/a-nommer/` ; relancer avec `--names "Titre A, Titre B, …"` pour les nommer.

## Paroles synchronisées

Déposer un fichier `.lrc` avec le même nom que la musique (ex. `library/Werenoi - Pétunias.lrc`) :
la ligne en cours s'affiche au-dessus de la lune.

## Robustesse

* l'overlay se reconnecte tout seul au serveur et reprend le morceau là où il en était ;
* si l'overlay ne donne plus signe de vie pendant la lecture → passage automatique au suivant ;
* une préparation qui échoue est retirée de la file (message d'erreur), le processus de préparation
  est relancé automatiquement s'il plante ;
* jamais d'écran noir : écran d'attente animé (ciel + « TAPE !son ») ou playlist de secours.

## Tests

```bash
python tests/test_live.py      # logique : commandes, anti-spam, doublons, votes, recherche, TikFinity, LRC
```
