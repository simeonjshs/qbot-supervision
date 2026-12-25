function creer_modele(id, serveur, port, port_local)
% Crée le modèle qbot_liaison.slx dans le dossier courant.
%
%   creer_modele(3, '192.168.2.10')   QBot 3, serveur en 192.168.2.10:5005
%
% Il contient le bloc « Liaison supervision », à copier dans le modèle du QBot,
% relié à un robot fictif pour l'essayer. La liaison utilise le Stream Client de
% QUARC s'il est installé, sinon les blocs UDP de Simulink (essai sur PC).
%
% port       : port UDP du serveur (5005 par défaut)
% port_local : port d'écoute des blocs UDP de Simulink, sans effet avec QUARC

arguments
    id (1,1) double {mustBeInteger, mustBeInRange(id, 1, 999)}
    serveur (1,:) char = '127.0.0.1'
    port (1,1) double {mustBeInteger, mustBeInRange(port, 1, 65535)} = 5005
    port_local (1,1) double {mustBeInteger, mustBeInRange(port_local, 1, 65535)} = 5105
end

nom = 'qbot_liaison';
if bdIsLoaded(nom)
    error('Fermer d''abord le modèle %s.', nom);
end
if isfile([nom '.slx'])
    error('%s.slx existe déjà : le renommer ou le supprimer d''abord.', nom);
end
quarc = ~isempty(which('quarc_library'));

new_system(nom);
fermer = onCleanup(@() close_system(nom, 0));
set_param(nom, 'SolverType', 'Fixed-step', 'Solver', 'FixedStepDiscrete', ...
    'FixedStep', '1/30', 'StopTime', 'inf', 'EnablePacing', 'on');

liaison = [nom '/Liaison supervision'];
essai = [nom '/Robot d''essai'];
creer_liaison(liaison, id, serveur, port, port_local, quarc);
set_param(liaison, 'Position', [120 60 320 300]);
ajouter_fonction(essai, 'robot_essai.m');
set_param(essai, 'Position', [440 60 600 300]);

for i = 1:4
    add_line(nom, sprintf('Liaison supervision/%d', i), sprintf('Robot d''essai/%d', i), ...
        'autorouting', 'on');
end
for i = 1:7
    add_line(nom, sprintf('Robot d''essai/%d', i), sprintf('Liaison supervision/%d', i), ...
        'autorouting', 'on');
end

save_system(nom, fullfile(pwd, [nom '.slx']));
transport = 'blocs UDP de Simulink';
if quarc
    transport = 'Stream Client de QUARC';
end
fprintf('%s.slx créé : QBot %d vers %s:%d (%s)\n', nom, id, serveur, port, transport);
end

function creer_liaison(sys, id, serveur, port, port_local, quarc)
add_block('built-in/Subsystem', sys);
entrees = {'x (m)', 'y (m)', 'theta (deg)', 'vitesse (m per s)', 'batterie (%)', 'fini', 'echec'};
sorties = {'action', 'x_cible', 'y_cible', 'deplacement'};
for i = 1:numel(entrees)
    add_block('simulink/Sources/In1', [sys '/' entrees{i}], ...
        'Position', [30 40*i 60 40*i+14]);
end

ajouter_fonction([sys '/Gestion commandes'], 'gestion_commandes.m');
set_param([sys '/Gestion commandes'], 'Position', [420 330 580 530]);
for i = 1:numel(sorties)
    add_block('simulink/Sinks/Out1', [sys '/' sorties{i}], ...
        'Position', [680 320+30*i 710 334+30*i]);
    add_line(sys, sprintf('Gestion commandes/%d', i), [sorties{i} '/1']);
end

% Paquet POSE : 11 double, dans l'ordre de protocole.py. 0 = répondre au port
% d'où vient le paquet, ce que permet le Stream Client.
port_reponse = port_local;
if quarc
    port_reponse = 0;
end
constante(sys, 'code POSE', 3601, 20);
constante(sys, 'id du robot', id, 60);
constante(sys, 'port de reponse', port_reponse, 300);
add_block('simulink/Signal Routing/Mux', [sys '/Paquet POSE'], ...
    'Inputs', '11', 'Position', [760 30 765 310]);
sources = [{'code POSE/1', 'id du robot/1'}, strcat(entrees(1:5), '/1'), ...
    {'Gestion commandes/5', 'Gestion commandes/6', 'Gestion commandes/7', 'port de reponse/1'}];
for i = 1:numel(sources)
    add_line(sys, sources{i}, sprintf('Paquet POSE/%d', i), 'autorouting', 'on');
end

% Retards d'un pas : évitent toute boucle algébrique.
retard(sys, 'Commande recue', 'zeros(5,1)', [300 340 335 370]);
add_line(sys, 'Commande recue/1', 'Gestion commandes/1');
for i = 1:2
    signal = entrees{5 + i};
    add_block('simulink/Signal Attributes/Data Type Conversion', [sys '/' signal ' double'], ...
        'OutDataTypeStr', 'double', 'Position', [200 350+60*i 240 380+60*i]);
    retard(sys, [signal ' retarde'], '0', [300 350+60*i 335 380+60*i]);
    add_line(sys, [signal '/1'], [signal ' double/1'], 'autorouting', 'on');
    add_line(sys, [signal ' double/1'], [signal ' retarde/1']);
    add_line(sys, [signal ' retarde/1'], sprintf('Gestion commandes/%d', 1 + i));
end

if quarc
    % Entrées : snd, en. Sorties : state, err, sent, rcv, new.
    client = 'Stream Client';
    add_block('quarc_library/Communications/Basic/Stream Client', [sys '/' client], ...
        'Position', [860 120 980 260], ...
        'uri', sprintf('udp://%s:%d', serveur, port), ...
        'byte_order', 'little endian (Intel - LSB first)', ...
        'optimization', 'Minimum latency', ...
        'send_options', 'Send most recent data', ...
        'receive_options', 'Receive most recent data', ...
        'default_value', 'zeros(5,1)');
    constante(sys, 'envoi actif', 1, 340);
    add_line(sys, 'Paquet POSE/1', [client '/1'], 'autorouting', 'on');
    add_line(sys, 'envoi actif/1', [client '/2'], 'autorouting', 'on');
    add_line(sys, [client '/4'], 'Commande recue/1', 'autorouting', 'on');
    inutilisees = {[client '/1'], [client '/2'], [client '/3'], [client '/5']};
else
    load_system('dspnetwork');
    add_block('dspnetwork/UDP Send', [sys '/Envoi UDP'], 'Position', [860 140 960 190], ...
        'remoteURL', ['''' serveur ''''], 'remotePort', num2str(port));
    add_block('dspnetwork/UDP Receive', [sys '/Reception UDP'], 'Position', [120 330 220 390], ...
        'localPort', num2str(port_local), 'dims', '5', 'signalDatatype', 'double', ...
        'isVarSize', 'off', 'sampletime', '1/30');
    add_line(sys, 'Paquet POSE/1', 'Envoi UDP/1', 'autorouting', 'on');
    add_line(sys, 'Reception UDP/1', 'Commande recue/1', 'autorouting', 'on');
    inutilisees = {'Reception UDP/2'};
end
for i = 1:numel(inutilisees)
    fin = sprintf('non utilise %d', i);
    add_block('simulink/Sinks/Terminator', [sys '/' fin], ...
        'Position', [1040 100+40*i 1060 120+40*i]);
    add_line(sys, inutilisees{i}, [fin '/1'], 'autorouting', 'on');
end
end

function ajouter_fonction(bloc, fichier)
add_block('simulink/User-Defined Functions/MATLAB Function', bloc);
config = get_param(bloc, 'MATLABFunctionConfiguration');
config.FunctionScript = fileread(fullfile(fileparts(mfilename('fullpath')), fichier));
end

function constante(sys, nom, valeur, y)
add_block('simulink/Sources/Constant', [sys '/' nom], 'Value', num2str(valeur), ...
    'Position', [620 y 670 y+20]);
end

function retard(sys, nom, initiale, position)
add_block('simulink/Discrete/Unit Delay', [sys '/' nom], ...
    'InitialCondition', initiale, 'SampleTime', '-1', 'Position', position);
end
