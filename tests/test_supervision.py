import json
import math
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import flotte as module_flotte
from base import Base
from flotte import CommandeInvalide, Flotte
from protocole import (PaquetInvalide, Pose, decoder_commande, decoder_pose, encoder_commande,
                       encoder_pose)
from serveur import creer_serveur
from simulateur import RobotSimule


def attendre(condition, delai=4):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("condition jamais remplie")


def pose(**champs):
    return Pose(**{"id": 1, "x": 1, "y": 1, "theta": 0, "vitesse": 0, "batterie": 50,
                   "etat": "ATTENTE"} | champs)


class AvecFlotte(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.chemin = Path(dossier.name) / "test.db"
        self.flotte = Flotte(Base(self.chemin), "127.0.0.1", 0)
        self.addCleanup(lambda: self.flotte.fermer())

    def simuler(self, id):
        robot = RobotSimule(id, (1.0, 1.0, 0), ("127.0.0.1", self.flotte.port))
        self.addCleanup(robot.udp.close)
        return robot

    def vu(self, id):
        return next((r for r in self.flotte.etat() if r["id"] == id), None)


class TestFlotte(AvecFlotte):
    def test_reconnait_chaque_robot(self):
        for i in range(1, 6):
            self.simuler(i).cycle(0)
        attendre(lambda: len(self.flotte.etat()) == 5)
        r = self.vu("3")
        self.assertEqual((r["nom"], r["ip"], r["en_ligne"]), ("QBot 3", "127.0.0.1", True))

    def test_commande_confirmee_puis_terminee(self):
        robot = self.simuler(1)
        robot.cycle(0)
        attendre(lambda: self.vu("1"))
        self.flotte.commander("1", "aller_a", 1.3, 1.0)
        attendre(lambda: robot.cycle(0) or self.vu("1")["cible"] == (1.3, 1.0))
        for _ in range(40):
            robot.cycle(0.05)
        attendre(lambda: "FIN_TÂCHE" in self.vu("1")["journal"][0]["texte"])
        r = self.vu("1")
        self.assertEqual((r["x"], r["etat"], r["cible"], r["mission"]), (1.3, "ATTENTE", None, "Aucune"))

    def test_deconnexion_memoire_et_oubli(self):
        self.simuler(1).cycle(0)
        attendre(lambda: self.vu("1"))
        with self.assertRaises(CommandeInvalide):
            self.flotte.oublier("1")
        attendre(lambda: not self.vu("1")["en_ligne"])
        with self.assertRaises(CommandeInvalide):
            self.flotte.commander("1", "attendre")
        self.flotte.commander("1", "stop")  # toujours tenté

        self.flotte.fermer()
        self.flotte = Flotte(Base(self.chemin), "127.0.0.1", 0)
        r = self.vu("1")
        self.assertEqual((r["nom"], r["x"], r["en_ligne"], r["numero"]), ("QBot 1", 1.0, False, 1))
        self.flotte.oublier("1")
        self.assertEqual(self.flotte.etat(), [])

    def test_meme_id_depuis_une_autre_ip(self):
        self.flotte._recevoir(pose(x=1), ("10.0.0.1", 6000))
        self.flotte._recevoir(pose(x=3), ("10.0.0.2", 6000))
        self.assertEqual((self.vu("1")["ip"], self.vu("1")["x"]), ("10.0.0.1", 1))
        self.flotte._robots["1"].en_ligne = False  # déconnecté : nouvelle IP acceptée
        self.flotte._recevoir(pose(), ("10.0.0.2", 6000))
        self.assertEqual(self.vu("1")["ip"], "10.0.0.2")

    def test_stop_relance_jusqu_a_confirmation(self):
        udp, reponse = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
        self.addCleanup(udp.close)
        self.addCleanup(reponse.close)
        reponse.bind(("127.0.0.1", 0))  # le robot écoute sur un autre port que celui d'envoi
        reponse.settimeout(2)
        serveur = ("127.0.0.1", self.flotte.port)
        port = reponse.getsockname()[1]
        udp.sendto(encoder_pose(pose(port_reponse=port)), serveur)
        attendre(lambda: self.vu("1"))
        seq = self.flotte.commander("1", "stop")
        recus = {decoder_commande(reponse.recv(4096)) for _ in range(3)}
        self.assertEqual(recus, {(seq, "stop", 0, 0)})
        attendre(lambda: "non confirmé" in self.vu("1")["alerte"])
        udp.sendto(encoder_pose(pose(port_reponse=port, seq_recue=seq, etat="ARRÊT")), serveur)
        attendre(lambda: not self.vu("1")["alerte"])
        self.assertEqual(self.vu("1")["etat"], "ARRÊT")

    def test_base_effacee_pas_de_fausse_confirmation(self):
        self.flotte._recevoir(pose(seq_recue=7), ("127.0.0.1", 9))
        self.assertEqual(self.flotte.commander("1", "stop"), 8)
        self.flotte._recevoir(pose(seq_recue=7), ("127.0.0.1", 9))
        self.assertIsNotNone(self.flotte._robots["1"].en_attente)

    def test_nombre_de_robots_limite(self):
        for i in range(1, module_flotte.MAX_ROBOTS + 4):
            self.flotte._recevoir(pose(id=i), ("10.0.0.1", 1))
        self.assertEqual(len(self.flotte.etat()), module_flotte.MAX_ROBOTS)


class TestProtocole(unittest.TestCase):
    def test_aller_retour(self):
        p = pose(id=12, batterie=None, seq_recue=5, seq_finie=4, echec=True, port_reponse=5006)
        self.assertEqual(len(encoder_pose(p)), 88)
        self.assertEqual(decoder_pose(encoder_pose(p)), p)
        self.assertEqual(len(encoder_commande(3, "aller_a", 1.5, 2)), 40)
        self.assertEqual(decoder_commande(encoder_commande(3, "aller_a", 1.5, 2)), (3, "aller_a", 1.5, 2))

    def test_paquets_refuses(self):
        bon = list(struct.unpack("<11d", encoder_pose(pose())))
        mauvais = [b"\xff", b"{}", struct.pack(">11d", *bon)]
        for i, valeur in [(0, 0), (1, 0), (1, 1.5), (2, math.nan), (7, 9), (8, -1), (9, math.inf), (10, 70000)]:
            mauvais.append(struct.pack("<11d", *bon[:i], valeur, *bon[i + 1:]))
        for octets in mauvais:
            with self.subTest(octets=octets), self.assertRaises(PaquetInvalide):
                decoder_pose(octets)


class TestServeur(AvecFlotte):
    def setUp(self):
        super().setUp()
        serveur = creer_serveur("127.0.0.1", 0, self.flotte)
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        self.url = f"http://127.0.0.1:{serveur.server_port}"
        self.simuler(1).cycle(0)
        attendre(lambda: self.vu("1"))

    def poster(self, corps, type_mime="application/json"):
        requete = urllib.request.Request(self.url + "/api/commande", corps.encode(),
                                         {"Content-Type": type_mime})
        try:
            with urllib.request.urlopen(requete) as reponse:
                return reponse.status
        except urllib.error.HTTPError as erreur:
            erreur.close()
            return erreur.code

    def test_commande(self):
        self.assertEqual(self.poster('{"robot": "1", "action": "stop"}'), 200)
        self.assertEqual(self.poster('{"robot": "9", "action": "stop"}'), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": ["stop"]}'), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": "aller_a", "x": NaN, "y": 1}'), 400)
        self.assertEqual(self.poster("[]"), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": "stop"}', "text/plain"), 415)

    def test_flux(self):
        with urllib.request.urlopen(self.url + "/api/flux") as flux:
            message = json.loads(flux.readline().removeprefix(b"data: "))
        self.assertEqual([r["id"] for r in message["robots"]], ["1"])


if __name__ == "__main__":
    unittest.main()
