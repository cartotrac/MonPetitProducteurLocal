"""Peuple l'instance avec des espaces pro et clients de DÉMONSTRATION.

Crée des exploitations fictives — le Tarn, ses départements
limitrophes (Aveyron, Aude, Hérault, Haute-Garonne, Tarn-et-Garonne),
la Bretagne, la Loire, la Corse, La Réunion et la Martinique — avec
des catalogues MIXTES multi-catégories (issus des produits types,
dont un vignoble récoltant de démonstration),
points de livraison, créneaux, récoltes de la semaine, clients de démo
et un historique de commandes/paniers couvrant tous les statuts : de
quoi montrer le portail de bout en bout, y compris la recherche
géographique, en quelques clics.

Les espaces de démo sont identifiables partout (vignettes de recherche,
carte, fiche producteur) par un badge 🧪 DÉMO et le champ
« Espace de démonstration » (page Paramètres).

⚠️ Toutes les données sont FICTIVES : noms, SIRET (valides au format
Luhn mais inventés), adresses et coordonnées ne référencent aucune
entreprise réelle.

Usage :
    python manage.py peupler_demo            # crée si absent (idempotent)
    python manage.py peupler_demo --purge   # supprime les comptes de démo
    python manage.py peupler_demo --reset-commandes
                                           # PONCTUEL : efface TOUTES
                                           # les commandes/paniers
                                           # (comptes réels inclus)
    python manage.py peupler_demo --reset-commandes-demo
                                           # courant : efface les
                                           # commandes/paniers des
                                           # SEULS espaces de démo et
                                           # régénère le jeu
    python manage.py peupler_demo --reset-complet
                                           # GRAND NETTOYAGE : purge les
                                           # comptes de démo, efface
                                           # commandes, paniers, récoltes
                                           # et cartes de TOUS les
                                           # comptes (les comptes réels
                                           # non démo sont conservés,
                                           # vidés de leurs données),
                                           # puis repeuple le jeu

Comptes d'essai « sans engagement » (mot de passe demo1234!) :
    demo.pro     : espace producteur (La Ferme Découverte)
    demo.public  : espace client (Camille Public)

La purge efface TOUS les comptes de démo : ceux du jeu actuel, tout
compte en « demo.* » et toute exploitation marquée « démo » dans la
base (même issue d'un jeu plus ancien) — le jeu peut donc être purgé
et repeuplé à volonté.

Comptes créés (mot de passe : demo1234!) :
    Tarn        : demo.maraicher, demo.vergers, demo.fromager
    Limitrophes : demo.aveyron.eleveur, demo.aveyron.maraicher,
                  demo.aude.apiculteur, demo.herault.arboriculteur,
                  demo.toulouse.fromager, demo.montauban.maraicher
    Bretagne    : demo.brest.maraicher, demo.rennes.eleveur
    Loire       : demo.loire.maraicher, demo.loire.apiculteur
    Corse       : demo.corse.eleveur, demo.corse.fromager
    Réunion     : demo.reunion.maraicher, demo.reunion.arboriculteur
    Martinique  : demo.martinique.maraicher, demo.martinique.eleveur
    Brasseries : demo.brasserie.sor, demo.brasserie.leguer
    Foodtrucks  : demo.foodtruck.pizza.lavaur,
                  demo.foodtruck.pizza.rennes,
                  demo.foodtruck.burger.castres,
                  demo.foodtruck.sandwichs.albi,
                  demo.foodtruck.rotisseur.toulouse
    Traiteurs   : demo.traiteur.gaillac, demo.traiteur.lavaur,
                  demo.traiteur.montauban, demo.traiteur.brest,
                  demo.traiteur.rennes
    Restaurants : demo.albi.restaurant, demo.annecy.restaurant
    Nouveautés  : demo.normandie.arboriculteur,
                  demo.provence.maraicher, demo.savoie.eleveur,
                  demo.lyon.fromager, demo.gers.apiculteur,
                  demo.alsace.conserverie, demo.lille.microbrasseur,
                  demo.nice.traiteur, demo.orleans.foodtruck.burger,
                  demo.reims.foodtruck.rotisseur
    Série Tarn 100 : 44 espaces de démo couvrant tous les profils
                 d'activité, localisées dans le Tarn. Identifiants
                 de test simples : demo.maraicher, demo.arboriculteur,
                 demo.eleveur, demo.fromager, demo.apiculteur,
                 demo.microbrasseur, demo.conserverie, demo.restaurant,
                 demo.traiteur, demo.foodtruck
    Clients     : demo.cliente, demo.client
    Marchés    : jeu étendu « marchés & boutiques partagés » —
                 demo.maraicher.giroussens, demo.apiculteur.lavaur,
                 demo.arboriculteur.lavaur, demo.eleveur.lavaur
                 (marché de Lavaur), demo.fromager.gaillac,
                 demo.maraicher.gaillac (marché de Gaillac),
                 demo.conserverie.gaillac, demo.miellerie.gaillac
                 (boutique de la gare de Gaillac), demo.traiteur.castres,
                 demo.foodtruck.crepes.gaillac
"""
import datetime
from decimal import Decimal
from itertools import count

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils.text import slugify
from django.utils import timezone

from portal.models import (Bulletin, Carte, Categorie, Commande,
                           CreneauLivraison, Exploitant, LigneCarte,
                           LigneCommande, LignePanier, LigneRecolte,
                           Panier, ParametresVitrine, PointLivraison,
                           Produit, ProduitStandard, ProfilClient,
                           SemaineRecolte)

MOT_DE_PASSE_DEMO = "demo1234!"

# Tables dont les séquences (PostgreSQL) sont réalignées après un
# effacement des commandes / paniers : le compteur est repositionné
# juste après l'id le plus élevé restant en base (à 1 si la table
# est vidée) — jamais en dessous d'un id existant.
TABLES_SEQUENCE = ("portal_commande", "portal_panier",
                   "portal_lignecommande", "portal_lignepanier",
                   "portal_carte", "portal_lignecarte",
                   "portal_semainerecolte", "portal_lignerecolte")


def reinitialiser_sequences():
    """Repositionne les compteurs d'id de PostgreSQL de chaque table
    juste après l'id le plus élevé restant en base (à 1 si la table
    est vide). Un effacement partiel (--reset-commandes-demo, purge
    laissant des commandes réelles) ne peut donc JAMAIS faire
    retomber le compteur sur un id déjà utilisé : plus de collision
    « duplicate key » au repeuplement. Sans effet sur les autres SGBD."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as curseur:
        for table in TABLES_SEQUENCE:
            # Table absente (base non migrée) : ignorée sans erreur.
            curseur.execute("SELECT to_regclass(%s)", [table])
            if not curseur.fetchone()[0]:
                continue
            # table provient de TABLES_SEQUENCE (constante interne) :
            # aucune injection possible ; MAX(id) rend le réalignement
            # idempotent et sûr même sur une base non vidée.
            curseur.execute(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                "COALESCE((SELECT MAX(id) FROM " + table + "), 0) + 1, "
                "false)",
                [table])


def _siret_valide(prefixe13):
    """Complète 13 chiffres par la clé de Luhn (règle du modèle Produit
    — indices pairs doublés depuis la gauche sur 14 chiffres)."""
    total = 0
    for i, chiffre in enumerate(prefixe13):
        valeur = int(chiffre)
        if i % 2 == 0:
            valeur *= 2
            if valeur > 9:
                valeur -= 9
        total += valeur
    cle = (10 - total % 10) % 10
    return prefixe13 + str(cle)


_SIRET_SEQ = count(1)


def _ferme_spec(utilisateur, ferme, activite, mode, cp, adresse, ville,
                lat, lon, tel, description, prix_base, mix, points,
                creneaux, note_semaine, bulletin_objet, bulletin_corps,
                specialite=None, type_point=None):
    """Construit la spécification d'une ferme de démo (appel compact).
    Le préfixe SIRET (13 chiffres, clé de Luhn ajoutée ensuite) est
    dérivé du code postal + un compteur global unique."""
    return {
        "utilisateur": utilisateur, "ferme": ferme, "activite": activite,
        "mode": mode,
        "siret_prefixe": cp + "123400" + str(next(_SIRET_SEQ)).zfill(2),
        "adresse": adresse, "ville": ville, "cp": cp,
        "lat": lat, "lon": lon, "tel": tel,
        "description": description, "prix_base": prix_base, "mix": mix,
        "specialite": specialite, "type_point": type_point,
        "points": points, "creneaux": creneaux, "note_semaine": note_semaine,
        "bulletin": (bulletin_objet, bulletin_corps),
    }


A = Exploitant.Activite
M = Exploitant.ModeProduction
S = Exploitant.Specialite

# Spécialités du jeu de démo (valeurs stockées pour les métiers qui ont
# une liste — cf. Exploitant.SPECIALITES_PAR_ACTIVITE). Les foodtrucks
# portent déjà la leur dans leur spécification ; ce tableau complète
# éleveurs, traiteurs et restaurants, et rattrape le foodtruck crêpes.
SPECIALITES_DEMO = {
    # 🐄 Éleveurs — spécialité alignée sur la présentation de la ferme
    "demo.aveyron.eleveur": S.BOVINE,       # Aubrac : bœuf, agneau
    "demo.rennes.eleveur": S.BOVINE,        # veaux et bœufs de la Vilaine
    "demo.corse.eleveur": S.OVINE,          # Bergerie de Restonica
    "demo.martinique.eleveur": S.VOLAILLE,
    "demo.eleveur.lavaur": S.VOLAILLE,      # veaux et volailles de l'Agout
    "demo.savoie.eleveur": S.BOVINE,
    "demo.eleveur": S.BOVINE,               # bœuf et agneau des coteaux
    "demo.castres.eleveur": S.OVINE,        # agneau du Sidobre
    "demo.lacaune.eleveur": S.PORCINE,     # porc noir gascon
    "demo.mazamet.eleveur": S.BOVINE,       # bœuf et veau des Monts
    "demo.realmont.eleveur": S.BOVINE,      # veau et œufs du Dadou
    # 🥗 Traiteurs
    "demo.traiteur.gaillac": S.BUFFET,
    "demo.traiteur.lavaur": S.COCKTAIL,
    "demo.traiteur.montauban": S.FETES,
    "demo.traiteur.brest": S.MARITIME,
    "demo.traiteur.rennes": S.BUFFET,
    "demo.traiteur.castres": S.BUFFET,      # Le Buffet Castrais
    "demo.nice.traiteur": S.MARITIME,
    "demo.traiteur": S.FETES,               # Traiteur des Bastides
    "demo.albi.traiteur": S.CHARCUTIER,
    "demo.castres.traiteur": S.COCKTAIL,
    # 🍽️ Restaurants
    "demo.albi.restaurant": S.TERROIR,      # La Table albigeoise
    "demo.annecy.restaurant": S.MER,        # Comptoir du Lac
    "demo.restaurant": S.MARCHE,            # Le Pont Vieux
    "demo.castres.restaurant": S.BISTRO,    # Quai des Laitières
    "demo.graulhet.restaurant": S.GRILL,    # La Table du Pastel
    # 🚚 Foodtruck (cas omis de sa spécification)
    "demo.foodtruck.crepes.gaillac": S.GALETTE,
}

# Produits adaptés à la spécialité : le catalogue ÉLEVEUR du jeu de
# démo suit la spécialité de l'élevage (viandes / volaille + œufs).
CATEGORIES_SPECIALITE_ELEVEUR = {
    S.BOVINE: ["Viandes", "Œufs"],
    S.OVINE: ["Viandes"],
    S.PORCINE: ["Viandes"],
    S.VOLAILLE: ["Volaille", "Œufs"],
}


JOURS_FR = {1: "Lundi", 2: "Mardi", 3: "Mercredi", 4: "Jeudi",
            5: "Vendredi", 6: "Samedi", 7: "Dimanche"}


def _modules_demo(exploitant):
    """Modules vitrine du jeu de démonstration : bloc « À propos »
    (texte de la fiche), « Horaires » déduits des créneaux RÉELS de
    l'espace (jour, heures, point), FAQ générique et mini-carte
    (les espaces de démo sont géolocalisés). Utilisé à la création
    ET en rattrapage des espaces de démo plus anciens."""
    horaires = []
    for c in (exploitant.creneaux.all()
              .select_related("point_livraison")
              .order_by("jour", "heure_debut")):
        heures = (c.heure_debut.strftime("%H:%M") + "–"
                  + c.heure_fin.strftime("%H:%M"))
        if c.point_livraison:
            heures += " · " + c.point_livraison.nom
        horaires.append({"jour": JOURS_FR.get(c.jour, "Jour"),
                         "heures": heures})
    texte = (exploitant.description or exploitant.nom_espace).strip()
    return {
        "apropos": {"texte": texte + "\n\n🧪 Espace de démonstration : "
                     "données fictives pour découvrir le portail de "
                     "bout en bout."},
        "horaires": horaires,
        "faq": [
            {"q": "Comment passer commande ?",
             "r": "Directement sur cette vitrine : choisissez la "
                  "publication de la semaine, indiquez vos quantités "
                  "et envoyez — le producteur vous répond."},
            {"q": "Où récupérer ma commande ?",
             "r": "Aux points et créneaux affichés sur la vitrine, "
                  "selon le jour choisi."},
        ],
        "carte": True,
    }


def _type_deduit(nom):
    """Devine le type d'un point d'après son libellé (jeu de démo) :
    « Marché … » / « Halle … » → Marché, « Boutique … » → Boutique ;
    sinon le type par défaut (point de livraison)."""
    bas = nom.lower()
    if bas.startswith(("marché", "marche", "halle")):
        return PointLivraison.Type.MARCHE
    if bas.startswith("boutique"):
        return PointLivraison.Type.BOUTIQUE
    return PointLivraison.Type.LIVRAISON

FERMES = [
    # ── Tarn ──────────────────────────────────────────────────────
    {
        "utilisateur": "demo.maraicher",
        "ferme": "Les Jardins du Sor",
        "activite": A.MARAICHER, "mode": M.PERMA,
        "siret_prefixe": "8150012300003",
        "adresse": "Chemin de Gandalou", "ville": "Lavaur",
        "cp": "81500", "lat": 43.699, "lon": 1.915,
        "tel": "05 63 00 00 03",
        "description": ("Jardin maraîcher en permaculture dans la vallée "
                        "du Sor : légumes de saison, herbes aromatiques, "
                        "œufs fermiers et fruits du verger, en "
                        "distribution directe."),
        "prix_base": Decimal("2.20"),
        "mix": [
            {"activite": A.MARAICHER, "limite": 24},
            {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
             "limite": 6},
            {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2},
            {"activite": A.APICULTEUR, "limite": 3},
        ],
        "points": [
            ("Marché de Lavaur", "Place de la Halle",
             "Lavaur", "81500", 43.700, 1.900),
            ("Quai de Rabastens", "Parking des halles",
             "Rabastens", "81600", 43.820, 1.722),
        ],
        "creneaux": [(6, "08:00", "12:00", 0), (2, "17:30", "19:30", 1)],
        "note_semaine": "Arrivée des premières courges — butternut et potimarron !",
        "bulletin": ("Paniers de la semaine aux Jardins du Sor",
                     "Courges d'hiver, poireaux, choux kale et salades "
                     "d'automne. Œufs fermiers en nombre limité, "
                     "pensez à les réserver avec votre panier."),
    },
    {
        "utilisateur": "demo.vergers",
        "ferme": "Les Vergers de l'Agout",
        "activite": A.ARBORICULTEUR, "mode": M.AB,
        "siret_prefixe": "8137012340001",
        "adresse": "Chemin des Hauts, lieu-dit Las Rives",
        "ville": "Saint-Sulpice-la-Pointe", "cp": "81370",
        "lat": 43.656, "lon": 2.138,
        "tel": "05 63 00 00 01",
        "description": ("Vergers familiaux conduits en agriculture "
                        "biologique au bord de l'Agout : pommes, poires, "
                        "petits fruits et jus de la ferme, récoltés à "
                        "maturité et vendus en circuit court."),
        "prix_base": Decimal("1.90"),
        "mix": [
            {"activite": A.ARBORICULTEUR, "limite": 20},
            {"activite": A.APICULTEUR, "limite": 4},
            {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 3},
        ],
        "points": [
            ("Marché de Saint-Sulpice", "Place de la Halle",
             "Saint-Sulpice-la-Pointe", "81370", 43.660, 2.140),
            ("Place de Gaillac", "Place du marché couvert",
             "Gaillac", "81600", 43.900, 1.895),
        ],
        "creneaux": [(6, "08:30", "12:00", 0), (3, "17:00", "19:00", 1)],
        "note_semaine": "Premières pommes Gala de la saison — mûres à point !",
        "bulletin": ("Récolte de la semaine aux Vergers de l'Agout",
                     "Pommes Gala et Reinette arrivent au marché, "
                     "poires Williams à maturité. Les barquettes de "
                     "framboises partent vite : commandez tôt !"),
    },
    {
        "utilisateur": "demo.fromager",
        "ferme": "Ferme des Cabanes",
        "activite": A.FROMAGER, "mode": M.PAYSAN,
        "siret_prefixe": "8128076540002",
        "adresse": "Route de Montredon, lieu-dit Les Cabanes",
        "ville": "Réalmont", "cp": "81280",
        "lat": 43.778, "lon": 2.531,
        "tel": "05 63 00 00 02",
        "description": ("Ferme fromagère familiale en agriculture paysanne "
                        "sur les coteaux du Dadou : tomme de brebis, "
                        "fromages frais et caillé, fabrication à la ferme "
                        "en bidons de cuivre."),
        "prix_base": Decimal("4.50"),
        "mix": [
            {"activite": A.FROMAGER, "limite": 20},
            {"activite": A.APICULTEUR, "limite": 2},
            {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2},
        ],
        "points": [
            ("Halte de Réalmont", "Place de la République",
             "Réalmont", "81280", 43.775, 2.528),
            ("Marché de Castres", "Place Jean Jaurès (étal n°12)",
             "Castres", "81100", 43.605, 2.242),
        ],
        "creneaux": [(6, "09:00", "12:30", 0), (4, "16:30", "18:30", 1)],
        "note_semaine": "Tomme de brebis affinée 3 mois — stock limité.",
        "bulletin": ("Fromages de la semaine à la Ferme des Cabanes",
                     "La tomme de brebis 3 mois d'affinage est de retour ! "
                     "Fromage frais du vendredi et caillé à emporter "
                     "directement au marché."),
    },
    # ── Viticulture (nouvelle activité 🍇) ────────────────────────
    {
        "utilisateur": "demo.vigneron",
        "ferme": "Domaine de la Rive",
        "activite": A.VITICULTEUR, "mode": M.AB,
        "siret_prefixe": "8160012340005",
        "adresse": "Route de Técou, lieu-dit Les Vignes Hautes",
        "ville": "Gaillac", "cp": "81600",
        "lat": 43.897, "lon": 1.902,
        "tel": "05 63 00 00 45",
        "description": ("Vignoble familial récoltant en agriculture "
                        "biologique sur les terrasses du Tarn : cuvées "
                        "rouges, blancs secs et moelleux, effervescents "
                        "méthode traditionnelle, raisins de table et jus "
                        "de raisin, vendus au caveau et sur les marchés."),
        "prix_base": Decimal("8.50"),
        "specialite": S.ROUGE,
        "mix": [
            {"activite": A.VITICULTEUR, "limite": 12},
            {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
             "limite": 3},
        ],
        "points": [
            ("Boutique du caveau", "Route de Técou, lieu-dit Les Vignes "
             "Hautes", "Gaillac", "81600", 43.897, 1.902),
            ("Marché de Gaillac", "Place du marché couvert",
             "Gaillac", "81600", 43.900, 1.895),
        ],
        "creneaux": [(6, "10:00", "12:30", 0), (5, "16:30", "19:00", 1)],
        "note_semaine": "Cuvée rouge 2024 mise en bouteille — disponible au caveau !",
        "bulletin": ("Cuvées de la semaine au Domaine de la Rive",
                     "Le rouge 2024 arrive au caveau, le moelleux et le "
                     "pétillant naturel aussi. Raisins de table vendanges "
                     "à la boutique du caveau, jus de raisin en quantité "
                     "limitée : pensez à réserver."),
    },
    # ── Conserveries (nouvelle activité 🥫) ────────────────────────
    _ferme_spec(
        "demo.conserverie.sor", "Conserverie du Sor", A.CONSERVERIE,
        M.AB, "81500", "Le Bourg, lieu-dit Las Garrigues",
        "Giroussens", 43.832, 1.696, "05 63 00 00 21",
        "Atelier de transformation en agriculture biologique dans la "
        "vallée du Sor : confitures cuites au chaudron, bocaux de "
        "légumes, terrines et coulis, tout est fait à la ferme.",
        Decimal("4.20"),
        [{"activite": A.CONSERVERIE, "limite": 24}],
        [("Marché de Giroussens", "Place de la Halle",
          "Giroussens", "81500", 43.835, 1.690),
         ("Marché de Lavaur", "Place de la Halle",
          "Lavaur", "81500", 43.700, 1.900)],
        [(6, "08:30", "12:30", 0), (5, "16:00", "19:00", 1)],
        "Nouvelle fournée : ratatouille et confiture de figue !",
        "Bocaux de la semaine à la Conserverie du Sor",
        "Terrine de campagne, ratatouille et coulis de tomate "
        "sortent de l'atelier ; la confiture de figue part vite, "
        "pensez à réserver vos bocaux."),
    _ferme_spec(
        "demo.bretagne.conserverie", "Conserves de la Villaine",
        A.CONSERVERIE, M.PAYSAN, "35310",
        "Route de Bain, lieu-dit Le Boël",
        "Bain-de-Bretagne", 47.842, -1.682, "02 99 00 00 22",
        "Conserverie paysanne en Ille-et-Vilaine : soupes et veloutés "
        "du jardin, conserves de légumes bretons, terrines et sauces "
        " maison, cuissons de saison.",
        Decimal("4.00"),
        [{"activite": A.CONSERVERIE, "limite": 24}],
        [("Marché de Bain", "Place du Champ de Foire",
          "Bain-de-Bretagne", "35310", 47.840, -1.680)],
        [(6, "09:00", "12:30", 0)],
        "Velouté de potimarron de retour en bocal 750 g.",
        "Bocaux de la semaine aux Conserves de la Villaine",
        "Soupes d'hiver, choucroute et haricots verts en bocal, "
        "terrine de campagne de la semaine : tout est au marché de "
        "Bain dès 9 h."),
    # ── Comptes d'essai « sans engagement » ────────────────────────
    # Fermes à communiquer aux personnes qui veulent tester l'espace
    # pro sans créer leur compte : demo.pro (producteur) et
    # demo.public (client, dans CLIENTS ci-dessous).
    _ferme_spec(
        "demo.pro", "La Ferme Découverte", A.MARAICHER,
        M.AB, "81500", "Route de Sor, lieu-dit Larérou",
        "Lavaur", 43.700, 1.905, "05 63 00 00 30",
        "Ferme d'essai du portail : espace pro de démonstration à "
        "communiquer aux producteurs qui veulent tester sans créer "
        "leur compte. Maraîchage bio, paniers hebdomadaires.",
        Decimal("2.50"),
        [{"activite": A.MARAICHER, "limite": 20},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 3},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Lavaur", "Place de la Halle",
          "Lavaur", "81500", 43.700, 1.900)],
        [(6, "08:00", "12:00", 0), (3, "17:00", "19:00", 0)],
        "Semaine d'essai : salades, radis et premières courges.",
        "Paniers de la semaine à la Ferme Découverte",
        "L'espace pro de cette ferme est un compte d'essai : "
        "expérimentez librement les produits, récoltes et commandes."),
    # ── Aveyron (2) ──────────────────────────────────────────────
    _ferme_spec(
        "demo.aveyron.eleveur", "Ferme de l'Aubrac", A.ELEVEUR, M.PAYSAN,
        "12200", "Route de Laguiole, lieu-dit Coubjacou",
        "Villefranche-de-Rouergue", 44.349, 2.032, "05 65 00 00 04",
        "Élevage d'Aubrac en agriculture paysanne sur les causse : "
        "viande de bœuf et d'agneau, vente directe à la ferme et au "
        "marché de Villefranche.",
        Decimal("6.00"),
        [{"activite": A.ELEVEUR, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 3}],
        [("Marché de Villefranche", "Place de la Halle",
          "Villefranche-de-Rouergue", "12200", 44.350, 2.030)],
        [(6, "08:00", "12:00", 0)],
        "Agneaux de pâturage prêts pour les fêtes de fin d'année.",
        "Viande de la semaine à la Ferme de l'Aubrac",
        "Colis de bœuf et agneau disponibles à la ferme ; le miel de "
        "causse part vite, réservez-le avec votre colis."),
    _ferme_spec(
        "demo.aveyron.maraicher", "Les Jardins de l'Ondes", A.MARAICHER,
        M.AB, "12000", "Chemin des Berges, Vallon des Ondes",
        "Rodez", 44.561, 2.575, "05 65 00 00 05",
        "Maraîchage biologique sur les hauteurs de Rodez : légumes de "
        "saison, salades et herbes, paniers hebdomadaires.",
        Decimal("2.40"),
        [{"activite": A.MARAICHER, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché couvert de Rodez", "Place du Foirail",
          "Rodez", "12000", 44.352, 2.573)],
        [(6, "08:00", "12:30", 0), (4, "16:30", "19:00", 0)],
        "Retour des épinards d'hiver et des mâches.",
        "Paniers de la semaine aux Jardins de l'Ondes",
        "Légumes racines, choux et salades d'hiver du Rouergue. "
        "Paniers de 5 ou 8 € à retirer au Foirail."),
    # ── Aude (1) ──────────────────────────────────────────────────
    _ferme_spec(
        "demo.aude.apiculteur", "Ruchers de la Clamoux", A.APICULTEUR,
        M.AB, "11170", "Vallée de la Clamoux, lieu-dit La Prade",
        "Caunes-Minervois", 43.336, 2.531, "04 68 00 00 06",
        "Ruchers d'altitude sur les contreforts de la Montagne Noire : "
        "miels de garrigue, châtaignier et fleurs de printemps, cires "
        "et pollens, en bio.",
        Decimal("4.00"),
        [{"activite": A.APICULTEUR, "limite": 20},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits", "limite": 4}],
        [("Marché de Caunes", "Place de la Halle",
          "Caunes-Minervois", "11170", 43.335, 2.530)],
        [(3, "16:00", "19:00", 0)],
        "Récolte de miel de châtaignier — berlingots disponibles.",
        "Miel de la semaine aux Ruchers de la Clamoux",
        "Miels de garrigue et de châtaignier du Minervois, cire "
        "d'abeille et pollen frais. Vente au marché le mercredi."),
    # ── Hérault (1) ───────────────────────────────────────────────
    _ferme_spec(
        "demo.herault.arboriculteur", "Les Oliviers du Vic", A.ARBORICULTEUR,
        M.RAISONNE, "34500", "Chemin du Vic, lieu-dit Le Puech",
        "Béziers", 43.343, 3.221, "04 67 00 00 07",
        "Oliviers et vergers du Biterrois : huile d'olive de la "
        "première pression, olives de table, pêches et abricots "
        "de pleine saison, en agriculture raisonnée.",
        Decimal("2.10"),
        [{"activite": A.ARBORICULTEUR, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 3},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 3}],
        [("Les Halles de Béziers", "Place Pierre-Pascal",
          "Béziers", "34500", 43.341, 3.218)],
        [(5, "08:00", "12:00", 0)],
        "Nouvelle huile d'olive AOC — tombée début novembre.",
        "Récolte de la semaine aux Oliviers du Vic",
        "Huile d'olive nouvelle, olives cassées et pêches de vigne. "
        "Œufs du jour et miel de garrigue en complément."),
    # ── Haute-Garonne (1) ─────────────────────────────────────────
    _ferme_spec(
        "demo.toulouse.fromager", "Ferme du Lauragais", A.FROMAGER,
        M.PAYSAN, "31250", "Route de Sorèze, lieu-dit Lacombe",
        "Revel", 43.460, 2.004, "05 61 00 00 08",
        "Ferme du Lauragais au bord du lac de Saint-Ferréol : tomme de "
        "vache, fromages frais et yaourts au lait cru, fabrication "
        "à la ferme deux fois par jour.",
        Decimal("5.00"),
        [{"activite": A.FROMAGER, "limite": 18},
         {"activite": A.APICULTEUR, "limite": 2},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2}],
        [("Halle de Revel", "Place de la Halle",
          "Revel", "31250", 43.455, 2.007)],
        [(6, "09:00", "12:00", 0), (2, "17:00", "19:00", 0)],
        "Yaourts au lait cru à la vanille — fabrication du samedi.",
        "Fromages de la semaine à la Ferme du Lauragais",
        "Tomme de vache du Lauragais, fromage frais et yaourts. "
        "La traite du soir, c'est à 17 h : venez y goûter !"),
    # ── Tarn-et-Garonne (1) ───────────────────────────────────────
    _ferme_spec(
        "demo.montauban.maraicher", "Jardins du Tarn-et-Garonne",
        A.MARAICHER, M.PERMA, "82000", "Chemin de Sapiac",
        "Montauban", 44.017, 1.355, "05 63 00 00 09",
        "Maraîchage en permaculture dans la plaine du Tarn : légumes "
        "de saison, aromatiques et petits fruits, paniers et marché "
        "de Montauban.",
        Decimal("2.30"),
        [{"activite": A.MARAICHER, "limite": 18},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits", "limite": 5},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Sapiac", "Marché couvert de Sapiac",
          "Montauban", "82000", 44.012, 1.348)],
        [(6, "08:00", "12:00", 0), (3, "16:30", "19:00", 0)],
        "Choux-fleurs et brocolis — pleine saison.",
        "Paniers de la semaine aux Jardins du Tarn-et-Garonne",
        "Légumes d'automne de la plaine : choux, poireaux, salades. "
        "Pommes et poires du verger en supplément du panier."),
    # ── Bretagne (2) ──────────────────────────────────────────────
    _ferme_spec(
        "demo.brest.maraicher", "Jardins de l'Élorn", A.MARAICHER, M.AB,
        "29000", "Route de Landerneau, lieu-dit Kerivad",
        "Quimper", 47.996, -4.108, "02 98 00 00 10",
        "Maraîchage bio en bord d'Élorn : choux-fleurs, artichauts, "
        "poireaux et pommes de terre de primeur, le goût du "
        "littoral breton.",
        Decimal("2.60"),
        [{"activite": A.MARAICHER, "limite": 20},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 3},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Quimper", "Place du Jubilé",
          "Quimper", "29000", 47.997, -4.100)],
        [(5, "08:00", "12:30", 0)],
        "Artichauts bretons primeurs — arrive en quantité cette semaine.",
        "Paniers de la semaine aux Jardins de l'Élorn",
        "Choux-fleurs, artichauts et poireaux du Finistère. Œufs "
        "de pleines mer du vendredi, beurre demi-sel de la ferme."),
    _ferme_spec(
        "demo.rennes.eleveur", "Ferme de la Vilaine", A.ELEVEUR, M.RAISONNE,
        "35600", "Les Rives de la Vilaine, lieu-dit Tréhan",
        "Redon", 47.652, -2.083, "02 99 00 00 11",
        "Élevage bovin en agriculture raisonnée dans la vallée de la "
        "Vilaine : veaux, bœufs et porc de la ferme, colis et "
        "vente directe.",
        Decimal("5.80"),
        [{"activite": A.ELEVEUR, "limite": 18},
         {"activite": A.FROMAGER, "limite": 5}],
        [("Marché de Redon", "Place de la République",
          "Redon", "35600", 47.650, -2.080)],
        [(6, "08:30", "12:30", 0)],
        "Colis de bœuf : commandes avant le vendredi midi.",
        "Viande de la semaine à la Ferme de la Vilaine",
        "Colis de bœuf et de veau de la vallée de la Vilaine ; "
        "tomme fermière et fromage frais en complément du colis."),
    # ── Loire (2) ─────────────────────────────────────────────────
    _ferme_spec(
        "demo.loire.maraicher", "Jardins du Gier", A.MARAICHER, M.PERMA,
        "42400", "Rue du Gier, lieu-dit Montferré",
        "Saint-Chamond", 45.473, 4.522, "04 77 00 00 12",
        "Maraîchage en permaculture dans la vallée du Gier : légumes "
        "de saison et aromatiques, paniers hebdomadaires à "
        "Saint-Chamond et Saint-Étienne.",
        Decimal("2.50"),
        [{"activite": A.MARAICHER, "limite": 18},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits", "limite": 5},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Saint-Chamond", "Place de la Halle",
          "Saint-Chamond", "42400", 45.470, 4.530),
         ("Marché de Saint-Étienne", "Grand Marché de Carnot",
          "Saint-Étienne", "42000", 45.439, 4.387)],
        [(6, "08:00", "12:00", 0), (5, "08:00", "12:00", 1)],
        "Cardons et blettes du Gier, spécialités foréziennes.",
        "Paniers de la semaine aux Jardins du Gier",
        "Légumes de la vallée du Gier : cardons, blettes, poireaux. "
        "Pommes du Pilat et miel de sapin en supplément."),
    _ferme_spec(
        "demo.loire.apiculteur", "Ruchers du Pilat", A.APICULTEUR, M.AB,
        "42220", "Route du Pilat, lieu-dit Les Sellières",
        "Bourg-Argental", 45.322, 4.292, "04 77 00 00 13",
        "Ruchers d'altitude dans le parc naturel du Pilat : miels de "
        "sapin, d'acacia et de montagne, gelée royale et propolis, "
        "en agriculture biologique.",
        Decimal("5.20"),
        [{"activite": A.APICULTEUR, "limite": 20},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits", "limite": 4}],
        [("Marché de Bourg-Argental", "Place de la Halle",
          "Bourg-Argental", "42220", 45.320, 4.290)],
        [(3, "16:00", "19:00", 0)],
        "Miel de sapin du Pilat — récolte d'altitude exceptionnelle.",
        "Miel de la semaine aux Ruchers du Pilat",
        "Miels de sapin et d'acacia du massif du Pilat, pollen et "
        "propolis. Pommes des vergers voisins en supplément."),
    # ── Corse (2) ─────────────────────────────────────────────────
    _ferme_spec(
        "demo.corse.eleveur", "Bergerie de Restonica", A.ELEVEUR, M.PAYSAN,
        "20250", "Route de la Restonica, lieu-dit Talcu",
        "Corte", 42.309, 9.148, "04 95 00 00 14",
        "Bergerie transhumante de la vallée de la Restonica : agneaux "
        "de lait, brocciu et charcuterie de montagne, les saveurs "
        "de la Corse de l'intérieur.",
        Decimal("7.00"),
        [{"activite": A.ELEVEUR, "limite": 18},
         {"activite": A.FROMAGER, "limite": 6},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Corte", "Place Paoli",
          "Corte", "20250", 42.306, 9.150)],
        [(5, "08:00", "12:00", 0)],
        "Brocciu frais de la traite du matin — du mardi au vendredi.",
        "Produits de la semaine à la Bergerie de Restonica",
        "Brocciu AOP, agneau de lait et figatellu de la vallée. "
        "Miel de maquis de nos ruchers d'altitude en supplément."),
    _ferme_spec(
        "demo.corse.fromager", "Fromagerie de Balagne", A.FROMAGER, M.AB,
        "20260", "Route de Calenzana, lieu-dit Spano",
        "Calvi", 42.569, 8.762, "04 95 00 00 15",
        "Fromagerie de brebis en Balagne, entre mer et montagne : "
        "tomme corse, brin d'amour et fromages frais, en "
        "agriculture biologique.",
        Decimal("6.50"),
        [{"activite": A.FROMAGER, "limite": 18},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2}],
        [("Port de Calvi", "Quai des Pêcheurs (étal été)",
          "Calvi", "20260", 42.570, 8.760)],
        [(6, "09:00", "12:30", 0)],
        "Brin d'amour affiné 2 mois — lot limité.",
        "Fromages de la semaine à la Fromagerie de Balagne",
        "Tomme corse et brin d'amour de la Balagne, fromage frais "
        "du vendredi. Œufs de la ferme voisine en supplément."),
    # ── La Réunion (2) ────────────────────────────────────────────
    _ferme_spec(
        "demo.reunion.maraicher", "Légumes des Hauts", A.MARAICHER, M.AB,
        "97410", "Chemin des Manguiers, Les Savannahs",
        "Saint-Pierre", -21.339, 55.478, "06 92 00 00 16",
        "Maraîchage bio sur les hauts de Saint-Pierre : chouchous, "
        "brèdes, piments et légumes créoles, paniers du terroir "
        "réunionnais.",
        Decimal("3.00"),
        [{"activite": A.MARAICHER, "limite": 20},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits", "limite": 5}],
        [("Marché forain de Saint-Pierre", "Terrain de l'Est",
          "Saint-Pierre", "97410", -21.340, 55.480)],
        [(6, "07:00", "11:00", 0), (3, "16:00", "18:00", 0)],
        "Chouchous des hauts — pleine récolte cette semaine.",
        "Paniers de la semaine aux Légumes des Hauts",
        "Brèdes songes, chouchous, piments et légumes créoles de "
        "La Réunion. Mangues et ananas Victoria du jardin en "
        "supplément du panier."),
    _ferme_spec(
        "demo.reunion.arboriculteur", "Vanilleraie de Sainte-Suzanne",
        A.ARBORICULTEUR, M.RAISONNE, "97441", "Chemin de la Vanilleraie",
        "Sainte-Suzanne", -20.906, 55.612, "06 92 00 00 17",
        "Vanilleraie et verger tropical au pied de la Rivière du "
        "Mât : gousses de vanille Bourbon, ananas Victoria et "
        "fruits de la passion, préparés à la ferme.",
        Decimal("3.50"),
        [{"activite": A.ARBORICULTEUR, "limite": 15},
         {"activite": A.APICULTEUR, "limite": 3}],
        [("Marché de Saint-André", "Champ Bazar",
         "Saint-André", "97490", -20.960, 55.650)],
        [(5, "07:30", "11:30", 0)],
        "Ananas Victoria mûres — récolte du jeudi.",
        "Récolte de la semaine à la Vanilleraie de Sainte-Suzanne",
        "Gousses de vanille Bourbon préparées à la ferme, ananas "
        "Victoria et fruits de la passion. Miel de fleurs tropicales "
        "des ruches du jardin."),
    # ── Martinique (2) ────────────────────────────────────────────
    _ferme_spec(
        "demo.martinique.maraicher", "Jardins Créoles du Lamentin",
        A.MARAICHER, M.AB, "97232", "Route de Duclos, lieu-dit La Jetée",
        "Le Lamentin", 14.610, -60.941, "06 96 00 00 18",
        "Maraîchage bio en plein cœur de la Martinique : ignames, "
        "dachines, christophines et légumes créoles, paniers "
        "ékotè et marché du Lamentin.",
        Decimal("3.20"),
        [{"activite": A.MARAICHER, "limite": 18},
         {"activite": A.APICULTEUR, "limite": 3}],
        [("Marché du Lamentin", "Place du Marché Couvert",
          "Le Lamentin", "97232", 14.608, -60.939)],
        [(6, "07:00", "11:00", 0), (4, "15:30", "18:00", 0)],
        "Ignames pays — récolte fraîche du jour.",
        "Paniers de la semaine aux Jardins Créoles",
        "Ignames, dachines, christophines et légumes créoles du "
        "Lamentin. Miel de fleurs de canne des ruches de la "
        "habitation voisine."),
    _ferme_spec(
        "demo.martinique.eleveur", "Élevage des Trois-Îlets",
        A.ELEVEUR, M.PAYSAN, "97229", "Route d'Anse à l'Âne",
        "Les Trois-Îlets", 14.541, -61.031, "06 96 00 00 19",
        "Élevage paysan face à la baie de Fort-de-France : porc "
        "créole, volailles de plein air et produits de la ferme "
        "transformés sur place.",
        Decimal("5.50"),
        [{"activite": A.ELEVEUR, "limite": 16},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché des Trois-Îlets", "Place des Artisans",
          "Les Trois-Îlets", "97229", 14.540, -61.035)],
        [(5, "08:00", "12:00", 0)],
        "Poulets de plein air — commande avant le jeudi.",
        "Produits de la semaine à l'Élevage des Trois-Îlets",
        "Porc créole, volailles de plein air et boudin de la "
        "ferme. Miel de forêt tropicale en supplément du colis."),
    # ── Micro-brasseries (mode boutique / stock à date) ───────────
    _ferme_spec(
        "demo.brasserie.sor", "Brasserie du Sor", A.MICRO_BRASSEUR, M.AB,
        "81600", "Route de Cordes, lieu-dit Les Chais",
        "Gaillac", 43.898, 1.898, "05 63 00 00 20",
        "Micro-brasserie bio au bord du Sor : blondes, ambrées, IPA et "
        "bières de saison brassées en petits lots, fûts et bouteilles "
        "en vente directe à la boutique de la brasserie.",
        Decimal("4.00"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 18},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique de la brasserie", "Route de Cordes",
          "Gaillac", "81600", 43.897, 1.899),
         ("Marché de Gaillac", "Place du marché couvert",
          "Gaillac", "81600", 43.900, 1.895)],
        [(5, "16:00", "19:30", 0), (6, "08:30", "12:30", 1)],
        "Nouvelle IPA aux houblons du Tarn — série limitée !",
        "Bières de la semaine à la Brasserie du Sor",
        "L'IPA aux houblons locaux arrive en fûts et en bouteilles ; "
        "la rousse de garde et la blanche restent disponibles toute la "
        "semaine en boutique. Miel de bruyère de la ferme voisine."),
    _ferme_spec(
        "demo.brasserie.leguer", "Brasserie du Léguer", A.MICRO_BRASSEUR,
        M.RAISONNE, "22300", "Quai du Léguer, zone du Rosmeur",
        "Lannion", 48.732, -3.478, "02 96 00 00 21",
        "Micro-brasserie lannionnaise en agriculture raisonnée : "
        "blondes et brunes maltées, weizen épicée et stout au blé noir, "
        "fûts 20 L pour les Associations et bouteilles en boutique.",
        Decimal("4.20"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 18},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique de la brasserie", "2 quai du Léguer",
          "Lannion", "22300", 48.733, -3.477)],
        [(3, "15:00", "19:00", 0), (5, "15:00", "19:00", 0)],
        "Stout au blé noir : le lot de novembre arrive en boutique.",
        "Bières de la semaine à la Brasserie du Léguer",
        "Blonde, ambrée et weizen en bouteilles et en fûts ; le stout "
        "au blé noir arrive mercredi. Miel de sarrasin des ruches de "
        "la baie de Lannion en complément."),
    # ── Foodtrucks 🚚 : emplacements du soir, spécialité au camion ─
    _ferme_spec(
        "demo.foodtruck.pizza.lavaur", "Pizza Vago", A.FOODTRUCK,
        M.RAISONNE, "81500", "Place de la Halle (parking nord)",
        "Lavaur", 43.700, 1.918, "05 63 00 00 41",
        "Camion pizza du centre de Lavaur : pâte fraîche du jour, "
        "cuisson au feu de bois, margherita, reine et 4 fromages, "
        "menus du soir et desserts maison.",
        Decimal("9.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place de la Halle", "Place de la Halle",
          "Lavaur", "81500", 43.700, 1.900),
         ("Quai de Rabastens", "Parking des halles",
          "Rabastens", "81600", 43.820, 1.722)],
        [(4, "18:00", "21:30", 0), (5, "18:00", "22:00", 0),
         (6, "11:00", "14:00", 0)],
        "Spécial 4 fromages : le bleu d'Auvergne arrive au camion.",
        "Au camion cette semaine",
        "Pizzas au feu de bois jeudi et vendredi soir place de la "
        "Halle, samedi midi aussi. Menu enfant disponible.",
        specialite=Exploitant.Specialite.PIZZA,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.foodtruck.pizza.rennes", "Fornu Pizza Truck", A.FOODTRUCK,
        M.CONV, "35000", "Place Sainte-Anne (jeudi soirs)",
        "Rennes", 48.110, -1.678, "02 99 00 00 41",
        "Camion pizza rennais : pâtes maturées 48 h, produits bretons "
        "(andouille, emmental de Bretagne), menus et boissons locales.",
        Decimal("9.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place Sainte-Anne", "Place Sainte-Anne",
          "Rennes", "35000", 48.109, -1.679),
         ("Marché des Lices", "Marché des Lices",
          "Rennes", "35000", 48.110, -1.672)],
        [(4, "18:00", "22:00", 0), (6, "10:00", "14:00", 1)],
        "La pizza aux andouilles de Guémené revient ce week-end.",
        "Fornu : pizzas du week-end",
        "Jeudi soir place Sainte-Anne, dimanche midi aux Lices. "
        "Pâtes maturées 48 h, cuisson 90 secondes.",
        specialite=Exploitant.Specialite.PIZZA,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.foodtruck.burger.castres", "Burger du Dadou", A.FOODTRUCK,
        M.RAISONNE, "81100", "Parking de la Rouère",
        "Castres", 43.605, 2.240, "05 63 00 00 42",
        "Burger gourmand castrais : viande du Tarn, frites maison "
        "coupées minute, cheddar affiné et burger végétarien.",
        Decimal("9.50"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Parking de la Rouère", "Parking de la Rouère",
          "Castres", "81100", 43.604, 2.241)],
        [(4, "18:00", "22:00", 0), (5, "18:00", "22:00", 0)],
        "Double burger : le cheddar affiné 6 mois est de retour.",
        "Burger du Dadou : cette semaine",
        "Jeudi et vendredi soir, parking de la Rouère. Frites maison "
        "et limonade artisanale du Tarn.",
        specialite=Exploitant.Specialite.BURGER,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.foodtruck.sandwichs.albi", "Le Camion Gourmand",
        A.FOODTRUCK, M.CONV, "81000", "Place du Vigan (midi)",
        "Albi", 43.930, 2.150, "05 63 00 00 43",
        "Sandwichs et plats du jour à Albi : pain de la boulangerie "
        "voisine, produits du marché, kebab agneau et poulet, wrap du "
        "moment et barquettes à emporter.",
        Decimal("9.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place du Vigan", "Place du Vigan",
          "Albi", "81000", 43.929, 2.148)],
        [(3, "11:30", "14:30", 0), (6, "11:30", "15:00", 0),
         (5, "18:30", "22:00", 0)],
        "Plat du jour vendredi : confit de canard et pommes sarlaises.",
        "Le Camion Gourmand : menus de la semaine",
        "Sandwichs le midi en semaine et samedi, plat du jour en "
        "barquette, et le vendredi soir c'est kebab !",
        specialite=Exploitant.Specialite.SANDWICHS,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.foodtruck.rotisseur.toulouse", "Rôti-Route",
        A.FOODTRUCK, M.RAISONNE, "31000", "Allées Jean-Jaurès",
        "Toulouse", 43.595, 1.444, "05 61 00 00 44",
        "Rôtisseur ambulant : poulets fermiers des Landes rôtis sur "
        "place, pommes de terre au gras de volaille, gratins et "
        "plats familiaux à emporter.",
        Decimal("11.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Allées Jean-Jaurès", "Allées Jean-Jaurès",
          "Toulouse", "31000", 43.595, 1.440),
         ("Emplacement Capitole", "Place du Capitole",
          "Toulouse", "31000", 43.604, 1.444)],
        [(5, "17:00", "21:00", 0), (6, "10:30", "13:30", 1)],
        "Ce samedi au Capitole : poulets fermiers et gratin dauphinois.",
        "Rôti-Route : rôtisserie du week-end",
        "Vendredi soir allées Jean-Jaurès, samedi midi place du "
        "Capitole. Poulets fermiers des Landes, rôtis devant vous.",
        specialite=Exploitant.Specialite.ROTISSEUR,
        type_point=PointLivraison.Type.EMPLACEMENT),
    # ── Traiteurs 🥗 : boutique en centre-ville, plats du jour ─────
    _ferme_spec(
        "demo.traiteur.gaillac", "Saveurs du Girou", A.TRAITEUR,
        M.RAISONNE, "81600", "5 rue des Abattoirs",
        "Gaillac", 43.920, 1.894, "05 63 00 00 51",
        "Traiteur gaillacois : terrines et pâtés maison, plats "
        "cuisinés du terroir, salades composées et menus du jour à "
        "emporter ou à déguster sur place.",
        Decimal("8.00"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique Saveurs du Girou", "5 rue des Abattoirs",
          "Gaillac", "81600", 43.900, 1.896),
         ("Marché couvert de Gaillac", "Place du marché couvert",
          "Gaillac", "81600", 43.900, 1.895)],
        [(2, "09:00", "18:00", 0), (6, "08:00", "12:30", 1)],
        "Terrine de lièvre : la fournée de samedi arrive en boutique.",
        "La semaine chez Saveurs du Girou",
        "Menus du jour en boutique du mardi au samedi, terrines et "
        "pâtés frais, plats cuisinés pour la famille.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.traiteur.lavaur", "La Table de Lavaur", A.TRAITEUR,
        M.CONV, "81500", "12 rue Alsace-Lorraine",
        "Lavaur", 43.700, 1.905, "05 63 00 00 52",
        "Traiteur lavaurais : plats cuisinés de saison, volailles du "
        "Tarn, gratins et desserts maison, formules midi et plateaux "
        "pour les familles.",
        Decimal("8.50"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique La Table de Lavaur", "12 rue Alsace-Lorraine",
          "Lavaur", "81500", 43.700, 1.905)],
        [(2, "10:00", "19:00", 0), (4, "10:00", "19:00", 0),
         (6, "09:00", "13:00", 0)],
        "Cassoulet maison : cuite du mercredi, à réserver !",
        "Chez La Table de Lavaur",
        "Cassoulet du mercredi, poulet fermier du vendredi, et le "
        "plat du jour chaque midi en boutique.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.traiteur.montauban", "Montauban Gourmand", A.TRAITEUR,
        M.RAISONNE, "82000", "18 rue de la République",
        "Montauban", 43.999, 1.352, "05 63 00 00 53",
        "Traiteur montalbanais : spécialités du Sud-Ouest, confits, "
        "terrines et pâtés, menus du jour et buffets pour vos "
        "réceptions.",
        Decimal("8.00"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique Montauban Gourmand", "18 rue de la République",
          "Montauban", "82000", 43.998, 1.350),
         ("Marché de Montauban", "Place du marché couvert",
          "Montauban", "82000", 44.015, 1.353)],
        [(2, "09:00", "18:30", 0), (6, "08:00", "13:00", 1),
         (6, "15:00", "19:00", 0)],
        "Confit de canard : le lot du mois est arrivé.",
        "La semaine chez Montauban Gourmand",
        "Menus du jour en boutique, confits et terrines du "
        "Sud-Ouest, plateaux repas et buffets sur commande.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.traiteur.brest", "Armor Traiteur", A.TRAITEUR,
        M.CONV, "29200", "24 rue de Siam",
        "Brest", 48.390, -4.486, "02 98 00 00 54",
        "Traiteur brestois : poissons et fruits de mer cuisinés, "
        "terrines marines, plats du jour et plateaux pour vos "
        "apéritifs et repas de famille.",
        Decimal("8.50"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique Armor Traiteur", "24 rue de Siam",
          "Brest", "29200", 48.389, -4.487)],
        [(2, "09:30", "19:00", 0), (5, "09:30", "19:00", 0),
         (6, "09:30", "18:00", 0)],
        "Terrine de saumon aux algues : nouvelle fournée vendredi.",
        "Armor Traiteur : la semaine iodée",
        "Poissons cuisinés, terrines marines et plateaux de fruits "
        "de mer sur commande, boutique rue de Siam.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.traiteur.rennes", "Traiteur Rennais", A.TRAITEUR,
        M.RAISONNE, "35000", "8 rue Saint-Michel",
        "Rennes", 48.110, -1.680, "02 99 00 00 55",
        "Traiteur rennais : galettes garnies, plats bretons "
        "cuisinés, gratins et desserts maison, formules midi et "
        "buffets pour toutes les occasions.",
        Decimal("8.00"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique Traiteur Rennais", "8 rue Saint-Michel",
          "Rennes", "35000", 48.110, -1.681),
         ("Marché des Lices", "Marché des Lices",
          "Rennes", "35000", 48.110, -1.672)],
        [(2, "09:00", "18:30", 0), (6, "08:30", "13:30", 1)],
        "Far aux pruneaux : le quatre-quarts du samedi.",
        "Traiteur Rennais : menus de la semaine",
        "Plats bretons cuisinés en boutique rue Saint-Michel, "
        "stand au marché des Lices le samedi matin.",
        type_point=PointLivraison.Type.BOUTIQUE),
    # ── MARCHÉ PARTAGÉ de Lavaur : quatre pros déclarent LE MÊME
    #    marché sous des noms DIFFÉRENTS et à quelques dizaines de
    #    mètres d'écart — le mode 🎪 Marchés & Boutiques doit les
    #    regrouper en UNE fiche (nom le plus probable, horaires
    #    fusionnés, liste des producteurs). ────────────────────────
    _ferme_spec(
        "demo.maraicher.giroussens", "Jardins du Girou", A.MARAICHER,
        M.AB, "81500", "Chemin de Lasbordes, lieu-dit Pourque",
        "Giroussens", 43.833, 1.698, "05 63 00 00 61",
        "Petit jardin maraîcher bio sur les coteaux du Girou : "
        "légumes de saison, salades et aromatiques, paniers "
        "hebdomadaires et stand du samedi à Lavaur.",
        Decimal("2.30"),
        [{"activite": A.MARAICHER, "limite": 16},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché couvert de Lavaur", "Place de la Halle",
          "Lavaur", "81500", 43.701, 1.901)],
        [(6, "08:00", "12:30", 0)],
        "Salades d'automne et radis noir du Girou.",
        "Paniers de la semaine aux Jardins du Girou",
        "Légumes des coteaux du Girou, stand au marché couvert "
        "de Lavaur le samedi matin. Miel de la ferme voisine en "
        "supplément."),
    _ferme_spec(
        "demo.apiculteur.lavaur", "Ruchers de l'Agout", A.APICULTEUR,
        M.AB, "81500", "Route de Toulouse, lieu-dit La Vauré",
        "Lavaur", 43.706, 1.921, "05 63 00 00 62",
        "Ruchers fixes entre Agout et Dadou : miels de fleurs, "
        "de châtaignier et de garrigue, pollens et cires, "
        "stand de la halle de Lavaur chaque samedi.",
        Decimal("4.50"),
        [{"activite": A.APICULTEUR, "limite": 10},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 3}],
        [("Halle de Lavaur", "Place de la Halle",
          "Lavaur", "81500", 43.699, 1.902)],
        [(6, "08:30", "12:30", 0)],
        "Miel de châtaignier de l'automne — berlingots disponibles.",
        "Miels de la semaine aux Ruchers de l'Agout",
        "Miel de châtaignier et pollen frais à la halle de "
        "Lavaur samedi matin. Pommes du verger voisin en "
        "supplément."),
    _ferme_spec(
        "demo.arboriculteur.lavaur", "Les Noyers de l'Agout",
        A.ARBORICULTEUR, M.RAISONNE, "81500",
        "Chemin des Noyeraies, lieu-dit Lagarrigue",
        "Lavaur", 43.692, 1.888, "05 63 00 00 63",
        "Noyeraie et verger au bord de l'Agout : noix fraîches, "
        "pommes, poires et jus pressé à la ferme, vente au "
        "marché hebdomadaire de Lavaur.",
        Decimal("2.80"),
        [{"activite": A.ARBORICULTEUR, "limite": 14},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché hebdo de Lavaur", "Esplanade de la Halle",
          "Lavaur", "81500", 43.698, 1.903)],
        [(6, "08:00", "12:00", 0)],
        "Noix fraîches de la première récolte — cassettes de 1 kg.",
        "Récolte de la semaine aux Noyers de l'Agout",
        "Noix fraîches, pommes et jus pressé au marché de "
        "Lavaur le samedi. Miel de tilleul des ruches du coteau."),
    _ferme_spec(
        "demo.eleveur.lavaur", "Élevage de l'Agout", A.ELEVEUR,
        M.PAYSAN, "81500", "Route de Sor, lieu-dit Engalès",
        "Lavaur", 43.710, 1.905, "05 63 00 00 64",
        "Élevage de veaux et volailles en agriculture paysanne "
        "dans la plaine de l'Agout : colis de viande, poulets "
        "fermiers et œufs, étal du samedi à Lavaur.",
        Decimal("5.50"),
        [{"activite": A.ELEVEUR, "limite": 12},
         {"activite": A.FROMAGER, "limite": 3}],
        [("Marché de la Halle", "Place de la Halle",
          "Lavaur", "81500", 43.702, 1.898)],
        [(6, "08:30", "12:30", 0)],
        "Poulets fermiers du lundi : à réserver avant vendredi soir.",
        "Viande de la semaine à l'Élevage de l'Agout",
        "Colis de veau, poulets fermiers et œufs à l'étal du "
        "marché de Lavaur. Tomme de la ferme voisine en "
        "supplément."),
    # ── MARCHÉ PARTAGÉ de Gaillac + BOUTIQUE PARTAGÉE de la gare :
    #    deux pros au marché couvert, deux pros à la boutique de la
    #    gare — deux clusters distincts à fusionner séparément. ────
    _ferme_spec(
        "demo.fromager.gaillac", "Tomme de Gaillac", A.FROMAGER,
        M.PAYSAN, "81600", "Route de Toulouse, lieu-dit La Rivalie",
        "Gaillac", 43.895, 1.885, "05 63 00 00 65",
        "Ferme laitière et fromagerie du Gaillacois : tomme de "
        "vache, fromages frais et yaourts au lait cru, stand du "
        "marché couvert de Gaillac.",
        Decimal("4.80"),
        [{"activite": A.FROMAGER, "limite": 12},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2}],
        [("Marché couvert de Gaillac", "Place du marché couvert",
          "Gaillac", "81600", 43.899, 1.896)],
        [(6, "08:30", "12:30", 0), (3, "16:30", "19:00", 0)],
        "Tomme de vache affinée 2 mois — le lot de novembre.",
        "Fromages de la semaine à la Tomme de Gaillac",
        "Tomme de vache et fromages frais au marché couvert de "
        "Gaillac, mercredi soir et samedi matin. Œufs de la "
        "ferme en supplément."),
    _ferme_spec(
        "demo.maraicher.gaillac", "Paniers du Tarn", A.MARAICHER,
        M.PERMA, "81600", "Chemin de Rieux, lieu-dit Les Pradets",
        "Gaillac", 43.905, 1.880, "05 63 00 00 66",
        "Maraîchage en permaculture sur les rives du Tarn : "
        "légumes de plein champ et sous serre, paniers "
        "hebdomadaires et stand du grand marché de Gaillac.",
        Decimal("2.40"),
        [{"activite": A.MARAICHER, "limite": 16},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 4}],
        [("Grand Marché de Gaillac", "Place du marché couvert",
          "Gaillac", "81600", 43.901, 1.894)],
        [(6, "08:00", "12:30", 0), (4, "17:00", "19:30", 0)],
        "Pleines saison des poireaux et premières mâches.",
        "Paniers de la semaine aux Paniers du Tarn",
        "Légumes de saison du Tarn au grand marché de Gaillac "
        "samedi matin, retrait des paniers jeudi soir aussi. "
        "Pommes du verger en supplément."),
    _ferme_spec(
        "demo.conserverie.gaillac", "Bocaux du Ségala", A.CONSERVERIE,
        M.AB, "81600", "Route de la Gare, lieu-dit Le Colombié",
        "Gaillac", 43.900, 1.883, "05 63 00 00 67",
        "Atelier de bocaux bio du Ségala : soupes, terrines, "
        "confitures et conserves de légumes, en vente à la "
        "boutique de la gare de Gaillac et au marché.",
        Decimal("4.30"),
        [{"activite": A.CONSERVERIE, "limite": 14}],
        [("Boutique de la Gare", "2 place de la Gare",
          "Gaillac", "81600", 43.898, 1.890),
         ("Marché couvert de Gaillac", "Place du marché couvert",
          "Gaillac", "81600", 43.900, 1.895)],
        [(3, "15:00", "19:00", 0), (6, "08:30", "12:30", 1)],
        "Velouté de potimarron et confiture de coing du moment.",
        "Bocaux de la semaine aux Bocaux du Ségala",
        "Soupes, terrines et confitures à la boutique de la "
        "gare de Gaillac ; étal au marché couvert le samedi."),
    _ferme_spec(
        "demo.miellerie.gaillac", "Ruchers de la Gare", A.APICULTEUR,
        M.AB, "81600", "Avenue de la Gare, lieu-dit Las Crozes",
        "Gaillac", 43.896, 1.885, "05 63 00 00 68",
        "Miellerie de la gare : miels toutes fleurs, gelée royale "
        "et cires façonnées, vente en boutique à la gare de "
        "Gaillac et au marché couvert.",
        Decimal("4.60"),
        [{"activite": A.APICULTEUR, "limite": 10},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 3}],
        [("Boutique gare de Gaillac", "4 place de la Gare",
          "Gaillac", "81600", 43.8975, 1.8905),
         ("Marché de Gaillac (halle)", "Place du marché couvert",
          "Gaillac", "81600", 43.9005, 1.8955)],
        [(2, "14:00", "18:30", 0), (6, "09:00", "12:30", 1)],
        "Gelée royale fraîche de la semaine — pots de 30 g.",
        "Miels de la semaine aux Ruchers de la Gare",
        "Miels toutes fleurs et gelée royale à la boutique de "
        "la gare ; pommes et poires du Gaillacois en supplément."),
    # ── Restauration : un traiteur de plus (boutique Castres) et un
    #    foodtruck de plus (emplacements de Gaillac) — les libellés
    #    « 📜 Cartes » du menu Publications se testent dessus. ──────
    _ferme_spec(
        "demo.traiteur.castres", "Le Buffet Castrais", A.TRAITEUR,
        M.RAISONNE, "81100", "6 rue de la Mairie",
        "Castres", 43.606, 2.241, "05 63 00 00 69",
        "Traiteur castrais : volailles du Tarn et farcis de "
        "saison, terrines, gratins et menus du jour à emporter "
        "en boutique au cœur de Castres.",
        Decimal("8.20"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique Le Buffet Castrais", "6 rue de la Mairie",
          "Castres", "81100", 43.6055, 2.2405)],
        [(2, "09:30", "18:30", 0), (5, "09:30", "18:30", 0),
         (6, "09:00", "13:00", 0)],
        "Farcis de saison : courgons du jardin et chair à saucisse.",
        "Chez Le Buffet Castrais",
        "Menus du jour en boutique, volailles farcies du week-end "
        "et terrines maison, à emporter rue de la Mairie.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.foodtruck.crepes.gaillac", "Crêpes du Vieux Gaillac",
        A.FOODTRUCK, M.CONV, "81600",
        "Place de la Libération (soirs de marché)",
        "Gaillac", 43.899, 1.893, "05 63 00 00 70",
        "Camion crêpes et galettes de sarrasin du vieux "
        "Gaillac : pâte du moment, cidre du coin et desserts "
        "de la ferme, place de la Libération.",
        Decimal("7.50"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement place de la Libération",
          "Place de la Libération",
          "Gaillac", "81600", 43.899, 1.893)],
        [(5, "18:00", "22:30", 0), (6, "11:00", "14:00", 0)],
        "Galette complète au bleu de la tomme de Gaillac.",
        "Au camion cette semaine",
        "Galettes de sarrasin et crêpes maison vendredi soir et "
        "samedi midi place de la Libération, cidre doux du coin.",
        type_point=PointLivraison.Type.EMPLACEMENT),

    # ── Nouveautés régionales : dix pros diversifiés pour couvrir
    #    tous les cas d'usage — récoltes publiées ou « à publier »
    #    (maraîcher, arboriculteur), boutiques avec ou sans stock
    #    publié (éleveur, fromager, apiculteur, conserverie,
    #    micro-brasseur), cartes saisonnières ou annuelles, lignes
    #    avec ou sans stock (traiteur, foodtrucks). ───────────────
    _ferme_spec(
        "demo.normandie.arboriculteur", "Vergers du Pays d'Auge",
        A.ARBORICULTEUR, M.AB, "27210",
        "Route des Vergers, lieu-dit Le Clos",
        "Beaumont-en-Auge", 49.283, 0.156, "02 31 00 00 81",
        "Pommeraie du Pays d'Auge en agriculture biologique : "
        "pommes à couteau, poires, jus pressés à la ferme et "
        "cidre doux, vendus directement au verger et au marché.",
        Decimal("2.10"),
        [{"activite": A.ARBORICULTEUR, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 4}],
        [("Marché de Beaumont", "Place du marché",
          "Beaumont-en-Auge", "27210", 49.283, 0.155),
         ("Verger du Clos", "Route des Vergers",
          "Beaumont-en-Auge", "27210", 49.284, 0.157)],
        [(6, "09:00", "12:30", 0), (5, "15:30", "18:30", 1)],
        "Premières poires Passe-Crassane de la saison.",
        "Récolte de la semaine aux Vergers du Pays d'Auge",
        "Pommes Royal Gala et jus frais au marché de Beaumont ; "
        "premières poires Passe-Crassane du verger, à réserver "
        "avec votre panier."),
    _ferme_spec(
        "demo.provence.maraicher", "Les Terrasses du Mistral",
        A.MARAICHER, M.PERMA, "84120",
        "Chemin des Restanques, lieu-dit Les Terrès",
        "Pertuis", 43.692, 5.506, "04 90 00 00 82",
        "Jardin maraîcher en permaculture sur les terrasses du "
        "Luberon : légumes de soleil, herbes de Provence et "
        "melons de Cavaillon, en vente directe au marché.",
        Decimal("2.40"),
        [{"activite": A.MARAICHER, "limite": 24},
         {"activite": A.APICULTEUR, "limite": 3}],
        [("Marché de Pertuis", "Place Jean Jaurès",
          "Pertuis", "84120", 43.692, 5.504),
         ("Ferme des Terrasses", "Chemin des Restanques",
          "Pertuis", "84120", 43.690, 5.509)],
        [(6, "08:00", "12:30", 0), (3, "16:30", "19:00", 1)],
        "Melons de Cavaillon à maturité — les derniers de la saison !",
        "Paniers de la semaine aux Terrasses du Mistral",
        "Tomates cœur de bœuf, courgettes rondes et melons mûrs "
        "au marché de Pertuis ; aubergines grillées à la ferme "
        "mercredi soir."),
    _ferme_spec(
        "demo.savoie.eleveur", "Ferme des Bauges",
        A.ELEVEUR, M.PAYSAN, "73000",
        "Route du Semnoz, lieu-dit Le Cotterg",
        "Chambéry", 45.564, 5.918, "04 79 00 00 83",
        "Élevage de tarines et d'abondances en pays de Savoie : "
        "tome des Bauges au lait cru, viande de boucherie et "
        "charcuterie de montagne, tout est fait à la ferme.",
        Decimal("5.20"),
        [{"activite": A.ELEVEUR, "limite": 24}],
        [("Marché de Chambéry", "Place des Éléphants",
          "Chambéry", "73000", 45.566, 5.920),
         ("Ferme du Cotterg", "Route du Semnoz",
          "Chambéry", "73000", 45.559, 5.922)],
        [(2, "08:30", "12:30", 0), (5, "16:00", "19:00", 1)],
        "Tome des Bauges d'affinage 5 semaines — arrivage du jeudi.",
        "Produits de la semaine à la Ferme des Bauges",
        "Tome au lait cru et caillettes de savoie au marché de "
        "Chambéry ; la boutique de la ferme est ouverte vendredi "
        "de 16 h à 19 h.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.lyon.fromager", "Fromagerie des Monts d'Or",
        A.FROMAGER, M.AB, "69250",
        "Route de Poleymieux, lieu-dit La Cave",
        "Saint-Cyr-au-Mont-d'Or", 45.812, 4.826, "04 78 00 00 84",
        "Fromagerie fermière des Monts d'Or en agriculture "
        "biologique : saint-marcellin, rigottes et tomme de "
        "vache, affinées dans la cave de la maison.",
        Decimal("4.80"),
        [{"activite": A.FROMAGER, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de la Croix-Rousse", "Boulevard de la Croix-Rousse",
          "Lyon", "69001", 45.772, 4.828),
         ("Cave des Monts d'Or", "Route de Poleymieux",
          "Saint-Cyr-au-Mont-d'Or", "69250", 45.813, 4.825)],
        [(2, "08:00", "12:30", 0), (5, "15:00", "19:00", 1)],
        "Saint-marcellin frais du jour — affinage 8 jours.",
        "Fromages de la semaine à la Fromagerie des Monts d'Or",
        "Saint-marcellin et rigottes au marché de la Croix-Rousse ; "
        "la cave de la ferme ouvre vendredi après-midi pour les "
        "tomes affinées 3 mois.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.gers.apiculteur", "Ruchers de l'Adour",
        A.APICULTEUR, M.RAISONNE, "32000",
        "Chemin des Tilleuls, lieu-dit Houeillat",
        "Auch", 43.646, 0.586, "05 62 00 00 85",
        "Miellerie gersoise entre Adour et collines : miels "
        "toutes fleurs, de chêne et de fleur d'acacia, pollen "
        "frais et propolis, récoltés sur les coteaux du Gers.",
        Decimal("6.50"),
        [{"activite": A.APICULTEUR, "limite": 24}],
        [("Marché d'Auch", "Place de la Libération",
          "Auch", "32000", 43.647, 0.586),
         ("Miellerie de l'Adour", "Chemin des Tilleuls",
          "Auch", "32000", 43.644, 0.588)],
        [(4, "08:00", "12:30", 0), (5, "15:30", "18:30", 1)],
        "Miel de chêne du printemps — pots de 500 g en stock.",
        "Miels de la semaine aux Ruchers de l'Adour",
        "Miel de chêne et pollen frais au marché d'Auch ; fleur "
        "d'acacia en quantité limitée à la miellerie vendredi.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.alsace.conserverie", "Conserverie du Kochersberg",
        A.CONSERVERIE, M.PAYSAN, "67370",
        "Rue du Village, lieu-dit Le Fgout",
        "Truchtersheim", 48.832, 7.598, "03 88 00 00 86",
        "Atelier alsacien du Kochersberg : choucroute cuite au "
        "fût, baeckeoffe en bocal, terrines et tartes maison, "
        "cuissons de saison à l'ancienne.",
        Decimal("4.60"),
        [{"activite": A.CONSERVERIE, "limite": 24}],
        [("Marché de Truchtersheim", "Place de la Mairie",
          "Truchtersheim", "67370", 48.833, 7.597),
         ("Atelier du Kochersberg", "Rue du Village",
          "Truchtersheim", "67370", 48.831, 7.599)],
        [(3, "08:30", "12:00", 0), (5, "16:00", "18:30", 1)],
        "Baeckeoffe du mois : la fournée sort vendredi.",
        "Bocaux de la semaine à la Conserverie du Kochersberg",
        "Choucroute au fût et baeckeoffe en bocal au marché de "
        "Truchtersheim ; terrine de gibier en édition limitée "
        "à l'atelier.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.lille.microbrasseur", "Brasserie du Beffroi",
        A.MICRO_BRASSEUR, M.RAISONNE, "59000",
        "Rue des Canonniers, entrepôt 12",
        "Lille", 50.629, 3.057, "03 20 00 00 87",
        "Micro-brasserie lilloise : blondes des Flandres, ambrée "
        "au malt caramalt et bière de garde traditionnelle, en "
        "fûts 20 L pour les associations et bouteilles à la brasserie.",
        Decimal("4.30"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 18},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Brasserie du Beffroi", "Rue des Canonniers",
          "Lille", "59000", 50.630, 3.058),
         ("Marché de Wazemmes", "Place de la Nouvelle Aventure",
          "Lille", "59000", 50.627, 3.052)],
        [(3, "15:00", "19:30", 0), (2, "08:00", "13:00", 1)],
        "Ambrée caramalmalt du mois — fûts et bouteilles à la brasserie.",
        "Bières de la semaine à la Brasserie du Beffroi",
        "Blonde des Flandres et bière de garde à la brasserie ; "
        "ambrée caramalt en fûts 20 L pour les associations, "
        "retrait mardi et mercredi.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.nice.traiteur", "Traiteur du Vieux Nice",
        A.TRAITEUR, M.CONV, "06300",
        "12 rue Sainte-Réparate",
        "Nice", 43.696, 7.265, "04 93 00 00 88",
        "Traiteur niçois du Vieux Nice : socca, pissaladière, "
        "petits farcis et salade niçoise à emporter, huile "
        "d'olive de la maison et tourtes de saison.",
        Decimal("8.90"),
        [{"activite": A.TRAITEUR, "limite": 12}],
        [("Boutique du Vieux Nice", "12 rue Sainte-Réparate",
          "Nice", "06300", 43.696, 7.264)],
        [(2, "09:00", "18:30", 0), (3, "09:00", "18:30", 0),
         (4, "09:00", "18:30", 0), (5, "09:00", "18:30", 0),
         (6, "09:00", "13:00", 0)],
        "Petits farcis niçois : la fournée du matin sort à 11 h.",
        "Chez le Traiteur du Vieux Nice",
        "Socca chaude et pissaladière tous les midis, tourte de "
        "bles à la boutique rue Sainte-Réparate.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.orleans.foodtruck.burger", "Burger sur Loire",
        A.FOODTRUCK, M.RAISONNE, "45000",
        "Place du Martroi (soirs et midi)",
        "Orléans", 47.902, 1.904, "02 38 00 00 89",
        "Camion burger orléanais : bœuf du Loiret, cheddar "
        "affiné, frites maison et sauce secrète de la maison, "
        "place du Martroi midi et soir.",
        Decimal("9.80"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement place du Martroi", "Place du Martroi",
          "Orléans", "45000", 47.902, 1.903),
         ("Quai du Châtelet", "Quai du Châtelet",
          "Orléans", "45000", 47.901, 1.905)],
        [(2, "11:30", "14:00", 0), (4, "18:00", "22:00", 0),
         (5, "11:30", "14:00", 1)],
        "Le double cheddar du mois est de retour au camion !",
        "Au camion cette semaine chez Burger sur Loire",
        "Burgers du bœuf du Loiret midi et soir place du "
        "Martroi ; frites maison et sauce secrète, sans oublier "
        "le cheddar affiné.",
        specialite=Exploitant.Specialite.BURGER,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.reims.foodtruck.rotisseur", "Rôtisserie de Champagne",
        A.FOODTRUCK, M.CONV, "51100",
        "Place d'Erlon (parking sud)",
        "Reims", 49.258, 4.031, "03 26 00 00 90",
        "Camion rôtissoire rémois : poulets de Champagne dorés "
        "à la broche, pommes grenaille confites et jus rôti, "
        "place d'Erlon du mercredi au samedi.",
        Decimal("11.50"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement place d'Erlon", "Place d'Erlon",
          "Reims", "51100", 49.258, 4.030),
         ("Croix Rouge", "Place de la Croix-Rouge",
          "Reims", "51100", 49.271, 4.027)],
        [(3, "11:00", "14:00", 0), (5, "11:00", "14:00", 0),
         (6, "11:00", "14:30", 1)],
        "Poulets de Champagne à la broche — arrivage du mercredi.",
        "Au camion cette semaine, Rôtisserie de Champagne",
        "Poulets rôtis et grenailles confites mercredi et "
        "vendredi place d'Erlon, samedi à la Croix Rouge ; "
        "jus rôti offert avec chaque poulet.",
        specialite=Exploitant.Specialite.ROTISSEUR,
        type_point=PointLivraison.Type.EMPLACEMENT),

    # ── Restaurants : cartes catégorisées (entrées, plats, desserts…)
    _ferme_spec(
        "demo.albi.restaurant", "La Table albigeoise",
        A.RESTAURANT, M.RAISONNE, "81000",
        "12 rue des Lozerettes",
        "Albi", 43.933, 2.148, "05 63 00 00 91",
        "Table albigeoise de saison : le garde-manger du Tarn en "
        "assiettes — légumes du terroir, farce albigeoise revisité, "
        "croustade aux pommes de la maison, midi et soir sauf lundi.",
        Decimal("16.00"),
        [{"activite": A.RESTAURANT, "limite": 24}],
        [("Restaurant — 12 rue des Lozerettes",
          "12 rue des Lozerettes", "Albi", "81000", 43.933, 2.147)],
        [(2, "12:00", "14:00", 0), (3, "12:00", "14:00", 0),
         (4, "19:00", "21:30", 0), (5, "12:00", "14:00", 0),
         (6, "12:00", "14:00", 0)],
        "La croustade aux pommes du chef est de retour à la carte !",
        "Au restaurant La Table albigeoise",
        "Carte de saison renouvelée : farce albigeoise, croustade "
        "maison, légumes des maraîchers du Tarn — service midi et "
        "soir, rue des Lozerettes.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.annecy.restaurant", "Le Comptoir du Lac",
        A.RESTAURANT, M.AB, "74000",
        "3 quai des Clarisses",
        "Annecy", 45.899, 6.129, "04 50 00 00 92",
        "Comptoir lacustre auvergnat-savoyard : filets du lac "
        "fumés, diots de Savoie, tartiflette de saison et "
        "escalope de tomme, quai des Clarisses face au canal.",
        Decimal("14.50"),
        [{"activite": A.RESTAURANT, "limite": 24}],
        [("Restaurant — 3 quai des Clarisses",
          "3 quai des Clarisses", "Annecy", "74000", 45.899, 6.128)],
        [(3, "12:00", "14:30", 0), (4, "12:00", "14:30", 0),
         (5, "12:00", "14:30", 0), (5, "19:00", "22:00", 0),
         (6, "12:00", "14:30", 0)],
        "Arrivage de tomme de chèvre : l'escalope du mois change.",
        "Au Comptoir du Lac, Annecy",
        "Diots, tartiflette et filets du lac sur le quai des "
        "Clarisses ; carte bio et de saison, terrasse au canal.",
        type_point=PointLivraison.Type.BOUTIQUE),

    # ------------------------------------------------------------------
    # Série « Tarn 100 » : 44 nouvelles fermes de démo localisées dans
    # le Tarn, couvrant tous les profils d'activité, dont 8 comptes de
    # test à identifiants simples (demo.<metier>) pour les parcours
    # de gestion d'espace pro.
    # ------------------------------------------------------------------
    _ferme_spec(
        "demo.arboriculteur", "Le Verger des Coteaux", A.ARBORICULTEUR,
        M.AB, "81700", "Lieu-dit Les Coteaux",
        "Saïx", 43.657, 2.099, "05 63 00 00 51",
        "Pommes, poires et jus pressés à la ferme de Saïx ; reine "
        "des reinettes, cloche du Tarn et compotes maison.",
        Decimal("2.60"),
        [{"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 16},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique du Verger", "Lieu-dit Les Coteaux",
          "Saïx", "81700", 43.655, 2.101),
         ("Marché de Lavaur", "Place de la Halle",
          "Lavaur", "81500", 43.786, 1.918)],
        [(3, "16:30", "19:30", 0), (6, "08:00", "12:30", 1)],
        "Arrivage de reinettes : les compotes maison sont de retour.",
        "Le Verger des Coteaux : infos de la semaine",
        "Boutique à la ferme mercredi soir et marché de Lavaur "
        "samedi matin ; pommes, poires et jus frais de la presse."),
    _ferme_spec(
        "demo.eleveur", "Élevage des Coteaux de l'Agout", A.ELEVEUR,
        M.PAYSAN, "81300", "Route de Giroussens, lieu-dit En Gabach",
        "Graulhet", 43.767, 2.047, "05 63 00 00 52",
        "Bœuf et agneau des coteaux de l'Agout, élevés sur place "
        "près de Graulhet ; colis de viande à la demande.",
        Decimal("9.00"),
        [{"activite": A.ELEVEUR, "limite": 18},
         {"activite": A.FROMAGER, "categorie": "Fromages", "limite": 3}],
        [("Boutique de la Ferme", "Route de Giroussens",
          "Graulhet", "81300", 43.766, 2.045),
         ("Marché de Graulhet", "Place de l'Hôtel-de-Ville",
          "Graulhet", "81300", 43.768, 2.048)],
        [(5, "17:00", "19:30", 0), (6, "08:00", "12:00", 1)],
        "Colis de bœuf : pensez à commander avant jeudi soir.",
        "Élevage des Coteaux de l'Agout",
        "Viande de bœuf et d'agneau des coteaux ; boutique à la "
        "ferme vendredi soir et marché de Graulhet le samedi."),
    _ferme_spec(
        "demo.apiculteur", "Ruchers du Dadou", A.APICULTEUR,
        M.AB, "81500", "Lieu-dit Le Moulinas",
        "Ambres", 43.790, 1.940, "05 63 00 00 53",
        "Miels toutes fleurs, châtaignier et tilleul des vallées du "
        "Dadou ; pollen frais et cire de la miellerie d'Ambres.",
        Decimal("7.50"),
        [{"activite": A.APICULTEUR, "limite": 14}],
        [("Boutique du Rucher", "Lieu-dit Le Moulinas",
          "Ambres", "81500", 43.791, 1.942)],
        [(2, "17:00", "19:00", 0), (5, "17:00", "19:00", 0)],
        "Miellée de châtaignier : pots disponibles la semaine prochaine.",
        "Ruchers du Dadou : miel de la semaine",
        "Miel toutes fleurs, châtaignier et pollen frais ; vente au "
        "rucher mardi et vendredi soirs."),
    _ferme_spec(
        "demo.microbrasseur", "Brasserie de la Vère", A.MICRO_BRASSEUR,
        M.AB, "81170", "Route du Causse, lieu-dit La Serre",
        "Cordes-sur-Ciel", 43.920, 1.939, "05 63 00 00 54",
        "Blondes, ambrées et blanches bio de la vallée de la Vère, "
        "brassées à Cordes-sur-Ciel avec l'orge de Gaillac.",
        Decimal("4.20"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 15}],
        [("Boutique de la Brasserie", "Route du Causse",
          "Cordes-sur-Ciel", "81170", 43.919, 1.937),
         ("Marché de Cordes", "Place de la Halle",
          "Cordes-sur-Ciel", "81170", 43.920, 1.939)],
        [(4, "16:00", "19:00", 0), (6, "09:00", "12:30", 1)],
        "Nouvelle cuvée : l'Ambrée du Ciel, brassée à l'orge de Gaillac.",
        "Brasserie de la Vère",
        "Bières bio de la vallée de la Vère ; boutique jeudi soir "
        "et marché de Cordes le samedi matin."),
    _ferme_spec(
        "demo.conserverie", "Conserverie de la Montagne", A.CONSERVERIE,
        M.PAYSAN, "81240", "Avenue des Thermes, lieu-dit Le Suc",
        "Lacaune-les-Bains", 43.713, 2.718, "05 63 00 00 55",
        "Jambons, terrines et confits du pays de Lacaune ; "
        "charcuterie sèche de la Montagne Noire, fabrication sur place.",
        Decimal("5.80"),
        [{"activite": A.CONSERVERIE, "limite": 20}],
        [("Boutique des Thermes", "Avenue des Thermes",
          "Lacaune-les-Bains", "81240", 43.712, 2.716),
         ("Marché de Lacaune", "Place de la Halle",
          "Lacaune", "81240", 43.710, 2.717)],
        [(3, "10:00", "18:00", 0), (6, "08:30", "12:00", 1)],
        "Terrine de sanglier de la Montagne Noire : production limitée.",
        "Conserverie de la Montagne",
        "Jambons et terrines du pays de Lacaune ; boutique et "
        "marché de Lacaune le samedi matin."),
    _ferme_spec(
        "demo.restaurant", "Le Pont Vieux", A.RESTAURANT,
        M.RAISONNE, "81000", "10 rue de la République",
        "Albi", 43.928, 2.148, "05 63 00 00 56",
        "Cuisine tarnaise face à la cathédrale : cassoulet, "
        "confits et desserts du terroir albigeois.",
        Decimal("16.00"),
        [{"activite": A.RESTAURANT, "limite": 22}],
        [("Restaurant — 10 rue de la République",
          "10 rue de la République", "Albi", "81000", 43.928, 2.146)],
        [(3, "12:00", "14:00", 0), (4, "12:00", "14:00", 0),
         (5, "12:00", "14:00", 0), (5, "19:00", "21:30", 0),
         (6, "12:00", "14:00", 0)],
        "Cassoulet maison tous les vendredis : pensez à réserver.",
        "Le Pont Vieux : menu de la semaine",
        "Cuisine tarnaise face au Pont Vieux ; terrasse midi et "
        "soir en saison.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.traiteur", "Traiteur des Bastides", A.TRAITEUR,
        M.RAISONNE, "81500", "5 place Saint-Alary",
        "Lavaur", 43.786, 1.918, "05 63 00 00 57",
        "Plats cuisinés, plateaux de réception et buffets du "
        "terroir lavaurais, préparés à la commande.",
        Decimal("12.00"),
        [{"activite": A.TRAITEUR, "limite": 18}],
        [("Traiteur — 5 place Saint-Alary",
          "5 place Saint-Alary", "Lavaur", "81500", 43.785, 1.916)],
        [(2, "09:00", "18:30", 0), (4, "09:00", "18:30", 0),
         (5, "09:00", "19:00", 0), (6, "09:00", "12:30", 0)],
        "Menus de fête : commandez vos plateaux avant le mercredi.",
        "Traiteur des Bastides",
        "Plats cuisinés, plateaux de réception et buffets ; "
        "cuisine du terroir lavaurais.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.foodtruck", "Le Camion du Tarn", A.FOODTRUCK,
        M.CONV, "81000",
        "Place du Vigan (midi), parking de la Piscine (soir)",
        "Albi", 43.930, 2.150, "05 63 00 00 58",
        "Burgers du Tarn, frites maison et limonades "
        "artisanales ; midi place du Vigan, soir parking de la piscine.",
        Decimal("10.50"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place du Vigan", "Place du Vigan",
          "Albi", "81000", 43.929, 2.148),
         ("Emplacement Parking de la Piscine", "Rue de la Piscine",
          "Albi", "81000", 43.927, 2.141)],
        [(3, "11:30", "14:30", 0), (5, "18:00", "22:00", 1),
         (6, "11:30", "15:00", 0)],
        "Le burger albigeois revient vendredi avec ses frites maison.",
        "Le Camion du Tarn",
        "Burgers, frites maison et limonades ; midi place du "
        "Vigan, soir parking de la piscine.",
        specialite=Exploitant.Specialite.BURGER,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.albi.maraicher", "Les Jardins du Tarn", A.MARAICHER,
        M.AB, "81000", "Route de Cordes, lieu-dit Las Gals",
        "Albi", 43.935, 2.131, "05 63 00 00 59",
        "Légumes de pleine terre de l'Albigeois, paniers bio "
        "hebdomadaires et herbes aromatiques de la ferme.",
        Decimal("3.50"),
        [{"activite": A.MARAICHER, "limite": 24}],
        [("Marché couvert d'Albi", "Place Jean-Jaurès",
          "Albi", "81000", 43.928, 2.147),
         ("Boutique Route de Cordes", "Route de Cordes",
          "Albi", "81000", 43.935, 2.132)],
        [(3, "16:00", "19:00", 1), (6, "08:00", "12:00", 0)],
        "Premières courges butternut de la saison cette semaine.",
        "Les Jardins du Tarn : paniers de la semaine",
        "Légumes de pleine terre de l'Albigeois ; marché couvert "
        "samedi matin, boutique mercredi soir."),
    _ferme_spec(
        "demo.castres.maraicher", "Maraîchage de l'Agout", A.MARAICHER,
        M.AB, "81100", "Chemin des Rives",
        "Castres", 43.607, 2.237, "05 63 00 00 60",
        "Légumes de saison en agriculture biologique sur les "
        "rives de l'Agout, à deux pas de Castres.",
        Decimal("3.20"),
        [{"activite": A.MARAICHER, "limite": 22}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241),
         ("Boutique des Rives", "Chemin des Rives",
          "Castres", "81100", 43.607, 2.236)],
        [(4, "16:30", "19:00", 1), (6, "08:30", "12:30", 0)],
        "Tomates anciennes et basilic en cette fin de saison.",
        "Maraîchage de l'Agout",
        "Légumes bio des rives de l'Agout ; marché de Castres et "
        "boutique jeudi soir."),
    _ferme_spec(
        "demo.gaillac.maraicher", "Ferme du Vignon", A.MARAICHER,
        M.AB, "81600", "Lieu-dit Le Vignon",
        "Gaillac", 43.898, 1.897, "05 63 00 00 61",
        "Légumes et miel du vignoble gaillacois, cultivés entre "
        "vignes et vergers au bord du Vignon.",
        Decimal("3.40"),
        [{"activite": A.MARAICHER, "limite": 20},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché de Gaillac", "Place de la Halle",
          "Gaillac", "81600", 43.899, 1.893)],
        [(5, "16:00", "19:30", 0), (6, "08:00", "12:00", 0)],
        "Salades, radis rose ; miel de la ferme aussi au marché.",
        "Ferme du Vignon",
        "Légumes et miel du vignoble gaillacois, marché de "
        "Gaillac vendredi soir et samedi matin."),
    _ferme_spec(
        "demo.graulhet.maraicher", "Le Plateau du Pastel", A.MARAICHER,
        M.AB, "81300", "Route du Pastel",
        "Graulhet", 43.770, 2.050, "05 63 00 00 62",
        "Maraîchage biologique sur les terres du pastel "
        "graulhetois ; légumes de plein champ et sous serre.",
        Decimal("3.00"),
        [{"activite": A.MARAICHER, "limite": 18}],
        [("Marché de Graulhet", "Place de l'Hôtel-de-Ville",
          "Graulhet", "81300", 43.768, 2.048)],
        [(2, "16:30", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Poireaux et choux : vente mardi soir et samedi matin.",
        "Le Plateau du Pastel",
        "Légumes bio du pays de Cocagne, marché de Graulhet "
        "mardi soir et samedi matin."),
    _ferme_spec(
        "demo.mazamet.maraicher", "Les Jardins de la Montagne",
        A.MARAICHER, M.AB, "81200",
        "Route de Labruguière, lieu-dit Caux",
        "Mazamet", 43.500, 2.402, "05 63 00 00 63",
        "Légumes de montagne cultivés en bio au pied de la "
        "Montagne Noire, près de Mazamet.",
        Decimal("3.80"),
        [{"activite": A.MARAICHER, "limite": 20}],
        [("Marché de Mazamet", "Place Jean-Jaurès",
          "Mazamet", "81200", 43.496, 2.408),
         ("Boutique de la Montagne", "Route de Labruguière",
          "Mazamet", "81200", 43.500, 2.401)],
        [(4, "17:00", "19:00", 1), (6, "08:30", "12:30", 0)],
        "Pommes de terre nouvelles et choux kale de la Montagne Noire.",
        "Les Jardins de la Montagne",
        "Légumes de montagne bio près de Mazamet ; marché et "
        "boutique à la ferme."),
    _ferme_spec(
        "demo.carmaux.maraicher", "Le Potager du Saut du Tarn",
        A.MARAICHER, M.AB, "81400", "Route du Saut-du-Tarn",
        "Carmaux", 43.932, 2.160, "05 63 00 00 64",
        "Légumes du bassin carmausin, entre Saut du Tarn et "
        "Rosali ; paniers bio et cueillette au jardin.",
        Decimal("3.30"),
        [{"activite": A.MARAICHER, "limite": 16}],
        [("Marché de Carmaux", "Place Jean-Jaurès",
          "Carmaux", "81400", 43.930, 2.156)],
        [(5, "16:00", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Blettes, épinards et premières mâches du bassin carmausin.",
        "Le Potager du Saut du Tarn",
        "Légumes du Saut du Tarn ; marché de Carmaux vendredi "
        "soir et samedi matin."),
    _ferme_spec(
        "demo.cordes.maraicher", "Le Potager des Remparts",
        A.MARAICHER, M.AB, "81170", "Chemin des Jardins",
        "Cordes-sur-Ciel", 43.921, 1.936, "05 63 00 00 65",
        "Maraîchage bio sous les remparts de Cordes-sur-Ciel ; "
        "légumes d'altitude et herbes de la bastide.",
        Decimal("3.60"),
        [{"activite": A.MARAICHER, "limite": 16}],
        [("Marché de Cordes", "Place de la Halle",
          "Cordes-sur-Ciel", "81170", 43.920, 1.939)],
        [(3, "16:00", "19:00", 0), (6, "09:00", "13:00", 0)],
        "Ail rose de la montagne et oignons doux récoltés cette semaine.",
        "Le Potager des Remparts",
        "Légumes bio sous les remparts de Cordes-sur-Ciel ; "
        "marché mercredi soir et samedi matin."),
    _ferme_spec(
        "demo.rabastens.maraicher", "Les Coteaux du Tarn", A.MARAICHER,
        M.AB, "81400", "Route de Toulouse",
        "Rabastens", 43.997, 1.723, "05 63 00 00 66",
        "Légumes bio du val de Tarn, entre coteaux et rive ; "
        "paniers hebdomadaires et vente au marché.",
        Decimal("3.40"),
        [{"activite": A.MARAICHER, "limite": 18}],
        [("Marché de Rabastens", "Place de la Halle",
          "Rabastens", "81400", 43.995, 1.721)],
        [(4, "16:00", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Navets, radis et salades du val de Tarn ; paniers bio disponibles.",
        "Les Coteaux du Tarn",
        "Légumes bio du val de Tarn ; marché de Rabastens jeudi "
        "soir et samedi matin."),
    _ferme_spec(
        "demo.saint-sulpice.maraicher", "Le Jardin des Bordes",
        A.MARAICHER, M.AB, "81370", "Route d'Albi, lieu-dit Les Bordes",
        "Saint-Sulpice", 43.630, 1.682, "05 63 00 00 67",
        "Légumes et fruits du Tarn au bord du canal du Midi, "
        "près de Saint-Sulpice ; paniers et boutique à la ferme.",
        Decimal("3.20"),
        [{"activite": A.MARAICHER, "limite": 18},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 2}],
        [("Marché de Saint-Sulpice", "Place de la Mairie",
          "Saint-Sulpice", "81370", 43.631, 1.680),
         ("Boutique des Bordes", "Route d'Albi",
          "Saint-Sulpice", "81370", 43.629, 1.683)],
        [(2, "16:30", "19:00", 1), (6, "08:00", "12:00", 0)],
        "Carottes des sables et pommes du verger en boutique.",
        "Le Jardin des Bordes",
        "Légumes et fruits du canal du Midi ; marché et boutique "
        "de Saint-Sulpice."),
    _ferme_spec(
        "demo.albi.arboriculteur", "Les Pommes du Ségala",
        A.ARBORICULTEUR, M.AB, "81000",
        "Route de Saint-Juéry, lieu-dit Le Ségala",
        "Albi", 43.941, 2.171, "05 63 00 00 68",
        "Pommes, poires et jus du verger albigeois ; gala, "
        "golden et variétés anciennes du Ségala.",
        Decimal("2.80"),
        [{"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 18},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Marché couvert d'Albi", "Place Jean-Jaurès",
          "Albi", "81000", 43.928, 2.147),
         ("Boutique du Verger", "Route de Saint-Juéry",
          "Albi", "81000", 43.941, 2.172)],
        [(3, "16:00", "19:00", 1), (6, "08:00", "12:00", 0)],
        "Gala et golden du Ségala à croquer, jus frais à la presse.",
        "Les Pommes du Ségala",
        "Pommes, poires et jus du verger albigeois ; marché "
        "couvert et boutique à la ferme."),
    _ferme_spec(
        "demo.gaillac.arboriculteur", "Les Vergers du Gaillacois",
        A.ARBORICULTEUR, M.AB, "81600", "Route de Cahors, lieu-dit Le Lac",
        "Gaillac", 43.902, 1.889, "05 63 00 00 69",
        "Fruits de saison des coteaux gaillacois, entre vignes "
        "et vergers ; prunes, pommes et nectarines.",
        Decimal("2.70"),
        [{"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 16}],
        [("Marché de Gaillac", "Place de la Halle",
          "Gaillac", "81600", 43.899, 1.893)],
        [(5, "16:00", "19:00", 0), (6, "08:00", "12:30", 0)],
        "Prunes d'Ente et reines-claudes mûres à point.",
        "Les Vergers du Gaillacois",
        "Fruits de saison des coteaux gaillacois ; marché de "
        "Gaillac vendredi soir et samedi matin."),
    _ferme_spec(
        "demo.castres.arboriculteur", "Le Verger du Thoré",
        A.ARBORICULTEUR, M.AB, "81100",
        "Route de Labruguière, lieu-dit Las Costes",
        "Castres", 43.603, 2.235, "05 63 00 00 70",
        "Fruits et jus du Sidobre ; pommes à cidre, poires "
        "Williams et cidre fermier pressé au verger.",
        Decimal("2.90"),
        [{"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 15},
         {"activite": A.MICRO_BRASSEUR, "limite": 2}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241)],
        [(4, "16:00", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Pommes à cidre et poires Williams ; jus et cidre du verger.",
        "Le Verger du Thoré",
        "Fruits et jus du Sidobre ; marché de Castres jeudi soir "
        "et samedi matin."),
    _ferme_spec(
        "demo.cordes.arboriculteur", "Verger de la Cité",
        A.ARBORICULTEUR, M.AB, "81170", "Route de la Châtaigneraie",
        "Cordes-sur-Ciel", 43.918, 1.945, "05 63 00 00 71",
        "Châtaignes, noix et pommes du pays cordais ; verger "
        "de montagne au dessus de la bastide.",
        Decimal("3.00"),
        [{"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 14},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique de la Cité", "Route de la Châtaigneraie",
          "Cordes-sur-Ciel", "81170", 43.917, 1.944)],
        [(3, "15:00", "18:30", 0), (6, "09:30", "12:30", 0)],
        "Premières châtaignes et noix du Gouffre de la saison.",
        "Verger de la Cité",
        "Châtaignes, noix et pommes du pays cordais ; boutique "
        "sur place mercredi et samedi."),
    _ferme_spec(
        "demo.castres.eleveur", "Ferme du Sidobre", A.ELEVEUR,
        M.PAYSAN, "81100", "Route du Sidobre, lieu-dit Las Cabres",
        "Castres", 43.601, 2.256, "05 63 00 00 72",
        "Agneau et fromage du Sidobre ; viande des Causses et "
        "tommes fermières près de Castres.",
        Decimal("9.50"),
        [{"activite": A.ELEVEUR, "limite": 16},
         {"activite": A.FROMAGER, "categorie": "Fromages",
          "limite": 4}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241),
         ("Boutique du Sidobre", "Route du Sidobre",
          "Castres", "81100", 43.601, 2.255)],
        [(4, "16:30", "19:00", 1), (6, "08:00", "12:00", 0)],
        "Agneaux de lait et fromage frais du Sidobre cette semaine.",
        "Ferme du Sidobre",
        "Agneau et fromage du Sidobre ; boutique jeudi soir, "
        "marché de Castres samedi."),
    _ferme_spec(
        "demo.lacaune.eleveur", "Élevage de la Montagne Noire",
        A.ELEVEUR, M.AB, "81240", "Route de Murat, lieu-dit Le Puech",
        "Lacaune-les-Bains", 43.715, 2.705, "05 63 00 00 73",
        "Porc noir gascon et agneaux des Monts de Lacaune ; "
        "viande et charcuterie sèche de la Montagne Noire.",
        Decimal("9.00"),
        [{"activite": A.ELEVEUR, "limite": 18},
         {"activite": A.CONSERVERIE, "limite": 4}],
        [("Marché de Lacaune", "Place de la Halle",
          "Lacaune", "81240", 43.710, 2.717),
         ("Boutique de la Montagne", "Route de Murat",
          "Lacaune-les-Bains", "81240", 43.715, 2.704)],
        [(3, "15:00", "18:00", 1), (6, "08:30", "12:00", 0)],
        "Porc noir gascon : saucisses et jarrets sur l'étal du samedi.",
        "Élevage de la Montagne Noire",
        "Viande de porc noir et charcuterie sèche du pays de "
        "Lacaune ; boutique et marché."),
    _ferme_spec(
        "demo.mazamet.eleveur", "Élevage du Thoré", A.ELEVEUR,
        M.PAYSAN, "81200", "Route des Monts, lieu-dit Cancep",
        "Mazamet", 43.493, 2.420, "05 63 00 00 74",
        "Bœuf et veau élevés aux Monts de Lacaune, près de "
        "Mazamet ; colis de viande et tommes fermières.",
        Decimal("9.20"),
        [{"activite": A.ELEVEUR, "limite": 14},
         {"activite": A.FROMAGER, "categorie": "Fromages",
          "limite": 2}],
        [("Marché de Mazamet", "Place Jean-Jaurès",
          "Mazamet", "81200", 43.496, 2.408)],
        [(3, "16:00", "19:00", 0), (6, "08:00", "12:30", 0)],
        "Bœuf des Monts et tommes fermières au marché de mercredi.",
        "Élevage du Thoré",
        "Viande de bœuf et veau des Monts de Lacaune ; marché de "
        "Mazamet mercredi et samedi."),
    _ferme_spec(
        "demo.realmont.eleveur", "Élevage du Dadou", A.ELEVEUR,
        M.PAYSAN, "81280", "Route de Graulhet, lieu-dit Las Vayssos",
        "Réalmont", 43.776, 2.201, "05 63 00 00 75",
        "Veau et œufs du bassin du Dadou, près de Réalmont ; "
        "colis de viande à la commande.",
        Decimal("8.80"),
        [{"activite": A.ELEVEUR, "limite": 15},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 3}],
        [("Marché de Réalmont", "Place de la Halle",
          "Réalmont", "81280", 43.777, 2.190),
         ("Boutique du Dadou", "Route de Graulhet",
          "Réalmont", "81280", 43.776, 2.200)],
        [(2, "17:00", "19:00", 1), (6, "08:30", "12:00", 0)],
        "Colis de veau : œufs fermiers en boutique mardi soir.",
        "Élevage du Dadou",
        "Veau et œufs du bassin du Dadou ; boutique et marché "
        "de Réalmont."),
    _ferme_spec(
        "demo.albi.fromager", "Fromagerie du Vigan", A.FROMAGER,
        M.AB, "81000", "18 rue Sainte-Cécile",
        "Albi", 43.929, 2.146, "05 63 00 00 76",
        "Tommes du Tarn, faisselles et fromages frais de "
        "l'atelier albigeois ; lait des troupeaux du Ségala.",
        Decimal("6.50"),
        [{"activite": A.FROMAGER, "limite": 20}],
        [("Marché couvert d'Albi", "Place Jean-Jaurès",
          "Albi", "81000", 43.928, 2.147)],
        [(2, "15:00", "18:30", 0), (5, "15:00", "18:30", 0),
         (6, "08:00", "12:00", 0)],
        "Tomme de brebis nouvelle, affinée 60 jours, sur l'étal.",
        "Fromagerie du Vigan",
        "Tommes du Tarn, faisselles et fromages frais ; marché "
        "couvert d'Albi mardi, vendredi et samedi."),
    _ferme_spec(
        "demo.castres.fromager", "Fromagerie de l'Agout", A.FROMAGER,
        M.PAYSAN, "81100", "Route de Brassac",
        "Castres", 43.604, 2.234, "05 63 00 00 77",
        "Fromages de chèvre et tommes du bassin castrais ; "
        "cabécous, pélards et fromages de brebis.",
        Decimal("6.20"),
        [{"activite": A.FROMAGER, "limite": 18},
         {"activite": A.ELEVEUR, "categorie": "Œufs", "limite": 2}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241),
         ("Boutique de l'Agout", "Route de Brassac",
          "Castres", "81100", 43.604, 2.234)],
        [(4, "16:00", "19:00", 1), (6, "08:00", "12:00", 0)],
        "Le cabécou de l'Agout est de retour, en quantité limitée.",
        "Fromagerie de l'Agout",
        "Fromages de chèvre et tommes du bassin castrais ; "
        "boutique et marché de Castres."),
    _ferme_spec(
        "demo.graulhet.fromager", "Fromagerie du Pastel", A.FROMAGER,
        M.PAYSAN, "81300", "Route de Lavaur, lieu-dit Las Planques",
        "Graulhet", 43.769, 2.043, "05 63 00 00 78",
        "Tommes et fromages frais du pays de Graulhet, au lait "
        "cru du troupeau ; affinage dans le caveau du pastel.",
        Decimal("6.00"),
        [{"activite": A.FROMAGER, "limite": 16}],
        [("Marché de Graulhet", "Place de l'Hôtel-de-Ville",
          "Graulhet", "81300", 43.768, 2.048)],
        [(2, "16:30", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Tomme de vache du pastel : affinage de 90 jours.",
        "Fromagerie du Pastel",
        "Tommes et fromages frais au lait cru du pays de "
        "Graulhet ; marché mardi soir et samedi matin."),
    _ferme_spec(
        "demo.saint-sulpice.fromager", "Fromagerie de Saint-Sulpice",
        A.FROMAGER, M.AB, "81370", "Route de Castres",
        "Saint-Sulpice", 43.627, 1.685, "05 63 00 00 79",
        "Fromages de chèvre du val du Tarn ; tommes, faisselles "
        "et fromages frais du canal du Midi.",
        Decimal("6.80"),
        [{"activite": A.FROMAGER, "limite": 16},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique du Canal", "Route de Castres",
          "Saint-Sulpice", "81370", 43.627, 1.685),
         ("Marché de Saint-Sulpice", "Place de la Mairie",
          "Saint-Sulpice", "81370", 43.631, 1.680)],
        [(5, "16:00", "19:00", 0), (6, "08:30", "12:00", 1)],
        "Faisselle et miel du canal : l'accord du week-end.",
        "Fromagerie de Saint-Sulpice",
        "Fromages de chèvre du val du Tarn ; boutique et marché "
        "de Saint-Sulpice."),
    _ferme_spec(
        "demo.castres.apiculteur", "Ruchers du Sidobre", A.APICULTEUR,
        M.AB, "81100", "Route de Brassac, lieu-dit La Grange",
        "Castres", 43.598, 2.283, "05 63 00 00 80",
        "Miel de châtaignier et de bruyère du Sidobre ; cire, "
        "pollen et propolis de la miellerie castraise.",
        Decimal("7.00"),
        [{"activite": A.APICULTEUR, "limite": 12}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241)],
        [(4, "16:00", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Miel de bruyère du Sidobre : récolte limitée.",
        "Ruchers du Sidobre",
        "Miel de châtaignier et de bruyère du Sidobre ; cire et "
        "pollen au marché de Castres."),
    _ferme_spec(
        "demo.graulhet.apiculteur", "Miellerie du Pastel", A.APICULTEUR,
        M.AB, "81300", "Route de Castres, lieu-dit Las Fargues",
        "Graulhet", 43.763, 2.058, "05 63 00 00 81",
        "Miel toutes fleurs du pays de Cocagne ; pollen, propolis "
        "et cire d'opercule de la miellerie.",
        Decimal("6.90"),
        [{"activite": A.APICULTEUR, "limite": 10},
         {"activite": A.FROMAGER, "limite": 2}],
        [("Marché de Graulhet", "Place de l'Hôtel-de-Ville",
          "Graulhet", "81300", 43.768, 2.048)],
        [(2, "16:30", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Miel toutes fleurs du pays de cocagne ; cire d'opercule en vente.",
        "Miellerie du Pastel",
        "Miel, pollen et propolis du pays de Cocagne ; marché de "
        "Graulhet mardi soir et samedi matin."),
    _ferme_spec(
        "demo.realmont.apiculteur", "Ruchers de la Montagne Rouge",
        A.APICULTEUR, M.AB, "81280", "Route du Sidobre, lieu-dit La Rouquette",
        "Réalmont", 43.781, 2.182, "05 63 00 00 82",
        "Miels de printemps et d'été des coteaux de la Montagne "
        "Rouge ; acacia, tilleul et toutes fleurs.",
        Decimal("7.20"),
        [{"activite": A.APICULTEUR, "limite": 11}],
        [("Marché de Réalmont", "Place de la Halle",
          "Réalmont", "81280", 43.777, 2.190),
         ("Boutique du Rucher", "Route du Sidobre",
          "Réalmont", "81280", 43.781, 2.181)],
        [(3, "17:00", "19:00", 1), (6, "08:30", "12:00", 0)],
        "Miel d'acacia et tilleul de la Montagne Rouge en boutique.",
        "Ruchers de la Montagne Rouge",
        "Miels de printemps et d'été des coteaux de la Montagne "
        "Rouge ; boutique et marché de Réalmont."),
    _ferme_spec(
        "demo.castres.microbrasseur", "Brasserie de l'Agout",
        A.MICRO_BRASSEUR, M.AB, "81100", "Rue de l'Ancienne Gare",
        "Castres", 43.610, 2.225, "05 63 00 00 83",
        "Bières artisanales brassées à Castres ; blondes, "
        "ambrées et IPAs, dégustation à la brasserie.",
        Decimal("4.50"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 14}],
        [("Boutique de la Gare", "Rue de l'Ancienne Gare",
          "Castres", "81100", 43.610, 2.225)],
        [(2, "16:00", "19:00", 0), (5, "16:00", "19:00", 0)],
        "IPA du Sidobre brassée cette semaine au houblon local.",
        "Brasserie de l'Agout",
        "Bières artisanales de Castres ; dégustation et vente à "
        "la brasserie, mardi et vendredi soirs."),
    _ferme_spec(
        "demo.albi.microbrasseur", "Brasserie du Vigan", A.MICRO_BRASSEUR,
        M.AB, "81000", "Rue de la Verrerie",
        "Albi", 43.927, 2.155, "05 63 00 00 84",
        "Blanches et blondes bio de la cité épiscopale ; bière "
        "au miel de l'Albigeois et cuvées de saison.",
        Decimal("4.60"),
        [{"activite": A.MICRO_BRASSEUR, "limite": 13},
         {"activite": A.APICULTEUR, "limite": 2}],
        [("Boutique du Vigan", "Rue de la Verrerie",
          "Albi", "81000", 43.927, 2.155),
         ("Marché couvert d'Albi", "Place Jean-Jaurès",
          "Albi", "81000", 43.928, 2.147)],
        [(3, "15:00", "19:00", 0), (6, "08:00", "12:00", 1)],
        "Bière au miel de l'Albigeois : retour de la cuvée du printemps.",
        "Brasserie du Vigan",
        "Blanches et blondes bio d'Albi ; boutique de la "
        "Verrerie et marché couvert le samedi."),
    _ferme_spec(
        "demo.castres.conserverie", "Conserverie du Thoré", A.CONSERVERIE,
        M.PAYSAN, "81100", "Zone des Martys",
        "Castres", 43.596, 2.243, "05 63 00 00 85",
        "Terrines, confits et plats cuisinés de la vallée du "
        "Thoré ; cassoulets et charcuteries artisanales.",
        Decimal("5.50"),
        [{"activite": A.CONSERVERIE, "limite": 18}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241),
         ("Boutique du Thoré", "Zone des Martys",
          "Castres", "81100", 43.596, 2.243)],
        [(3, "14:00", "18:00", 1), (6, "08:00", "12:00", 0)],
        "Cassoulet de la vallée du Thoré : lots de 4 terrines.",
        "Conserverie du Thoré",
        "Terrines, confits et plats cuisinés de la vallée du "
        "Thoré ; boutique et marché de Castres."),
    _ferme_spec(
        "demo.gaillac.conserverie", "Conserverie du Vignoble",
        A.CONSERVERIE, M.PAYSAN, "81600", "Route de Toulouse, lieu-dit Las Clauses",
        "Gaillac", 43.895, 1.902, "05 63 00 00 86",
        "Confits, terrines au vin de Gaillac et jus de fruits "
        "du vignoble ; bocaux et jars de la ferme.",
        Decimal("5.90"),
        [{"activite": A.CONSERVERIE, "limite": 16},
         {"activite": A.ARBORICULTEUR, "categorie": "Fruits",
          "limite": 3}],
        [("Boutique du Vignoble", "Route de Toulouse",
          "Gaillac", "81600", 43.895, 1.902),
         ("Marché de Gaillac", "Place de la Halle",
          "Gaillac", "81600", 43.899, 1.893)],
        [(2, "15:00", "18:30", 0), (5, "16:00", "19:00", 0),
         (6, "08:00", "12:00", 1)],
        "Terrine au vin de Gaillac : pichets et jars en boutique.",
        "Conserverie du Vignoble",
        "Confits, terrines et jus de fruits du vignoble "
        "gaillacois ; boutique et marché de Gaillac."),
    _ferme_spec(
        "demo.castres.autre", "Les Saisons du Tarn", A.AUTRE,
        M.AB, "81100", "Route de Mazamet, lieu-dit Las Saisons",
        "Castres", 43.590, 2.244, "05 63 00 00 87",
        "Production multiple : plants de saison, jus de fruits, "
        "œufs du jour et savons de la ferme, près de Castres.",
        Decimal("3.10"),
        [{"activite": A.MARAICHER, "limite": 12}],
        [("Marché de Castres", "Place Jean-Jaurès",
          "Castres", "81100", 43.606, 2.241)],
        [(3, "16:00", "19:00", 0), (6, "08:00", "12:00", 0)],
        "Plants de saison, savons de la ferme et œufs du jour.",
        "Les Saisons du Tarn",
        "Plants, jus, œufs et savons de la ferme de la route de "
        "Mazamet ; marché de Castres mercredi et samedi."),
    _ferme_spec(
        "demo.albi.foodtruck.pizza", "Pizz'Tarn", A.FOODTRUCK,
        M.CONV, "81000", "Place de la Libération (midi)",
        "Albi", 43.927, 2.152, "05 63 00 00 88",
        "Pizzas au feu de bois ; midi place de la Libération, "
        "soir au Pavillon de Roquelongue, pâte du jour.",
        Decimal("11.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place de la Libération",
          "Place de la Libération", "Albi", "81000", 43.927, 2.152),
         ("Emplacement Pavillon de Roquelongue",
          "Pavillon de Roquelongue", "Albi", "81000", 43.941, 2.162)],
        [(2, "11:30", "14:00", 0), (4, "18:00", "22:00", 1),
         (6, "18:00", "22:00", 1)],
        "La montagnarde, reblochon et lardons, au four à bois.",
        "Pizz'Tarn : pizzas de la semaine",
        "Pizzas au feu de bois ; midi place de la Libération, "
        "soir au Pavillon de Roquelongue.",
        specialite=Exploitant.Specialite.PIZZA,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.castres.foodtruck.sandwichs", "Le Panier du Thoré",
        A.FOODTRUCK, M.RAISONNE, "81100", "Place Pierre-Fabre (midi)",
        "Castres", 43.605, 2.237, "05 63 00 00 89",
        "Sandwichs, salades et plats du jour ; pain des "
        "boulangeries castraises, midi place Pierre-Fabre.",
        Decimal("9.50"),
        [{"activite": A.FOODTRUCK, "limite": 11}],
        [("Emplacement Place Pierre-Fabre", "Place Pierre-Fabre",
          "Castres", "81100", 43.604, 2.236)],
        [(3, "11:30", "14:00", 0), (5, "11:30", "14:00", 0),
         (6, "11:30", "15:00", 0)],
        "Sandwich au jambon de montagne et tomme du Thoré.",
        "Le Panier du Thoré",
        "Sandwichs, salades et plats du jour ; midi sur la place "
        "Pierre-Fabre.",
        specialite=Exploitant.Specialite.SANDWICHS,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.mazamet.foodtruck.burger", "Burger des Monts",
        A.FOODTRUCK, M.CONV, "81200", "Place Jean-Jaurès (soir)",
        "Mazamet", 43.496, 2.408, "05 63 00 00 90",
        "Burgers et frites maison au bœuf de la Montagne Noire ; "
        "camion place Jean-Jaurès jeudi et samedi soirs.",
        Decimal("10.00"),
        [{"activite": A.FOODTRUCK, "limite": 12}],
        [("Emplacement Place Jean-Jaurès", "Place Jean-Jaurès",
          "Mazamet", "81200", 43.496, 2.408)],
        [(4, "18:00", "22:00", 0), (6, "18:00", "22:00", 0)],
        "Le Double des Monts : bœuf de la Montagne Noire et cheddar.",
        "Burger des Monts",
        "Burgers et frites maison ; jeudi et samedi soirs sur la "
        "place Jean-Jaurès.",
        specialite=Exploitant.Specialite.BURGER,
        type_point=PointLivraison.Type.EMPLACEMENT),
    _ferme_spec(
        "demo.albi.traiteur", "Traiteur du Ségala", A.TRAITEUR,
        M.RAISONNE, "81000", "8 rue Sainte-Cécile",
        "Albi", 43.928, 2.143, "05 63 00 00 91",
        "Plats cuisinés, buffets et plateaux apéritifs du "
        "Ségala ; cuisine à la commande au cœur d'Albi.",
        Decimal("13.00"),
        [{"activite": A.TRAITEUR, "limite": 16}],
        [("Traiteur — 8 rue Sainte-Cécile",
          "8 rue Sainte-Cécile", "Albi", "81000", 43.928, 2.143)],
        [(2, "09:00", "18:00", 0), (4, "09:00", "18:00", 0),
         (5, "09:00", "19:00", 0), (6, "09:00", "12:30", 0)],
        "Plateaux apéritifs tarnais : commander avant le mercredi.",
        "Traiteur du Ségala",
        "Plats cuisinés, buffets et plateaux ; cuisine du "
        "Ségala à Albi.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.castres.traiteur", "Traiteur de la Gourjade", A.TRAITEUR,
        M.PAYSAN, "81100", "Avenue de la Gourjade",
        "Castres", 43.612, 2.232, "05 63 00 00 92",
        "Cuisine castraise, cassoulets en jars et réceptions ; "
        "plats cuisinés de l'avenue de la Gourjade.",
        Decimal("12.50"),
        [{"activite": A.TRAITEUR, "limite": 15},
         {"activite": A.CONSERVERIE, "limite": 3}],
        [("Traiteur — Avenue de la Gourjade",
          "Avenue de la Gourjade", "Castres", "81100", 43.607, 2.242)],
        [(3, "09:00", "18:30", 0), (5, "09:00", "19:00", 0),
         (6, "09:00", "12:30", 0)],
        "Cassoulets en jars de 5 portions : cuisson du mercredi.",
        "Traiteur de la Gourjade",
        "Cuisine castraise, cassoulets et réceptions ; avenue de "
        "la Gourjade.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.castres.restaurant", "Le Quai des Laitières",
        A.RESTAURANT, M.AB, "81100", "1 rue de l'Hôtel-de-Ville",
        "Castres", 43.605, 2.240, "05 63 00 00 93",
        "Cuisine de saison au bord de l'Agout ; produits du "
        "marché castrais et assiettes du terroir.",
        Decimal("15.00"),
        [{"activite": A.RESTAURANT, "limite": 20}],
        [("Restaurant — 1 rue de l'Hôtel-de-Ville",
          "1 rue de l'Hôtel-de-Ville", "Castres", "81100", 43.605, 2.240)],
        [(2, "12:00", "14:00", 0), (3, "12:00", "14:00", 0),
         (4, "12:00", "14:00", 0), (5, "12:00", "14:00", 0),
         (6, "12:00", "14:30", 0)],
        "Menu du marché : sauté de porc noir gascon.",
        "Le Quai des Laitières : menu de la semaine",
        "Cuisine de saison au bord de l'Agout ; produits du "
        "marché castrais.",
        type_point=PointLivraison.Type.BOUTIQUE),
    _ferme_spec(
        "demo.graulhet.restaurant", "La Table du Pastel",
        A.RESTAURANT, M.RAISONNE, "81300", "3 place de l'Hôtel-de-Ville",
        "Graulhet", 43.768, 2.049, "05 63 00 00 94",
        "Cuisine tarnaise en pays de Cocagne ; terrasse sur la "
        "place et produits des fermes voisines.",
        Decimal("14.00"),
        [{"activite": A.RESTAURANT, "limite": 18}],
        [("Restaurant — 3 place de l'Hôtel-de-Ville",
          "3 place de l'Hôtel-de-Ville", "Graulhet", "81300", 43.768, 2.049)],
        [(3, "12:00", "14:00", 0), (4, "12:00", "14:00", 0),
         (5, "12:00", "14:00", 0), (5, "19:00", "21:30", 0),
         (6, "12:00", "14:30", 0)],
        "Cassoulet maison le vendredi, réservation conseillée.",
        "La Table du Pastel",
        "Cuisine tarnaise en pays de Cocagne ; terrasse sur la "
        "place de l'Hôtel-de-Ville.",
        type_point=PointLivraison.Type.BOUTIQUE),
]

CLIENTS = [
    {"utilisateur": "demo.cliente", "prenom": "Marie", "nom": "Dupont",
     "email": "marie.dupont@example.fr", "tel": "06 12 34 56 78",
     "ville": "Gaillac", "cp": "81600"},
    {"utilisateur": "demo.client", "prenom": "Paul", "nom": "Martin",
     "email": "paul.martin@example.fr", "tel": "06 98 76 54 32",
     "ville": "Castres", "cp": "81100"},
    # Compte client « sans engagement » : à communiquer aux personnes
    # qui veulent essayer le portail sans créer leur propre compte.
    {"utilisateur": "demo.public", "prenom": "Camille", "nom": "Public",
     "email": "camille.public@example.fr", "tel": "06 11 22 33 44",
     "ville": "Lavaur", "cp": "81500"},
]


class Command(BaseCommand):
    help = ("Crée des données de démonstration fictives (Tarn et "
            "départements limitrophes, Bretagne, Loire, Corse, Réunion, "
            "Martinique, nouveaux pros régionaux ; clients, commandes "
            "et paniers). Idempotent ; --purge efface tout compte de "
            "démo ; --reset-complet purge et efface toutes les "
            "données (comptes réels conservés) puis repeuple.")

    def add_arguments(self, parser):
        parser.add_argument("--purge", action="store_true",
                            help="Supprime les comptes et données de démo")
        parser.add_argument(
            "--reset-commandes", action="store_true",
            help=("Efface TOUTES les commandes et paniers de la base "
                  "(comptes réels inclus) puis régénère les commandes "
                  "et paniers du jeu de démo pour tous les espaces. "
                  "Usage ponctuel uniquement."))
        parser.add_argument(
            "--reset-commandes-demo", action="store_true",
            help=("Efface UNIQUEMENT les commandes et paniers des "
                  "espaces de démonstration (les commandes réelles "
                  "sont conservées) puis régénère le jeu de démo."))
        parser.add_argument(
            "--reset-complet", action="store_true",
            help=("GRAND NETTOYAGE : purge les comptes de démo et "
                  "efface TOUTES les commandes, paniers, récoltes "
                  "et cartes de la base (les comptes réels non démo "
                  "sont conservés, vidés de leurs données), puis "
                  "repeuple le jeu de démo complet."))

    def _lundi(self):
        today = timezone.localdate()
        return today - datetime.timedelta(days=today.weekday())

    def _ferme(self, spec, recree_commandes=False):
        """Exploitation de démo : compte, fiche, catalogue, points,
        créneaux, récolte de la semaine, bulletin."""
        if User.objects.filter(username=spec["utilisateur"]).exists():
            # Compte déjà présent : on s'assure au minimum qu'il porte
            # le badge démo, puis on passe (idempotence) — sauf avec
            # --reset-commandes, où l'on récupère catalogue et points
            # pour régénérer les commandes et paniers de démo.
            Exploitant.objects.filter(
                user__username=spec["utilisateur"]
            ).update(est_demo=True)
            if not recree_commandes:
                self.stdout.write(self.style.NOTICE(
                    f"Compte {spec['utilisateur']} déjà présent : ferme "
                    "ignorée (badge démo réappliqué)."))
                return None
            exploitant = Exploitant.objects.get(
                user__username=spec["utilisateur"])
            produits = list(exploitant.produits.filter(actif=True))
            points = list(exploitant.points_livraison.all())
            if not produits or not points:
                self.stdout.write(self.style.NOTICE(
                    f"Compte {spec['utilisateur']} : catalogue ou "
                    "point de livraison vide, commandes non régénérées."))
                return None
            self.stdout.write(self.style.NOTICE(
                f"Compte {spec['utilisateur']} déjà présent : ferme "
                "conservée, commandes de démo régénérées."))
            return exploitant, produits, points
        specialite_ferme = (spec.get("specialite")
                            or SPECIALITES_DEMO.get(spec["utilisateur"], "")
                            or "")
        user = User.objects.create_user(
            username=spec["utilisateur"], password=MOT_DE_PASSE_DEMO,
            first_name="Famille", last_name=spec["ferme"],
            email=spec["utilisateur"] + "@example.fr")
        exploitant = Exploitant.objects.create(
            user=user, nom_espace=spec["ferme"], activite=spec["activite"],
            mode_production=spec["mode"],
            specialite=specialite_ferme,
            siret=_siret_valide(spec["siret_prefixe"]),
            description=spec["description"], adresse=spec["adresse"],
            ville=spec["ville"], code_postal=spec["cp"],
            telephone=spec["tel"], latitude=spec["lat"],
            longitude=spec["lon"], visible=True, est_demo=True)

        # Catalogue MIXTE multi-catégories : on pioche dans les
        # catalogues types de plusieurs activités (la catégorie type
        # de chaque produit devient une catégorie du producteur) ;
        # les prix progressent au sein de chaque catégorie.
        produits = []
        slugs_vus = set()
        for source in spec["mix"]:
            qs = ProduitStandard.objects.filter(
                activite=source["activite"])
            if source.get("categorie"):
                qs = qs.filter(categorie=source["categorie"])
            elif (source["activite"] == A.ELEVEUR and specialite_ferme
                  in CATEGORIES_SPECIALITE_ELEVEUR):
                # Éleveur : le catalogue suit la spécialité (viandes
                # ou volaille + œufs) — produits adaptés au métier.
                qs = qs.filter(categorie__in=(
                    CATEGORIES_SPECIALITE_ELEVEUR[specialite_ferme]))
            for std in qs[:source["limite"]]:
                if Produit.objects.filter(
                        exploitant=exploitant,
                        origine_standard=std).exists():
                    continue
                # Les catalogues croisés peuvent contenir des produits
                # homonymes (ex. « Fraise » en maraîcher et en fruits) :
                # le slug du produit étant dérivé du nom, on ne garde
                # que le premier pour éviter la collision (exploitant,
                # slug).
                slug_produit = slugify(std.nom)
                if slug_produit in slugs_vus:
                    continue
                slugs_vus.add(slug_produit)
                cat, _cree = Categorie.objects.get_or_create(
                    exploitant=exploitant, nom=std.categorie)
                if _cree:
                    cat.position = exploitant.categories.count()
                    cat.save()
                rang = (Produit.objects
                        .filter(exploitant=exploitant, categorie=cat)
                        .count())
                prix_produit = (
                    std.prix_indicatif if getattr(std, "prix_indicatif", None) is not None
                    else (spec["prix_base"] + Decimal(rang) * Decimal("0.50"))
                )
                produit = Produit.objects.create(
                    exploitant=exploitant, nom=std.nom, categorie=cat,
                    unite_vente=std.unite_vente,
                    attributs={"saisons": std.saisons},
                    origine_standard=std,
                    prix=prix_produit,
                    actif=True)
                produits.append(produit)

        # Points de livraison + créneaux. Le type est déduit du libellé
        # quand la saisie est explicite : les points « Marché … » et
        # « Boutique … » alimentent le mode Marchés & Boutiques de la
        # recherche (le type explicite de la spécification prime).
        points = []
        for nom, adresse, ville, cp, lat, lon in spec["points"]:
            points.append(PointLivraison.objects.create(
                exploitant=exploitant, nom=nom, adresse=adresse,
                ville=ville, code_postal=cp, latitude=lat, longitude=lon,
                type_point=(spec.get("type_point") or _type_deduit(nom))))
        for jour, debut, fin, idx_point in spec["creneaux"]:
            CreneauLivraison.objects.create(
                exploitant=exploitant, point_livraison=points[idx_point],
                jour=jour,
                heure_debut=datetime.time.fromisoformat(debut),
                heure_fin=datetime.time.fromisoformat(fin),
                frequence=CreneauLivraison.Frequence.HEBDO)

        # Vitrine : modules de démonstration (à propos, horaires
        # déduits des créneaux, FAQ générique, mini-carte).
        ParametresVitrine.objects.update_or_create(
            exploitant=exploitant,
            defaults={"modules": _modules_demo(exploitant)})

        # Récolte de la semaine en cours (publiée) + une semaine à venir
        lundi = self._lundi()
        # Semaine en cours publiée + semaine à venir publiée + une
        # seconde semaine à venir NON publiée (en préparation) : de
        # quoi montrer côté pro une récolte prête « à publier » et
        # le bouton de publication correspondant.
        for decal, publiee in ((0, True), (7, True), (14, False)):
            semaine = SemaineRecolte.objects.create(
                exploitant=exploitant,
                lundi=lundi + datetime.timedelta(days=decal),
                note=(spec["note_semaine"] if decal == 0 else ""),
                publiee=publiee)
            if decal == 0:
                for i, produit in enumerate(produits[:6]):
                    LigneRecolte.objects.create(
                        recolte=semaine, produit=produit,
                        quantite_estimee=Decimal(10 + 2 * i),
                        prix_unitaire=produit.prix)
        Bulletin.objects.create(
            exploitant=exploitant, objet=spec["bulletin"][0],
            corps=spec["bulletin"][1])
        self.stdout.write(self.style.SUCCESS(
            f"🌾 {exploitant.nom_espace} créée ({spec['ville']}, compte "
            f"{spec['utilisateur']}, mot de passe {MOT_DE_PASSE_DEMO}) : "
            f"{len(produits)} produits en "
            f"{exploitant.categories.count()} catégories, "
            f"{len(points)} point(s)."))
        return exploitant, produits, points

    def _clients(self):
        clients = []
        for spec in CLIENTS:
            if User.objects.filter(username=spec["utilisateur"]).exists():
                user = User.objects.filter(
                    username=spec["utilisateur"]).first()
            else:
                user = User.objects.create_user(
                    username=spec["utilisateur"], password=MOT_DE_PASSE_DEMO,
                    first_name=spec["prenom"], last_name=spec["nom"],
                    email=spec["email"])
                self.stdout.write(self.style.SUCCESS(
                    f"👤 Client {spec['utilisateur']} créé "
                    f"(mot de passe {MOT_DE_PASSE_DEMO})."))
            ProfilClient.objects.get_or_create(
                user=user,
                defaults={"telephone": spec["tel"], "ville": spec["ville"],
                          "code_postal": spec["cp"]})
            clients.append(user)
        return clients

    def _commande(self, exploitant, produits, point, client, lignes,
                  statut, jours, panier_statut=None, quantite_livree=None):
        """Commande (+ éventuellement son panier numéroté) de démo."""
        date_livraison = self._lundi() + datetime.timedelta(days=jours)
        nom = (client.get_full_name() if client else "Client anonyme")
        commande = Commande.objects.create(
            exploitant=exploitant, client=client, nom_client=nom,
            email_client=(client.email if client else ""),
            telephone_client=("" if client else "06 11 22 33 44"),
            point_livraison=point, date_livraison=date_livraison,
            statut=statut,
            validee_le=(timezone.now() if statut != Commande.Statut.NOUVELLE
                        else None),
            note="")
        total = Decimal("0")
        for produit, quantite in lignes:
            LigneCommande.objects.create(
                commande=commande, produit=produit, quantite=quantite,
                prix_unitaire=produit.prix)
            total += quantite * produit.prix
        commande.total = total
        commande.save()
        if panier_statut:
            panier = Panier.objects.create(
                exploitant=exploitant, client=client, nom_client=nom,
                email_client=(client.email if client else ""),
                telephone_client=(
                    (client.profil_client.telephone
                     if hasattr(client, "profil_client") else "")
                    if client else "06 11 22 33 44"),
                numero=Panier.prochain_numero(exploitant, date_livraison,
                                               point),
                date_livraison=date_livraison, point_livraison=point,
                commande=commande, statut=panier_statut)
            total_panier = Decimal("0")
            for produit, quantite in lignes:
                q = quantite
                if quantite_livree is not None:
                    q = quantite_livree.get(produit.pk, quantite)
                if q <= 0:
                    continue
                LignePanier.objects.create(
                    panier=panier, produit=produit, quantite=q,
                    prix_unitaire=produit.prix)
                total_panier += q * produit.prix
            panier.total = total_panier
            panier.save()
        return commande

    def _cartes_demo(self):
        """Cartes / boutiques de DÉMONSTRATION couvrant tous les cas
        d'usage. Boutiques de producteurs (fromager, apiculteur,
        éleveur, conserverie, micro-brasseur) : « En boutique en ce
        moment ». Restauration (restaurants, traiteurs, foodtrucks) :
        une ferme sur
        deux reçoit une carte SAISONNIÈRE (« Carte du moment »),
        l'autre une carte ANNUELLE (« Toute l'année ») — long terme.
        Dans tous les cas, une ligne sur deux porte un stock publié,
        l'autre est vendue sans suivi (illimitée). Une carte déjà
        active est conservée telle quelle."""
        concernees = ("FOODTRUCK", "TRAITEUR", "RESTAURANT", "FROMAGER",
                      "APICULTEUR", "CONSERVERIE", "MICRO_BRASSEUR",
                      "ELEVEUR")
        nb_cartes = 0
        fermes = list(Exploitant.objects.filter(
            est_demo=True, activite__in=concernees).order_by("id"))
        for rang, ferme in enumerate(fermes):
            if ferme.cartes.filter(
                    statut=Carte.Statut.ACTIVE).exists():
                continue
            restauration = ferme.activite in ("FOODTRUCK", "TRAITEUR",
                                              "RESTAURANT")
            annuelle = restauration and rang % 2 == 1
            carte = Carte.objects.create(
                exploitant=ferme,
                nom=("Toute l'année" if annuelle
                     else "Carte du moment" if restauration
                     else "En boutique en ce moment"),
                statut=Carte.Statut.ACTIVE)
            nb_max = 12 if ferme.activite == "RESTAURANT" else 8
            produits = list(ferme.produits.filter(actif=True)
                            .select_related("categorie")
                            .order_by("categorie__position", "nom")
                            [:nb_max])
            for n, produit in enumerate(produits):
                section = ""
                if ferme.activite == "RESTAURANT":
                    # Carte catégorisée / thématisée : chaque rubrique
                    # suit la catégorie catalogue du plat (Entrées,
                    # Plats, Accompagnements, Desserts, Boissons…).
                    section = (produit.categorie.nom
                               if produit.categorie else "Plats")
                elif restauration:
                    section = ("Entrées" if n < 2
                               else "Plats" if n < 6 else "Desserts")
                elif produit.categorie:
                    section = produit.categorie.nom
                # Alternance des cas d'usage « avec / sans stock » :
                # une ligne sur deux publie un stock, les autres sont
                # vendues en illimité (stock vide).
                stock = Decimal(8 + 3 * n) if n % 2 == 0 else None
                LigneCarte.objects.create(
                    carte=carte, produit=produit, section=section,
                    unite_vente=produit.unite_vente, prix=None,
                    stock=stock, position=n + 1)
            nb_cartes += 1
        if nb_cartes:
            self.stdout.write(self.style.SUCCESS(
                "Cartes de démo créées : " + str(nb_cartes)
                + " carte(s) active(s) — restaurants, traiteurs et "
                + "foodtrucks "
                "(cartes saisonnières ou annuelles), boutiques de "
                "producteurs (éleveurs inclus), lignes avec ou sans "
                "stock publié."))

    def _purger_demo(self):
        # Purge LARGE : tout compte « demo.* », toute exploitation
        # marquée « démo » (même créée par un jeu plus ancien
        # aujourd'hui disparu de la liste) et les fermes du jeu
        # courant (au cas où un compte aurait été renommé).
        connus = ([s["utilisateur"] for s in FERMES]
                  + [s["utilisateur"] for s in CLIENTS])
        users = (User.objects.filter(username__startswith="demo.")
                 | User.objects.filter(exploitant__est_demo=True)
                 | User.objects.filter(
                     exploitant__nom_espace__in=[
                         s["ferme"] for s in FERMES])
                 ).distinct()
        # Les lignes de commandes et paniers de démo portent des
        # clés étrangères PROTÉGÉES (produits, points) : sans cet
        # effacement préalable, la suppression du compte échoue
        # (ProtectedError) et les espaces sont conservés avec leurs
        # anciens points — les nouveaux types MARCHE/BOUTIQUE ne
        # sont alors jamais appliqués au jeu de démo.
        cibles = list(users)
        ids = [u.pk for u in cibles]
        Panier.objects.filter(exploitant__user_id__in=ids).delete()
        Commande.objects.filter(exploitant__user_id__in=ids).delete()
        n, purges = 0, []
        for user in cibles:
            try:
                n += user.delete()[0]
                purges.append(user.username)
            except Exception as erreur:  # PROTECT éventuel
                self.stdout.write(self.style.ERROR(
                    f"Impossible de supprimer {user.username} "
                    f"({erreur})."))
        if connus and not purges:
            self.stdout.write(self.style.NOTICE(
                "Aucun compte de démo trouvé à purger."))
        elif purges:
            self.stdout.write(self.style.SUCCESS(
                f"Comptes de démo supprimés : "
                f"{', '.join(sorted(purges))} ({n} objet(s))."))
        # Les index sont réalignés sur l'id le plus élevé restant :
        # à 1 si la purge a vidé toute la base (100 % démo), sinon
        # à la suite des commandes/paniers réels conservés — aucun
        # doublon possible au repeuplement.
        base_vide = (not Panier.objects.exists()
                     and not Commande.objects.exists())
        reinitialiser_sequences()
        if base_vide:
            self.stdout.write(self.style.SUCCESS(
                "Base sans commande ni panier : index réinitialisés."))
        else:
            self.stdout.write(self.style.SUCCESS(
                "Commandes/paniers réels conservés : index réalignés "
                "à la suite des id existants."))


    def _reset_complet(self):
        """GRAND NETTOYAGE : efface les données de TOUS les comptes,
        démo et réels — commandes, paniers, cartes/boutiques et
        récoltes hebdomadaires. Les COMPTES non démo (admin, pros et
        clients réels) sont conservés, vidés de leurs données."""
        stats = [(Panier.objects.count(), "panier(s)"),
                 (Commande.objects.count(), "commande(s)"),
                 (Carte.objects.count(), "carte(s)"),
                 (SemaineRecolte.objects.count(), "récolte(s)")]
        Panier.objects.all().delete()
        Commande.objects.all().delete()
        Carte.objects.all().delete()
        SemaineRecolte.objects.all().delete()
        reinitialiser_sequences()
        self.stdout.write(self.style.SUCCESS(
            "Base nettoyée : "
            + ", ".join(str(n) + " " + libelle for n, libelle in stats)
            + " supprimé(s) — les comptes réels sont conservés vides "
              "de leurs données, index réalignés."))

    def handle(self, *args, **options):
        if options["reset_complet"]:
            # GRAND NETTOYAGE : purge des comptes de démo PUIS
            # effacement des commandes, paniers, récoltes et cartes
            # de TOUS les comptes (les comptes réels non démo sont
            # conservés, vidés de leurs données). Le peuplement
            # ci-dessous reconstruit ensuite le jeu complet.
            self._purger_demo()
            self._reset_complet()
        if options["purge"]:
            # Purge LARGE : tout compte « demo.* », toute exploitation
            # marquée « démo » (même créée par un jeu plus ancien
            # aujourd'hui disparu de la liste) et les fermes du jeu
            # courant (au cas où un compte aurait été renommé).
            connus = ([s["utilisateur"] for s in FERMES]
                      + [s["utilisateur"] for s in CLIENTS])
            users = (User.objects.filter(username__startswith="demo.")
                     | User.objects.filter(exploitant__est_demo=True)
                     | User.objects.filter(
                         exploitant__nom_espace__in=[
                             s["ferme"] for s in FERMES])
                     ).distinct()
            # Les lignes de commandes et paniers de démo portent des
            # clés étrangères PROTÉGÉES (produits, points) : sans cet
            # effacement préalable, la suppression du compte échoue
            # (ProtectedError) et les espaces sont conservés avec leurs
            # anciens points — les nouveaux types MARCHE/BOUTIQUE ne
            # sont alors jamais appliqués au jeu de démo.
            cibles = list(users)
            ids = [u.pk for u in cibles]
            Panier.objects.filter(exploitant__user_id__in=ids).delete()
            Commande.objects.filter(exploitant__user_id__in=ids).delete()
            n, purges = 0, []
            for user in cibles:
                try:
                    n += user.delete()[0]
                    purges.append(user.username)
                except Exception as erreur:  # PROTECT éventuel
                    self.stdout.write(self.style.ERROR(
                        f"Impossible de supprimer {user.username} "
                        f"({erreur})."))
            if connus and not purges:
                self.stdout.write(self.style.NOTICE(
                    "Aucun compte de démo trouvé à purger."))
            elif purges:
                self.stdout.write(self.style.SUCCESS(
                    f"Comptes de démo supprimés : "
                    f"{', '.join(sorted(purges))} ({n} objet(s))."))
            # Les index sont réalignés sur l'id le plus élevé restant :
            # à 1 si la purge a vidé toute la base (100 % démo), sinon
            # à la suite des commandes/paniers réels conservés — aucun
            # doublon possible au repeuplement.
            base_vide = (not Panier.objects.exists()
                         and not Commande.objects.exists())
            reinitialiser_sequences()
            if base_vide:
                self.stdout.write(self.style.SUCCESS(
                    "Base sans commande ni panier : index réinitialisés."))
            else:
                self.stdout.write(self.style.SUCCESS(
                    "Commandes/paniers réels conservés : index réalignés "
                    "à la suite des id existants."))
            return

        reset_total = bool(options.get("reset_commandes"))
        reset_demo = bool(options.get("reset_commandes_demo"))
        recree = reset_total or reset_demo
        if reset_total:
            # Nettoyage PONCTUEL : on efface TOUTES les commandes et
            # paniers de la base (comptes réels inclus), puis le
            # peuplement ci-dessous régénère les commandes du jeu de
            # démo pour chaque ferme. Panier d'abord (FK SET_NULL),
            # commandes ensuite.
            nb_paniers = Panier.objects.count()
            nb_commandes = Commande.objects.count()
            Panier.objects.all().delete()
            Commande.objects.all().delete()
            reinitialiser_sequences()
            self.stdout.write(self.style.SUCCESS(
                f"Commandes et paniers effacés : {nb_commandes} "
                f"commande(s), {nb_paniers} panier(s) supprimé(s), "
                "index réalignés."))
        elif reset_demo:
            # Nettoyage courant : seules les commandes et paniers des
            # espaces de DÉMONSTRATION sont effacés — les commandes
            # réelles des vrais comptes sont conservées.
            nb_paniers = Panier.objects.filter(
                exploitant__est_demo=True).count()
            nb_commandes = Commande.objects.filter(
                exploitant__est_demo=True).count()
            Panier.objects.filter(exploitant__est_demo=True).delete()
            Commande.objects.filter(exploitant__est_demo=True).delete()
            reinitialiser_sequences()
            self.stdout.write(self.style.SUCCESS(
                f"Commandes et paniers de DÉMO effacés : {nb_commandes} "
                f"commande(s), {nb_paniers} panier(s) — les commandes "
                "réelles sont conservées, index réalignés sur les id "
                "restants."))

        # Les catalogues types par activité doivent être en base avant
        # de piocher les produits : foodtrucks et traiteurs reposent
        # entièrement dessus (évite les catalogues erronés).
        call_command("charger_catalogues_activites")

        clients = self._clients()
        for spec in FERMES:
            resultat = self._ferme(spec, recree_commandes=recree)
            if resultat is None:
                continue
            exploitant, produits, points = resultat
            if not produits:
                # Garde-fou : catalogue vide (produits types absents
                # de la base) — on ne crée pas de commandes vides.
                self.stdout.write(self.style.NOTICE(
                    f"{spec['utilisateur']} : catalogue vide, commandes "
                    "de démo non générées pour cette ferme."))
                continue
            # Garde-fou : les catalogues types comptent une dizaine de
            # produits, mais on reste robuste si un est plus court.
            def pick(i):
                return produits[i % len(produits)]
            deux = [(pick(0), Decimal("2")),
                    (pick(2), Decimal("1"))]
            trois = [(pick(1), Decimal("3")),
                     (pick(3), Decimal("2")),
                     (pick(4), Decimal("1"))]
            # 1. Commande à valider (portail, cliente avec compte)
            self._commande(exploitant, produits, points[0], clients[0],
                            deux, Commande.Statut.NOUVELLE, jours=6)
            # 2. Commande validée → panier en préparation
            self._commande(exploitant, produits, points[0], clients[1],
                           trois, Commande.Statut.VALIDEE, jours=6,
                           panier_statut=Panier.Statut.PREPARATION)
            # 3. Panier prêt (commande sans compte, au marché)
            self._commande(exploitant, produits, points[-1], None,
                           deux, Commande.Statut.VALIDEE, jours=5,
                           panier_statut=Panier.Statut.PRET)
            # 4. Panier livré (lecture seule) avec un ajustement
            ajuste = {pick(1).pk: Decimal("2")}  # 3 kg souhaités → 2 livrés
            self._commande(exploitant, produits, points[-1], clients[0],
                           trois, Commande.Statut.VALIDEE, jours=-2,
                           panier_statut=Panier.Statut.LIVRE,
                           quantite_livree=ajuste)
            # 5. Panier PRÊT pour le compte client d'essai (demo.public)
            #    → permet de tester « Valider la réception ».
            if len(clients) > 2:
                self._commande(exploitant, produits, points[0], clients[2],
                               deux, Commande.Statut.VALIDEE, jours=6,
                               panier_statut=Panier.Statut.PRET)
            # 6. Commande ANNULEE PAR LE CLIENT avec motif : teste le
            #    filtre pro « ❌ Annulées client » et l'affichage du
            #    motif des deux côtés.
            annul_client = self._commande(
                exploitant, produits, points[0], clients[1],
                deux, Commande.Statut.ANNULEE, jours=4)
            annul_client.annulee_par = Commande.AnnulationPar.CLIENT
            annul_client.motif_annulation = ("Finalement absent ce "
                                             "jour-là, désolé !")
            annul_client.save()
            # 7. Panier ANNULE PAR LE PRODUCTEUR : la commande repasse
            #    « Annulée (producteur) » et le motif du panier est
            #    visible côté client — teste le filtre « 🚫 Annulées
            #    par moi » et le bloc motif côté « Mes commandes ».
            annul_pro = self._commande(
                exploitant, produits, points[-1], clients[0],
                deux, Commande.Statut.VALIDEE, jours=3,
                panier_statut=Panier.Statut.PREPARATION)
            panier_pro = Panier.objects.filter(
                commande=annul_pro).first()
            if panier_pro is not None:
                panier_pro.statut = Panier.Statut.ANNULE
                panier_pro.motif_annulation = ("Récolte insuffisante "
                                               "cette semaine, désolé.")
                panier_pro.save()
            annul_pro.statut = Commande.Statut.ANNULEE
            annul_pro.annulee_par = Commande.AnnulationPar.PRODUCTEUR
            annul_pro.save()
        # Rattrapage des espaces de démo plus anciens : tout espace
        # démo sans modules vitrine (jeux créés avant le remplissage
        # automatique) reçoit le jeu de démonstration.
        rattrapes = 0
        for exploitant in Exploitant.objects.filter(est_demo=True):
            vitrine, _cree = ParametresVitrine.objects.get_or_create(
                exploitant=exploitant)
            if not vitrine.modules:
                vitrine.modules = _modules_demo(exploitant)
                vitrine.save(update_fields=["modules"])
                rattrapes += 1
        if rattrapes:
            self.stdout.write(self.style.SUCCESS(
                f"Modules vitrine de démonstration remplis pour "
                f"{rattrapes} espace(s)."))

        self._cartes_demo()

        self.stdout.write(self.style.SUCCESS(
            f"Démonstration prête : {len(FERMES)} espaces fictifs "
            "(Tarn et limitrophes, Bretagne, Loire, Corse, Réunion, "
            "Martinique + 10 pros régionaux diversifiés) avec "
            f"{len(CLIENTS)} clients, commandes à valider, paniers en "
            "préparation, prêts et livrés, récoltes publiées et une "
            "semaine à venir « à publier », cartes saisonnières ou "
            "annuelles et boutiques avec ou sans stock publié."))
        self.stdout.write("Connexion producteur : demo.maraicher, "
                          "demo.vergers, demo.fromager, etc. — mot de "
                          "passe " + MOT_DE_PASSE_DEMO)
