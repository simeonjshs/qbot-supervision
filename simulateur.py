"""QBots simulés, qui dialoguent avec le serveur en UDP comme de vrais robots.

    python simulateur.py [--robots 2] [--premier-id 101] [--serveur 127.0.0.1] [--port 5005]
"""

import argparse
import math
import socket
import time

from protocole import Pose, decoder_commande, encoder_pose

FREQ_POSE = 20  # Hz
VITESSE = 0.30  # m/s
ROTATION = 120.0  # °/s
DUREE_CHARGEMENT = 3.0  # s
# Points libres de web/carte_salle.mat
DEPARTS = [(1.00, 2.00, 0), (1.50, -1.00, 90), (0.40, -2.00, 0), (1.00, 3.50, -90),
           (2.40, -2.40, 180), (0.00, 0.80, -90), (1.60, 0.40, 0), (1.50, 3.00, 90)]


class RobotSimule:
    def __init__(self, id, depart, serveur):
        self.id, self.serveur = id, serveur
        self.x, self.y, self.theta = depart
        self.etat, self.vitesse, self.cible = "ATTENTE", 0.0, None
        self.seq_recue = self.seq_finie = 0
        self.reste_chargement = 0.0
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.setblocking(False)
        self.udp.bind(("", 0))

    def cycle(self, dt):
        self.recevoir()
        self.avancer(dt)
        pose = Pose(self.id, self.x, self.y, self.theta, self.vitesse, 78, self.etat,
                    self.seq_recue, self.seq_finie)
        try:
            self.udp.sendto(encoder_pose(pose), self.serveur)
        except OSError:
            pass  # serveur absent : on réessaie au prochain cycle

    def recevoir(self):
        while True:
            try:
                seq, action, x, y = decoder_commande(self.udp.recvfrom(4096)[0])
            except BlockingIOError:
                return
            except ConnectionResetError:
                continue  # serveur arrêté (signalé ainsi par Windows)
            # Le serveur répète une commande jusqu'à voir son numéro dans la pose.
            if seq != self.seq_recue:
                self.seq_recue = seq
                self.executer(action, x, y)

    def executer(self, action, x, y):
        self.cible, self.vitesse = None, 0.0
        if action in ("aller_a", "rentrer"):
            self.etat = "EN ROUTE" if action == "aller_a" else "RETOUR BASE"
            self.cible = (x, y)
        elif action in ("prendre", "deposer"):
            self.etat, self.reste_chargement = "CHARGEMENT", DUREE_CHARGEMENT
        else:
            self.etat = "ARRÊT" if action == "stop" else "ATTENTE"

    def avancer(self, dt):
        if self.cible:
            self.deplacer(dt)
        elif self.etat == "CHARGEMENT":
            self.reste_chargement -= dt
            if self.reste_chargement <= 0:
                self.terminer()

    def terminer(self):
        self.etat, self.cible, self.vitesse = "ATTENTE", None, 0.0
        self.seq_finie = self.seq_recue

    def deplacer(self, dt):
        """Pivote vers la cible, puis avance en ligne droite (sans évitement)."""
        dx, dy = self.cible[0] - self.x, self.cible[1] - self.y
        distance = math.hypot(dx, dy)
        if distance <= VITESSE * dt:
            self.x, self.y = self.cible
            self.terminer()
            return
        ecart = (math.degrees(math.atan2(dy, dx)) - self.theta + 180) % 360 - 180
        pas = max(-ROTATION * dt, min(ROTATION * dt, ecart))
        self.theta = (self.theta + pas + 180) % 360 - 180
        self.vitesse = VITESSE if pas == ecart else 0.0
        self.x += dx / distance * self.vitesse * dt
        self.y += dy / distance * self.vitesse * dt


def main():
    options = argparse.ArgumentParser(description="QBots simulés")
    options.add_argument("--robots", type=int, default=2)
    options.add_argument("--premier-id", type=int, default=101,
                         help="à partir de 101 pour ne pas gêner les vrais QBots")
    options.add_argument("--serveur", default="127.0.0.1")
    options.add_argument("--port", type=int, default=5005)
    args = options.parse_args()

    robots = [RobotSimule(args.premier_id + i, DEPARTS[i % len(DEPARTS)], (args.serveur, args.port))
              for i in range(args.robots)]
    print(f"{len(robots)} robot(s) simulé(s) vers {args.serveur}:{args.port}", flush=True)
    try:
        while True:
            for robot in robots:
                robot.cycle(1 / FREQ_POSE)
            time.sleep(1 / FREQ_POSE)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
