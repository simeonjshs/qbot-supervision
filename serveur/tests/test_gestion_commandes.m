% Essai de liaison_simulink/gestion_commandes.m sans Simulink. Depuis le dossier serveur :
%   matlab -batch "run('tests/test_gestion_commandes.m')"
addpath(fullfile(fileparts(mfilename('fullpath')), '..', 'liaison_simulink'));
clear gestion_commandes
aller = [3602 7 1 2.9 2.4]';

[a, ~, ~, d, e, r, f] = gestion_commandes(zeros(5, 1), 1, 0);
assert(isequal([a d e r f], [0 0 0 0 0]), 'rien reçu : attendre');
[a, x, y, d, e, r, f] = gestion_commandes(aller, 1, 0);
assert(isequal([a x y d e r f], [1 2.9 2.4 1 1 7 0]), 'nouvelle commande');
for i = 1:3 % « fini » de la tâche précédente : à ignorer
    [~, ~, ~, d] = gestion_commandes(aller, 1, 0);
    assert(d == 1, 'fini pris en compte trop tôt');
end
[a, ~, ~, d, e, r, f] = gestion_commandes(aller, 1, 0);
assert(isequal([a d e r f], [0 0 0 7 7]), 'tâche terminée');
for i = 1:5 % même numéro répété : ne pas recommencer
    [a, ~, ~, d, ~, ~, f] = gestion_commandes(aller, 0, 0);
end
assert(isequal([a d f], [0 0 7]), 'commande exécutée deux fois');

gestion_commandes([3602 8 3 0 0]', 0, 0);
for i = 1:4
    [~, ~, ~, ~, ~, ~, f] = gestion_commandes([3602 8 3 0 0]', 1, 1);
end
assert(f == -8, 'échec signalé par un numéro négatif');

gestion_commandes([3602 9 2 0.4 0.3]', 0, 0);
for i = 1:6
    [a, ~, ~, d, e, r] = gestion_commandes([3602 10 5 0 0]', 1, 0);
end
assert(isequal([a d e r], [5 0 4 10]), 'arrêt d''urgence maintenu');
[~, ~, ~, d, ~, r] = gestion_commandes([1234 11 1 1 1]', 0, 0);
assert(isequal([d r], [0 10]), 'paquet étranger ignoré');
disp('gestion_commandes : OK');
