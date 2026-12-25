"""Comptes de l'interface : mots de passe, rôles et sessions.

    python comptes.py ajouter NOM --role administrateur
    python comptes.py ajouter NOM --role operateur
    python comptes.py mot-de-passe NOM
    python comptes.py supprimer NOM
    python comptes.py lister

Le mot de passe est demandé au clavier. Seule son empreinte est enregistrée.
Ces commandes peuvent être lancées pendant que le serveur tourne.
"""

import argparse
import getpass
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path

ADMINISTRATEUR, OPERATEUR = "administrateur", "operateur"
DUREE_SESSION = 12 * 3600  # s sans activité ; une page ouverte compte comme activité
PERIODE_RENOUVELLEMENT = 60  # s, pour ne pas écrire en base à chaque requête
LONGUEUR_MIN = 8
LONGUEUR_MAX = 200
MAX_ECHECS = 5  # par adresse IP, pendant DUREE_ECHECS
DUREE_ECHECS = 60  # s

SCHEMA = """
CREATE TABLE IF NOT EXISTS comptes (
    nom        TEXT PRIMARY KEY COLLATE NOCASE,
    role       TEXT NOT NULL CHECK (role IN ('administrateur', 'operateur')),
    sel        BLOB NOT NULL,
    empreinte  BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    jeton       BLOB PRIMARY KEY,  -- empreinte du jeton, pas le jeton lui-même
    nom         TEXT NOT NULL COLLATE NOCASE REFERENCES comptes(nom) ON DELETE CASCADE,
    expiration  REAL NOT NULL
);
"""


class CompteInvalide(ValueError):
    """Demande refusée ; le message est affiché à l'utilisateur."""


class TropDEssais(CompteInvalide):
    pass


def _normaliser(texte):
    # Un même « é » peut être codé de deux façons selon le clavier.
    return unicodedata.normalize("NFKC", texte)


def _empreinte(mot_de_passe, sel):
    return hashlib.scrypt(_normaliser(mot_de_passe).encode(), salt=sel, n=2**14, r=8, p=1)


def _hacher_jeton(jeton):
    return hashlib.sha256(jeton.encode()).digest()


class Comptes:
    def __init__(self, chemin):
        self._verrou = threading.Lock()
        self._echecs = {}  # adresse IP → dates des derniers échecs
        self._sql = sqlite3.connect(chemin, check_same_thread=False)
        self._sql.execute("PRAGMA foreign_keys = ON")
        self._sql.executescript(SCHEMA)

    def fermer(self):
        with self._verrou:
            self._sql.close()

    def _ecrire(self, requete, valeurs):
        with self._verrou, self._sql:
            return self._sql.execute(requete, valeurs).rowcount

    def _lire(self, requete, valeurs=()):
        with self._verrou:
            return self._sql.execute(requete, valeurs).fetchall()

    # --- Gestion des comptes -------------------------------------------------

    def lister(self):
        return self._lire("SELECT nom, role FROM comptes ORDER BY nom")

    def ajouter(self, nom, role, mot_de_passe):
        nom = _normaliser(nom).strip()
        if not 0 < len(nom) <= 40 or not nom.isprintable():
            raise CompteInvalide("Nom d'utilisateur : 1 à 40 caractères.")
        sel, empreinte = self._nouveau(mot_de_passe)
        try:
            self._ecrire("INSERT INTO comptes (nom, role, sel, empreinte) VALUES (?, ?, ?, ?)",
                         (nom, role, sel, empreinte))
        except sqlite3.IntegrityError:
            raise CompteInvalide(f"Le compte {nom} existe déjà.") from None

    def changer_mot_de_passe(self, nom, mot_de_passe):
        """Change le mot de passe et ferme les sessions ouvertes de ce compte."""
        nom = _normaliser(nom).strip()
        sel, empreinte = self._nouveau(mot_de_passe)
        if not self._ecrire("UPDATE comptes SET sel = ?, empreinte = ? WHERE nom = ?",
                            (sel, empreinte, nom)):
            raise CompteInvalide(f"Compte {nom} inconnu.")
        self._ecrire("DELETE FROM sessions WHERE nom = ?", (nom,))

    def supprimer(self, nom):
        nom = _normaliser(nom).strip()
        if not self._ecrire("DELETE FROM comptes WHERE nom = ?", (nom,)):
            raise CompteInvalide(f"Compte {nom} inconnu.")

    def _nouveau(self, mot_de_passe):
        if not LONGUEUR_MIN <= len(mot_de_passe) <= LONGUEUR_MAX:
            raise CompteInvalide(f"Mot de passe : {LONGUEUR_MIN} à {LONGUEUR_MAX} caractères.")
        sel = secrets.token_bytes(16)
        return sel, _empreinte(mot_de_passe, sel)

    # --- Sessions ------------------------------------------------------------

    def connecter(self, nom, mot_de_passe, ip):
        """Vérifie les identifiants et renvoie le jeton d'une nouvelle session."""
        if not isinstance(nom, str) or not isinstance(mot_de_passe, str) \
                or len(mot_de_passe) > LONGUEUR_MAX:
            raise CompteInvalide("Nom d'utilisateur ou mot de passe incorrect.")
        self._compter_essai(ip)
        ligne = self._lire("SELECT nom, sel, empreinte FROM comptes WHERE nom = ?",
                           (_normaliser(nom).strip(),))
        if not ligne and not self.lister():
            raise CompteInvalide("Aucun compte : lancer « python comptes.py ajouter NOM "
                                 "--role administrateur » sur le serveur.")
        # Même calcul si le compte n'existe pas, pour ne pas le révéler par la durée.
        nom, sel, attendue = ligne[0] if ligne else ("", bytes(16), bytes(64))
        if not hmac.compare_digest(_empreinte(mot_de_passe, sel), attendue):
            raise CompteInvalide("Nom d'utilisateur ou mot de passe incorrect.")

        jeton = secrets.token_urlsafe(32)
        maintenant = time.time()
        self._ecrire("DELETE FROM sessions WHERE expiration < ?", (maintenant,))
        self._ecrire("INSERT INTO sessions (jeton, nom, expiration) VALUES (?, ?, ?)",
                     (_hacher_jeton(jeton), nom, maintenant + DUREE_SESSION))
        with self._verrou:
            self._echecs.pop(ip, None)
        return jeton

    def _compter_essai(self, ip):
        # Compté avant la vérification : des essais simultanés ne passent pas la limite.
        with self._verrou:
            limite = time.monotonic() - DUREE_ECHECS
            self._echecs = {i: d for i, d in self._echecs.items() if d[-1] > limite}
            dates = [d for d in self._echecs.get(ip, []) if d > limite]
            if len(dates) >= MAX_ECHECS:
                raise TropDEssais("Trop d'essais. Réessayer dans une minute.")
            self._echecs[ip] = dates + [time.monotonic()]

    def session(self, jeton):
        """Renvoie (nom, role) si la session est valable, sinon None."""
        if not jeton:
            return None
        cle, maintenant = _hacher_jeton(jeton), time.time()
        lignes = self._lire(
            "SELECT comptes.nom, role, expiration FROM sessions JOIN comptes USING (nom)"
            " WHERE jeton = ? AND expiration > ?", (cle, maintenant))
        if not lignes:
            return None
        nom, role, expiration = lignes[0]
        if expiration < maintenant + DUREE_SESSION - PERIODE_RENOUVELLEMENT:
            self._ecrire("UPDATE sessions SET expiration = ? WHERE jeton = ?",
                         (maintenant + DUREE_SESSION, cle))
        return nom, role

    def deconnecter(self, jeton):
        if jeton:
            self._ecrire("DELETE FROM sessions WHERE jeton = ?", (_hacher_jeton(jeton),))


def _demander_mot_de_passe():
    mot_de_passe = getpass.getpass("Mot de passe : ")
    if getpass.getpass("Le retaper : ") != mot_de_passe:
        raise CompteInvalide("Les deux mots de passe sont différents.")
    return mot_de_passe


def main():
    options = argparse.ArgumentParser(description="Comptes de la supervision")
    options.add_argument("--base", default=Path(__file__).parent / "supervision.db",
                         help="fichier de la base SQLite")
    actions = options.add_subparsers(dest="action", required=True)
    ajouter = actions.add_parser("ajouter", help="créer un compte")
    ajouter.add_argument("nom")
    ajouter.add_argument("--role", required=True, choices=[ADMINISTRATEUR, OPERATEUR])
    actions.add_parser("mot-de-passe", help="changer un mot de passe").add_argument("nom")
    actions.add_parser("supprimer", help="supprimer un compte").add_argument("nom")
    actions.add_parser("lister", help="afficher les comptes")
    args = options.parse_args()

    comptes = Comptes(args.base)
    try:
        if args.action == "ajouter":
            comptes.ajouter(args.nom, args.role, _demander_mot_de_passe())
            print(f"Compte {args.nom} créé ({args.role}).")
        elif args.action == "mot-de-passe":
            comptes.changer_mot_de_passe(args.nom, _demander_mot_de_passe())
            print("Mot de passe changé.")
        elif args.action == "supprimer":
            comptes.supprimer(args.nom)
            print(f"Compte {args.nom} supprimé.")
        else:
            for nom, role in comptes.lister():
                print(f"{nom} ({role})")
    except CompteInvalide as erreur:
        raise SystemExit(str(erreur))
    finally:
        comptes.fermer()


if __name__ == "__main__":
    main()
