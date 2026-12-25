'use strict';

const ARENE = 3.6; // côté de l'arène (m)
const DELAI_FLUX = 2000; // ms sans message avant de signaler la perte du serveur
const COULEURS = ['#2F6FEB', '#E8792B', '#7B3FB5', '#0F8A8A', '#C2307A', '#6B7A12', '#8A4B2A', '#4A5568'];

const $ = (id) => document.getElementById(id);
const couleur = (r) => COULEURS[(r.numero - 1) % COULEURS.length];
const court = (r) => `R${r.id}`;
const pct = (x, y) => [x / ARENE * 100, (1 - y / ARENE) * 100];
const nombre = (valeur, decimales) => (valeur === null ? '—' : valeur.toFixed(decimales));

let selection = null; // id du robot piloté
let robots = [];
let connecte = false;
let minuterie;
let optionsAffichees = '';
let erreurLocale = '';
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
    bouton.addEventListener('click', () => selectionner(id));
    $('arene').insertBefore(modele, $('attente'));

    const legende = document.createElement('span');
    legende.className = 'legende-robot';
    $('legende').insertBefore(legende, $('legende').lastElementChild);
    vues.set(id, { bouton, etiquette, legende });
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
    const { bouton, etiquette, legende } = vue(r.id);
    const enLigne = connecte && r.en_ligne;
    legende.style.setProperty('--couleur', couleur(r));
    legende.textContent = `${r.nom} · ${enLigne ? 'en ligne' : 'hors ligne'}`;
    // Un robot peut être connecté sans avoir encore envoyé sa position.
    bouton.hidden = etiquette.hidden = r.x === null;
    if (r.x === null) continue;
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
  const visible = Boolean(r && r.cible && r.x !== null);
  $('trajet').hidden = $('pointCible').hidden = !visible;
  if (!visible) return;
  const depart = pct(r.x, r.y);
  const arrivee = pct(...r.cible);
  const dx = arrivee[0] - depart[0];
  const dy = arrivee[1] - depart[1];
  placer($('trajet'), depart);
  $('trajet').style.width = `${Math.hypot(dx, dy)}%`;
  $('trajet').style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
  placer($('pointCible'), arrivee);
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
    bouton.disabled = !r || (!r.en_ligne && bouton.dataset.action !== 'stop');
  }
  $('oublier').hidden = !r || r.en_ligne;

  const erreur = erreurLocale || (r ? r.alerte : '');
  if ($('erreur').textContent !== erreur) $('erreur').textContent = erreur;
  $('erreur').hidden = !erreur;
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
  erreurLocale = '';
  afficher();
}

async function poster(chemin, corps, echec) {
  erreurLocale = '';
  try {
    const reponse = await fetch(chemin, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corps),
      signal: AbortSignal.timeout(2000),
    });
    if (!reponse.ok) erreurLocale = (await reponse.json()).erreur;
  } catch (erreur) {
    console.error(erreur);
    erreurLocale = echec;
  }
  afficher();
}

function commander(action, parametres = {}) {
  const r = robotChoisi();
  if (!r) return;
  poster('/api/commande', { robot: r.id, action, ...parametres },
    `Commande non transmise à ${r.nom} : le serveur ne répond pas.`);
}

// Une saisie illisible est refusée plutôt que d'envoyer le robot en (0 ; 0).
function lireCoordonnee(champ) {
  const texte = champ.value.trim().replace(',', '.');
  const valeur = texte === '' ? NaN : Number(texte);
  champ.setCustomValidity(Number.isFinite(valeur) ? '' : 'Entrer un nombre en mètres, par exemple 2,90');
  return champ.reportValidity() ? valeur : null;
}

function perdreConnexion() {
  connecte = false;
  $('connexion').dataset.statut = 'perdue';
  $('connexion').textContent = 'Serveur déconnecté';
  afficherCarte();
}

function ecouter() {
  const flux = new EventSource('/api/flux');
  flux.onmessage = (evenement) => {
    const message = JSON.parse(evenement.data);
    robots = message.robots;
    if (!connecte) {
      connecte = true;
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
$('oublier').addEventListener('click', () => {
  const r = robotChoisi();
  if (r && confirm(`Oublier ${r.nom} et supprimer son historique ?`)) {
    poster('/api/oublier', { robot: r.id }, 'Le serveur ne répond pas.');
  }
});

afficher();
ecouter();
