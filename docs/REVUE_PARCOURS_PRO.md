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

## Journal d’itération — V4.7, commande directe mobile

### Périmètre et constats

- Audit Chromium à 390 et 820 px du catalogue rapide, de l’édition détaillée d’un produit et de la commande directe ; contrôle desktop à 1280 px pour la commande.
- À 390 px, la commande directe élargissait le document de 390 à 464 px : le tableau mesurait 448 px dans un conteneur de 316 px, sans défilement local.
- La soumission avec le créneau facultatif « aucun » retournait une erreur 500, la vue transmettant une chaîne vide à un filtre de clé primaire.
- L’édition détaillée du produit ne débordait pas. Le catalogue rapide conserve un champ média dépassant de 7 px à 390 px, sans élargissement du document : correction reportée à un lot catalogue.
- Le prétendu chevauchement du bouton flottant à 900 px a été revérifié avec propriétaire et membre, menu ouvert/fermé et défilement par pas de 10 px : aucune intersection, donc aucun correctif.

### Correctifs

- Chaque tableau de produits est enveloppé dans une région `.table-scroll` nommée, focusable au clavier, avec `overflow-x: auto` : seul le tableau défile, plus la page.
- Un identifiant de créneau vide ou non numérique devient `None` au lieu d’être transmis au filtre ORM ; le panier est créé sans créneau.

### Vérifications

- Avant : document 464 px à 390 px de viewport. Après : document 390 px ; conteneur 316 px, contenu 448 px, défilement local maximal 132 px et dernière colonne « 3,00 € » entièrement visible après défilement.
- À 820 et 1280 px : aucun défilement horizontal, rendu desktop inchangé.
- Soumission Chromium à 390 px avec « aucun » créneau : redirection réussie vers `/espace-paniers/1/` et panier n°1 affiché.
- Trois régressions en section 34 : région accessible, CSS de confinement et POST de bout en bout avec créneau vide. Le test POST retournait 500 avant correction.
- Suite complète après réintégration de `dev` : 203 réussites, aucun échec ; `manage.py check` sans erreur ; CSS minifié régénéré avec `scripts/optimiser_css.py`.
- Réintégration : les règles footer/drapeau présentes uniquement dans l’ancien fichier minifié sont reportées dans `append.css` avant régénération, sans perte du travail i18n.

### Reste à faire

- Corriger le champ média du catalogue rapide à 390 px et poursuivre l’audit de ses longues lignes de produits.
- Restaurer dans un lot qualité séparé les contrôles UI/navigation documentés aux sections 31–32 mais absents du script lors de cet audit.
- Poursuivre les revues métier priorisées : fromager, micro-brasseur, foodtruck, pizzéria puis maraîcher.

## Journal d’itération — V4.8, onboarding fiche, nav tablette et catalogue mobile

### Périmètre et méthode

- Trois correctifs validés par Cart OtraC le 2026-12-30 à la suite de
  l'audit des parcours métiers (agents de dev « parcours métiers »,
  déclenchement à la demande) :
  (1) check-list d'onboarding : étape « fiche complète » ;
  (2) navigation pro tablette : rétablissement du correctif JS V4.6
      perdu (seuil 960 px) et restauration des contrôles UI V4.5/V4.6
      dans le script de tests ;
  (3) catalogue rapide : champ média confiné à 390 px (reste à faire
      documenté en V4.7).
- Audit statique des vues, gabarits, CSS et du script de tests ; la
  minification CSS est régénérée avec `scripts/optimiser_css.py`.

### Constats et correctifs

| Priorité | Constat | Correctif V4.8 |
|---|---|---|
| Haute | Entre 821 et 960 px, le titre des groupes Pro naviguait au lieu d'ouvrir l'accordéon : les deux `matchMedia` du menu étaient restés à 820 px alors que le burger et les règles CSS V4.6 sont à 960 px. | `templates/base.html` : les deux seuils JS passent à 960 px. |
| Haute | La check-list d'onboarding ne guidait pas vers la fiche (SIRET, logo, description), citée pourtant en premier dans le message d'inscription et conditionnant la crédibilité de la vitrine. | `dashboard` : nouvelle étape « fiche » (propriétaire/support uniquement), lien vers Paramètres → Mon espace. |
| Moyenne | Le champ média du catalogue rapide dépassait de 7 px à 390 px (reste à faire V4.7). | `append.css` : bloc V4.8 sous 480 px, champ en pleine largeur et bouton Drive en dessous ; `append.min.css` régénéré. |
| Moyenne | Les contrôles UI V4.5/V4.6 documentés avaient disparu du script de tests lors des ajouts i18n. | `test_parcours.py` : sections 39 (navigation et rôles), 40 (onboarding fiche), 41 (champ média). |

### Vérifications

- `py_compile` des vues et du script de tests ; équilibre des tags du
  gabarit dashboard ; correspondance des régressions statiques avec les
  fichiers modifiés ; minification locale strictement identique au
  minifié de `dev` avant modification (contrôle de fidélité de
  `scripts/optimiser_css.py`).
- La suite complète tourne en CI (check « parcours ») ; la validation
  visuelle mobile à 390 px reste à faire sur préproduction.

### Reste à faire

- Audit mobile des longs formulaires : l'édition détaillée produit
  (`form.as_p`, sans tableau) et la commande directe (`.table-scroll`
  V4.7) sont conformes statiquement ; validation visuelle à planifier.
- Revue métier persona par persona : fromager, micro-brasseur,
  foodtruck, pizzéria italienne puis maraîcher, selon le protocole
  ci-dessus.

## Journal d’itération — V4.9, pluriel « créneaux » et darkmode des badges

### Constats et correctifs

- Page « Mes points » : le filtre pluralize ajoutait un s à « créneau »,
  d’où « créneaus ». Corrigé avec pluralize:"x" dans les stats et le
  badge de chaque point.
- Darkmode : la règle globale html.dark .badge imposait un texte clair
  aux badges à fond clair fixe, les rendant invisibles (« voir sur la
  carte », statuts de commande, etc.). Ajout de règles dark avec fond
  sombre et texte clair dans append.css, contrastes WCAG AA >= 4.5,
  append.min.css régénéré.
- Tests : section 42 (pluriel rendu « 2 créneaux », règles source et
  minifiées, contrastes).

### Vocabulaire foodtruck en mode boutique — proposition non appliquée

Le titre « Points de vente & horaires d'ouverture » vient du vocab du
mode boutique. Pour les foodtrucks, proposition à valider :
« Emplacements & arrêts » et « horaires d'arrêt ».

## Journal d’itération — V5.1, dashboard pro i18n FR/EN

### Périmètre validé

- Première passe de traduction des pages pros, en français et anglais.
- Dashboard pro : textes statiques (onboarding, aide des raccourcis,
  titres, boutons, libellés de fréquence et de quinzaines).
- Vocabulaire dynamique simple : `Exploitant.vocab`, `libelle_rythme`,
  `titre_publications`, `titre_semaine`, `titre_carte_boutique` et
  `libelle_frequence_publication`.
- Libellés du calendrier de publication dans `_calendrier_recoltes`.

### Fichiers modifiés

- `templates/portal/pro/dashboard.html` : `{% load i18n %}` et
  `{% trans %}` sur les blocs ciblés, y compris les libellés JS des
  raccourcis clavier.
- `portal/models.py` : `gettext` sur le vocabulaire métier et les titres.
- `portal/views.py` : mois et libellés « Sem. n° / Quinzaine » traduits.
- `locale/en/LC_MESSAGES/django.po` : msgids et traductions anglaises.
- `scripts/tests_locaux/test_parcours.py` : section 43 (vocabulaire
  FR/EN et rendu `/en/espace-pro/`).

### Vérifications

- `py_compile` de `portal/models.py`, `portal/views.py` et du script de
  tests.
- La CI compile les catalogues `.po` vers `.mo` avant la suite « parcours ».

### Reste à faire

- V5.2 : phrases de livraison, météo et gabarit `_saisie_recolte.html`.
- Extensions aux autres pages pros et aux autres langues après validation
  du rendu anglais.

## Journal d’itération — V5.2, livraison, météo et publication i18n FR/EN

### Périmètre validé

- Seconde passe de traduction des pages pros, en français et anglais.
- Phrases de livraison du dashboard : jours, périodes, horaires, soir et
  libellés des points de retrait ou de vente.
- Météo : libellés des codes et titres du bloc dashboard.
- Formulaire de publication `_saisie_recolte.html` et ses gabarits inclus
  `_saisie_groupe.html` et `_saisie_ligne.html`, y compris les libellés
  JavaScript et les compteurs conditionnels.

### Fichiers modifiés

- `portal/views.py` : `gettext` sur les motifs de phrases avec
  placeholders, afin de conserver la grammaire française et permettre
  leur réordonnancement en anglais.
- `portal/meteo.py` : traduction du libellé retourné par
  `meteo_synthese`, à la lecture du cache pour ne pas figer la langue de la
  première requête.
- `templates/portal/pro/dashboard.html` : titres « Livraisons », bloc
  météo et libellés associés.
- `templates/portal/pro/_saisie_recolte.html`, `_saisie_groupe.html` et
  `_saisie_ligne.html` : `{% load i18n %}`, `{% trans %}` et un
  `{% blocktrans %}` pour le message d’invite au catalogue.
- `locale/en/LC_MESSAGES/django.po` : msgids et traductions anglaises
  V5.2, sans doublons, y compris les jours et fréquences passés
  dynamiquement par `gettext`.
- `scripts/tests_locaux/test_parcours.py` : section 44 (phrases FR/EN,
  météo, dashboard et formulaire de publication).
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` de `portal/meteo.py`, `portal/views.py` et du script de
  tests.
- Audit statique des balises `trans` et `blocktrans` des gabarits modifiés.
- Compilation locale avec `scripts/compacter_catalogues.py` : 891 entrées,
  contrôle `.mo` OK ; simulation des phrases « every Wednesday »,
  « on Thursday », « from Monday to Friday » et « Clear sky » validée.
- La CI compile les catalogues `.po` vers `.mo` avant la suite « parcours » ;
  le check « parcours » reste à valider sur la PR V5.2.

### Reste à faire

- Valider le rendu anglais sur préproduction, puis étendre la traduction
  aux autres pages pros et aux autres langues.

## Journal d’itération — V5.3, gabarits pro et badge de langue FR/EN

### Périmètre validé

- Troisième passe de traduction anglaise de l’espace pro : les 25 gabarits
  pros restants, leurs fragments inclus et les messages JavaScript associés.
- Badge de langue courante dans le bandeau, avec un GIF animé Wikimedia
  ondulé en fond pour le français et l’anglais.
- Sélecteur de langue du pied de page conservé ; les autres langues gardent
  leur emoji jusqu’à leur implémentation.

### Fichiers modifiés

- `templates/portal/pro/` et `templates/portal/_form_profil.html` :
  `{% load i18n %}`, `{% trans %}` et `{% blocktrans with %}` pour les
  fragments fixes et les variables.
- `templates/base.html` : badge `.langue-courante`, ancre
  `id="selecteur-langue"` et crédits des auteurs/licences des GIF.
- `portal/context.py` : URL des GIF FR/EN et variable `drapeau_actif_image`.
- `static/css/append.css` et `static/css/append.min.css` : styles du badge,
  du code de langue et des crédits.
- `locale/en/LC_MESSAGES/django.po` : 758 nouvelles entrées V5.3, sans
  doublons, puis les libellés du pied de page.
- `scripts/tests_locaux/test_parcours.py` : section 45 (gabarits, badge
  FR/EN, crédits, page Clients anglaise et repli emoji pour l’italien).
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- Audit statique des balises Django et des variables des 25 gabarits.
- `py_compile` de `portal/context.py` et du script de tests.
- Compilation locale avec `scripts/compacter_catalogues.py` : 1651 entrées,
  contrôle `.mo` OK ; le `.mo` local n’est pas destiné à être commité.
- Minification CSS via `scripts/optimiser_css.py` ; les classes du badge et
  des crédits sont présentes dans `append.min.css`.
- La CI « parcours » reste à valider sur la PR V5.3.

### Reste à faire

- Valider le rendu anglais sur préproduction, puis merger après CI verte.
- V5.4 : traduire les libellés Python encore dynamiques dans
  `portal/forms.py`, `portal/models.py` et `portal/views.py`, puis implémenter
  les autres langues.

## Journal d’itération — V5.4, messages Python de l’espace pro i18n FR/EN

### Périmètre du lot

- Quatrième passe de traduction anglaise de l’espace pro : libellés et
  erreurs de `portal/forms.py`, métadonnées et choix de `portal/models.py`,
  messages, jours dynamiques, unités, exports CSV et e-mails de
  `portal/views.py`.
- `portal/context.py` est inclus uniquement pour matérialiser en `str` les
  libellés paresseux utilisés dans la salutation et le badge ambassadeur.
- Les libellés paresseux (`gettext_lazy`) sont évalués dans la langue active
  au rendu ; les codes techniques, les valeurs persistées et les unités
  personnalisées ne sont pas traduits.

### Fichiers modifiés

- `portal/forms.py` : labels, aide, choix et erreurs de validation traduits.
- `portal/models.py` : métadonnées, `TextChoices`, unités et libellés
  dynamiques traduits.
- `portal/views.py` : messages, jours, périodes, unités, en-têtes CSV et
  contenus d’e-mails traduits.
- `portal/context.py` : conversion en `str` des libellés d’activité et de
  spécialité dans la salutation et le badge ambassadeur (compatibilité
  `gettext_lazy`, sans nouvelle chaîne à traduire).
- `locale/en/LC_MESSAGES/django.po` : 619 nouvelles entrées V5.4, sans
  doublon, pour un catalogue de 2270 entrées.
- `scripts/tests_locaux/test_parcours.py` : section 46 (messages Python,
  jours, unités, pluriel de récolte, codes techniques, exports CSV FR/EN et
  non-régression du badge ambassadeur EN/FR).
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` de `portal/context.py`, `portal/forms.py`, `portal/models.py`,
  `portal/views.py` et du script de tests.
- Extraction statique à jour : 1007 appels, 827 msgids uniques, aucun appel
  dynamique et aucun msgid Python manquant dans le catalogue anglais.
- Les 619 nouvelles traductions V5.4 correspondent exactement au `.po`, sans
  doublon de `msgid` ni écart de placeholder détecté.
- Compilation locale avec `scripts/compacter_catalogues.py` : 2270 entrées,
  contrôle `.mo` OK ; lecture indépendante avec `GNUTranslations` : 619
  traductions V5.4 vérifiées, aucun écart. Le `.mo` local n’est pas destiné
  à être commité.
- La suite Django complète et les anciens contrôles Drive/pluriels déjà
  corrigés sur `dev` restent à revérifier par le check « parcours » sur la
  PR V5.4.

### Reste à faire

- Ouvrir la PR V5.4 depuis `dev` après validation explicite, puis attendre
  le check « parcours » vert avant tout merge.
- Valider le rendu anglais sur préproduction, puis implémenter les autres
  langues.

## Journal d’itération : V5.5, navigation de l’en-tête pro i18n FR/EN

### Périmètre du lot

- Cinquième passe de traduction anglaise : en-tête de navigation de
  `templates/base.html` et ses contrôles associés.
- Menus Gestion, Publications et Paramètres, bascules d’espace et de
  démonstration, mode sombre, libellés d’accessibilité et scripts du burger.
- Le bloc session, le pied de page, les autres gabarits et les autres langues
  ne sont pas modifiés dans ce lot.

### Fichiers modifiés

- `templates/base.html` : balises `{% trans %}` sur les libellés visibles,
  titres, `aria-label`, `data-libelle`, alternatives et chaînes JavaScript.
- `locale/en/LC_MESSAGES/django.po` : 20 nouvelles entrées V5.5, pour un
  catalogue de 2290 entrées ; les traductions existantes sont réutilisées.
- `scripts/tests_locaux/test_parcours.py` : section 47 (navigation pro EN/FR,
  contrôles publics EN et libellés JavaScript).
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` du script de tests.
- Audit du gabarit : 111 appels `trans`, 79 msgids uniques, aucun msgid
  manquant, balises `if`, `for` et `block` équilibrées.
- Aucun ancien libellé brut détecté dans la navigation cible.
- Compilation locale avec `scripts/compacter_catalogues.py` : 2290 entrées,
  contrôle `.mo` OK ; lecture indépendante avec `GNUTranslations` : 79
  msgids du gabarit vérifiés, aucun écart. Le `.mo` local n’est pas commité.
- La suite Django complète reste à valider par le check « parcours » en CI,
  Django n’étant pas disponible dans l’environnement local.

### Reste à faire

- Validation explicite de CartOtraC avant création de la branche, du push et
  de la PR V5.5 depuis `dev`.
- Attendre le check « parcours » vert avant tout merge, puis implémenter les
  autres langues.

## Journal d’itération : V5.6, drapeaux et catalogues des 11 langues

### Périmètre du lot

- Drapeaux du badge de langue et du sélecteur pour les 11 langues configurées :
  FR, EN, ES, OC, CA, IT, GL, PT, EU, DE et NL.
- Complément des catalogues `django.po` des 9 langues autres que FR/EN :
  1732 entrées ajoutées par langue, dont le libellé « Drapeaux : ».
- Chaque catalogue `django.po` passe ainsi à 2291 entrées ; les catalogues
  `djangojs.po` restent inchangés (91 entrées).
- Crédits et licences des GIF/SVG Wikimedia ajoutés au pied de page.

### Fichiers modifiés

- `portal/context.py` : URL des drapeaux pour les 11 langues et image transmise
  à chaque bouton du sélecteur.
- `templates/base.html` : badge avec image pour toutes les langues, icônes dans
  le sélecteur et crédits complets.
- `static/css/append.css` et `static/css/append.min.css` : styles des icônes.
- `locale/en/LC_MESSAGES/django.po` : ajout de « Drapeaux : » / "Flags:".
- `locale/{es,oc,ca,it,gl,pt,eu,de,nl}/LC_MESSAGES/django.po` : catalogues
  complétés ; quelques placeholders et libellés existants corrigés.
- `scripts/tests_locaux/test_parcours.py` : section 48 pour les drapeaux,
  les catalogues et le rendu des 9 nouvelles langues.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` de `portal/context.py` et du script de tests.
- Compilation locale avec `scripts/compacter_catalogues.py` : 20 catalogues
  relus sans écart (10 langues × `django`/`djangojs`) ; 2291 entrées `django`
  et 91 entrées `djangojs` par langue.
- Couverture : aucun msgid manquant ni msgstr vide dans les 9 catalogues
  complétés ; placeholders et balises contrôlés sans écart.
- Revue linguistique ciblée de la navigation et du pied de page : corrections
  des libellés `Trouver`, `Accueil`, `🧾 Ventes`, des placeholders `%d`, de
  `traiteur` en catalan et de l’acronyme RGPD en galicien.
- Audit du gabarit : 110 appels `trans`, 78 msgids uniques, aucun msgid
  manquant, balises `if`, `for` et `block` équilibrées.
- Classes `.btn-langue-icone` et `.drapeau-actif-image` présentes dans le CSS
  minifié. Les `.mo` locaux ne sont pas commités.
- La suite Django complète reste à valider par le check « parcours » en CI.

### Reste à faire

- Validation explicite de CartOtraC avant création de la branche, du push et
  de la PR V5.6 depuis `dev`.
- Attendre le check « parcours » vert avant tout merge, puis valider le rendu
  sur préproduction. Le déploiement AlwaysData/WSGI reste une validation
  distincte.

## Journal d’itération : V5.7, créole antillais et créole réunionnais

### Périmètre du lot

- Ajout des langues `gcf` (créole antillais, Guadeloupe/Martinique) et `rcf`
  (créole réunionnais) aux 11 langues V5.6, soit 13 langues configurées.
- Catalogues `django.po` et `djangojs.po` complets pour ces deux langues.
- Drapeaux de Guadeloupe et de La Réunion, avec leurs crédits Wikimedia.
- Le tahitien (`tah`) est exclu de ce lot : sa relecture linguistique n’est
  pas suffisamment fiable pour être livrée avec les deux créoles.

### Fichiers modifiés

- `config/settings.py` : ajout des couples `gcf` et `rcf` aux `LANGUAGES`.
- `portal/context.py` : émojis de repli et URL Wikimedia des deux drapeaux.
- `templates/base.html` : crédits Germenfer (GCF, CC BY-SA 4.0) et Ch1902
  (RCF, domaine public).
- `locale/gcf/LC_MESSAGES/{django,djangojs}.po` et
  `locale/rcf/LC_MESSAGES/{django,djangojs}.po` : catalogues régénérés et
  corrigés ; les `.mo` restent locaux et ne sont pas versionnés.
- `scripts/tests_locaux/test_parcours.py` : section 49 pour les catalogues,
  les drapeaux, les libellés et le rendu des routes `/gcf/` et `/rcf/`.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` de `config/settings.py`, `portal/context.py` et du script de
  tests.
- Audit des quatre catalogues : 2291 lignes `msgid` pour `django` (2290
  traductions plus l’en-tête) et 91 pour `djangojs` (90 traductions plus
  l’en-tête), aucun identifiant manquant ou supplémentaire, aucun msgstr vide,
  aucun doublon, aucune variable ou balise altérée.
- Compilation locale avec `scripts/compacter_catalogues.py` : quatre catalogues
  relus sans écart. Les `.mo` générés ne sont pas commités.
- Revue linguistique ciblée des libellés de navigation et des textes juridiques,
  suppression des répétitions automatiques pathologiques et harmonisation des
  termes courants. Une relecture native complète reste recommandée avant une
  diffusion large.
- La suite Django complète reste à valider par le check « parcours » en CI,
  Django n’étant pas disponible dans l’environnement local.

### Reste à faire

- Pousser uniquement les fichiers `.po` et les sources modifiés sur la branche
  `revue/v57-creoles-gcf-rcf`, puis créer la PR vers `dev`.
- Attendre le check « parcours » vert et redemander une validation explicite
  avant tout merge. Aucun déploiement AlwaysData/WSGI sans validation distincte.

## Journal d’itération : V5.8, carte de recherche et zones de langues

### Périmètre du lot

- Légende de la carte de recherche déplacée dans un bloc HTML sous la carte,
  au lieu d’un contrôle Leaflet superposé au canvas.
- Mode de visualisation actif agrandi, avec bordure et contraste renforcés.
- Fond mondial CARTO Voyager/OSM ajouté et utilisé par défaut : les étiquettes
  de pays, régions et grandes villes suivent les niveaux de zoom.
- Couche optionnelle « Zones de langues (13) » pour les langues du catalogue,
  avec visibilité synchronisée entre le contrôle Leaflet et la case sous la
  carte, contours dès le zoom 2 et étiquettes calligraphiées selon leur taille.
- GeoJSON local allégé : territories CLDR et Natural Earth pour les zones
  mondiales ; contours simplifiés et explicitement approximatifs pour les
  langues régionales et insulaires (oc, ca, gl, eu, gcf, rcf).

### Fichiers modifiés ou ajoutés

- `templates/portal/search_results.html` : bloc de légende, contrôle de
  visibilité, URL du GeoJSON et version du script portée à `v=11`.
- `static/js/search-map.js` : fond mondial, couche linguistique, seuils de
  zoom, étiquettes et déplacement de la légende.
- `static/css/carte-langues.css` : nouveau fichier de styles dédié, chargé
  uniquement par la page de recherche.
- `static/data/langues-zones.geojson` : 13 entités GeoJSON avec métadonnées,
  couleurs, positions d’étiquettes et avertissement d’approximation.
- `scripts/tests_locaux/test_parcours.py` : section 50 et mise à jour de la
  version du script dans les tests existants.
- `locale/en/LC_MESSAGES/django.po` et `djangojs.po` : libellés anglais des
  nouveaux contrôles de carte (les autres catalogues restent inchangés).
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `node --check` sur `static/js/search-map.js`.
- Validation JSON du GeoJSON : 13 fonctionnalités, géométries Polygon ou
  MultiPolygon, codes exactement `fr, en, es, oc, ca, it, gl, pt, eu, de, nl,
  gcf, rcf`.
- `py_compile` du script de tests.
- Catalogues anglais relus : `Légende`, `Langues`, `Monde (OSM/CARTO)` et
  `Zones de langues (13)` sont présents ; aucun `.mo` n’est versionné.
- La suite Django complète et le rendu Leaflet restent à valider par le check
  « parcours » en CI et une revue visuelle sur préproduction.

### Reste à faire

- Pousser la branche `revue/v58-carte-langues` depuis `dev`, créer la PR vers
  `dev`, attendre le check « parcours » vert et redemander une validation
  explicite avant tout merge. Aucun déploiement AlwaysData/WSGI sans validation
  distincte.

## Journal d’itération : V5.9, corrections de la carte de recherche

### Périmètre du lot

- Remplacer le fond CARTO Voyager, dont les tuiles affichent désormais une
  mention `APIKEY REQUIRED`, par les tuiles raster OpenStreetMap standard.
  L’URL officielle est utilisée sans clé API, avec attribution OpenStreetMap
  et lien `fixthemap` conformément à la [tile usage policy](https://operations.osmfoundation.org/policies/tiles/).
- Conserver les noms de pays, régions et grandes villes selon le zoom sur ce
  fond mondial.
- Réduire les boutons de mode de vue à un seul symbole chacun : `🚜`, `🍽️`,
  `🍾`, `🎪`, `🌍`. La distinction et l’agrandissement du mode actif sont
  conservés.
- Faire utiliser toute la largeur disponible à la légende All-in-1 au lieu de
  la limite historique de `360px` et de deux colonnes. La grille adaptative
  conserve les titres de sous-rubriques sur toute la largeur.

### Fichiers modifiés

- `static/js/search-map.js` : fond OSM officiel, libellé `Monde (OSM)` et
  icônes uniques des modes.
- `static/css/carte-langues.css` : grille All-in-1 adaptative sur toute la
  largeur.
- `templates/portal/search_results.html` : version du script portée à `v=12`.
- `locale/en/LC_MESSAGES/djangojs.po` : libellé anglais `Monde (OSM)`.
- `scripts/tests_locaux/test_parcours.py` : section 50 mise à jour et tests
  de non-régression V5.9.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `node --check` sur `static/js/search-map.js`.
- `py_compile` du script de tests.
- La suite Django complète et le rendu Leaflet restent à valider par le check
  « parcours » en CI et une revue visuelle sur préproduction.

### Reste à faire

- Pousser la branche `revue/v59-corrections-carte` depuis `dev`, créer la PR
  vers `dev`, attendre le check « parcours » vert et redemander une validation
  explicite avant tout merge. Aucun déploiement AlwaysData/WSGI sans validation
  distincte.

## Journal d’itération : V5.10, guides utilisateur public et pro

### Périmètre du lot

- Rendre les fiches d’aide existantes accessibles sous forme de pages
  complètes, sans dupliquer leur contenu ni créer de nouveaux `msgid`.
- Ajouter le guide public `/aide/`, accessible aux visiteurs et clients, et
  le guide professionnel `/espace-pro/aide/`, réservé aux comptes rattachés
  à une exploitation.
- Conserver les popups comme aide contextuelle et ajouter dans chacune un
  lien vers la page correspondante.
- Réutiliser les fragments `_fiche_aide_public.html` et `_fiche_aide_pro.html`,
  déjà balisés avec `{% trans %}` et `{% blocktranslate %}`, ainsi que le
  libellé existant `Aide du portail`.
- Activer l’exploitation par défaut dans la session lorsqu’un compte pro
  ouvre directement son guide depuis le mode Localien, afin d’afficher le
  bon vocabulaire, les bons droits et le bon nom d’espace.

### Fichiers modifiés ou ajoutés

- `portal/urls.py` : routes `aide_public` et `aide_pro` sous `i18n_patterns`.
- `portal/views.py` : vues `aide_public` et `aide_pro`, avec les protections
  `login_required` et `exploitant_requis` pour la page professionnelle.
- `templates/portal/aide_public.html` et `templates/portal/aide_pro.html` :
  nouvelles pages qui étendent `base.html` et incluent les fragments d’aide.
- `templates/base.html` : lien `Aide du portail` dans la popup, vers la page
  publique ou professionnelle selon le mode actif.
- `scripts/tests_locaux/test_parcours.py` : section 51 couvrant l’accès
  public, la traduction anglaise, la redirection anonyme et le contexte pro.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `py_compile` des vues et du script de tests.
- Aucun catalogue `.po`, `.mo` ou fichier généré modifié : les chaînes
  existantes sont réutilisées.
- La suite Django complète et le rendu des pages restent à valider par le
  check « parcours » en CI et une revue visuelle.

### Reste à faire

- Pousser la branche `revue/v510-guides-utilisateur-pro` depuis `dev`, créer
  la PR vers `dev`, attendre le check « parcours » vert et redemander une
  validation explicite avant tout merge. Aucun déploiement AlwaysData/WSGI
  sans validation distincte.

## Journal d’itération : V5.11, rendu progressif des zones de langues

### Périmètre du lot

- Afficher les grandes zones mondiales dès le zoom 2, les zones régionales
  dès le zoom 3 et les îles `gcf`/`rcf` dès le zoom 5.
- Filtrer individuellement les petits polygones pour éviter de dessiner les
  communes et micro-territoires aux zooms peu lisibles.
- Ajouter un label principal par langue et des labels secondaires pour les
  grandes parties discontinues, avec orientation plafonnée à ±25°.
- Détecter les collisions à l'écran avec `getBoundingClientRect()`, planifier
  la mise en page avec `requestAnimationFrame()` et désactiver la rotation sur
  mobile pour préserver la lisibilité.
- Utiliser le GeoJSON détaillé local, réparti en trois fichiers avec un
  manifeste fusionné par le navigateur, sans service externe au moment de
  l'affichage.

### Fichiers modifiés ou ajoutés

- `static/js/search-map.js` : rendu par zoom, métriques des polygones, labels
  principaux/secondaires, orientation et gestion des collisions.
- `static/css/carte-langues.css` : calligraphie sans cadre, style principal
  uniforme pour les labels secondaires/régionaux, contraste dark mode et
  adaptation mobile.
- `static/data/langues-zones-detaille-manifest.json` et
  `static/data/langues-zones-detaille-1.geojson` à `-3.geojson` : candidat
  détaillé des 13 langues, avec sources et limites d'approximation documentés.
- `templates/portal/search_results.html` : nouvelle URL de données et version
  de script `v=13`.
- `scripts/tests_locaux/test_parcours.py` : section 52 de non-régression V5.11.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `node --check` du JavaScript et simulation locale des zooms 2 à 7.
- Validation structurelle du GeoJSON, fusion des trois parties et contrôle
  visuel d'un aperçu matplotlib.
- `py_compile` du script de tests ; la suite Django complète, le check
  « parcours » et le rendu navigateur restent à valider en CI/revue.

### Reste à faire

- Livrer la branche `revue/v511-rendu-langues` depuis `dev`, ouvrir la PR vers
  `dev`, puis attendre le check « parcours » vert avant toute nouvelle
  validation de merge. Ne pas modifier la PR V5.10 #215. Aucun déploiement
  sans validation distincte.

## Journal d’itération : V5.12, correction des langues officielles

### Périmètre du lot

- Corriger le doublon du Brésil entre les zones « Anglais » et « Portugais » :
  le territoire `BR` appartient uniquement au groupe `off_pt`.
- Remplacer les zones de locuteurs probables des pays par les statuts CLDR
  `officialStatus` et `de_facto_official`.
- Regrouper les territoires ayant exactement le même ensemble de langues
  officielles dans des features `off_*` ; chaque territoire n'appartient qu'à
  un seul groupe.
- Conserver les co-officialités dans le libellé et les ancres `pays`, et
  marquer les langues absentes du catalogue du site avec `(nd)`.
- Conserver les six couches régionales détaillées `ca`, `gl`, `eu`, `oc`,
  `gcf` et `rcf` au-dessus des langues officielles.
- Adapter les étiquettes aux groupes `off_*` : une ancre par territoire,
  collision à l'écran et seuils de zoom selon la taille du polygone.

### Fichiers modifiés ou ajoutés

- `static/js/search-map.js` : prise en charge des groupes `off_*`, du tableau
  `pays`, des libellés `(nd)` et de la légende adaptée ; nom de couche sans
  le nombre fixe de 13.
- `static/css/carte-langues.css` : légende défilante pour les groupes et
  conservation de la calligraphie sans cadre.
- `static/data/langues-zones-detaille-manifest.json` et
  `static/data/langues-zones-detaille-1.geojson` à `-4.geojson` : 128 features,
  122 groupes officiels et six couches régionales.
- `templates/portal/search_results.html` : version de cache `v=14` et texte
  des sources CLDR/Natural Earth.
- `scripts/tests_locaux/test_parcours.py` : assertions V5.12 et non-régression
  spécifique du Brésil.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications

- `node --check` du JavaScript.
- Simulation Leaflet des zooms 2 à 7 : 128 entités, 249 anchors candidats,
  aucun chevauchement de rectangles visibles dans la simulation.
- Fusion du manifeste : quatre requêtes, 128 features, ordre préservé et
  Brésil uniquement dans `off_pt`.
- Validation GeoJSON : 237 territoires uniques, 3 493 polygones, 127 783
  positions, anneaux officiels uniques et géométries fermées.
- `py_compile` du script de tests.

### Limites et suite

- Les contours Natural Earth sont simplifiés séparément : de très petits
  artefacts de frontière peuvent subsister, notamment avec le repli 1:110m
  pour la Russie, le Canada et les États-Unis. Ils sont documentés dans les
  métadonnées et ne correspondent pas à un double affectation de territoire.
- La suite Django complète, le check « parcours » et le rendu navigateur
  restent à valider en CI/revue.
- La couche climats Köppen-Geiger n'est pas incluse dans ce correctif de
  non-régression ; elle fera l'objet d'un lot séparé validé.

### Reste à faire

- Créer une branche depuis `dev`, pousser ce lot et ouvrir une PR vers `dev`.
- Attendre le check « parcours » vert et redemander une validation explicite
  avant merge ; aucun déploiement AlwaysData/WSGI sans validation distincte.

## Journal d’itération : V5.13, ergonomie de la carte et légende

### Demande

- Filtrer la légende des langues selon l’emprise visible, ne présenter que les
  langues prises en charge et exclure les items `(nd)`.
- Nommer la couche « Zone de langue » et fournir son msgid JavaScript dans
  les catalogues des langues prises en charge.
- Placer la recherche par localisation à gauche et 🎯 🏠 🌍 à droite dans un
  bloc au-dessus de la carte, sous son titre.
- Regrouper les modes de visualisation en barre compacte en bas à gauche pour
  libérer le haut de la carte sur PC et mobile.

### Vérifications

- `node --check` de `search-map.js` et `py_compile` des tests locaux.
- Assertions V5.13 ajoutées à `scripts/tests_locaux/test_parcours.py`.
- Le check CI « parcours » et le rendu navigateur restent à valider sur la PR.

## Journal d’itération : V5.14, zones bioclimatiques et ergonomie

### Demande

- Ajouter la couche « Zones bioclimatiques » Köppen-Geiger 1976-2000,
  chargée à la demande et avec une légende limitée aux classes visibles
  dans l'emprise.
- Placer les boutons de modes de visualisation en haut centré de la carte,
  avec défilement horizontal, centrage de la vue active et roulette.
- Déplacer les contrôles + / − de zoom en bas à droite et conserver les
  outils de localisation au-dessus de la carte.
- Traduire le nom de la nouvelle couche dans les catalogues JavaScript.

### Fichiers modifiés ou ajoutés

- `static/data/zones-bioclimatiques.geojson` : 31 classes Köppen-Geiger,
  2 259 polygones MultiPolygon, métadonnées de source et licence.
- `static/js/search-map.js` : couche bioclimatique, légende selon l'emprise,
  barre de modes en haut centré et zoom en bas à droite.
- `static/css/carte-langues.css` : styles responsives de la barre, de la
  légende bioclimatique et du contrôle de zoom.
- `templates/portal/search_results.html` : URL des données, contrôle et
  légende bioclimatiques, version de cache `v=16`.
- `locale/*/LC_MESSAGES/djangojs.po` : msgid « Zones bioclimatiques » dans
  les douze catalogues pris en charge.
- `scripts/tests_locaux/test_parcours.py` : assertions de non-régression
  V5.14.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Source

- Köppen-Geiger 1976-2000, conversion de travail depuis
  `circleofconfusion/climate-map` (`topojson/1976-2000.geojson`).
- Source de référence : Banque mondiale, licence CC BY 4.0, avec attribution
  dans le template et les métadonnées du GeoJSON.

### Vérifications

- `node --check` du JavaScript et `py_compile` des tests locaux.
- Validation structurelle du GeoJSON : 31 features MultiPolygon.
- Présence unique du msgid dans les douze catalogues JavaScript.
- Empreintes Git des dix-sept fichiers poussés comparées au staging local.
- Le check CI « parcours » et le rendu navigateur restent à valider sur la PR.

### Reste à faire

- Ouvrir la PR vers `dev`, attendre le check « parcours » vert et redemander
  une validation explicite avant merge. Aucun déploiement sans validation
  distincte.


## Journal d’itération : V5.18, libellés bioclimatiques explicites

### Demande validée

- Lot 1 uniquement : rendre la légende et les info-bulles des zones
  bioclimatiques intelligibles avec des libellés de température et de
  précipitations.
- Ne pas afficher d’humidité relative, absente de la source Köppen-Geiger.
- La couche de suggestions culturales reste un lot 2 non validé.

### Fichiers modifiés

- `static/data/zones-bioclimatiques.geojson` : sept libellés simplifiés
  attribués aux 31 codes, dans les métadonnées et les propriétés des features.
- `static/js/search-map.js` : fonction `libelleBioclim`, traduction via
  `traduire`, libellé dans la légende et les info-bulles, repli sur le code.
- `static/css/carte-langues.css` : libellés longs autorisé à passer à la ligne.
- `templates/portal/search_results.html` : caches `carte-langues.css` v=19,
  `search-map.js` v=18 et GeoJSON bioclimatique v=2.
- `locale/*/LC_MESSAGES/djangojs.po` : sept msgids et traductions ajoutés
  dans les douze catalogues JavaScript.
- `scripts/tests_locaux/test_parcours.py` : section 58 V5.18 et versions de
  cache mises à jour dans les assertions existantes.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications locales

- `py_compile` du script de tests et du script de modification : OK.
- `node --check static/js/search-map.js` : OK.
- GeoJSON relu : 31 features et 31 classes avec libellé, sept libellés uniques.
- Catalogues relus : sept msgids avec traduction dans les douze langues.
- Contrôles ciblés V5.18 : OK.

### Reste à faire

- Pousser les dix-huit fichiers sur `revue/v518-legende-bioclim`.
- Ouvrir la PR vers `dev`, attendre le check « parcours » vert et redemander
  une validation explicite avant merge. Aucun déploiement sans validation
  distincte.


## Journal d’itération : V5.19, étiquettes linguistiques et navigation i18n

### Demande validée

- Ancrer les libellés des zones linguistiques dans le polygone principal
  lorsque son centroïde est intérieur, avec repli sur une ancre existante.
- Supprimer les doublons d’une même langue sur des entités contiguës.
- Garder les langues officielles horizontales ; composer les langues
  régionales en arc SVG orienté selon l’axe du polygone, avec un corps plus
  petit.
- À un changement de langue, conserver les filtres de l’URL, la position
  exacte de la page, le centre/zoom, le fond et les couches actives de carte.

### Fichiers modifiés

- `static/js/search-map.js` : point-dans-polygone, ancrage principal,
  déduplication contiguë, libellés régionaux SVG `textPath` et restauration
  de l’état Leaflet via les événements `overlayadd` existants.
- `static/css/carte-langues.css` : styles distincts officiels/régionaux,
  arc SVG, halo clair/sombre et adaptation mobile.
- `templates/base.html` : sauvegarde de la position et de la carte lors de
  la soumission des formulaires de langue, restauration globale du scroll.
- `templates/portal/search_results.html` : caches `carte-langues.css` v=20
  et `search-map.js` v=19.
- `portal/context.py` : conservation de `request.GET.urlencode()` dans les
  URL `next` du sélecteur de langue.
- `scripts/tests_locaux/test_parcours.py` : section 59 V5.19 et versions de
  cache mises à jour dans les assertions V5.18.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications locales

- `node --check static/js/search-map.js` : OK.
- `py_compile` des tests locaux et de `portal/context.py` : OK.
- Contrôles ciblés V5.19 : OK (ancrage, styles officiel/régional, SVG,
  déduplication et conservation de la query string).
- Test d’exécution Node des fonctions pures de la carte : OK.
- La suite Django complète n’a pas pu démarrer dans le sandbox (Django absent) ;
  le check CI « parcours » reste à valider sur la PR.

### Reste à faire

- Pousser les sept fichiers sur `revue/v519-etiquettes-langues-navigation`.
- Ouvrir la PR vers `dev`, attendre le check « parcours » vert et redemander
  une validation explicite avant merge. Aucun déploiement sans validation
  distincte.


## Journal d’itération : V5.20, corrections des étiquettes régionales et du footer

### Demande validée

- Corriger l’orientation des étiquettes des langues régionales sans plafonner
  l’axe réel du polygone.
- Empêcher leur débordement du polygone principal, y compris pour les formes
  concaves et les trous, avec un repli horizontal ou une réduction si nécessaire.
- Lors d’un changement de langue depuis le pied de page, restaurer réellement
  le bas de la page après le recalcul du bandeau fixe, sans restauration native
  concurrente du navigateur.

### Fichiers modifiés

- `static/js/search-map.js` : axe non plafonné, exclusion des trous, ancrage
  intérieur strict, centrage et confinement exact du rectangle, essai de
  positions intérieures et masquage si aucun rendu ne tient.
- `static/css/carte-langues.css` : centrage du libellé régional sur son ancre,
  clipping du SVG et cache passé à v=21.
- `templates/base.html` : détection du footer visible, marqueur `bas`, nettoyage
  de l’ancien indice de recherche et restauration multiple après load.
- `templates/portal/search_results.html` : caches `carte-langues.css` v=21 et
  `search-map.js` v=20.
- `scripts/tests_locaux/test_parcours.py` : section 60 V5.20 et assertions de
  cache mises à jour.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications locales

- `node --check static/js/search-map.js` : OK.
- `py_compile` des tests locaux et de `portal/context.py` : OK.
- Tests Node ciblés : ancres des six zones régionales, orientation, trous,
  rectangles intérieur/extérieur/traversant : OK.
- La suite Django complète et le rendu navigateur restent à valider par le
  check CI « parcours » et la revue de la PR.

### Reste à faire

- Pousser les six fichiers sur `revue/v520-correction-etiquettes-footer`.
- Ouvrir la PR vers `dev`, attendre le check « parcours » vert et redemander
  une validation explicite avant merge. Aucun déploiement sans validation
  distincte.


## Journal d’itération : V5.21, dissolve occitan et labels régionaux visibles

### Demande validée

- Remplacer la géométrie occitan par une union dissolve des polygones
  départementaux et communaux concernés, afin de supprimer les frontières
  internes entre territoires contigus.
- Garder les étiquettes des langues régionales visibles sur la partie du
  polygone qui reste dans l’emprise, y compris après un déplacement de la
  carte, sans les laisser déborder hors de leur géométrie.
- Conserver un libellé par partie discontinue significative, avec confinement
  dans le polygone correspondant et collision existante entre libellés.

### Fichiers modifiés

- `static/data/langues-zones-detaille-4.geojson` : géométrie occitan
  unionisée (31 polygones, frontières internes contiguës supprimées), autres
  features et propriétés conservées.
- `static/js/search-map.js` : emprise par polygone régional, specs pour les
  parties discontinues, placement dans l’intersection polygone/écran, écoute
  `move`, déduplication limitée aux entités différentes et projection du
  polygone mutualisée pendant le layout pour éviter le ralentissement.
- `templates/portal/search_results.html` : cache du manifeste des langues et
  de `search-map.js` passé à `v=21` ; le suffixe est propagé aux fragments.
- `scripts/tests_locaux/test_parcours.py` : section 61 V5.21 et assertions de
  cache JavaScript mises à jour, sans modifier les assertions CSS.
- `docs/REVUE_PARCOURS_PRO.md` : présente entrée de journal.

### Vérifications locales

- `node --check static/js/search-map.js` : OK.
- Tests Node ciblés : polygone visible, polygone partiellement visible après
  déplacement, polygone hors écran et specs des parties discontinues : OK.
- GeoJSON relu : rings fermés, aucune arête interne dupliquée, autres
  features inchangées ; les micro-interstices de jonction sont comblés tandis
  que les trous sources ou significatifs sont conservés.
- `py_compile` des tests locaux : OK. La suite Django complète, le rendu
  navigateur et le check CI « parcours » restent à valider sur la PR.

### Reste à faire

- Pousser les cinq fichiers sur `revue/v521-occitan-dissolve-labels-visibles`.
- Ouvrir la PR vers `dev`, attendre le check « parcours » vert et redemander
  une validation explicite avant merge. Aucun déploiement sans validation
  distincte.
