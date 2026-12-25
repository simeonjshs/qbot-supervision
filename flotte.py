"""Flotte de QBots : liaison UDP, reconnaissance des robots et commandes.

Un robot est reconnu dès son premier paquet, grâce à son `id` ; son adresse IP
est celle d'où vient le paquet. Le format des paquets est dans protocole.py.
"""

import math
import socket
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from protocole import ACTIONS, PaquetInvalide, decoder_pose, encoder_commande

COTE_BASE = 0.5  # m, côté de la zone base (carrée) d'un robot
DELAI_HORS_LIGNE = 1.0  # s sans paquet
DELAI_RELANCE = 0.2  # s entre deux envois d'une commande non confirmée
DELAI_ALERTE = 2.0  # s sans ACK avant de prévenir l'opérateur
DUREE_RELANCE_STOP = 30.0  # s, un arrêt d'urgence est relancé bien plus longtemps
PERIODE_SAUVEGARDE = 5.0  # s entre deux sauvegardes de la position en base
LIGNES_JOURNAL = 5
MAX_ROBOTS = 50

ETATS_IMMOBILES = {"ATTENTE", "ARRÊT", "CHARGEMENT"}


class CommandeInvalide(ValueError):
    """Commande refusée ; le message est affiché à l'opérateur."""


@dataclass
class Commande:
    seq: int
    action: str
    x: float | None
    y: float | None
    debut: float
    dernier_envoi: float = 0.0


@dataclass
class Robot:
    numero: int
    id: str
    nom: str
    ip: str
    port: int
    dernier_paquet: float  # horloge monotone
    x: float | None = None
    y: float | None = None
    theta: float | None = None
    batterie: float | None = None
    vitesse: float | None = None
    etat: str = "ATTENTE"
    mission: str = "Aucune"
    cible: tuple[float, float] | None = None
    base: tuple[float, float] | None = None  # centre de sa zone base
    en_ligne: bool = False
    seq_en_cours: int | None = None
    seq_recue: int = 0  # dernière commande que le robot dit avoir reçue
    en_attente: Commande | None = None  # commande envoyée, pas encore confirmée
    alerte: str = ""
    derniere_sauvegarde: float = 0.0
    ip_en_conflit: str = ""
    journal: deque = field(default_factory=lambda: deque(maxlen=LIGNES_JOURNAL))


def _nombre(valeur, erreur):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        raise erreur
    return float(valeur)


class Flotte:
    def __init__(self, base, carte, hote="0.0.0.0", port=5005):
        self.carte = carte
        self._verrou = threading.RLock()
        self._base = base
        self._robots = {}
        zones_base = base.zones_base()
        for ligne in base.robots():
            age = max(DELAI_HORS_LIGNE, time.time() - ligne["dernier_paquet"])
            robot = Robot(ligne["numero"], ligne["id"], ligne["nom"], ligne["ip"], ligne["port"],
                          time.monotonic() - age, ligne["x"], ligne["y"], ligne["theta"],
                          ligne["batterie"], base=zones_base.get(ligne["id"]))
            robot.journal.extend(
                (l["date"], l["texte"]) for l in base.journal(robot.id, LIGNES_JOURNAL))
            self._robots[robot.id] = robot

        self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp.bind((hote, port))
        self._udp.settimeout(0.05)
        self.port = self._udp.getsockname()[1]
        self._actif = True
        self._fil = threading.Thread(target=self._ecouter, daemon=True)
        self._fil.start()

    def fermer(self):
        self._actif = False
        self._fil.join()
        self._udp.close()
        with self._verrou:
            for r in self._robots.values():
                self._sauver(r)
            self._base.fermer()

    # --- Côté page web -------------------------------------------------------

    def etat(self):
        """Photo de tous les robots connus, sérialisable en JSON."""
        with self._verrou:
            maintenant = time.monotonic()
            return [
                {
                    "numero": r.numero,
                    "id": r.id,
                    "nom": r.nom,
                    "ip": r.ip,
                    "en_ligne": r.en_ligne,
                    "age_paquet": maintenant - r.dernier_paquet,
                    "x": r.x,
                    "y": r.y,
                    "theta": r.theta,
                    "vitesse": r.vitesse,
                    "batterie": r.batterie,
                    "etat": r.etat,
                    "mission": r.mission,
                    "cible": r.cible,
                    "base": r.base,
                    "alerte": r.alerte,
                    "journal": [{"date": date, "texte": texte} for date, texte in r.journal],
                }
                for r in self._robots.values()
            ]

    def commander(self, robot_id, action, x=None, y=None):
        """Envoie une commande au robot et renvoie son numéro de séquence."""
        with self._verrou:
            r = self._trouver(robot_id)
            if not isinstance(action, str) or action not in ACTIONS:
                raise CommandeInvalide("Action inconnue.")
            if action == "aller_a":
                x, y = self._point(x, y)
                libelle = f"ALLER_À ({x:.2f} ; {y:.2f})"
            else:
                if action == "rentrer" and r.base is None:
                    raise CommandeInvalide(f"{r.nom} n'a pas de zone base.")
                x, y = r.base if action == "rentrer" else (None, None)
                libelle = {"rentrer": "RENTRER", "prendre": "PRENDRE colis",
                           "deposer": "DÉPOSER colis", "attendre": "ATTENDRE",
                           "stop": "STOP_URGENCE"}[action]
            # L'arrêt d'urgence est toujours tenté, à la dernière adresse connue.
            if not r.en_ligne and action != "stop":
                raise CommandeInvalide(f"{r.nom} est hors ligne : commande non envoyée.")

            if r.en_attente:
                self._base.changer_statut(r.en_attente.seq, "remplacee")
            seq = self._base.ajouter_commande(r.id, action, x, y, apres=r.seq_recue)
            r.en_attente = Commande(seq, action, x, y, time.monotonic())
            r.alerte = ""
            self._noter(r, f"→ {libelle} · seq {seq}")
            self._envoyer(r)
            return seq

    def definir_base(self, robot_id, x, y):
        """Place la zone base du robot, centrée sur (x, y), ou la supprime si x et y valent None."""
        with self._verrou:
            r = self._trouver(robot_id)
            if x is None and y is None:
                self._base.supprimer_zone_base(r.id)
                r.base = None
                self._noter(r, "Zone base supprimée")
                return
            x, y = self._point(x, y)
            for autre in self._robots.values():
                if autre is not r and autre.base and max(
                        abs(x - autre.base[0]), abs(y - autre.base[1])) < COTE_BASE:
                    raise CommandeInvalide(f"Trop près de la zone base de {autre.nom}.")
            self._base.definir_zone_base(r.id, x, y)
            r.base = (x, y)
            self._noter(r, f"Zone base ({x:.2f} ; {y:.2f})")

    def oublier(self, robot_id):
        """Supprime un robot hors ligne et son historique."""
        with self._verrou:
            r = self._trouver(robot_id)
            if r.en_ligne:
                raise CommandeInvalide(f"{r.nom} est en ligne : impossible de l'oublier.")
            self._base.supprimer_robot(r.id)
            del self._robots[r.id]

    def _point(self, x, y):
        erreur = CommandeInvalide("Coordonnées attendues en mètres.")
        x, y = _nombre(x, erreur), _nombre(y, erreur)
        if not self.carte.contient(x, y):
            raise CommandeInvalide("Point en dehors de la carte.")
        return x, y

    def _trouver(self, robot_id):
        r = self._robots.get(robot_id) if isinstance(robot_id, str) else None
        if r is None:
            raise CommandeInvalide("Robot inconnu.")
        return r

    # --- Côté robots ---------------------------------------------------------

    def _ecouter(self):
        while self._actif:
            try:
                self._ecouter_une_fois()
            except sqlite3.Error as erreur:
                # Base momentanément indisponible : continuer à écouter les robots.
                print(f"Erreur de base de données : {erreur}", flush=True)

    def _ecouter_une_fois(self):
        try:
            octets, adresse = self._udp.recvfrom(4096)
        except OSError:
            pass  # rien reçu, ou un robot a fermé son port (signalé ici par Windows)
        else:
            try:
                if octets:  # QUARC envoie un paquet vide en se fermant
                    self._recevoir(decoder_pose(octets), adresse)
            except PaquetInvalide as erreur:
                print(f"Paquet ignoré de {adresse[0]} : {erreur}", flush=True)
        self._surveiller()

    def _recevoir(self, pose, adresse):
        with self._verrou:
            r = self._reconnaitre(pose, adresse)
            if r is None:
                return
            r.seq_recue = pose.seq_recue
            self._confirmer(r, pose.seq_recue)
            if r.seq_en_cours is not None and pose.seq_finie == r.seq_en_cours:
                self._noter(r, f"← FIN_TÂCHE seq {r.seq_en_cours} · {'échec' if pose.echec else 'ok'}")
                r.seq_en_cours, r.cible, r.mission = None, None, "Aucune"
            r.x, r.y, r.theta = pose.x, pose.y, pose.theta
            r.vitesse, r.batterie, r.etat = pose.vitesse, pose.batterie, pose.etat
            if r.etat in ETATS_IMMOBILES:
                r.cible = None

    def _reconnaitre(self, pose, adresse):
        """Retrouve ou enregistre l'émetteur ; None si le paquet doit être ignoré."""
        ip, port = adresse[0], pose.port_reponse or adresse[1]
        id = str(pose.id)
        r = self._robots.get(id)
        if r is None:
            if len(self._robots) >= MAX_ROBOTS:
                return None
            nom = f"QBot {id}"
            numero = self._base.ajouter_robot(id, nom, ip, port)
            r = self._robots[id] = Robot(numero, id, nom, ip, port, 0.0)
        elif r.en_ligne and ip != r.ip:
            # Deux robots avec le même id : garder le premier, sinon les
            # commandes partiraient tantôt vers l'un, tantôt vers l'autre.
            if r.ip_en_conflit != ip:
                r.ip_en_conflit = ip
                self._noter(r, f"✕ id déjà utilisé, {ip} ignoré")
            return None

        change = (r.ip, r.port) != (ip, port)
        r.ip, r.port = ip, port
        r.dernier_paquet = time.monotonic()
        if not r.en_ligne:
            r.en_ligne = True
            r.ip_en_conflit = ""
            self._noter(r, f"← CONNEXION {ip}")
            change = True
        if change:
            self._sauver(r)
        return r

    def _confirmer(self, r, seq):
        c = r.en_attente
        if c is None or c.seq != seq:
            return
        r.en_attente, r.alerte, r.seq_en_cours = None, "", c.seq
        self._base.changer_statut(c.seq, "confirmee")
        self._noter(r, f"← ACK seq {c.seq}")
        r.cible = None if c.x is None else (c.x, c.y)
        if c.action == "aller_a":
            r.mission = f"Manuel · vers ({c.x:.2f} ; {c.y:.2f})"
        else:
            r.mission = {"rentrer": "Retour à la base", "prendre": "Prise de colis",
                         "deposer": "Dépose de colis"}.get(c.action, "Aucune")

    def _surveiller(self):
        """Détecte les déconnexions, relance les commandes, sauvegarde les positions."""
        with self._verrou:
            maintenant = time.monotonic()
            for r in self._robots.values():
                if r.en_ligne and maintenant - r.dernier_paquet > DELAI_HORS_LIGNE:
                    r.en_ligne = False
                    r.vitesse = None
                    self._noter(r, "✕ DÉCONNEXION")
                    self._sauver(r)
                if r.en_ligne and maintenant - r.derniere_sauvegarde > PERIODE_SAUVEGARDE:
                    self._sauver(r)
                if r.en_attente:
                    self._relancer(r, maintenant)

    def _relancer(self, r, maintenant):
        c = r.en_attente
        age = maintenant - c.debut
        if age > DELAI_ALERTE and not r.alerte:
            r.alerte = (f"Arrêt d'urgence non confirmé par {r.nom} !" if c.action == "stop"
                        else f"{r.nom} n'a pas confirmé la commande.")
            self._noter(r, f"✕ sans réponse · seq {c.seq}")
        if age > (DUREE_RELANCE_STOP if c.action == "stop" else DELAI_ALERTE):
            self._base.changer_statut(c.seq, "sans_reponse")
            r.en_attente = None
        elif maintenant - c.dernier_envoi >= DELAI_RELANCE:
            self._envoyer(r)

    def _envoyer(self, r):
        c = r.en_attente
        c.dernier_envoi = time.monotonic()
        try:
            self._udp.sendto(encoder_commande(c.seq, c.action, c.x, c.y), (r.ip, r.port))
        except OSError as erreur:
            print(f"Envoi impossible vers {r.ip} : {erreur}", flush=True)

    def _noter(self, r, texte):
        date = time.time()
        r.journal.appendleft((date, texte))
        self._base.noter(r.id, date, texte)

    def _sauver(self, r):
        r.derniere_sauvegarde = time.monotonic()
        self._base.sauver_robot(r, time.time() - (time.monotonic() - r.dernier_paquet))
