# qbot-supervision
serveur de supervision des Qbots

contributeur :
Siméon JOSEPH
Maxence Sierens

## Organisation du dépôt

| dossier | contenu |
|---|---|
| [`serveur/`](serveur/) | serveur de supervision en Python : interface web, comptes, liaison avec les robots, QBots simulés |
| [`simulink/`](simulink/) | code Simulink complet du QBot (à venir) |

## Démarrage rapide

```
cd serveur
python comptes.py ajouter NOM --role administrateur   # la première fois
python serveur.py
```

Puis ouvrir http://127.0.0.1:8000. Avec Docker : `docker compose up -d --build`.
Le reste (Docker, comptes, carte SLAM, zones base,
liaison Simulink, protocole UDP) est décrit dans [`serveur/README.md`](serveur/README.md).
