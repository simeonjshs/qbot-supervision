# qbot-supervision
serveur de supervision des Qbots

contributeur :
Siméon JOSEPH
Maxence Sierens

## Lancer la supervision

Python 3.10 ou plus récent, sans dépendance à installer :

```
python serveur.py
```

Puis ouvrir http://127.0.0.1:8000. Les robots sont attendus en UDP sur le
port 5005. Pour essayer sans vrai QBot, dans un second terminal :

```
python simulateur.py --robots 3
```

- `serveur.py` : page web, état des robots à 10 Hz, réception des commandes
- `flotte.py` : liaison UDP, reconnaissance des robots, envoi des commandes
- `base.py` : base SQLite (`supervision.db`) : robots, commandes, journal
- `protocole.py` : format des paquets UDP
- `simulateur.py` : QBots simulés en Python (id à partir de 101)
- `simulink/` : partie robot, pour Simulink / QUARC
- `web/` : écran de supervision

Tests : `python -m unittest discover tests`, et pour la partie MATLAB
`matlab -batch "run('tests/test_gestion_commandes.m')"`

## Côté robot : Simulink / QUARC

Dans MATLAB, avec le dossier `simulink/` dans le path :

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
