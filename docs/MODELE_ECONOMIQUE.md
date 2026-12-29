# Modèle économique de l'instance MonPetitProducteurLocal

> Document de cadrage (v1, décembre 2026). Les valeurs et règles
> ci-dessous constituent la référence pour les développements à
> venir (comptes, facturation, droits d'accès). Toute évolution passe
> par une mise à jour de ce document et une décision dans
> `DECISIONS.md`.

## 1. Principes

- **Gratuit pour les client·es Localiens** : créer un compte client,
  commander, suivre ses commandes et gérer ses favoris restent
  gratuits, sans limite de durée.
- **Paiement côté espaces pro** : seuls la création d'espaces pro et
  les services associés (vitrine publique, fonctionnalités métier)
  sont concernés par la monétisation.
- **La gestion des commandes/paniers** : gratuité pendant la phase
  bêta ; modèle au-delà de la première année **à décider**
  (incluse dans l'abonnement ou maintenue gratuite), arbitrage
  reporté.

## 2. Phase bêta — première année gratuite

- **Durée** : un an à compter de l'activation du compte pro
  (bêta-testeur).
- **Bénéficiaires** : profils sélectionnés par l'administration de
  l'instance, à raison d'au moins un **beta-testeur par métier**
  (maraîcher·ère, arboriculteur·rice, éleveur·euse, fromager·ère,
  apiculteur·rice, micro-brasseur·euse, conserverie, foodtruck,
  traiteur·e, restaurant, viticulteur·rice…).
- **Contenu** : accès complet et gratuit à la création d'espace pro,
  à la vitrine publique associée (listes saisonnières de produits
  mis en avant), et à la gestion des commandes/paniers.
- **Contrepartie** : engagement de retour d'usage régulier via le
  formulaire de retours intégré (axe « Vocabulaire métier »,
  « Ergonomie du dashboard », etc.).
- **Assistance** : accompagnement individualisé assuré par la
  structure admin de l'instance (paramétrage, saisie des catalogues,
  points de livraison, publication).

## 3. Après la première année — abonnement préférentiel

| Formule | Prix | Cible |
| --- | --- | --- |
| Annuel préférentiel | **100 € / an** | espace pro + vitrine publique associée + accès aux fonctionnalités métier |
| Mensuel | **10 € / mois** | même périmètre, sans engagement (reconduction mensuelle) |

- L'abonnement couvre **la création d'espace pro, la vitrine publique
  associée et l'accès aux fonctionnalités métier** (catalogues types
  par métier, jargon métier, cartes, points de livraison, créneaux,
  notifications clients, modules vitrine…).
- Les **listes saisonnières de produits mis en avant** sur la vitrine
  relèvent de l'abonnement : leur publication reste illimitée en
  volume pendant l'abonnement.
- Grille d'essai avant facturation : période d'essai à définir
  (proposition : 30 jours non prélevés à l'ouverture).

## 4. Publicité hors vitrines pro

- **Emplacements réservés** : landing page (accueil public) et page
  publique de recherche. **Jamais sur les vitrines pro**, ni sur les
  parcours de commande/panier, ni sur les tableaux de bord.
- **Cadre** : charte publicitaire restrictive
  (`docs/CHARTE_PUBLICITAIRE.md`) : concordance locale, pas de
  concurrence directe avec les espaces pro référencés, formats
  discrets, signalés, refusables.
- **Objectif** : monétisation complémentaire sans nuire à la
  navigation ni à l'expérience utilisateur : aucun interstitiel, aucune
  lecture vidéo imposée, aucun pop-up bloquant.

## 5. Règles de non-régression UX

1. Aucun encart publicitaire ne s'intercale dans un tunnel de
   commande (du choix des produits à la confirmation).
2. Les vitrines pro restent exemptes de toute publicité tierce :
   l'espace appartient au producteur.
3. Le poids des encarts (poids réseau, place visuelle) reste plafonné
   (dimensions maximales à définir lors de l'implémentation).
4. Le mode sombre et les affichages mobiles respectent la charte.

## 6. Suivi

- Décisions d'arbitrage consignées dans `docs/DECISIONS.md`.
- Ticket de suivi : issue #44 (fil de la beta v1).
