# Tests à froid des parcours clés

Ce dossier (volet « docs & qualité ») versionne les tests de parcours
exécutés avant chaque livraison : ils reconstruisent une base sqlite
jetable, sèment deux espaces (maraîcher et foodtruck) et vérifient
les parcours de bout en bout, sans réseau ni écriture hors du dossier.

## Exécution

Depuis la racine du dépôt, avec les dépendances du `requirements.txt`
installées :

```bash
python3 scripts/compacter_catalogues.py
python3 scripts/tests_locaux/test_parcours.py
```

- Code de sortie `0` : tout passe. `1` : au moins un échec (lignes
  « KO »).
- La base `base_test.sqlite3` est créée puis supprimée à chaque
  exécution ; les e-mails sont captés en mémoire (backend locmem),
  rien ne part réellement.

La même suite tourne automatiquement à chaque PR et poussée sur
`dev`/`main` via GitHub Actions
(`.github/workflows/tests-parcours.yml`) : une PR volet qui casse un
parcours est signalée avant la fusion.

## Ce que couvre `test_parcours.py`

1. Vitrines publiques (carte du moment, bloc « Nous trouver »,
   bandeau des créneaux).
2. Commande client + e-mail de confirmation (dont : la commande
   survit à un échec SMTP).
3. Panier passé en « prêt » + notification e-mail au client.
4. Page de recherche : données de la carte présentes, clustering câblé.
5. Photo quotidienne enrichie des statistiques (O2) : accueil et
   recherche remplissent les 13 colonnes de `StatistiqueQuotidienne`.
6. Géocodage serveur des points de livraison (O6) : un point sans
   position est géocodé depuis l'adresse, un point déjà positionné
   n'est jamais écrasé.
7. Commande sans adresse e-mail : créée normalement, aucun envoi.
8. Panier livré : e-mail « livraison faite » au client (destinataire
   et remerciement).
9. Annulation producteur : le panier passe en « annulé » avec son
   motif, la commande liée est re-passée en « annulée » et imputée au
   producteur (e-mail PANIER_ANNULE au client) ; un panier livré ne
   peut plus être annulé.
10. Commande de rattrapage `geocoder_points` (O6) : géocode les points
    sans position, ignore les points sans adresse, ne touche jamais
    les points déjà localisés.
11. Validation d'une commande par le producteur : panier numéroté créé
    et lié (statut, total, point de retrait figé), e-mail de
    confirmation avec le n° de panier.
12. Refus de commande : motif obligatoire, commande re-passée en
    « refusée » avec motif visible par le client, aucun panier créé.
13. Côté client (« Mes commandes ») : annulation d'une commande à
    valider (imputée au client, motif enregistré) ; une commande déjà
    validée par le producteur n'est plus annulable.
14. Parcours pro transverse (section 31) : pour les cinq personas du
    protocole de revue, comparaison propriétaire/membre/support du dashboard,
    de l'onboarding, des raccourcis, de l'aide, de la navigation et de
    la saisie de publication, afin d'éviter les liens vers des actions
    réservées au propriétaire.
15. Navigation pro tablette (section 32) : alignement du breakpoint
    JavaScript sur le burger à 960 px et accordéon CSS explicite sur la
    plage 821–960 px, complémentaire des règles mobile jusqu'à 820 px.
16. Commande directe mobile (section 34) : région de tableau défilable
    accessible et création d'une commande avec créneau facultatif vide.

17. Bouton de session compact (section 35) : pastille ronde de 34 px
    pour la connexion et la déconnexion, y compris à 820 px, sans
    pseudo-libellé dans le burger.

## Pourquoi le schéma portal est créé « à la main »

La migration initiale de `portal` est spécifique PostgreSQL (elle est
appliquée en production, jamais rejouable sur sqlite). Le script marque
donc `migrate portal --fake` puis crée les tables via
`connection.schema_editor().create_model()` : le modèle est la source
de vérité, la base de test reste fidèle sans migrations sqlite.

## Ajouter un parcours

Ajoutez une section numérotée dans `test_parcours.py` avec des
`check(nom, condition)` : chaque vérification apparaît au bilan final.
Un échec de test ne doit jamais refléter un problème d'environnement
(réseau, SMTP) : on simule les services (locmem, stubs) pour ne tester
que le portail lui-même.
