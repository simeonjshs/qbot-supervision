'use strict';

const $ = (id) => document.getElementById(id);

$('formulaire').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('valider').disabled = true;
  $('erreur').hidden = true;
  let erreur;
  try {
    const reponse = await fetch('/api/connexion', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nom: $('nom').value, mot_de_passe: $('motDePasse').value }),
      signal: AbortSignal.timeout(10000),
    });
    if (reponse.ok) {
      location.replace('/');
      return;
    }
    erreur = (await reponse.json()).erreur;
  } catch (echec) {
    console.error(echec);
    erreur = 'Le serveur ne répond pas.';
  }
  $('erreur').textContent = erreur;
  $('erreur').hidden = false;
  $('valider').disabled = false;
  $('motDePasse').value = '';
  $('motDePasse').focus();
});
