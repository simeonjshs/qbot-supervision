"""Paquets UDP échangés avec les QBots : vecteurs de `double` little-endian.

Toutes les valeurs ont le même type et chaque paquet une taille fixe, pour être
reliés tels quels à un bloc Simulink (voir liaison_simulink/ et README.md).
"""

import math
import struct
from dataclasses import dataclass

CODE_POSE = 3601
CODE_COMMANDE = 3602
FORMAT_POSE = struct.Struct("<11d")
FORMAT_COMMANDE = struct.Struct("<5d")

# L'indice dans la liste est le code transmis. Même ordre dans liaison_simulink/*.m.
ETATS = ["ATTENTE", "EN ROUTE", "RETOUR BASE", "CHARGEMENT", "ARRÊT"]
ACTIONS = ["attendre", "aller_a", "rentrer", "prendre", "deposer", "stop"]

ID_MAX = 999
SEQ_MAX = 10**15  # largement dans les entiers exacts d'un double


class PaquetInvalide(ValueError):
    """Paquet UDP illisible ou incohérent : il est ignoré."""


@dataclass
class Pose:
    id: int
    x: float
    y: float
    theta: float  # degrés
    vitesse: float
    batterie: float | None  # %, transmis -1 si inconnue
    etat: str
    seq_recue: int = 0  # dernière commande reçue, 0 si aucune
    seq_finie: int = 0  # dernière commande terminée
    echec: bool = False  # transmis par une seq_finie négative
    port_reponse: int = 0  # 0 : répondre au port d'où vient le paquet


def _entier(valeur, mini, maxi, nom):
    if valeur != int(valeur) or not mini <= valeur <= maxi:
        raise PaquetInvalide(f"{nom} invalide : {valeur:g}")
    return int(valeur)


def decoder_pose(octets):
    if len(octets) != FORMAT_POSE.size:
        raise PaquetInvalide(f"{len(octets)} octets reçus au lieu de {FORMAT_POSE.size}")
    valeurs = FORMAT_POSE.unpack(octets)
    if valeurs[0] != CODE_POSE:
        raise PaquetInvalide("code inattendu (vérifier l'ordre des octets : little-endian)")
    if not all(map(math.isfinite, valeurs)):
        raise PaquetInvalide("valeur NaN ou infinie")
    _, id, x, y, theta, vitesse, batterie, etat, recue, finie, port = valeurs
    return Pose(
        id=_entier(id, 1, ID_MAX, "id"),
        x=x, y=y, theta=theta, vitesse=vitesse,
        batterie=None if batterie < 0 else min(100.0, batterie),
        etat=ETATS[_entier(etat, 0, len(ETATS) - 1, "état")],
        seq_recue=_entier(recue, 0, SEQ_MAX, "seq reçue"),
        seq_finie=abs(_entier(finie, -SEQ_MAX, SEQ_MAX, "seq finie")),
        echec=finie < 0,
        port_reponse=_entier(port, 0, 65535, "port de réponse"),
    )


def encoder_pose(p):
    return FORMAT_POSE.pack(
        CODE_POSE, p.id, p.x, p.y, p.theta, p.vitesse,
        -1 if p.batterie is None else p.batterie, ETATS.index(p.etat),
        p.seq_recue, -p.seq_finie if p.echec else p.seq_finie, p.port_reponse)


def encoder_commande(seq, action, x=None, y=None):
    return FORMAT_COMMANDE.pack(CODE_COMMANDE, seq, ACTIONS.index(action), x or 0, y or 0)


def decoder_commande(octets):
    """Renvoie (seq, action, x, y)."""
    if len(octets) != FORMAT_COMMANDE.size:
        raise PaquetInvalide("taille de commande inattendue")
    code, seq, action, x, y = FORMAT_COMMANDE.unpack(octets)
    if code != CODE_COMMANDE:
        raise PaquetInvalide("code inattendu")
    return (_entier(seq, 1, SEQ_MAX, "seq"),
            ACTIONS[_entier(action, 0, len(ACTIONS) - 1, "action")], x, y)
