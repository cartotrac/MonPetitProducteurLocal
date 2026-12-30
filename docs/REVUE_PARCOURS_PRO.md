# Revue du parcours pro — itérations incrémentales par profils métier

Ce document est le **protocole** des itérations d'amélioration de l'espace pro.
Chaque itération suit le même cycle, sans exception :

1. **Périmètre** : un seul thème (ex. bandeau nav, saisies, catalogues, commandes).
2. **Audit des 5 profils EN PARALLÈLE** sur ce périmètre (voir fiches ci-dessous) :
   pour chaque profil, on déroule ses parcours critiques dans le code
   (templates, vues, vocabulaire `vocab` de l'activité, émojis, unités,
   médias héros) et on note frictions, incohérences, manques.
3. **Constats** : liste priorisée (impact × fréquence) par profil + constats transverses.
4. **Correctifs** : une PR par lot cohérent, branchée sur `dev`, fusionnée,
   puis propagée vers `main` au moment du déploiement. Chaque lot porte un
   numéro de revue CSS (V3.43, V3.44… inséré en région stable du append.css).
5. **Journal** : le rapport d'itération est publié en commentaire de l'issue
   GitHub correspondante (backlog ci-dessous), avec ce qui reste à faire.

**Priorité des périmètres** : (1) interface pro générale — bandeau nav,
fonctionnalités communes, saisies ; puis simulation métier par profil :
(2) fromager, (3) micro-brasseur, (4) foodtruck, (5) pizzéria italienne,
(6) maraîcher.

## Fiches personas (clients bêta types)

### 🧀 Fromager — producteur transformateur
- Activité : `FROMAGER`. Vocabulaire : fromages, unités la pièce / le kg,
  affinage. Parcours critiques : catalogue (crèmes, tommes, yaourts),
  publications saisonnières (production limitée, aléas d'affinage), points de
  livraison (marchés, AMAP).
- Points d'attention : prix au kg vs à la pièce, quantités entières,
  duplication des publications récurrentes, note de période (clairières
  saisonnières de production).

### 🍺 Micro-brasseur — producteur transformateur
- Activité : `MICRO_BRASSEUR`. Vocabulaire : bières, unités la pièce / le kg
  (malt), fûts. Parcours critiques : catalogues par gamme, publications des
  séries limitées, vitrine.
- Points d'attention : séries éphémères = duplication, prix fût vs bouteille,
  médias (photos de brasserie), émojis (🍺 déjà présent).

### 🚚 Foodtruck — restauration nomade
- Activité : `FOODTRUCK` (+ spécialité). Vocabulaire : plats, cartes (le
  `vocab` bascule recolte→carte). Parcours critiques : cartes vitrines
  hebdo, points d'arrêt (créneaux), duplication carte de semaine,
  modification à la volée avec le rythme du service.
- Points d'attention : réagencement graphique par catégorie, publication
  ultra-fréquente, mobile (édition depuis un téléphone sur le terrain).

### 🍕 Pizzéria italienne — restauration fixe
- Activité : `PIZZERIA` (mapping existant : RESTAURANT à spécialité PIZZERIA
  — vérifier le vocab). Parcours critiques : carte fixe (catalogue
  permanent), mise à jour des prix en masse, médias des plats.
- Points d'attention : édition massive (💾 tout enregistrer), cartes du jour
  dupliquées, harmonisation vitrine client, allergènes en descriptif.

### 🥕 Maraîcher — producteur végétal
- Activité : `MARAICHER` (profil historique, déjà bien servi). Parcours
  critiques : publications saisonnières hebdo, reprise des valeurs, grande
  liste de produits (40+), réordonnancement par catégorie de saison.
- Points d'attention : vitesse d'édition d'une longue liste, imports
  sélectifs, unités (botte, barquette), émojis devinés par mot-clé.

## Grille d'audit commune (appliquée à chaque profil)
- [ ] Arrivée : dashboard, bandeau, onboarding, vocabulaire cohérent
- [ ] Catalogues : création / import / édition rapide / duplication / activation
- [ ] Publications : création, saisie (y compris mobile), duplication,
      publication / dépublication, note de période
- [ ] Vocabulaire de l'information : libellés qui parlent le métier,
      données d'exemple crédibles pour l'activité ?
- [ ] Ergonomie : clics gaspillés, raccourcis, sauvegarde, feedback
- [ ] Harmonisation : le rendu pro reflète-t-il la vitrine client ?
      (mêmes catégories, émojis, médias, hiérarchie)
- [ ] Mobile : édition utilisable sur petit écran ?

## Journal d’itération — V4.5, guidage et navigation selon le rôle

### Périmètre et méthode

- Thème unique : aligner les actions proposées sur les droits réels du compte, sans modifier les permissions métier.
- Audit transverse des cinq personas (maraîcher, fromager, micro-brasseur, foodtruck et pizzéria), chacun avec un compte propriétaire, un compte membre et un compte support.
- Parcours inspectés : dashboard, onboarding, raccourcis clavier, navigation, aide contextuelle et saisie d’une publication.
- Reproduction mobile dans Chromium en 390 × 844 px avec un compte membre, avant et après correction.

### Constats et correctifs

| Priorité | Constat transverse | Correctif V4.5 |
|---|---|---|
| Haute | Sur mobile, le sous-menu dont le titre est actif reste visible après le second tap, alors que `aria-expanded` repasse à `false`. | Une règle finale fait de `.ouvert` l’unique état d’affichage du sous-menu ; les anciens `!important` ne peuvent plus le maintenir ouvert. |
| Haute | Le raccourci `G` et le lien de la page de publication envoient les membres vers le catalogue, qui leur est refusé. | Raccourci et lien affichés uniquement au propriétaire ou au support. |
| Moyenne | L’onboarding compte une étape catalogue que le membre ne peut pas réaliser. | Étape catalogue retirée de sa check-list ; celle du propriétaire reste inchangée. |
| Moyenne | L’aide pro et les infobulles annoncent catalogue, équipe, espace et messagerie à tous les comptes. | Contenus conditionnés par le rôle ; le membre voit son profil et les actions courantes. |
| Faible | La page Équipe présente le catalogue comme une action des membres. | Libellé aligné sur les permissions réelles. |

Les cinq personas partagent les mêmes templates transverse ; leurs vocabulaires et modes (`récoltes`, `boutiques`, `cartes`) ont été vérifiés sans constater de régression spécifique.

### Vérifications

- Nouvelle section 31 de `scripts/tests_locaux/test_parcours.py` : comparaison propriétaire/membre/support sur les cinq personas, dashboard et publication.
- Suite complète exécutée après correction et réintégration de `dev` : 320 réussites, aucun échec ; `manage.py check` sans erreur.
- CSS minifié régénéré avec `scripts/optimiser_css.py`.
- Chromium mobile : avant correction, le menu actif restait en `display: block` après le second tap ; après correction, les états sont `none → block → none`, cohérents avec `aria-expanded=false → true → false`.
- Contrôle visuel de la capture du menu ouvert : liens alignés, lisibles et sans chevauchement.

### Reste à faire

- Harmonisation des seuils du burger (`960 px`) et de son accordéon (`820 px`) traitée en V4.6 ci-dessous.
- Poursuivre la revue métier priorisée : fromager, micro-brasseur, foodtruck, pizzéria puis maraîcher.
- Étendre l’audit mobile aux longs formulaires de catalogue et de commande directe.

## Journal d’itération — V4.6, navigation pro sur tablette

### Périmètre et audit

- Thème unique : harmoniser le burger affiché jusqu’à 960 px avec l’accordéon de ses groupes de navigation.
- Audit Chromium aux largeurs 390, 820, 821, 900, 960 et 961 px, avec un compte membre.
- Jusqu’à 820 px, l’accordéon existant fonctionnait. De 821 à 960 px, le burger restait visible mais le titre redevenait un lien direct et le sous-menu était affiché sans état fermé. À 961 px, la navigation desktop fonctionnait normalement.

### Correctifs

- Les deux gestionnaires JavaScript du menu utilisent désormais le même seuil que le burger, 960 px.
- Une règle V4.6 limitée à la plage 821–960 px affiche le libellé et la flèche du groupe, puis fait de `.ouvert` l’unique état d’affichage du sous-menu.
- Les règles V4.5 de la PR #154, limitées aux largeurs jusqu’à 820 px, sont conservées ; les deux plages d’affichage sont disjointes.

### Vérifications

- À 821, 900 et 960 px : menu fermé au chargement, premier tap ouvrant sans navigation, second tap refermant sans navigation.
- À 900 px, le libellé calculé est « Gestion » et le sous-menu suit `none → block → none`, avec `aria-expanded=false → true → false`.
- À 390 et 820 px, l’ouverture/fermeture existante est conservée ; à 961 px, le burger est masqué et la navigation desktop reste fonctionnelle.
- Captures ouvertes et fermées contrôlées : libellés et sous-liens lisibles, sans chevauchement dans l’accordéon.
- Section 32 de `scripts/tests_locaux/test_parcours.py` : deux régressions statiques sur le seuil JavaScript et la plage CSS.
- Suite complète combinée avec V4.5 et `dev` : 322 réussites, aucun échec ; `manage.py check` sans erreur ; CSS minifié régénéré avec `scripts/optimiser_css.py`.

### Reste à faire

- Traiter le chevauchement constaté à 900 px entre le bouton flottant et une action de commande au marché.
- Étendre l’audit mobile aux longs formulaires de catalogue et de commande directe.
- Poursuivre les revues métier priorisées : fromager, micro-brasseur, foodtruck, pizzéria puis maraîcher.
