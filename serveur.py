"""Serveur de supervision des QBots.

    python serveur.py [--port 8000] [--port-udp 5005] [--base supervision.db]

GET  /               page de supervision
GET  /api/flux       état des robots à 10 Hz (Server-Sent Events)
POST /api/commande   {"robot": "1", "action": "aller_a", "x": 2.9, "y": 2.4}
POST /api/oublier    {"robot": "1"} supprime un robot hors ligne
"""

import argparse
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from base import Base
from flotte import CommandeInvalide, Flotte

FREQ_FLUX = 10  # Hz
TAILLE_MAX_COMMANDE = 4096
WEB = Path(__file__).parent / "web"
FICHIERS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class Requete(BaseHTTPRequestHandler):
    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin == "/api/flux":
            self._flux()
        elif chemin in FICHIERS:
            nom, type_mime = FICHIERS[chemin]
            self._repondre(200, (WEB / nom).read_bytes(), type_mime)
        else:
            self._json(404, {"erreur": "introuvable"})

    def do_POST(self):
        if self.path not in ("/api/commande", "/api/oublier"):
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
        flotte = self.server.flotte
        try:
            if self.path == "/api/oublier":
                flotte.oublier(corps.get("robot"))
                self._json(200, {})
            else:
                seq = flotte.commander(
                    corps.get("robot"), corps.get("action"), corps.get("x"), corps.get("y"))
                self._json(200, {"seq": seq})
        except CommandeInvalide as erreur:
            self._json(400, {"erreur": str(erreur)})

    def _flux(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while True:
                message = {"frequence": FREQ_FLUX, "robots": self.server.flotte.etat()}
                donnees = json.dumps(message, ensure_ascii=False)
                self.wfile.write(f"data: {donnees}\n\n".encode())
                time.sleep(1 / FREQ_FLUX)
        except ConnectionError:
            pass  # page fermée

    def _json(self, code, contenu):
        self._repondre(code, json.dumps(contenu, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8")

    def _repondre(self, code, corps, type_mime):
        self.send_response(code)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(corps)


class ServeurWeb(ThreadingHTTPServer):
    # Sous Windows, cette option laisserait deux serveurs partager le même port :
    # un ancien serveur oublié continuerait à répondre à la place du nouveau.
    allow_reuse_address = os.name != "nt"


def creer_serveur(hote, port, flotte):
    serveur = ServeurWeb((hote, port), Requete)
    serveur.flotte = flotte
    return serveur


def main():
    options = argparse.ArgumentParser(description="Supervision des QBots")
    options.add_argument("--hote", default="127.0.0.1", help="adresse de la page web")
    options.add_argument("--port", type=int, default=8000, help="port de la page web")
    options.add_argument("--hote-udp", default="0.0.0.0", help="interface d'écoute des robots")
    options.add_argument("--port-udp", type=int, default=5005, help="port d'écoute des robots")
    options.add_argument("--base", default=Path(__file__).parent / "supervision.db",
                         help="fichier de la base SQLite")
    args = options.parse_args()

    try:
        flotte = Flotte(Base(args.base), args.hote_udp, args.port_udp)
        serveur = creer_serveur(args.hote, args.port, flotte)
    except OSError as erreur:
        raise SystemExit(f"Démarrage impossible, port {args.port} ou {args.port_udp} "
                         f"déjà utilisé ? ({erreur})")
    print(f"Supervision : http://{args.hote}:{args.port}", flush=True)
    print(f"Robots attendus en UDP sur le port {flotte.port}", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        flotte.fermer()


if __name__ == "__main__":
    main()
