# Serveur de supervision

Toutes les commandes se lancent depuis ce dossier (`cd serveur`).

## Lancer la supervision

Python 3.10 ou plus récent, sans dépendance à installer :

```
python comptes.py ajouter NOM --role administrateur   # la première fois
python serveur.py
```

Puis ouvrir http://127.0.0.1:8000. Les robots sont attendus en UDP sur le
port 5005. Pour essayer sans vrai QBot, dans un second terminal :

```
python simulateur.py --robots 3
```

ou, pour un seul QBot qui se déplace tout seul et envoie ses coordonnées :

```
python qbot_simule.py --id 201 --serveur 127.0.0.1
```

Il suit le trajet enregistré pendant le SLAM jusqu'à la première commande reçue,
puis obéit à l'écran. Le relancer pour qu'il reprenne son trajet.

- `serveur.py` : page web, état des robots à 10 Hz, réception des commandes
- `flotte.py` : liaison UDP, reconnaissance des robots, envoi des commandes
- `base.py` : base SQLite (`supervision.db`) : robots, zones base, commandes, journal
- `comptes.py` : comptes, mots de passe et sessions de l'interface
- `protocole.py` : format des paquets UDP
- `carte.py` : lecture de la carte SLAM
- `simulateur.py` : QBots simulés en Python (id à partir de 101)
- `qbot_simule.py` : un QBot simulé qui se déplace seul
- `Dockerfile`, `compose.yaml` : exécution dans un conteneur Alpine
- `liaison_simulink/` : bloc qui relie un modèle Simulink / QUARC à ce serveur
- `web/` : écran de supervision

Tests : `python -m unittest discover tests`, et pour la partie MATLAB
`matlab -batch "run('tests/test_gestion_commandes.m')"`

## Docker

Image basée sur Alpine Linux, sans autre dépendance que Python. Depuis ce dossier :

```
docker compose up -d --build
docker compose exec supervision python comptes.py ajouter NOM --role administrateur
```

Puis ouvrir http://127.0.0.1:8000. Avec un QBot simulé en plus :

```
docker compose --profile simulation up -d --build
```

- `docker compose logs -f` : messages du serveur
- `docker compose --profile simulation down` : arrêter
- `docker compose down -v` : arrêter **et effacer** comptes, robots et zones base

Les données sont dans le volume `donnees`, séparé du `supervision.db` de ce
dossier : les comptes sont à recréer. La carte est copiée dans l'image : relancer
la première commande après l'avoir remplacée. Le port 8000 n'est ouvert que sur ce
PC, le port 5005/udp l'est à tout le réseau (`compose.yaml`).

### Image publiée par GitHub

À chaque push sur `main`, GitHub Actions (`.github/workflows/docker.yml`) construit
l'image, lance les tests dedans, vérifie que le serveur démarre, puis la publie sur
`ghcr.io/simeonjshs/qbot-supervision`, avec les étiquettes `latest` et le numéro du
commit. Une pull request vers `main` est testée de la même façon, sans publication.

Il publie aussi `compose.yaml`, seul fichier nécessaire pour installer le serveur
sur une autre machine :
https://github.com/simeonjshs/qbot-supervision/releases/latest/download/compose.yaml
(dépôt privé : ouvrir ce lien dans un navigateur connecté à GitHub).

Dans le dossier où il a été téléchargé (ces deux commandes servent aussi à mettre à jour) :

```
docker compose pull
docker compose up -d
```

Si le dépôt est privé, l'image l'est aussi : faire d'abord
`docker login ghcr.io -u NOM_GITHUB`, avec comme mot de passe un jeton GitHub
(classic) qui a le droit `read:packages`.

### Vrais robots

Un serveur Linux est conseillé pour les vrais robots. Avec Docker Desktop (Windows,
macOS), les paquets passent par un relais : tous les robots semblent avoir la même
adresse IP, et ceux qui écoutent sur un autre port que celui d'envoi (« port de
réponse » non nul, cas des blocs UDP de Simulink) ne reçoivent pas les commandes,
**y compris l'arrêt d'urgence**. Avec QUARC, le port de réponse est 0.

## Comptes

L'interface demande un nom d'utilisateur et un mot de passe. Deux rôles :

| | opérateur | administrateur |
|---|---|---|
| voir la carte et les robots | oui | oui |
| envoyer des commandes, dont l'arrêt d'urgence | oui | oui |
| placer ou supprimer les zones base | non | oui |
| oublier un robot | non | oui |

Les comptes se gèrent sur le PC du serveur, même pendant qu'il tourne :

```
python comptes.py ajouter NOM --role operateur
python comptes.py mot-de-passe NOM
python comptes.py supprimer NOM
python comptes.py lister
```

Le mot de passe (8 caractères au moins) est demandé au clavier ; seule son
empreinte est enregistrée dans `supervision.db`. Une session se ferme après 12 h
sans page ouverte. Après 5 échecs en une minute, il faut patienter une minute.

La page est servie en HTTP, sans chiffrement : avec `--hote 0.0.0.0`, les mots de
passe circulent en clair sur le réseau. À réserver à un réseau de confiance. La
connexion protège l'interface, pas le protocole UDP des robots.

## Carte SLAM

L'écran affiche la carte de `web/carte_salle.mat` (autre fichier : `--carte`), lue
au démarrage : relancer le serveur après l'avoir remplacée. Variables utilisées :
`occ`, `resolution`, `poses` et `maxRange`, celles de
`map = buildMap(scans, poses, resolution, maxRange)` avec
`occ = occupancyMatrix(map)`. Enregistrer en `-v7` (format par défaut de MATLAB),
pas en `-v7.3`.

Les positions envoyées par les robots et les cibles sont dans le repère de cette
carte : (0, 0) est le point de départ du SLAM. Une cible hors de la carte affichée est refusée ;
les murs et les obstacles ne sont pas vérifiés.

## Zone base

Chaque robot a sa propre zone base, un carré de 0,5 m (`COTE_BASE` dans
`flotte.py`). Sélectionner le robot, puis **Placer sur la carte** et cliquer
l'emplacement, ou **Position du robot** pour prendre celle où il se trouve. Elle
est enregistrée dans `supervision.db`. « Rentrer à la base » envoie le robot au
centre de sa zone ; sans zone base, cette commande est indisponible. Deux zones
ne peuvent pas se chevaucher.

## Côté robot : Simulink / QUARC

Dans MATLAB, avec le dossier `serveur/liaison_simulink/` dans le path :

```
creer_modele(3, '192.168.2.10')   % QBot 3, adresse du PC de supervision
```

Cette commande crée `qbot_liaison.slx` : le bloc **Liaison supervision** relié à
un robot fictif. Copier ce bloc dans le modèle du QBot, puis relier :

- entrées : `x`, `y` (m), `theta` (degrés), `vitesse` (m/s), `batterie` (%, -1 si
  inconnue), `fini` (1 quand la tâche demandée est terminée), `echec` (1 en même
  temps que `fini` si elle a échoué)
- sorties : `action` (voir plus bas), `x_cible`, `y_cible` (m), `deplacement`
  (**0 : couper les moteurs**, c'est aussi le cas lors d'un arrêt d'urgence)

`fini` est ignoré pendant les 3 pas qui suivent une nouvelle commande, le temps
que le régulateur voie la nouvelle cible.

La liaison utilise le bloc Stream Client si QUARC est installé, sinon les blocs
UDP de Simulink, pour un essai sur PC. Le modèle est à créer sur le PC où QUARC
est installé.

Si la liaison est coupée, le robot termine sa tâche en cours : l'arrêt d'urgence
de l'écran ne peut plus l'atteindre.

## Protocole UDP

Chaque paquet est un vecteur de `double` little-endian, de taille fixe. Chacun
répète tout l'état : un paquet perdu est rattrapé par le suivant.

**Robot → serveur**, en continu (30 Hz par exemple), 11 `double` (88 octets) :

| n° | champ | valeur |
|---|---|---|
| 1 | code | 3601 |
| 2 | id | 1 à 999, **unique** ; le robot s'affiche « QBot id » |
| 3, 4 | x, y | m |
| 5 | theta | degrés |
| 6 | vitesse | m/s |
| 7 | batterie | %, -1 si inconnue |
| 8 | état | 0 ATTENTE, 1 EN ROUTE, 2 RETOUR BASE, 3 CHARGEMENT, 4 ARRÊT |
| 9 | seq reçue | numéro de la dernière commande reçue, 0 si aucune |
| 10 | seq finie | numéro de la dernière commande terminée, négatif en cas d'échec |
| 11 | port de réponse | port où le robot écoute, 0 = celui d'où vient ce paquet |

**Serveur → robot**, 5 `double` (40 octets), répété toutes les 0,2 s jusqu'à ce que
le robot renvoie son numéro dans « seq reçue » :

| n° | champ | valeur |
|---|---|---|
| 1 | code | 3602 |
| 2 | seq | numéro de la commande : ne l'exécuter qu'une fois |
| 3 | action | 0 attendre, 1 aller_a, 2 rentrer, 3 prendre, 4 deposer, 5 stop |
| 4, 5 | x, y | cible (m), pour aller_a et rentrer |

Un robot est enregistré dès son premier paquet. Sans paquet pendant 1 s, il est
affiché hors ligne. S'il revient avec une autre adresse IP, son `id` suffit à le
reconnaître. Les paquets mal formés sont ignorés et signalés dans le terminal.

Le protocole n'est ni chiffré ni authentifié : à réserver à un réseau de confiance.
