"""Un QBot simulé qui se déplace seul et envoie ses coordonnées au serveur.

    python qbot_simule.py [--id 201] [--serveur 127.0.0.1] [--port 5005]

Il suit, en aller-retour, le trajet enregistré pendant le SLAM. Dès qu'il reçoit
une commande de l'écran, il quitte ce trajet et obéit comme un vrai QBot.
Pour plusieurs robots immobiles qui attendent des commandes : simulateur.py.
"""

import argparse
import math
import time
from pathlib import Path

from carte import CarteInvalide, lire_carte
from simulateur import FREQ_POSE, RobotSimule

ECART_POINTS = 0.15  # m entre deux points du trajet
CARTE = Path(__file__).parent / "web" / "carte_salle.mat"


def points_du_trajet(poses):
    """Garde un point tous les ECART_POINTS : à l'arrêt, le SLAM en enregistre plusieurs."""
    points = [poses[0]]
    for point in poses:
        if math.dist(point, points[-1]) >= ECART_POINTS:
            points.append(point)
    return points


class QBotAutonome(RobotSimule):
    def __init__(self, id, trajet, serveur):
        super().__init__(id, (*trajet[0], 0.0), serveur)
        self.trajet = trajet + trajet[-2:0:-1]  # aller puis retour
        self.etape = 0

    def avancer(self, dt):
        if self.seq_recue == 0 and self.cible is None:  # aucune commande reçue
            self.etape = (self.etape + 1) % len(self.trajet)
            self.cible, self.etat = self.trajet[self.etape], "EN ROUTE"
        super().avancer(dt)


def main():
    options = argparse.ArgumentParser(description="QBot simulé autonome")
    options.add_argument("--id", type=int, default=201, choices=range(1, 1000), metavar="1-999",
                         help="numéro du QBot, unique")
    options.add_argument("--serveur", default="127.0.0.1", help="adresse du PC de supervision")
    options.add_argument("--port", type=int, default=5005, help="port UDP du serveur")
    options.add_argument("--carte", default=CARTE, help="fichier MATLAB de la carte SLAM")
    args = options.parse_args()

    try:
        trajet = points_du_trajet(lire_carte(args.carte).poses)
    except CarteInvalide as erreur:
        raise SystemExit(f"Carte illisible, {erreur}")
    robot = QBotAutonome(args.id, trajet, (args.serveur, args.port))
    print(f"QBot {args.id} simulé vers {args.serveur}:{args.port} (Ctrl+C pour arrêter)", flush=True)
    cycle = 0
    try:
        while True:
            robot.cycle(1 / FREQ_POSE)
            if cycle % FREQ_POSE == 0:  # une fois par seconde
                print(f"x = {robot.x:5.2f} m   y = {robot.y:5.2f} m   "
                      f"theta = {robot.theta:4.0f}°   {robot.etat}", flush=True)
            cycle += 1
            time.sleep(1 / FREQ_POSE)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
