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
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import flotte as module_flotte
from base import Base
from carte import Carte, CarteInvalide, lire_carte
import comptes as module_comptes
from comptes import ADMINISTRATEUR, OPERATEUR, CompteInvalide, Comptes, TropDEssais
from flotte import CommandeInvalide, Flotte
from protocole import (PaquetInvalide, Pose, decoder_commande, decoder_pose, encoder_commande,
                       encoder_pose)
from qbot_simule import QBotAutonome, points_du_trajet
from serveur import creer_serveur
from simulateur import DEPARTS, RobotSimule

CARTE = lire_carte(Path(__file__).parent.parent / "web" / "carte_salle.mat")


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
        self.flotte = Flotte(Base(self.chemin), CARTE, "127.0.0.1", 0)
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
        self.flotte = Flotte(Base(self.chemin), CARTE, "127.0.0.1", 0)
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

    def test_cible_dans_la_carte(self):
        self.flotte._recevoir(pose(), ("127.0.0.1", 9))
        self.flotte.commander("1", "aller_a", 1.0, -2.0)  # coordonnée négative valable
        c = self.flotte._robots["1"].en_attente
        self.assertEqual((c.x, c.y), (1.0, -2.0))
        with self.assertRaises(CommandeInvalide):
            self.flotte.commander("1", "aller_a", 9, 1)

    def test_zone_base_par_robot(self):
        for i in (1, 2):
            self.flotte._recevoir(pose(id=i), ("127.0.0.1", 9))
        with self.assertRaises(CommandeInvalide):
            self.flotte.commander("1", "rentrer")  # pas encore de base
        self.flotte.definir_base("1", 0.5, -2)
        for x, y in ((0.7, -1.8), (50, 0), ("a", 0), (None, 0)):  # chevauchement, hors carte...
            with self.subTest(x=x), self.assertRaises(CommandeInvalide):
                self.flotte.definir_base("2", x, y)
        self.flotte.definir_base("2", 1.5, -2)
        self.flotte.definir_base("1", 0.6, -2)  # déplacement
        for id, x in (("1", 0.6), ("2", 1.5)):
            self.flotte.commander(id, "rentrer")
            c = self.flotte._robots[id].en_attente
            self.assertEqual((c.x, c.y), (x, -2))

        self.flotte.definir_base("2", None, None)
        self.flotte.fermer()
        self.flotte = Flotte(Base(self.chemin), CARTE, "127.0.0.1", 0)
        self.assertEqual((self.vu("1")["base"], self.vu("2")["base"]), ((0.6, -2), None))
        self.flotte.oublier("1")
        self.assertEqual(self.flotte._base.zones_base(), {})

    def test_qbot_autonome(self):
        robot = QBotAutonome(1, points_du_trajet(CARTE.poses), ("127.0.0.1", self.flotte.port))
        self.addCleanup(robot.udp.close)
        positions = set()
        for _ in range(8000):  # plus d'un aller-retour
            robot.avancer(0.05)
            self.assertTrue(CARTE.contient(robot.x, robot.y))
            positions.add((round(robot.x), round(robot.y)))
        self.assertGreater(len(positions), 5)
        robot.cycle(0.05)
        attendre(lambda: self.vu("1"))
        self.assertEqual((self.vu("1")["x"], self.vu("1")["etat"]), (robot.x, "EN ROUTE"))

        self.flotte.commander("1", "stop")
        attendre(lambda: robot.cycle(0.05) or self.vu("1")["etat"] == "ARRÊT")
        arret = robot.x, robot.y
        for _ in range(20):
            robot.cycle(0.05)
        self.assertEqual((robot.x, robot.y), arret)  # ne repart pas tout seul

    def test_nombre_de_robots_limite(self):
        for i in range(1, module_flotte.MAX_ROBOTS + 4):
            self.flotte._recevoir(pose(id=i), ("10.0.0.1", 1))
        self.assertEqual(len(self.flotte.etat()), module_flotte.MAX_ROBOTS)


class TestCarte(unittest.TestCase):
    def test_carte_de_la_salle(self):
        # XWorldLimits et YWorldLimits de l'objet occupancyMap : -8.0778 et -9.8021.
        for valeur, origine in ((CARTE.x_min, -8.077817), (CARTE.y_min, -9.802125)):
            cases = (valeur - origine) * 20
            self.assertAlmostEqual(cases, round(cases), places=3)
        limites = (CARTE.x_min, CARTE.x_max, CARTE.y_min, CARTE.y_max)
        for obtenu, attendu in zip(limites, (-0.88, 3.32, -3.50, 4.65)):
            self.assertAlmostEqual(obtenu, attendu, places=2)
        for x, y, _ in DEPARTS:
            self.assertTrue(CARTE.contient(x, y))

    def test_orientation_et_cadrage(self):
        # Mur en haut (y max), écho isolé dans un coin, robot en (0, 0).
        occ = [[0.5] * 40 for _ in range(40)]
        occ[5][15:27] = [1.0] * 12
        occ[39][39] = 1.0
        carte = Carte(occ, 10, [(0, 0)], 2)
        self.assertAlmostEqual(carte.y_max, 1.8)
        self.assertAlmostEqual(carte.x_min, -0.8)
        self.assertAlmostEqual(carte.x_max, 1.0)
        largeur, hauteur = struct.unpack(">II", carte.png[16:24])
        self.assertEqual((largeur, hauteur), (18, 21))
        taille, = struct.unpack(">I", carte.png[33:37])
        pixels = zlib.decompress(carte.png[41:41 + taille])
        self.assertEqual(pixels[(1 + 3 * largeur) * 3 + 1 + 3 * 5], 22)  # mur, 4e ligne

    def test_fichiers_refuses(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "carte.mat"
            entete = b" " * 124 + b"\x00\x01IM"
            for octets in (None, b"", b"texte", entete, entete + b"\x0f\0\0\0\x04\0\0\0abcd"):
                if octets is not None:
                    chemin.write_bytes(octets)
                with self.subTest(octets=octets), self.assertRaises(CarteInvalide):
                    lire_carte(chemin)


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


class TestComptes(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.comptes = Comptes(Path(dossier.name) / "test.db")
        self.addCleanup(self.comptes.fermer)
        self.comptes.ajouter("Zoé", ADMINISTRATEUR, "secret-é-1")

    def test_connexion(self):
        jeton = self.comptes.connecter(" Zoe\u0301", "secret-e\u0301-1", "ip")
        self.assertEqual(self.comptes.session(jeton), ("Zoé", ADMINISTRATEUR))
        for faux in ("", None, "x", jeton + "x"):
            self.assertIsNone(self.comptes.session(faux))
        for nom, passe in (("Zoé", "mauvais-mdp"), ("Inconnu", "secret-é-1"), ("Zoé", None), ([], "x")):
            with self.subTest(nom=nom, passe=passe), self.assertRaises(CompteInvalide):
                self.comptes.connecter(nom, passe, "ip2")
        self.comptes.deconnecter(jeton)
        self.assertIsNone(self.comptes.session(jeton))

    def test_comptes_refuses(self):
        for nom, passe in (("zoé", "secret-é-1"), ("Luc", "court"), (" ", "assez-long")):
            with self.subTest(nom=nom), self.assertRaises(CompteInvalide):
                self.comptes.ajouter(nom, OPERATEUR, passe)
        with self.assertRaises(CompteInvalide):
            self.comptes.supprimer("Luc")

    def test_sessions_fermees(self):
        ouvrir = lambda passe: self.comptes.connecter("Zoé", passe, "ip")
        jeton = ouvrir("secret-é-1")
        self.comptes.changer_mot_de_passe("Zoé", "nouveau-secret")
        self.assertIsNone(self.comptes.session(jeton))
        jeton = ouvrir("nouveau-secret")
        self.comptes._ecrire("UPDATE sessions SET expiration = ?", (time.time() - 1,))
        self.assertIsNone(self.comptes.session(jeton))
        jeton = ouvrir("nouveau-secret")
        self.comptes.supprimer("Zoé")
        self.assertIsNone(self.comptes.session(jeton))

    def test_trop_d_essais(self):
        for _ in range(module_comptes.MAX_ECHECS):
            with self.assertRaises(CompteInvalide):
                self.comptes.connecter("Zoé", "mauvais-mdp", "ip")
        with self.assertRaises(TropDEssais):
            self.comptes.connecter("Zoé", "secret-é-1", "ip")
        self.comptes.connecter("Zoé", "secret-é-1", "autre ip")


class TestServeur(AvecFlotte):
    def setUp(self):
        super().setUp()
        self.comptes = Comptes(self.chemin)
        self.addCleanup(self.comptes.fermer)
        self.cookies = {None: ""}
        for role in (ADMINISTRATEUR, OPERATEUR):
            self.comptes.ajouter(role, role, "mot-de-passe")
            self.cookies[role] = "session=" + self.comptes.connecter(role, "mot-de-passe", "ip")
        serveur = creer_serveur("127.0.0.1", 0, self.flotte, self.comptes)
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        self.url = f"http://127.0.0.1:{serveur.server_port}"
        self.simuler(1).cycle(0)
        attendre(lambda: self.vu("1"))

    def poster(self, corps, type_mime="application/json", chemin="/api/commande", role=ADMINISTRATEUR):
        requete = urllib.request.Request(self.url + chemin, corps.encode(),
                                         {"Content-Type": type_mime, "Cookie": self.cookies[role]})
        try:
            with urllib.request.urlopen(requete) as reponse:
                return reponse.status
        except urllib.error.HTTPError as erreur:
            erreur.close()
            return erreur.code

    def lire(self, chemin, role=ADMINISTRATEUR):
        return urllib.request.urlopen(
            urllib.request.Request(self.url + chemin, headers={"Cookie": self.cookies[role]}))

    def test_roles(self):
        stop, base = '{"robot": "1", "action": "stop"}', '{"robot": "1", "x": 1, "y": 1}'
        for chemin, corps, attendus in (
                ("/api/commande", stop, (401, 200, 200)),
                ("/api/base", base, (401, 403, 200)),
                ("/api/oublier", '{"robot": "9"}', (401, 403, 400))):
            for role, attendu in zip((None, OPERATEUR, ADMINISTRATEUR), attendus):
                with self.subTest(chemin=chemin, role=role):
                    self.assertEqual(self.poster(corps, chemin=chemin, role=role), attendu)
        for chemin in ("/api/flux", "/api/carte", "/carte.png", "/api/session"):
            with self.subTest(chemin=chemin), self.assertRaises(urllib.error.HTTPError) as refus:
                self.lire(chemin, None)
            self.assertEqual(refus.exception.code, 401)
            refus.exception.close()
        with self.lire("/", None) as page:
            self.assertTrue(page.url.endswith("/connexion"))

    def test_connexion_http(self):
        corps = json.dumps({"nom": OPERATEUR, "mot_de_passe": "mot-de-passe"}).encode()
        requete = urllib.request.Request(self.url + "/api/connexion", corps,
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(requete) as reponse:
            cookie = reponse.headers["Set-Cookie"]
        self.assertIn("HttpOnly; SameSite=Strict", cookie)
        self.cookies["nouveau"] = cookie.split(";")[0]
        with self.lire("/api/session", "nouveau") as reponse:
            self.assertEqual(json.load(reponse), {"nom": OPERATEUR, "role": OPERATEUR})
        with self.lire("/api/flux", "nouveau") as flux:
            self.assertTrue(flux.readline())
            self.assertEqual(self.poster("{}", chemin="/api/deconnexion", role="nouveau"), 200)
            flux.read()  # le flux se termine : sinon ce test resterait bloqué ici
        self.assertEqual(self.poster("{}", chemin="/api/deconnexion", role="nouveau"), 401)
        self.assertEqual(self.poster('{"nom": "x", "mot_de_passe": "y"}', chemin="/api/connexion"), 401)

    def test_commande(self):
        self.assertEqual(self.poster('{"robot": "1", "action": "stop"}'), 200)
        self.assertEqual(self.poster('{"robot": "9", "action": "stop"}'), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": ["stop"]}'), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": "aller_a", "x": NaN, "y": 1}'), 400)
        self.assertEqual(self.poster("[]"), 400)
        self.assertEqual(self.poster('{"robot": "1", "action": "stop"}', "text/plain"), 415)

    def test_carte(self):
        with self.lire("/api/carte") as reponse:
            self.assertEqual(json.load(reponse), CARTE.limites() | {"cote_base": 0.5})
        with self.lire("/carte.png") as reponse:
            self.assertEqual(reponse.read(), CARTE.png)

    def test_base(self):
        self.assertEqual(self.poster('{"robot": "1", "x": 1, "y": -1}', chemin="/api/base"), 200)
        self.assertEqual(self.vu("1")["base"], (1, -1))
        self.assertEqual(self.poster('{"robot": "1", "x": 1}', chemin="/api/base"), 400)
        self.assertEqual(self.poster('{"robot": "1", "x": null, "y": null}', chemin="/api/base"), 200)
        self.assertIsNone(self.vu("1")["base"])

    def test_flux(self):
        with self.lire("/api/flux") as flux:
            message = json.loads(flux.readline().removeprefix(b"data: "))
        self.assertEqual([r["id"] for r in message["robots"]], ["1"])


if __name__ == "__main__":
    unittest.main()
