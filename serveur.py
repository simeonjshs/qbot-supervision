"""Serveur de supervision des QBots.

    python serveur.py [--port 8000] [--port-udp 5005] [--base supervision.db]
                      [--carte web/carte_salle.mat]

GET  /               page de supervision
GET  /connexion      page de connexion
POST /api/connexion  {"nom": "...", "mot_de_passe": "..."}
POST /api/deconnexion {}

Le reste demande une session ouverte ; /api/base et /api/oublier sont réservés
à l'administrateur.

GET  /api/session    nom et rôle de l'utilisateur connecté
GET  /api/carte      limites de la carte SLAM et côté d'une zone base (m)
GET  /carte.png      image de la carte SLAM
GET  /api/flux       état des robots à 10 Hz (Server-Sent Events)
POST /api/commande   {"robot": "1", "action": "aller_a", "x": 1, "y": 2}
POST /api/base       {"robot": "1", "x": 0.4, "y": 0.3}, ou x et y à null pour la supprimer
POST /api/oublier    {"robot": "1"} supprime un robot hors ligne
"""

import argparse
import json
import os
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from base import Base
from carte import CarteInvalide, lire_carte
from comptes import ADMINISTRATEUR, OPERATEUR, CompteInvalide, Comptes, TropDEssais
from flotte import COTE_BASE, CommandeInvalide, Flotte

FREQ_FLUX = 10  # Hz
TAILLE_MAX_COMMANDE = 4096
WEB = Path(__file__).parent / "web"
DUREE_COOKIE = 30 * 24 * 3600  # s ; la vraie limite est celle de la session, côté serveur
FICHIERS_PUBLICS = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/connexion.js": ("connexion.js", "text/javascript; charset=utf-8"),
}
TOUS = {ADMINISTRATEUR, OPERATEUR}
ACTIONS_POST = {  # rôles autorisés
    "/api/connexion": None,
    "/api/deconnexion": TOUS,
    "/api/commande": TOUS,
    "/api/base": {ADMINISTRATEUR},
    "/api/oublier": {ADMINISTRATEUR},
}


class Requete(BaseHTTPRequestHandler):
    def do_GET(self):
        chemin = self.path.split("?")[0]
        session = self._session()
        if chemin in FICHIERS_PUBLICS:
            self._fichier(*FICHIERS_PUBLICS[chemin])
        elif chemin == "/connexion":
            if session:
                self._rediriger("/")
            else:
                self._fichier("connexion.html", "text/html; charset=utf-8")
        elif chemin == "/":
            if session:
                self._fichier("index.html", "text/html; charset=utf-8")
            else:
                self._rediriger("/connexion")
        elif not session:
            self._json(401, {"erreur": "Connexion nécessaire."})
        elif chemin == "/api/session":
            self._json(200, {"nom": session[0], "role": session[1]})
        elif chemin == "/api/flux":
            self._flux()
        elif chemin == "/api/carte":
            self._json(200, self.server.flotte.carte.limites() | {"cote_base": COTE_BASE})
        elif chemin == "/carte.png":
            self._repondre(200, self.server.flotte.carte.png, "image/png")
        else:
            self._json(404, {"erreur": "introuvable"})

    def do_POST(self):
        if self.path not in ACTIONS_POST:
            return self._json(404, {"erreur": "introuvable"})
        # Exiger du JSON empêche un autre site ouvert dans le navigateur
        # d'envoyer une commande aux robots avec un simple formulaire.
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"erreur": "JSON attendu"})
        try:
            taille = int(self.headers.get("Content-Length", 0))
            if not 0 < taille <= TAILLE_MAX_COMMANDE:
                raise ValueError
            corps = json.loads(self.rfile.read(taille))
            if not isinstance(corps, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"erreur": "requête invalide"})

        if self.path == "/api/connexion":
            return self._connecter(corps)
        session = self._session()
        if not session:
            return self._json(401, {"erreur": "Connexion nécessaire."})
        if session[1] not in ACTIONS_POST[self.path]:
            return self._json(403, {"erreur": "Réservé à l'administrateur."})

        flotte = self.server.flotte
        try:
            if self.path == "/api/deconnexion":
                self.server.comptes.deconnecter(self._jeton())
                self._json(200, {}, {"Set-Cookie": self._cookie("", 0)})
            elif self.path == "/api/oublier":
                flotte.oublier(corps.get("robot"))
                self._json(200, {})
            elif self.path == "/api/base":
                flotte.definir_base(corps.get("robot"), corps.get("x"), corps.get("y"))
                self._json(200, {})
            else:
                seq = flotte.commander(
                    corps.get("robot"), corps.get("action"), corps.get("x"), corps.get("y"))
                self._json(200, {"seq": seq})
        except CommandeInvalide as erreur:
            self._json(400, {"erreur": str(erreur)})

    def _connecter(self, corps):
        try:
            jeton = self.server.comptes.connecter(
                corps.get("nom"), corps.get("mot_de_passe"), self.client_address[0])
        except TropDEssais as erreur:
            self._json(429, {"erreur": str(erreur)})
        except CompteInvalide as erreur:
            self._json(401, {"erreur": str(erreur)})
        else:
            self._json(200, {}, {"Set-Cookie": self._cookie(jeton, DUREE_COOKIE)})

    def _jeton(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("session")
        except CookieError:
            return None
        return cookie.value if cookie else None

    def _session(self):
        return self.server.comptes.session(self._jeton())

    @staticmethod
    def _cookie(jeton, duree):
        # HttpOnly : illisible par JavaScript. SameSite : jamais envoyé depuis un autre site.
        return f"session={jeton}; Path=/; Max-Age={duree}; HttpOnly; SameSite=Strict"

    def _flux(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            # Revérifiée chaque seconde : le flux s'arrête si la session est fermée.
            while self._session():
                for _ in range(FREQ_FLUX):
                    message = {"frequence": FREQ_FLUX, "robots": self.server.flotte.etat()}
                    donnees = json.dumps(message, ensure_ascii=False)
                    self.wfile.write(f"data: {donnees}\n\n".encode())
                    time.sleep(1 / FREQ_FLUX)
        except ConnectionError:
            pass  # page fermée

    def _fichier(self, nom, type_mime):
        self._repondre(200, (WEB / nom).read_bytes(), type_mime)

    def _rediriger(self, chemin):
        self._repondre(303, b"", "text/plain", {"Location": chemin})

    def _json(self, code, contenu, entetes=None):
        self._repondre(code, json.dumps(contenu, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8", entetes)

    def _repondre(self, code, corps, type_mime, entetes=None):
        self.send_response(code)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-cache")
        for nom, valeur in (entetes or {}).items():
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(corps)


class ServeurWeb(ThreadingHTTPServer):
    # Sous Windows, cette option laisserait deux serveurs partager le même port :
    # un ancien serveur oublié continuerait à répondre à la place du nouveau.
    allow_reuse_address = os.name != "nt"


def creer_serveur(hote, port, flotte, comptes):
    serveur = ServeurWeb((hote, port), Requete)
    serveur.flotte = flotte
    serveur.comptes = comptes
    return serveur


def main():
    options = argparse.ArgumentParser(description="Supervision des QBots")
    options.add_argument("--hote", default="127.0.0.1", help="adresse de la page web")
    options.add_argument("--port", type=int, default=8000, help="port de la page web")
    options.add_argument("--hote-udp", default="0.0.0.0", help="interface d'écoute des robots")
    options.add_argument("--port-udp", type=int, default=5005, help="port d'écoute des robots")
    options.add_argument("--base", default=Path(__file__).parent / "supervision.db",
                         help="fichier de la base SQLite")
    options.add_argument("--carte", default=WEB / "carte_salle.mat",
                         help="fichier MATLAB de la carte SLAM")
    args = options.parse_args()

    try:
        carte = lire_carte(args.carte)
    except CarteInvalide as erreur:
        raise SystemExit(f"Carte illisible, {erreur}")
    try:
        flotte = Flotte(Base(args.base), carte, args.hote_udp, args.port_udp)
        comptes = Comptes(args.base)
        serveur = creer_serveur(args.hote, args.port, flotte, comptes)
    except OSError as erreur:
        raise SystemExit(f"Démarrage impossible, port {args.port} ou {args.port_udp} "
                         f"déjà utilisé ? ({erreur})")
    print(f"Supervision : http://{args.hote}:{args.port}", flush=True)
    print(f"Robots attendus en UDP sur le port {flotte.port}", flush=True)
    if not comptes.lister():
        print("Aucun compte. En créer un dans un autre terminal :\n"
              "    python comptes.py ajouter NOM --role administrateur", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        flotte.fermer()
        comptes.fermer()


if __name__ == "__main__":
    main()
