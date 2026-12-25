"""Carte SLAM de la salle, lue dans un fichier MATLAB (.mat, version 7 ou antérieure).

Variables attendues, telles qu'utilisées avec buildMap(scans, poses, resolution, maxRange) :

    occ          probabilité d'occupation de chaque case, ligne 1 en haut (y max)
    resolution   cases par mètre
    poses        positions du robot pendant le SLAM (x, y, theta)
    maxRange     portée du lidar (m)

L'objet `map` (occupancyMap) du fichier n'est lisible que par MATLAB : il est ignoré.
"""

import math
import struct
import zlib

SEUIL_MUR = 0.9  # probabilité à partir de laquelle une case est un mur
TAILLE_MIN_MUR = 10  # cases contiguës ; en dessous, c'est un écho isolé du lidar
MARGE = 0.3  # m affichés autour des murs

# Couleur selon la probabilité d'occupation : libre, inconnu, obstacle.
COULEURS = [(0.0, (251, 251, 249)), (0.5, (208, 212, 204)), (1.0, (22, 24, 27))]

_TYPES = {1: "b", 2: "B", 3: "h", 4: "H", 5: "i", 6: "I", 7: "f", 9: "d", 12: "q", 13: "Q"}
_MATRICE, _COMPRESSE = 14, 15


class CarteInvalide(ValueError):
    """Fichier de carte absent, illisible ou incomplet."""


class Carte:
    def __init__(self, occ, resolution, poses, portee):
        """occ : lignes de probabilités, de haut en bas ; poses : liste de (x, y)."""
        self.poses = poses
        lignes, colonnes = len(occ), len(occ[0])
        # buildMap place le coin bas gauche à la portée du lidar des poses extrêmes.
        x0 = min(x for x, _ in poses) - portee
        y0 = min(y for _, y in poses) - portee

        # Cadrer sur les murs : au-delà, il n'y a que des rayons perdus du lidar.
        cases = _murs(occ)
        for x, y in poses:
            cases.append((lignes - 1 - math.floor((y - y0) * resolution),
                          math.floor((x - x0) * resolution)))
        marge = round(MARGE * resolution)
        haut = max(0, min(l for l, _ in cases) - marge)
        bas = min(lignes, max(l for l, _ in cases) + 1 + marge)
        gauche = max(0, min(c for _, c in cases) - marge)
        droite = min(colonnes, max(c for _, c in cases) + 1 + marge)
        if haut >= bas or gauche >= droite:
            raise CarteInvalide("les poses sont en dehors de la carte")

        self.x_min, self.x_max = x0 + gauche / resolution, x0 + droite / resolution
        self.y_min, self.y_max = y0 + (lignes - bas) / resolution, y0 + (lignes - haut) / resolution
        self.png = _png([ligne[gauche:droite] for ligne in occ[haut:bas]])

    def contient(self, x, y):
        return self.x_min <= x <= self.x_max and self.y_min <= y <= self.y_max

    def limites(self):
        return {"x_min": self.x_min, "x_max": self.x_max, "y_min": self.y_min, "y_max": self.y_max}


def lire_carte(chemin):
    try:
        with open(chemin, "rb") as fichier:
            variables = _lire_mat(fichier.read())
        occ, poses = variables["occ"], variables["poses"]
        resolution, portee = variables["resolution"][0][0], variables["maxRange"][0][0]
        if not occ[0] or len(poses[0]) < 2 or resolution <= 0:
            raise CarteInvalide("dimensions incorrectes")
        return Carte(occ, resolution, [(p[0], p[1]) for p in poses], portee)
    except CarteInvalide as erreur:
        raise CarteInvalide(f"{chemin} : {erreur}") from erreur
    except KeyError as erreur:
        raise CarteInvalide(f"{chemin} : variable {erreur} absente") from erreur
    except (OSError, ValueError, IndexError, struct.error, zlib.error) as erreur:
        raise CarteInvalide(f"{chemin} : lecture impossible ({erreur})") from erreur


def _murs(occ):
    """Cases (ligne, colonne) des groupes de cases occupées assez grands."""
    restantes = {(l, c) for l, ligne in enumerate(occ)
                 for c, p in enumerate(ligne) if p >= SEUIL_MUR}
    murs = []
    while restantes:
        groupe = [restantes.pop()]
        for l, c in groupe:  # la liste s'allonge pendant le parcours
            for voisine in [(l + i, c + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]:
                if voisine in restantes:
                    restantes.remove(voisine)
                    groupe.append(voisine)
        if len(groupe) >= TAILLE_MIN_MUR:
            murs += groupe
    return murs


# --- Format MAT 5 : suite d'éléments (type, taille, données) -------------------

def _lire_mat(octets):
    """Renvoie {nom: lignes} pour les matrices réelles à deux dimensions."""
    if octets[126:128] != b"IM" or octets[124:126] != b"\x00\x01":
        raise CarteInvalide("format non reconnu, enregistrer avec save(..., '-v7')")
    variables = {}
    for type_, donnees in _elements(octets[128:]):
        if type_ == _COMPRESSE:
            type_, donnees = next(_elements(zlib.decompress(donnees)))
        if type_ == _MATRICE:
            nom, lignes = _matrice(donnees)
            if lignes is not None:
                variables[nom] = lignes
    return variables


def _elements(octets):
    i = 0
    while i + 8 <= len(octets):
        type_, taille = struct.unpack_from("<II", octets, i)
        if type_ >> 16:  # petit élément : 4 octets de données au plus, dans l'en-tête
            type_, taille = type_ & 0xFFFF, type_ >> 16
            yield type_, octets[i + 4:i + 4 + taille]
            i += 8
        else:
            yield type_, octets[i + 8:i + 8 + taille]
            i += 8 + taille
            if type_ != _COMPRESSE:
                i += -taille % 8


def _matrice(octets):
    elements = _elements(octets)
    drapeaux = struct.unpack("<II", next(elements)[1])[0]
    classe, complexe = drapeaux & 0xFF, drapeaux & 0x800
    if not 6 <= classe <= 15 or complexe:
        return None, None
    dimensions = next(elements)[1]
    if len(dimensions) != 8:
        return None, None
    m, n = struct.unpack("<ii", dimensions)
    nom = next(elements)[1].decode()
    type_, donnees = next(elements)
    valeurs = struct.unpack(f"<{m * n}{_TYPES[type_]}", donnees)
    return nom, [valeurs[ligne::m] for ligne in range(m)]  # MATLAB range par colonnes


# --- Image ---------------------------------------------------------------------

def _couleur(p):
    for (p0, c0), (p1, c1) in zip(COULEURS, COULEURS[1:]):
        if p <= p1:
            t = max(0.0, (p - p0) / (p1 - p0))
            return bytes(round(a + (b - a) * t) for a, b in zip(c0, c1))
    return bytes(COULEURS[-1][1])


def _png(occ):
    def bloc(nom, donnees):
        return (struct.pack(">I", len(donnees)) + nom + donnees
                + struct.pack(">I", zlib.crc32(nom + donnees)))

    pixels = b"".join(b"\0" + b"".join(map(_couleur, ligne)) for ligne in occ)
    return (b"\x89PNG\r\n\x1a\n"
            + bloc(b"IHDR", struct.pack(">IIBBBBB", len(occ[0]), len(occ), 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(pixels)) + bloc(b"IEND", b""))
