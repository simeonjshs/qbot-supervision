function [action, x_cible, y_cible, deplacement, etat, seq_recue, seq_finie] = ...
    gestion_commandes(recu, fini, echec)
%#codegen
% Gère les commandes du serveur de supervision, à chaque pas du modèle.
%
% recu        : dernier paquet COMMANDE (5 double), zéros si rien n'a été reçu
% fini        : 1 quand la tâche demandée est terminée
% echec       : 1 (avec fini) si la tâche a échoué
% action      : 0 attendre, 1 aller_a, 2 rentrer, 3 prendre, 4 deposer, 5 stop
% deplacement : 1 si le robot est autorisé à rouler ; sinon, couper les moteurs
% etat        : 0 ATTENTE, 1 EN ROUTE, 2 RETOUR BASE, 3 CHARGEMENT, 4 ARRÊT
%
% Codes et ordre des champs : identiques à ceux de protocole.py.

CODE_COMMANDE = 3602;
PAS_IGNORES = 3; % laisse au régulateur le temps de voir la nouvelle cible

persistent p_action p_x p_y p_recue p_finie p_age
if isempty(p_action)
    p_action = 0; p_x = 0; p_y = 0; p_recue = 0; p_finie = 0; p_age = 0;
end

% Le serveur répète une commande jusqu'à recevoir son numéro : ne la prendre
% en compte qu'une fois.
if recu(1) == CODE_COMMANDE && recu(2) > 0 && recu(2) ~= p_recue
    p_recue = recu(2);
    p_action = recu(3);
    p_x = recu(4);
    p_y = recu(5);
    p_age = 0;
elseif p_age < PAS_IGNORES
    p_age = p_age + 1;
elseif fini ~= 0 && p_action >= 1 && p_action <= 4
    if echec ~= 0
        p_finie = -p_recue;
    else
        p_finie = p_recue;
    end
    p_action = 0;
end

action = p_action;
x_cible = p_x;
y_cible = p_y;
deplacement = double(p_action == 1 || p_action == 2);
seq_recue = p_recue;
seq_finie = p_finie;

switch p_action
    case 0
        etat = 0;
    case 1
        etat = 1;
    case 2
        etat = 2;
    case {3, 4}
        etat = 3;
    otherwise % stop, ou code inconnu : rester à l'arrêt
        etat = 4;
end
end
