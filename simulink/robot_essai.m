function [x, y, theta, vitesse, batterie, fini, echec] = ...
    robot_essai(action, x_cible, y_cible, deplacement)
%#codegen
% Robot fictif pour essayer la liaison. À remplacer par la localisation et le
% régulateur du vrai QBot.

DT = 1/30;        % s, pas du modèle
VITESSE = 0.30;   % m/s
ROTATION = 120;   % °/s
CHARGEMENT = 3;   % s

persistent px py pth duree
if isempty(px)
    px = 1.0; py = 1.0; pth = 0; duree = 0;
end

vitesse = 0;
fini = 0;
if deplacement ~= 0
    dx = x_cible - px;
    dy = y_cible - py;
    distance = hypot(dx, dy);
    if distance <= VITESSE * DT
        px = x_cible;
        py = y_cible;
        fini = 1;
    else
        ecart = mod(atan2d(dy, dx) - pth + 180, 360) - 180;
        pas = max(-ROTATION * DT, min(ROTATION * DT, ecart));
        pth = mod(pth + pas + 180, 360) - 180;
        if pas == ecart
            vitesse = VITESSE;
            px = px + dx / distance * VITESSE * DT;
            py = py + dy / distance * VITESSE * DT;
        end
    end
end

if action == 3 || action == 4
    duree = duree + DT;
    fini = double(duree >= CHARGEMENT);
else
    duree = 0;
end

x = px;
y = py;
theta = pth;
batterie = 78;
echec = 0;
end
