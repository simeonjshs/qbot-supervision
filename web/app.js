'use strict';

const DELAI_FLUX = 2000; // ms sans message avant de signaler la perte du serveur
const COULEURS = ['#2F6FEB', '#E8792B', '#7B3FB5', '#0F8A8A', '#C2307A', '#6B7A12', '#8A4B2A', '#4A5568'];

const $ = (id) => document.getElementById(id);
const couleur = (r) => COULEURS[(r.numero - 1) % COULEURS.length];
const court = (r) => `R${r.id}`;
const largeur = () => carte.x_max - carte.x_min;
const hauteur = () => carte.y_max - carte.y_min;
const pct = (x, y) => [(x - carte.x_min) / largeur() * 100, (carte.y_max - y) / hauteur() * 100];
const nombre = (valeur, decimales) => (valeur === null ? '—' : valeur.toFixed(decimales));

let selection = null; // id du robot piloté
let robots = [];
let carte = null; // limites de la carte SLAM (m), null tant qu'elle n'est pas chargée
let connecte = false;
let minuterie;
let optionsAffichees = '';
let erreurLocale = '';
let erreurBase = '';
let administrateur = false; // le serveur vérifie aussi le rôle à chaque demande
let placement = false; // vrai tant que l'on choisit la zone base sur la carte
const vues = new Map(); // id → éléments du robot sur la carte et dans la légende

const robotChoisi = () => robots.find((r) => r.id === selection);

function placer(element, [gauche, haut]) {
  element.style.left = `${gauche}%`;
  element.style.top = `${haut}%`;
}

function vue(id) {
  if (!vues.has(id)) {
    const modele = $('modeleRobot').content.cloneNode(true);
    const bouton = modele.querySelector('.robot');
    const etiquette = modele.querySelector('.etiquette');
    const base = modele.querySelector('.base');
    bouton.addEventListener('click', () => selectionner(id));
    $('arene').insertBefore(base, $('trajet')); // sous les robots
    $('arene').insertBefore(modele, $('attente'));

    const legende = document.createElement('span');
    legende.className = 'legende-robot';
    $('legende').insertBefore(legende, $('legende').lastElementChild);
    vues.set(id, { bouton, etiquette, legende, base });
  }
  return vues.get(id);
}

function afficherCarte() {
  for (const [id, elements] of vues) {
    if (!robots.some((r) => r.id === id)) {
      Object.values(elements).forEach((element) => element.remove());
      vues.delete(id);
    }
  }
  for (const r of robots) {
    const { bouton, etiquette, legende, base } = vue(r.id);
    const enLigne = connecte && r.en_ligne;
    legende.style.setProperty('--couleur', couleur(r));
    legende.textContent = `${r.nom} · ${enLigne ? 'en ligne' : 'hors ligne'}`;
    base.hidden = !carte || !r.base;
    if (!base.hidden) {
      base.style.setProperty('--couleur', couleur(r));
      base.textContent = `Base ${court(r)}`;
      placer(base, pct(...r.base));
    }
    // Un robot peut être connecté sans avoir encore envoyé sa position.
    bouton.hidden = etiquette.hidden = !carte || r.x === null;
    if (bouton.hidden) continue;
    const position = pct(r.x, r.y);
    placer(bouton, position);
    placer(etiquette, position);
    etiquette.textContent = court(r);
    bouton.style.setProperty('--couleur', couleur(r));
    bouton.style.transform = `translate(-50%, -50%) rotate(${-r.theta}deg)`;
    bouton.classList.toggle('hors-ligne', !enLigne);
    bouton.setAttribute('aria-label', `Sélectionner ${r.nom}`);
    bouton.setAttribute('aria-pressed', r.id === selection);
  }
  $('attente').hidden = !connecte || robots.length > 0;
}

function afficherTrajet(r) {
  const visible = Boolean(carte && r && r.cible && r.x !== null);
  $('trajet').hidden = $('pointCible').hidden = !visible;
  if (!visible) return;
  const dx = r.cible[0] - r.x;
  const dy = r.cible[1] - r.y;
  placer($('trajet'), pct(r.x, r.y));
  $('trajet').style.width = `${Math.hypot(dx, dy) / largeur() * 100}%`;
  $('trajet').style.transform = `rotate(${-Math.atan2(dy, dx)}rad)`;
  placer($('pointCible'), pct(...r.cible));
}

// Reconstruite seulement si la liste change, sinon le menu ouvert se refermerait.
function afficherChoix() {
  const choix = robots.map((r) => [r.id, `${r.nom} — ${court(r)}${r.en_ligne ? '' : ' (hors ligne)'}`]);
  const signature = JSON.stringify(choix);
  if (signature !== optionsAffichees) {
    optionsAffichees = signature;
    $('robotSel').replaceChildren(...(choix.length ? choix : [['', 'Aucun robot']])
      .map(([id, texte]) => new Option(texte, id)));
    $('robotSel').disabled = !choix.length;
  }
  $('robotSel').value = selection ?? '';
}

function age(secondes) {
  if (secondes < 60) return `il y a ${secondes.toFixed(2).replace('.', ',')} s`;
  if (secondes < 3600) return `il y a ${Math.floor(secondes / 60)} min`;
  if (secondes < 86400) return `il y a ${Math.floor(secondes / 3600)} h`;
  return `il y a ${Math.floor(secondes / 86400)} j`;
}

function ligneJournal({ date, texte }) {
  const quand = new Date(date * 1000);
  const jour = quand.toDateString() === new Date().toDateString()
    ? '' : `${quand.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' })} `;
  const ligne = document.createElement('div');
  ligne.textContent = `${jour}${quand.toLocaleTimeString('fr-FR')}  ${texte}`;
  return ligne;
}

function afficherPanneau(r) {
  const etat = !r ? '—' : r.en_ligne ? r.etat : 'HORS LIGNE';
  document.body.style.setProperty('--couleur-sel', r ? couleur(r) : '#B8BDB4');
  $('nom').textContent = r ? r.nom : 'Aucun robot';
  $('etat').textContent = etat;
  $('etat').dataset.etat = r ? etat : 'HORS LIGNE';
  $('identifiant').textContent = r ? r.id : '—';
  $('ip').textContent = r ? r.ip : '—';
  $('x').textContent = r ? nombre(r.x, 2) : '—';
  $('y').textContent = r ? nombre(r.y, 2) : '—';
  $('theta').textContent = r && r.theta !== null ? String(Math.round(r.theta)) : '—';
  $('vitesse').textContent = r && r.vitesse !== null ? `${nombre(r.vitesse, 2)} m/s` : '—';
  $('mission').textContent = r ? r.mission : '—';
  $('paquet').textContent = r ? age(r.age_paquet) : '—';
  const batterie = r ? r.batterie : null;
  $('batterie').textContent = batterie === null ? '—' : `${Math.round(batterie)} %`;
  $('jauge').style.width = `${batterie ?? 0}%`;
  $('journalRobot').textContent = r ? ` — ${court(r)}` : '';
  $('journal').replaceChildren(...(r ? r.journal.map(ligneJournal) : []));

  // L'arrêt d'urgence reste disponible même si le robot semble hors ligne.
  for (const bouton of document.querySelectorAll('[data-action], .btn-principal')) {
    bouton.disabled = !r || (!r.en_ligne && bouton.dataset.action !== 'stop')
      || (bouton.dataset.action === 'rentrer' && !r.base);
  }
  $('positionBase').textContent = !r ? '—' : r.base ? `(${nombre(r.base[0], 2)} ; ${nombre(r.base[1], 2)})` : 'non définie';
  $('placerBase').disabled = !r || !carte;
  $('baseIci').disabled = !r || !r.en_ligne || r.x === null;
  $('supprimerBase').disabled = !r || !r.base;
  $('oublier').hidden = !administrateur || !r || r.en_ligne;

  const erreur = erreurLocale || (r ? r.alerte : '');
  if ($('erreur').textContent !== erreur) $('erreur').textContent = erreur;
  $('erreur').hidden = !erreur;
  if ($('erreurBase').textContent !== erreurBase) $('erreurBase').textContent = erreurBase;
  $('erreurBase').hidden = !erreurBase;
}

function afficher() {
  if (!robotChoisi()) {
    const premier = robots.find((r) => r.en_ligne) ?? robots[0];
    selection = premier ? premier.id : null;
  }
  const r = robotChoisi();
  afficherChoix();
  afficherPanneau(r);
  afficherCarte();
  afficherTrajet(r);
}

function selectionner(id) {
  selection = id;
  erreurLocale = erreurBase = '';
  finirPlacement();
  afficher();
}

// Renvoie le message d'erreur à afficher, vide si tout va bien.
async function poster(chemin, corps, echec) {
  try {
    const reponse = await fetch(chemin, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corps),
      signal: AbortSignal.timeout(2000),
    });
    if (reponse.status === 401) location.replace('/connexion');
    return reponse.ok ? '' : (await reponse.json()).erreur;
  } catch (erreur) {
    console.error(erreur);
    return echec;
  }
}

async function commander(action, parametres = {}) {
  const r = robotChoisi();
  if (!r) return;
  erreurLocale = '';
  erreurLocale = await poster('/api/commande', { robot: r.id, action, ...parametres },
    `Commande non transmise à ${r.nom} : le serveur ne répond pas.`);
  afficher();
}

async function definirBase(x, y) {
  const r = robotChoisi();
  if (!r) return;
  erreurBase = '';
  erreurBase = await poster('/api/base', { robot: r.id, x, y }, 'Le serveur ne répond pas.');
  afficher();
}

function commencerPlacement() {
  placement = true;
  erreurBase = '';
  $('arene').classList.add('placement');
  $('placerBase').setAttribute('aria-pressed', 'true');
  $('placerBase').textContent = 'Annuler le placement';
  $('consigne').textContent = `Cliquer sur la carte pour placer la zone base de ${robotChoisi().nom} · Échap pour annuler`;
  $('consigne').hidden = false;
  $('arene').scrollIntoView({ block: 'nearest' });
}

function finirPlacement() {
  placement = false;
  $('arene').classList.remove('placement');
  $('placerBase').setAttribute('aria-pressed', 'false');
  $('placerBase').textContent = 'Placer sur la carte';
  $('consigne').hidden = $('apercuBase').hidden = true;
}

// Position du pointeur dans le repère de la carte (m).
function pointCarte(evenement) {
  const cadre = $('arene').getBoundingClientRect();
  const { clientLeft, clientTop, clientWidth, clientHeight } = $('arene'); // sans la bordure
  return [
    carte.x_min + (evenement.clientX - cadre.left - clientLeft) / clientWidth * largeur(),
    carte.y_max - (evenement.clientY - cadre.top - clientTop) / clientHeight * hauteur(),
  ];
}

// Une saisie illisible est refusée plutôt que d'envoyer le robot en (0 ; 0).
function lireCoordonnee(champ) {
  const texte = champ.value.trim().replace(',', '.');
  const valeur = texte === '' ? NaN : Number(texte);
  champ.setCustomValidity(Number.isFinite(valeur) ? '' : 'Entrer un nombre en mètres, par exemple 2,90');
  return champ.reportValidity() ? valeur : null;
}

// Relue à chaque connexion : le serveur a pu redémarrer avec une autre carte.
async function chargerCarte() {
  try {
    const reponse = await fetch('/api/carte', { signal: AbortSignal.timeout(2000) });
    if (!reponse.ok) throw new Error(`carte : HTTP ${reponse.status}`);
    carte = await reponse.json();
  } catch (erreur) {
    console.error(erreur);
    setTimeout(chargerCarte, 1000);
    return;
  }
  $('arene').style.setProperty('--ratio', largeur() / hauteur());
  $('slam').src = `/carte.png?${Date.now()}`;

  // Une ligne tous les mètres, calée sur l'origine du repère.
  let lignes = '';
  for (let x = Math.ceil(carte.x_min); x <= carte.x_max; x++) lignes += `M${x} ${-carte.y_max}V${-carte.y_min}`;
  for (let y = Math.ceil(carte.y_min); y <= carte.y_max; y++) lignes += `M${carte.x_min} ${-y}H${carte.x_max}`;
  $('quadrillage').setAttribute('viewBox', `${carte.x_min} ${-carte.y_max} ${largeur()} ${hauteur()}`);
  $('quadrillage').firstElementChild.setAttribute('d', lignes);

  $('arene').style.setProperty('--cote-base', `${carte.cote_base / largeur() * 100}%`);
  placer($('origine'), pct(0, 0));
  $('slam').hidden = $('origine').hidden = false;
  afficher();
}

function perdreConnexion() {
  connecte = false;
  $('connexion').dataset.statut = 'perdue';
  $('connexion').textContent = 'Serveur déconnecté';
  afficherCarte();
}

// Affiche l'utilisateur connecté, ou renvoie à la page de connexion.
async function lireSession() {
  try {
    const reponse = await fetch('/api/session', { signal: AbortSignal.timeout(2000) });
    if (reponse.status === 401) {
      location.replace('/connexion');
      return false;
    }
    if (!reponse.ok) throw new Error(`session : HTTP ${reponse.status}`);
    const { nom, role } = await reponse.json();
    administrateur = role === 'administrateur';
    $('utilisateur').textContent = `${nom} · ${administrateur ? 'Administrateur' : 'Opérateur'}`;
    $('zoneBase').hidden = !administrateur;
  } catch (erreur) {
    console.error(erreur); // serveur absent : on réessaie avec le flux
  }
  return true;
}

async function ecouter() {
  if (!await lireSession()) return;
  const flux = new EventSource('/api/flux');
  flux.onmessage = (evenement) => {
    const message = JSON.parse(evenement.data);
    robots = message.robots;
    if (!connecte) {
      connecte = true;
      chargerCarte();
      if (!$('utilisateur').textContent) lireSession(); // serveur absent au premier essai
      $('connexion').dataset.statut = 'ok';
      $('connexion').textContent = `Serveur connecté · ${message.frequence} Hz`;
    }
    clearTimeout(minuterie);
    minuterie = setTimeout(perdreConnexion, DELAI_FLUX);
    afficher();
  };
  flux.onerror = () => {
    clearTimeout(minuterie);
    perdreConnexion();
    // Le navigateur se reconnecte seul, sauf s'il a abandonné définitivement.
    if (flux.readyState === EventSource.CLOSED) setTimeout(ecouter, 1000);
  };
}

$('robotSel').addEventListener('change', (e) => selectionner(e.target.value));
$('cible').addEventListener('submit', (e) => {
  e.preventDefault();
  const x = lireCoordonnee($('tx'));
  if (x === null) return;
  const y = lireCoordonnee($('ty'));
  if (y !== null) commander('aller_a', { x, y });
});
for (const champ of [$('tx'), $('ty')]) {
  champ.addEventListener('input', () => champ.setCustomValidity(''));
}
for (const bouton of document.querySelectorAll('[data-action]')) {
  bouton.addEventListener('click', () => commander(bouton.dataset.action));
}
$('deconnexion').addEventListener('click', async () => {
  erreurLocale = await poster('/api/deconnexion', {}, 'Déconnexion impossible : le serveur ne répond pas.');
  if (erreurLocale) afficher();
  else location.replace('/connexion');
});
$('placerBase').addEventListener('click', () => (placement ? finirPlacement() : commencerPlacement()));
$('baseIci').addEventListener('click', () => {
  finirPlacement();
  const r = robotChoisi();
  if (r) definirBase(r.x, r.y);
});
$('supprimerBase').addEventListener('click', () => {
  finirPlacement();
  definirBase(null, null);
});
$('arene').addEventListener('pointermove', (e) => {
  if (!placement) return;
  $('apercuBase').hidden = false;
  placer($('apercuBase'), pct(...pointCarte(e)));
});
$('arene').addEventListener('pointerleave', () => { $('apercuBase').hidden = true; });
// En phase de capture : pendant le placement, un clic ne sélectionne pas de robot.
$('arene').addEventListener('click', (e) => {
  if (!placement) return;
  e.stopPropagation();
  const point = pointCarte(e); // avant de masquer la consigne, ce qui décale la carte
  finirPlacement();
  definirBase(...point);
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && placement) finirPlacement();
});
$('oublier').addEventListener('click', async () => {
  const r = robotChoisi();
  if (r && confirm(`Oublier ${r.nom} et supprimer son historique ?`)) {
    erreurLocale = await poster('/api/oublier', { robot: r.id }, 'Le serveur ne répond pas.');
    afficher();
  }
});

afficher();
ecouter();
