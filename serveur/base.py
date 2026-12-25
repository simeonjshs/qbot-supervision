"""Base SQLite : robots connus, zones base, commandes envoyées et journal des échanges."""

import os
import sqlite3
import time
from pathlib import Path

# SUPERVISION_BASE est définie dans l'image Docker.
CHEMIN_BASE = os.environ.get("SUPERVISION_BASE", Path(__file__).parent / "supervision.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS robots (
    numero              INTEGER PRIMARY KEY AUTOINCREMENT,
    id                  TEXT NOT NULL UNIQUE,
    nom                 TEXT NOT NULL,
    ip                  TEXT NOT NULL,
    port                INTEGER NOT NULL,
    premiere_connexion  REAL NOT NULL,
    dernier_paquet      REAL NOT NULL,
    x                   REAL,
    y                   REAL,
    theta               REAL,
    batterie            REAL
);
CREATE TABLE IF NOT EXISTS zones_base (
    robot_id  TEXT PRIMARY KEY REFERENCES robots(id) ON DELETE CASCADE,
    x         REAL NOT NULL,
    y         REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS commandes (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    robot_id  TEXT NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
    date      REAL NOT NULL,
    action    TEXT NOT NULL,
    x         REAL,
    y         REAL,
    statut    TEXT NOT NULL DEFAULT 'envoyee'
              CHECK (statut IN ('envoyee', 'confirmee', 'remplacee', 'sans_reponse'))
);
CREATE TABLE IF NOT EXISTS journal (
    numero    INTEGER PRIMARY KEY AUTOINCREMENT,
    robot_id  TEXT NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
    date      REAL NOT NULL,
    texte     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS journal_robot ON journal (robot_id, numero);
"""


class Base:
    """Accès SQL. Les appels doivent être protégés par le verrou de `Flotte`."""

    def __init__(self, chemin):
        self._sql = sqlite3.connect(chemin, check_same_thread=False)
        self._sql.row_factory = sqlite3.Row
        self._sql.execute("PRAGMA foreign_keys = ON")
        self._sql.executescript(SCHEMA)

    def _ecrire(self, requete, valeurs):
        with self._sql:
            return self._sql.execute(requete, valeurs).lastrowid

    def robots(self):
        return self._sql.execute("SELECT * FROM robots ORDER BY numero").fetchall()

    def ajouter_robot(self, id, nom, ip, port):
        maintenant = time.time()
        return self._ecrire(
            "INSERT INTO robots (id, nom, ip, port, premiere_connexion, dernier_paquet)"
            " VALUES (?, ?, ?, ?, ?, ?)", (id, nom, ip, port, maintenant, maintenant))

    def sauver_robot(self, r, dernier_paquet):
        self._ecrire(
            "UPDATE robots SET nom = ?, ip = ?, port = ?, dernier_paquet = ?,"
            " x = ?, y = ?, theta = ?, batterie = ? WHERE id = ?",
            (r.nom, r.ip, r.port, dernier_paquet, r.x, r.y, r.theta, r.batterie, r.id))

    def supprimer_robot(self, id):
        self._ecrire("DELETE FROM robots WHERE id = ?", (id,))

    def zones_base(self):
        return {z["robot_id"]: (z["x"], z["y"]) for z in self._sql.execute("SELECT * FROM zones_base")}

    def definir_zone_base(self, robot_id, x, y):
        self._ecrire("INSERT OR REPLACE INTO zones_base (robot_id, x, y) VALUES (?, ?, ?)",
                     (robot_id, x, y))

    def supprimer_zone_base(self, robot_id):
        self._ecrire("DELETE FROM zones_base WHERE robot_id = ?", (robot_id,))

    def ajouter_commande(self, robot_id, action, x, y, apres=0):
        """Enregistre une commande et renvoie son numéro de séquence.

        Ce numéro dépasse toujours `apres`, le dernier reçu par le robot : si la
        base a été effacée, une commande ne doit pas sembler déjà confirmée.
        """
        return self._ecrire(
            "INSERT INTO commandes (seq, robot_id, date, action, x, y) VALUES (1 + max(?,"
            " coalesce((SELECT seq FROM sqlite_sequence WHERE name = 'commandes'), 0)),"
            " ?, ?, ?, ?, ?)",
            (apres, robot_id, time.time(), action, x, y))

    def changer_statut(self, seq, statut):
        self._ecrire("UPDATE commandes SET statut = ? WHERE seq = ?", (statut, seq))

    def noter(self, robot_id, date, texte):
        self._ecrire("INSERT INTO journal (robot_id, date, texte) VALUES (?, ?, ?)",
                     (robot_id, date, texte))

    def journal(self, robot_id, limite):
        """Dernières lignes du journal, la plus récente en premier."""
        return self._sql.execute(
            "SELECT date, texte FROM journal WHERE robot_id = ? ORDER BY numero DESC LIMIT ?",
            (robot_id, limite)).fetchall()

    def fermer(self):
        self._sql.close()
