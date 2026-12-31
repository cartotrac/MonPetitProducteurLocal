from django.contrib.auth.models import User
from django.db import models, transaction
from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy


def logo_chemin(instance, filename):
    return f"exploitants/{instance.pk}/logo.png"


def banniere_chemin(instance, filename):
    return f"exploitants/{instance.pk}/banniere.jpg"


def illustration_produit_chemin(instance, filename):
    return f"exploitants/{instance.pk}/produits/{instance.slug}.jpg"


class Exploitant(models.Model):
    """Espace pro local : un compte propriétaire — et des comptes
    rattachés via MembreExploitation — gèrent un même espace, qu'il
    s'agisse d'une exploitation agricole, d'une fromagerie, d'un
    foodtruck ou d'un restaurant.

    Nommage français sans accent, voir docs/DATA_MODEL.md.
    """

    class ModeProduction(models.TextChoices):
        AB = "AB", gettext_lazy("Agriculture Biologique (AB)")
        PERMA = "PERMA", gettext_lazy("Permaculture")
        PAYSAN = "PAYSAN", gettext_lazy("Agriculture paysanne")
        RAISONNE = "RAISONNE", gettext_lazy("Agriculture raisonnée")
        CONV = "CONV", gettext_lazy("Conventionnelle")

    class Activite(models.TextChoices):
        """Segmentation des producteurs locaux : les pros existants sont
        des maraîchers ; d'autres activités (élevage, fromagerie,
        arboriculture…) arriveront, avec leurs propres listes de
        produits. La recherche publique filtre par activité et les
        vignettes l'affichent."""
        MARAICHER = "MARAICHER", gettext_lazy("Maraîcher·ère")
        ARBORICULTEUR = "ARBORICULTEUR", gettext_lazy("Arboriculteur·rice")
        ELEVEUR = "ELEVEUR", gettext_lazy("Éleveur·euse")
        FROMAGER = "FROMAGER", gettext_lazy("Fromager·ère")
        APICULTEUR = "APICULTEUR", gettext_lazy("Apiculteur·rice")
        MICRO_BRASSEUR = "MICRO_BRASSEUR", gettext_lazy("Micro-brasseur·euse")
        CONSERVERIE = "CONSERVERIE", gettext_lazy("Conserverie")
        FOODTRUCK = "FOODTRUCK", gettext_lazy("Foodtruck")
        TRAITEUR = "TRAITEUR", gettext_lazy("Traiteur·e")
        RESTAURANT = "RESTAURANT", gettext_lazy("Restaurant")
        VITICULTEUR = "VITICULTEUR", gettext_lazy("Viticulteur·rice")
        AUTRE = "AUTRE", gettext_lazy("Autre production locale")

    class Specialite(models.TextChoices):
        """Type précis au sein d'une activité — LISTE CONDITIONNELLE :
        chaque métier propose ses propres spécialités (table de
        correspondance ci-dessous) ; le champ n'est éditable que pour
        ces métiers, sinon valeur vide (null)."""
        # 🚚 Foodtrucks
        SANDWICHS = "SANDWICHS", gettext_lazy("Sandwichs & plats")
        PIZZA = "PIZZA", gettext_lazy("Pizza au feu de bois")
        BURGER = "BURGER", gettext_lazy("Burger gourmet")
        TRAITEUR = "TRAITEUR", gettext_lazy("Traiteur")
        ROTISSEUR = "ROTISSEUR", gettext_lazy("Rôtisseur")
        TACOS = "TACOS", gettext_lazy("Tacos & mexicain")
        KEBAB = "KEBAB", gettext_lazy("Kebab & grec")
        GALETTE = "GALETTE", gettext_lazy("Crêpes & galettes")
        POISSON = "POISSON", gettext_lazy("Fish & chips — friture")
        ASIATIQUE = "ASIATIQUE", gettext_lazy("Wok, buns & bao")
        GLACIER = "GLACIER", gettext_lazy("Glaces & desserts")
        # 🥗 Traiteurs
        BUFFET = "BUFFET", gettext_lazy("Buffets & réceptions")
        COCKTAIL = "COCKTAIL", gettext_lazy("Pièces cocktail & verrines")
        FETES = "FETES", gettext_lazy("Repas de fête & banquets")
        MARITIME = "MARITIME", gettext_lazy("Traiteur maritime")
        CHARCUTIER = "CHARCUTIER", gettext_lazy("Charcutier-traiteur")
        # 🍽️ Restaurants
        MARCHE = "MARCHE", gettext_lazy("Cuisine du marché")
        BISTRO = "BISTRO", gettext_lazy("Bistronomie")
        GASTRO = "GASTRO", gettext_lazy("Gastronomique")
        GRILL = "GRILL", gettext_lazy("Grillades & viandes")
        MER = "MER", gettext_lazy("Poissons & fruits de mer")
        PIZZERIA = "PIZZERIA", gettext_lazy("Pizzeria")
        TERROIR = "TERROIR", gettext_lazy("Cuisine de terroir")
        VEGETAL = "VEGETAL", gettext_lazy("Végétal & végétarien")
        # 🐄 Éleveurs
        BOVINE = "BOVINE", gettext_lazy("Viande bovine")
        VOLAILLE = "VOLAILLE", gettext_lazy("Volailles & œufs")
        PORCINE = "PORCINE", gettext_lazy("Porc & charcuterie")
        OVINE = "OVINE", gettext_lazy("Agneau & mouton")
        LAPIN = "LAPIN", gettext_lazy("Lapins")
        AQUACULTURE = "AQUACULTURE", gettext_lazy("Pisciculture & aquaculture")
        ESCARGOT = "ESCARGOT", gettext_lazy("Héliciculture — escargots")
        # 🍇 Viticulteurs
        ROUGE = "ROUGE", gettext_lazy("Vins rouges")
        BLANC = "BLANC", gettext_lazy("Vins blancs")
        ROSE = "ROSE", gettext_lazy("Vins rosés")
        EFFERVESCENT = "EFFERVESCENT", gettext_lazy("Effervescents")
        RAISINS = "RAISINS", gettext_lazy("Raisins de table")

    SPECIALITE_EMOJIS = {
        "SANDWICHS": "🥪", "PIZZA": "🍕", "BURGER": "🍔",
        "TRAITEUR": "🍽️", "ROTISSEUR": "🍗", "TACOS": "🌮",
        "KEBAB": "🥙", "GALETTE": "🥞", "POISSON": "🐟",
        "ASIATIQUE": "🍜", "GLACIER": "🍦",
        "BUFFET": "🍽️", "COCKTAIL": "🥂", "FETES": "🎉",
        "MARITIME": "🦞", "CHARCUTIER": "🥓",
        "MARCHE": "🥗", "BISTRO": "🍷", "GASTRO": "👨‍🍳",
        "GRILL": "🥩", "MER": "🦞", "PIZZERIA": "🍕",
        "TERROIR": "🏡", "VEGETAL": "🥕",
        "BOVINE": "🐄", "VOLAILLE": "🐔", "PORCINE": "🐖",
        "OVINE": "🐑", "LAPIN": "🐇", "AQUACULTURE": "🐟",
        "ESCARGOT": "🐌",
        "ROUGE": "🍷", "BLANC": "🥂", "ROSE": "🍷",
        "EFFERVESCENT": "🥂", "RAISINS": "🍇",
    }

    # Listes conditionnelles : quelles spécialités pour quel métier —
    # les autres activités n'ont pas de spécialité (champ vide/null).
    SPECIALITES_PAR_ACTIVITE = {
        Activite.FOODTRUCK: [
            Specialite.SANDWICHS, Specialite.PIZZA, Specialite.BURGER,
            Specialite.TRAITEUR, Specialite.ROTISSEUR, Specialite.TACOS,
            Specialite.KEBAB, Specialite.GALETTE, Specialite.POISSON,
            Specialite.ASIATIQUE, Specialite.GLACIER],
        Activite.TRAITEUR: [
            Specialite.BUFFET, Specialite.COCKTAIL, Specialite.FETES,
            Specialite.MARITIME, Specialite.CHARCUTIER],
        Activite.RESTAURANT: [
            Specialite.MARCHE, Specialite.BISTRO, Specialite.GASTRO,
            Specialite.GRILL, Specialite.MER, Specialite.PIZZERIA,
            Specialite.TERROIR, Specialite.VEGETAL],
        Activite.ELEVEUR: [
            Specialite.BOVINE, Specialite.VOLAILLE, Specialite.PORCINE,
            Specialite.OVINE, Specialite.LAPIN, Specialite.AQUACULTURE,
            Specialite.ESCARGOT],
        Activite.VITICULTEUR: [
            Specialite.ROUGE, Specialite.BLANC, Specialite.ROSE,
            Specialite.EFFERVESCENT, Specialite.RAISINS],
    }
    ACTIVITES_AVEC_SPECIALITE = frozenset(SPECIALITES_PAR_ACTIVITE)

    class FrequencePublication(models.TextChoices):
        HEBDO = "HEBDO", gettext_lazy("Hebdomadaire")
        QUINZAINE = "QUINZAINE", gettext_lazy("Tous les quinze jours")
        MENSUEL = "MENSUEL", gettext_lazy("Mensuelle")

    class ModeFonctionnement(models.TextChoices):
        RECOLTE = "RECOLTE", gettext_lazy("Récoltes hebdomadaires (paniers)")
        BOUTIQUE = "BOUTIQUE", gettext_lazy("Boutique / stock à date")

    # Visuel de chaque activité (vignettes, badges, popups de carte)
    ACTIVITE_EMOJIS = {"MARAICHER": "🥬", "ARBORICULTEUR": "🍎",
                       "ELEVEUR": "🚜", "FROMAGER": "🧀",
                       "APICULTEUR": "🍯", "MICRO_BRASSEUR": "🍺",
                       "CONSERVERIE": "🥫", "FOODTRUCK": "🚚",
                       "TRAITEUR": "🥗", "RESTAURANT": "🍽️",
                       "VITICULTEUR": "🍇",
                       "AUTRE": "🌾"}

    user = models.OneToOneField(User, on_delete=models.CASCADE,
                                related_name="exploitant")
    nom_espace = models.CharField(gettext_lazy("Nom de l'espace pro"), max_length=150)
    slug = models.SlugField(gettext_lazy("Adresse publique"), max_length=160,
                            unique=True, blank=True)
    siret = models.CharField(gettext_lazy("SIRET"), max_length=14, blank=True)
    mode_production = models.CharField(
        gettext_lazy("Mode de production"), max_length=10,
        choices=ModeProduction.choices, default=ModeProduction.CONV)
    activite = models.CharField(
        gettext_lazy("Activité"), max_length=15, choices=Activite.choices,
        default=Activite.MARAICHER,
        help_text=gettext_lazy("Les pros déjà enregistrés sont typés maraîcher ; "
                  "d'autres activités (élevage, fromagerie, arboriculture…) "
                  "arriveront avec leurs listes de produits dédiées."))
    specialite = models.CharField(
        gettext_lazy("Spécialité"), max_length=12, choices=Specialite.choices,
        blank=True, default="",
        help_text=gettext_lazy("Affine l'activité, listes propres à chaque métier : "
                  "foodtrucks (pizza, burger, tacos…), traiteurs "
                  "(buffets, pièces cocktail…), restaurants (cuisine "
                  "du marché, bistronomie…), éleveurs (bovine, "
                  "volailles…) et viticulteurs (rouges, blancs, "
                  "effervescents…). OPTIONNELLE pour tous, vide pour "
                  "les autres activités."))
    logo = models.ImageField(gettext_lazy("Logo miniature"), upload_to=logo_chemin,
                             blank=True, null=True)
    description = models.TextField(gettext_lazy("Présentation de l'exploitation"), blank=True)
    adresse = models.CharField(gettext_lazy("Adresse"), max_length=255, blank=True)
    ville = models.CharField(gettext_lazy("Ville"), max_length=100, blank=True)
    code_postal = models.CharField(gettext_lazy("Code postal"), max_length=10, blank=True)
    departement = models.CharField(gettext_lazy("Département"), max_length=3,
                                   db_index=True, blank=True)
    telephone = models.CharField(gettext_lazy("Téléphone"), max_length=20, blank=True)
    latitude = models.FloatField(gettext_lazy("Latitude"), blank=True, null=True,
                                 help_text=gettext_lazy("Position sur la carte (optionnel)"))
    longitude = models.FloatField(gettext_lazy("Longitude"), blank=True, null=True,
                                   help_text=gettext_lazy("Position sur la carte (optionnel)"))
    visible = models.BooleanField(gettext_lazy("Visible publiquement"), default=True)
    # Espace fictif créé par la commande peupler_demo : les
    # vignettes, la fiche et la carte l'affichent clairement comme DÉMO.
    est_demo = models.BooleanField(gettext_lazy("Espace de démonstration"),
                                   default=False)
    # Mode de fonctionnement : les maraîchers et arboriculteurs publient
    # des récoltes hebdomadaires livrées en paniers ; les fromagers,
    # éleveurs et micro-brasseurs tiennent plutôt une boutique avec un
    # stock renouvelé à date, des points de vente et des horaires
    # d'ouverture. Les libellés du portail s'adaptent.
    mode_fonctionnement = models.CharField(
        gettext_lazy("Mode de fonctionnement"), max_length=10,
        choices=ModeFonctionnement.choices,
        blank=True,
        help_text=(gettext_lazy("Récoltes : la semaine se publie et se commande en "
                   "paniers. Boutique : un stock de produits à date est "
                   "vendu en direct aux points de vente.")))
    # Cadence des publications saisonnières (ligne de publication du
    # dashboard) : hebdomadaire par défaut, quinzaine ou mensuelle.
    frequence_publication = models.CharField(
        gettext_lazy("Fréquence de publication"), max_length=10,
        choices=FrequencePublication.choices,
        default=FrequencePublication.HEBDO,
        help_text=(gettext_lazy("Cadence des publications saisonnières diffusées aux "
                   "clients : la ligne de publication du dashboard suit "
                   "cette fréquence.")))
    # Quinzaines : démarrage sur les semaines ISO PAIRES au choix du
    # gérant (impaires par défaut) — modifiable sans affecter les
    # publications existantes (chaque publication reste ancrée à son
    # lundi ; seule la grille de la ligne change).
    quinzaine_paire = models.BooleanField(
        gettext_lazy("Quinzaines en semaines paires"), default=False,
        help_text=(gettext_lazy("Quand la fréquence est « tous les quinze jours » : "
                   "les quinzaines démarrent sur les semaines ISO "
                   "paires au lieu d'impaires.")))
    creee_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Espace pro")
        verbose_name_plural = gettext_lazy("Espaces pro")
        ordering = ["nom_espace"]

    def __str__(self):
        return self.nom_espace

    @property
    def emoji_activite(self):
        return self.ACTIVITE_EMOJIS.get(self.activite, "🌾")

    @property
    def emoji_specialite(self):
        return self.SPECIALITE_EMOJIS.get(self.specialite, "")

    @property
    def activite_libelle(self):
        """Libellé d'activité traduit dans la langue active au rendu
        (vignettes, infobullles) — get_activite_display seul reste
        en français (labels des TextChoices)."""
        return str(self.get_activite_display())

    @property
    def specialite_libelle(self):
        """Libellé de spécialité traduit (vide si aucune spécialité)."""
        if not self.specialite:
            return ""
        return str(self.get_specialite_display())

    @property
    def emoji_vitrine(self):
        """Symbole complet affiché sur la carte, la légende et les
        vignettes : symbole d'activité + emoji de spécialité pour les
        métiers qui en ont une (foodtruck, traiteur, restaurant,
        éleveur), symbole d'activité seul sinon."""
        if (self.activite in self.ACTIVITES_AVEC_SPECIALITE
                and self.emoji_specialite):
            return self.emoji_activite + self.emoji_specialite
        return self.emoji_activite

    @property
    def en_mode_boutique(self):
        return (self.mode_fonctionnement
                == self.ModeFonctionnement.BOUTIQUE)

    @property
    def vocab(self):
        """Libellés adaptés à l'ACTIVITÉ pour la publication, et au
        MODE de fonctionnement pour les lieux. « Récoltes » pour les
        productions végétales (maraîchers, arboriculteurs) ; « Cartes »
        pour la restauration (foodtrucks, traiteurs, restaurants —
        carte du jour, sans notion de stock obligatoire) ; « Boutiques » pour toutes
        les autres activités (fromagerie, élevage, miellerie,
        conserverie, microbrasserie…). Les lieux suivent le mode :
        points de livraison et créneaux en paniers hebdo, points de
        vente et horaires d'ouverture en boutique."""
        if self.activite in (self.Activite.FOODTRUCK,
                             self.Activite.TRAITEUR,
                             self.Activite.RESTAURANT):
            publication = {
                "recolte": gettext("carte"), "recoltes": gettext("cartes"),
                "recoltes_titre": gettext("Cartes"),
                "recoltes_emoji": "📜",
                "nouvelle_recolte": gettext("➕ Nouvelle carte"),
                "recolte_hebdo": gettext("carte de la semaine"),
                "article": gettext("plat"), "articles": gettext("plats"),
                "panier": gettext("commande"), "paniers_titre": gettext("Commandes"),
                "paniers_min": gettext("commandes"),
            }
        elif self.activite == self.Activite.VITICULTEUR:
            publication = {
                "recolte": gettext("cuvée"), "recoltes": gettext("cuvées"),
                "recoltes_titre": gettext("Cuvées"),
                "recoltes_emoji": "🍷",
                "nouvelle_recolte": gettext("➕ Nouvelle cuvée"),
                "recolte_hebdo": gettext("cuvée du moment"),
                "article": gettext("produit"), "articles": gettext("produits"),
                "panier": gettext("commande"), "paniers_titre": gettext("Commandes"),
                "paniers_min": gettext("commandes"),
            }
        elif self.activite in (self.Activite.MARAICHER,
                               self.Activite.ARBORICULTEUR):
            publication = {
                "recolte": gettext("récolte"), "recoltes": gettext("récoltes"),
                "recoltes_titre": gettext("Récoltes"),
                "recoltes_emoji": "🧺",
                "nouvelle_recolte": gettext("➕ Nouvelle récolte"),
                "recolte_hebdo": gettext("récolte de la semaine"),
                "article": gettext("produit"), "articles": gettext("produits"),
                "panier": gettext("panier"), "paniers_titre": gettext("Paniers"),
                "paniers_min": gettext("paniers"),
            }
        else:
            publication = {
                "recolte": gettext("boutique"), "recoltes": gettext("boutiques"),
                "recoltes_titre": gettext("Boutiques"),
                "recoltes_emoji": "🛍️",
                "nouvelle_recolte": gettext("➕ Nouvelle boutique"),
                "recolte_hebdo": gettext("boutique de la semaine"),
                "article": gettext("article"), "articles": gettext("articles"),
                "panier": gettext("panier"), "paniers_titre": gettext("Paniers"),
                "paniers_min": gettext("paniers"),
            }
        if self.en_mode_boutique:
            lieux = {
                "point": gettext("point de vente"), "points": gettext("Points de vente"),
                "point_livraison": gettext("Point de vente / retrait"),
                "creneau": gettext("horaire d'ouverture"),
                "creneaux": gettext("horaires d'ouverture"),
                "points_min": gettext("points de vente"),
            }
        else:
            lieux = {
                "point": gettext("point de livraison"),
                "points": gettext("Points de livraison"),
                "point_livraison": gettext("Point de livraison / retrait"),
                "creneau": gettext("créneau de livraison"),
                "creneaux": gettext("créneaux de livraison"),
                "points_min": gettext("points de livraison"),
            }
        return {**publication, **lieux}

    # Libellé du bouton « Commander » des pages publiques (fiche
    # producteur et page de commande) : le verbe et l'emoji suivent le
    # métier — on ne « commande une récolte » que chez un producteur
    # de récoltes, on ne « commande chez un producteur » un camion.
    def libelle_commander(self):
        """Intitulé du bouton d'action public, adapté au métier."""
        activite = self.activite
        if activite in (self.Activite.MARAICHER,
                        self.Activite.ARBORICULTEUR):
            return gettext("🧺 Commande direct récolte")
        if activite == self.Activite.RESTAURANT:
            return gettext("🍽️ Commander au restaurant")
        if activite == self.Activite.FOODTRUCK:
            return gettext("🚚 Commander au truck")
        if activite == self.Activite.VITICULTEUR:
            return gettext("🍷 Commander au domaine")
        return gettext("🧺 Commander nos produits")

    # Libellé de la fiche pro adapté au métier : un foodtruck ou un
    # traiteur n'exploitent pas une « ferme » — la rubrique Paramètres,
    # le menu et le bouton d'enregistrement utilisent ce libellé.
    # Libellé de la fiche pro adapté au métier : l'onglet Paramètres
    # et le menu nomment l'espace selon l'activité — « Ma ferme » pour
    # les productions (maraîcher, arboriculteur, éleveur), « Ma
    # fromagerie », « Ma miellerie », « Ma boutique » pour les
    # activités de transformation (brasserie, conserverie), et le
    # métier de la restauration (restaurant, traiteur, foodtruck).
    LIBELLES_FICHE = {
        "MARAICHER": ("🥬", gettext_lazy("Ma ferme")),
        "ARBORICULTEUR": ("🍎", gettext_lazy("Ma ferme")),
        "ELEVEUR": ("🚜", gettext_lazy("Ma ferme")),
        "AUTRE": ("🌾", gettext_lazy("Mon espace")),
        "FROMAGER": ("🧀", gettext_lazy("Ma fromagerie")),
        "APICULTEUR": ("🍯", gettext_lazy("Ma miellerie")),
        "MICRO_BRASSEUR": ("🍺", gettext_lazy("Ma boutique")),
        "CONSERVERIE": ("🥫", gettext_lazy("Ma boutique")),
        "RESTAURANT": ("🍽️", gettext_lazy("Mon restaurant")),
        "TRAITEUR": ("🥗", gettext_lazy("Mon traiteur")),
        "FOODTRUCK": ("🚚", gettext_lazy("Mon foodtruck")),
        "VITICULTEUR": ("🍇", gettext_lazy("Mon domaine")),
    }

    @property
    def libelle_fiche(self):
        """« Ma ferme », « Mon foodtruck » ou « Ma boutique » selon
        l'activité du pro."""
        return str(self.LIBELLES_FICHE.get(self.activite, ("", gettext_lazy("Mon espace")))[1])

    @property
    def titre_fiche(self):
        """Libellé précédé de son emoji, prêt pour un titre de page ou
        une entrée de menu."""
        emoji, libelle = self.LIBELLES_FICHE.get(
            self.activite, ("🚜", gettext_lazy("Mon espace")))
        # Métier à spécialité : l'icône la porte aussi (🚚🍕, 🍽️🥗…),
        # comme sur la carte et les vignettes.
        if (self.activite in self.ACTIVITES_AVEC_SPECIALITE
                and self.specialite):
            emoji = emoji + self.emoji_specialite
        return f"{emoji} {str(libelle)}"

    # Libellé « équipe » selon l'activité, page publique producteur :
    # « L'équipe d'éleveurs », « L'équipe de brasseurs »…
    EQUIPE_LIBELLES = {
        "MARAICHER": gettext_lazy("L'équipe de maraîchers"),
        "ARBORICULTEUR": gettext_lazy("L'équipe d'arboriculteurs"),
        "ELEVEUR": gettext_lazy("L'équipe d'éleveurs"),
        "FROMAGER": gettext_lazy("L'équipe de fromagers"),
        "APICULTEUR": gettext_lazy("L'équipe d'apiculteurs"),
        "MICRO_BRASSEUR": gettext_lazy("L'équipe de brasseurs"),
        "CONSERVERIE": gettext_lazy("L'équipe de la conserverie"),
        "FOODTRUCK": gettext_lazy("L'équipe du foodtruck"),
        "TRAITEUR": gettext_lazy("L'équipe de traiteurs"),
        "RESTAURANT": gettext_lazy("L'équipe du restaurant"),
        "AUTRE": gettext_lazy("L'équipe de l'espace"),
    }

    @property
    def libelle_equipe(self):
        return str(self.EQUIPE_LIBELLES.get(self.activite,
                                        gettext_lazy("L'équipe de l'espace")))

    # Fréquence de publication par défaut selon l'activité
    # (sélecteur du dashboard) : le maraîcher publie chaque semaine,
    # l'arboriculteur ou la fromagerie plutôt chaque mois. Une seule
    # valeur désormais — l'ancien réglage « rythme de la vitrine »
    # (page Paramètres) est fusionné dedans.
    FREQUENCES_DEFAUT = {
        "MARAICHER": "HEBDO", "ARBORICULTEUR": "MENSUEL",
        "FOODTRUCK": "HEBDO", "TRAITEUR": "MENSUEL",
        "APICULTEUR": "MENSUEL", "MICRO_BRASSEUR": "MENSUEL",
        "CONSERVERIE": "MENSUEL", "FROMAGER": "MENSUEL",
        "ELEVEUR": "MENSUEL", "VITICULTEUR": "MENSUEL",
        "AUTRE": "HEBDO",
    }

    @property
    def libelle_rythme(self):
        """Libellé de l'encart vitrine, déduit de la fréquence de
        publication du dashboard : « …de la semaine », « …de la
        quinzaine », « …du mois »."""
        freq = self.frequence_publication or self.FREQUENCES_DEFAUT.get(
            self.activite, self.FrequencePublication.HEBDO)
        return {"HEBDO": gettext("de la semaine"),
                "QUINZAINE": gettext("de la quinzaine"),
                "MENSUEL": gettext("du mois")}.get(freq, gettext("de la semaine"))

    @property
    def libelle_frequence_publication(self):
        """Libellé traduit de la fréquence de publication."""
        return str(self.get_frequence_publication_display())

    @property
    def titre_publications(self):
        """Rubrique du dashboard pro, accordée au rythme choisi :
        « Publications de la semaine / de la quinzaine / du mois »."""
        return gettext("Publications {rythme}").format(
            rythme=self.libelle_rythme)

    @property
    def titre_semaine(self):
        """Titre de l'encart vitrine, accordé à l'activité, à l'équipe
        (Mes/Notre) et au rythme choisi : « Récolte de la semaine »,
        « Ma carte de la semaine », « Nos plats du mois », « Mes
        produits de la semaine », « Mes productions du mois »…"""
        nous = self.membres.filter(user__is_superuser=False).exists()
        rythme = self.libelle_rythme
        if self.activite in (self.Activite.MARAICHER,
                             self.Activite.ARBORICULTEUR):
            return (gettext("Nos récoltes {rythme}").format(rythme=rythme)
                    if nous else gettext("Récolte {rythme}").format(rythme=rythme))
        if self.activite == self.Activite.FOODTRUCK:
            return (gettext("Nos produits {rythme}").format(rythme=rythme)
                    if nous else gettext("Mes produits {rythme}").format(rythme=rythme))
        if self.activite == self.Activite.TRAITEUR:
            return (gettext("Nos plats {rythme}").format(rythme=rythme)
                    if nous else gettext("Mes plats {rythme}").format(rythme=rythme))
        if self.activite == self.Activite.VITICULTEUR:
            return (gettext("Nos cuvées {rythme}").format(rythme=rythme)
                    if nous else gettext("Mes cuvées {rythme}").format(rythme=rythme))
        if self.activite in (self.Activite.APICULTEUR,
                             self.Activite.MICRO_BRASSEUR,
                             self.Activite.CONSERVERIE):
            return (gettext("Nos productions {rythme}").format(rythme=rythme)
                    if nous else gettext("Mes productions {rythme}").format(rythme=rythme))
        return (gettext("Nos produits {rythme}").format(rythme=rythme)
                if nous else gettext("Mes produits {rythme}").format(rythme=rythme))

    @property
    def titres_avoir(self):
        """Titre de l'encart « à venir » de la vitrine publique,
         accordé à l'activité."""
        if self.activite in (self.Activite.MARAICHER,
                             self.Activite.ARBORICULTEUR):
            return gettext("Récoltes à venir")
        if self.activite == self.Activite.FOODTRUCK:
            return gettext("Arrêts & marchés à venir")
        if self.activite == self.Activite.TRAITEUR:
            return gettext("Plats à venir")
        if self.activite in (self.Activite.APICULTEUR,
                             self.Activite.MICRO_BRASSEUR,
                             self.Activite.CONSERVERIE):
            return gettext("Productions à venir")
        return gettext("Produits à venir")

    # Activités disposant d'une CARTE / BOUTIQUE stable en vitrine (en
    # plus de l'encart de la semaine) : menus et plats pour traiteurs
    # et foodtrucks, boutique à date pour fromagers, apiculteurs,
    # conserveries et micro-brasseurs.
    @property
    def a_carte_boutique(self):
        return self.activite in (self.Activite.FOODTRUCK,
                                 self.Activite.TRAITEUR,
                                 self.Activite.RESTAURANT,
                                 self.Activite.FROMAGER,
                                 self.Activite.APICULTEUR,
                                 self.Activite.MICRO_BRASSEUR,
                                 self.Activite.CONSERVERIE,
                                 self.Activite.ELEVEUR)

    @property
    def titre_carte_boutique(self):
        """« Ma carte » (foodtruck, restaurant), « Mes menus » (traiteur), « Ma
        boutique » (fromager, apiculteur, conserverie, brasseur, éleveur) —
        « Notre » dès que l'équipe s'étoffe."""
        nous = self.membres.filter(user__is_superuser=False).exists()
        if self.activite in (self.Activite.FOODTRUCK,
                             self.Activite.RESTAURANT):
            return gettext("Notre carte") if nous else gettext("Ma carte")
        if self.activite == self.Activite.TRAITEUR:
            return gettext("Nos menus") if nous else gettext("Mes menus")
        return gettext("Notre boutique") if nous else gettext("Ma boutique")

    @property
    def titre_points_vitrine(self):
        """Titre de la rubrique des points de la vitrine : les
        foodtrucks exposent des EMPLACEMENTS (qui peuvent être sur des
        marchés), les autres des points de retrait."""
        if self.activite == self.Activite.FOODTRUCK:
            return gettext("Emplacements & marchés")
        if self.en_mode_boutique:
            return gettext("Boutiques, marchés & points de vente")
        return gettext("Boutiques, marchés & points de livraison")

    def save(self, *args, **kwargs):
        # À la création : fréquence de publication par défaut adaptée
        # au métier (le formulaire d'inscription ne la propose pas).
        if (self._state.adding
                and self.frequence_publication
                in ("", self.FrequencePublication.HEBDO)):
            self.frequence_publication = self.FREQUENCES_DEFAUT.get(
                self.activite, self.FrequencePublication.HEBDO)
        if not self.slug:
            from django.utils.text import slugify
            base = slugify(self.nom_espace) or "exploitant"
            slug = base
            n = 2
            while Exploitant.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        # Département déduit du code postal (2 premiers chiffres) s'il
        # n'est pas saisi : la recherche « 81 » / « Tarn » s'appuie dessus.
        if not self.departement and self.code_postal:
            self.departement = self.code_postal[:2]
        # Mode de fonctionnement par défaut selon l'activité : récoltes
        # hebdomadaires pour maraîchers et arboriculteurs, boutique /
        # stock à date pour les autres (fromager, éleveur, ruche,
        # micro-brasserie…). L'exploitant peut changer dans Paramètres.
        if not self.mode_fonctionnement:
            self.mode_fonctionnement = (
                self.ModeFonctionnement.BOUTIQUE
                if self.activite not in (self.Activite.MARAICHER,
                                         self.Activite.ARBORICULTEUR)
                else self.ModeFonctionnement.RECOLTE)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("portal:producer_detail", kwargs={"slug": self.slug})

    @property
    def logo_url(self):
        """URL du logo : fichier si présent, ou logo externe configuré dans ParamètresVitrine."""
        if self.logo:
            try:
                return self.logo.url
            except Exception:
                pass
        try:
            return (self.parametres_vitrine.reseaux or {}).get("logo_url", "")
        except Exception:
            return ""

    @property
    def logo_forme(self):
        """Forme d'affichage du logo (vignettes de recherche et
        vitrine) : cercle par défaut, carré ou arrondi au choix du
        gérant — stockée dans ParametresVitrine.reseaux["logo_forme"],
        valeur manquante = ROND."""
        try:
            forme = (self.parametres_vitrine.reseaux
                     or {}).get("logo_forme", "ROND")
        except Exception:
            return "ROND"
        return forme if forme in ("ROND", "CARRE", "ARRONDI") else "ROND"

    @property
    def siret_valide(self):
        """SIRET syntaxiquement valide : 14 chiffres, clé de Luhn correcte.
        (Validation de forme, sans appel au registre national en V1.)"""
        chiffres = "".join(c for c in (self.siret or "") if c.isdigit())
        if len(chiffres) != 14:
            return False
        total = 0
        for i, c in enumerate(chiffres):
            d = int(c)
            if i % 2 == 0:  # 14 chiffres : indices pairs doublés depuis la gauche
                d *= 2
                if d > 9:
                    d -= 9
            total += d
        return total % 10 == 0


class ProfilClient(models.Model):
    """Profil client (optionnel, pour faciliter les commandes récurrentes)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE,
                                related_name="profil_client")
    telephone = models.CharField(gettext_lazy("Téléphone"), max_length=20, blank=True)
    adresse = models.CharField(gettext_lazy("Adresse"), max_length=255, blank=True)
    ville = models.CharField(gettext_lazy("Ville"), max_length=100, blank=True)
    code_postal = models.CharField(gettext_lazy("Code postal"), max_length=10, blank=True)
    photo_url = models.URLField(
        gettext_lazy("Photo externe"), max_length=1024, blank=True,
        help_text=gettext_lazy("Lien vers une photo hébergée ailleurs (drive, cloud, "
                  "réseau) : rien n'est hébergé par le portail."))
    alias = models.CharField(
        gettext_lazy("Alias affiché"), max_length=80, blank=True,
        help_text=gettext_lazy("S'il est renseigné, l'alias remplace le nom du compte "
                  "partout où il apparaît (salutation, commandes passées "
                  "en nom propre) — personnalisable dans « Mon profil »."))

    def __str__(self):
        return gettext('Client : {0}').format(self.user.get_full_name() or self.user.username)


class Categorie(models.Model):
    """Catégorie définie par chaque exploitant (issue #5)."""

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="categories")
    # Catalogue de rattachement (multi-catalogues : saisonnier, fixe,
    # carte de saison… un seul actif à la fois par espace pro).
    catalogue = models.ForeignKey(
        "Catalogue", on_delete=models.CASCADE,
        related_name="categories", null=True, blank=True,
        verbose_name=gettext_lazy("Catalogue"))
    nom = models.CharField(gettext_lazy("Nom"), max_length=80)
    slug = models.SlugField(max_length=100, blank=True)
    position = models.PositiveSmallIntegerField(gettext_lazy("Position"), default=0)
    # Médias externes de la catégorie (liens drive/cloud, un ou
    # plusieurs) : attributs["medias"] = ["https://…", …]
    attributs = models.JSONField(
        gettext_lazy("Attributs libres"), default=dict, blank=True,
        help_text=gettext_lazy('Ex : {"medias": ["https://…"]}'))

    class Meta:
        verbose_name = gettext_lazy("Catégorie")
        constraints = [
            # Nom de catégorie unique PAR CATALOGUE : « Burgers » peut
            # exister dans plusieurs catalogues du même espace pro
            # (duplication de listes, catalogues saisonniers). L'ancienne
            # unicité (« exploitant », « nom ») héritée de l'époque
            # mono-liste bloquait la duplication. Les catégories hors
            # catalogue (catalogue NULL, ex. produits d'historique
            # détachés) échappent à la contrainte : PostgreSQL n'applique
            # pas UNIQUE quand une colonne de la clé est NULL.
            models.UniqueConstraint(
                fields=["exploitant", "catalogue", "nom"],
                name="categorie_unique_par_catalogue"),
        ]
        ordering = ["position", "nom"]

    def __str__(self):
        return self.nom

    def save(self, *args, **kwargs):
        if not self.slug:
            from django.utils.text import slugify
            self.slug = slugify(self.nom)
        super().save(*args, **kwargs)

    @property
    def medias(self):
        """Liens médias externes de la catégorie (drive, cloud…)."""
        return (self.attributs or {}).get("medias", [])


class Catalogue(models.Model):
    """Catalogue d'un espace pro : chaque espace peut tenir PLUSIEURS
    catalogues (saisonnier, fixe, carte de saison, jardin…) mais UN
    SEUL est actif à la fois — c'est lui qui est édité en place et
    qui alimente les publications (récoltes, cartes, boutiques).
    Un catalogue archivé est simplement rangé, jamais supprimé :
    réactivable à tout moment."""

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="catalogues")
    nom = models.CharField(gettext_lazy("Nom"), max_length=120)
    actif = models.BooleanField(
        gettext_lazy("Catalogue actif"), default=False,
        help_text=gettext_lazy("Un seul catalogue actif à la fois par espace pro : "
                  "c'est lui qui permet l'édition rapide des listes "
                  "de publications saisonnières ou fixes."))
    archive = models.BooleanField(
        gettext_lazy("Archivé"), default=False,
        help_text=gettext_lazy("Catalogue rangé : plus proposé à l'édition ni aux "
                  "publications, réactivable à tout moment."))
    position = models.PositiveSmallIntegerField(gettext_lazy("Position"), default=0)
    cree_le = models.DateTimeField(gettext_lazy("Créé le"), auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Catalogue")
        verbose_name_plural = gettext_lazy("Catalogues")
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.nom} ({self.exploitant.nom_espace})"


class ProduitStandard(models.Model):
    """Produit du catalogue standard embarqué (~80–120 produits types,
    issue #1). Lecture seule pour les exploitants : point de départ
    copiable. Illustrations emojis/SVG embarquées : zéro dépendance."""

    class Unite(models.TextChoices):
        KG = "KG", gettext_lazy("le kg")
        PIECE = "PC", gettext_lazy("la pièce")
        BOTTE = "BO", gettext_lazy("la botte")
        BARQUETTE = "BQ", gettext_lazy("la barquette")

    nom = models.CharField(gettext_lazy("Nom"), max_length=150)
    categorie = models.CharField(gettext_lazy("Catégorie standard"), max_length=80)
    # Catalogue rattaché à une activité : le catalogue « maraîcher »
    # historique reste la base des producteurs maraîchers ; chaque
    # activité (arboriculture, élevage, fromagerie, ruche…) dispose de
    # sa propre liste, tous catalogues restant accessibles.
    activite = models.CharField(
        gettext_lazy("Activité"), max_length=15,
        choices=Exploitant.Activite.choices,
        default=Exploitant.Activite.MARAICHER)
    unite_vente = models.CharField(gettext_lazy("Unité de vente"), max_length=2,
                                   choices=Unite.choices, default=Unite.KG)
    saisons = models.JSONField(gettext_lazy("Saisons"), default=list, blank=True,
                               help_text=gettext_lazy('Ex : ["printemps", "été"]'))
    emoji = models.CharField(gettext_lazy("Emoji"), max_length=8, blank=True)
    svg = models.TextField(gettext_lazy("SVG inline"), blank=True)
    prix_indicatif = models.DecimalField(
        gettext_lazy("Prix indicatif (€)"), max_digits=6, decimal_places=2,
        null=True, blank=True,
        help_text=gettext_lazy("Prix unitaire réaliste suggéré par défaut lors de la copie."))

    class Meta:
        verbose_name = gettext_lazy("Produit standard")
        verbose_name_plural = gettext_lazy("Produits standard (catalogue embarqué)")
        ordering = ["categorie", "nom"]

    def __str__(self):
        return f"{self.emoji} {self.nom}".strip()


class Produit(models.Model):
    """Produit du catalogue d'un exploitant.

    Attributs libres en JSONB (issue #5), traçabilité de la copie depuis le
    catalogue standard (issue #1), produits perso autorisés.
    """

    class Unite(models.TextChoices):
        KG = "KG", gettext_lazy("le kg")
        PIECE = "PC", gettext_lazy("la pièce")
        BOTTE = "BO", gettext_lazy("la botte")
        BARQUETTE = "BQ", gettext_lazy("la barquette")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="produits")
    categorie = models.ForeignKey(Categorie, on_delete=models.SET_NULL,
                                  null=True, blank=True,
                                  related_name="produits")
    # Catalogue de rattachement (multi-catalogues) : le catalogue
    # ACTIF de l'espace pro est celui proposé à l'édition rapide et
    # aux publications.
    catalogue = models.ForeignKey(
        "Catalogue", on_delete=models.CASCADE,
        related_name="produits", null=True, blank=True,
        verbose_name=gettext_lazy("Catalogue"))
    nom = models.CharField(gettext_lazy("Nom"), max_length=150)
    slug = models.SlugField(max_length=160, blank=True)
    description = models.TextField(gettext_lazy("Description"), blank=True)
    illustration = models.ImageField(gettext_lazy("Photo"),
                                      upload_to=illustration_produit_chemin,
                                      blank=True, null=True)
    # Unité de vente : code de la liste par défaut OU libellé
    # personnalisé saisi par l'exploitant (16 caractères max).
    unite_vente = models.CharField(gettext_lazy("Unité de vente"), max_length=16,
                                   choices=Unite.choices, default=Unite.KG)
    attributs = models.JSONField(gettext_lazy("Attributs libres"), default=dict, blank=True,
                                 help_text=gettext_lazy('Ex : {"variété": "Butternut", "label": "AB"}'))
    origine_standard = models.ForeignKey(ProduitStandard,
                                          on_delete=models.SET_NULL,
                                          null=True, blank=True,
                                          related_name="copies")
    perso = models.BooleanField(gettext_lazy("Créé pour mon usage propre"), default=False)
    prix = models.DecimalField(gettext_lazy("Prix de référence (€)"), max_digits=6,
                               decimal_places=2, null=True, blank=True)
    actif = models.BooleanField(gettext_lazy("Actif"), default=True)
    # Ordre d'affichage au sein de la catégorie (mode édition du
    # dashboard : boutons ▲▼ pour reclasser les produits).
    position = models.PositiveSmallIntegerField(gettext_lazy("Position"), default=0)
    emoji = models.CharField(
        gettext_lazy("Emoji"), max_length=8, blank=True,
        help_text=gettext_lazy("Symbole affiché dans toutes les listes : hérité du "
                  "produit type d'origine, ou deviné par mot-clé "
                  "(commande charger_catalogues_activites)."))

    class Meta:
        verbose_name = gettext_lazy("Produit")
        unique_together = ("exploitant", "slug")
        ordering = ["categorie__position", "categorie__nom",
                    "position", "nom"]

    def __str__(self):
        return f"{self.nom} ({self.exploitant.nom_espace})"

    def save(self, *args, **kwargs):
        from django.utils.text import slugify
        if not self.slug or self.slug == slugify(self.nom or ""):
            # Slug dérivé du nom, dédoublonné au sein de l'exploitation
            # (comme Exploitant) : deux produits homonymes ne doivent
            # pas casser la contrainte (exploitant, slug).
            base = slugify(self.nom) or "produit"
            slug = base
            n = 2
            while Produit.objects.filter(
                    exploitant_id=self.exploitant_id,
                    slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    # Libellé d'unité pour l'affichage public : « kg », « pièce(s) »…
    UNITES_COURTES = {"KG": gettext_lazy("kg"), "PC": gettext_lazy("pièce(s)"),
                      "BO": gettext_lazy("botte(s)"),
                      "BQ": gettext_lazy("barquette(s)")}
    # Singulier / pluriel accordés à la quantité (kg invariable).
    UNITES_ACCORD = {"KG": (gettext_lazy("kg"), gettext_lazy("kg")),
                     "PC": (gettext_lazy("pièce"), gettext_lazy("pièces")),
                     "BO": (gettext_lazy("botte"), gettext_lazy("bottes")),
                     "BQ": (gettext_lazy("barquette"), gettext_lazy("barquettes"))}

    @property
    def unite_courte(self):
        return str(self.UNITES_COURTES.get(self.unite_vente, self.unite_vente))

    def unite_pour(self, quantite):
        """Libellé d'unité accordé à la quantité : 1 pièce, 2 pièces ;
        0,5 kg, 3 kg (le kilogramme est invariable)."""
        try:
            q = float(quantite or 0)
        except (TypeError, ValueError):
            q = 0
        singulier, pluriel = self.UNITES_ACCORD.get(
            self.unite_vente, (self.unite_vente, self.unite_vente))
        return str(pluriel if q > 1 else singulier)

    @property
    def image_externe(self):
        """Lien vers une photo hébergée ailleurs (drive, cloud, réseau) :
        stocké dans attributs["image_url"] — zéro stockage local."""
        return (self.attributs or {}).get("image_url", "")


class SemaineRecolte(models.Model):
    """Récolte d'une semaine donnée pour un exploitant.

    L'exploitant paramètre chaque semaine ce qui est visible côté vitrine.
    """

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="semaines")
    lundi = models.DateField(gettext_lazy("Lundi de la semaine"), db_index=True)
    note = models.CharField(gettext_lazy("Note / actualité de la semaine"), max_length=255,
                            blank=True)
    publiee = models.BooleanField(gettext_lazy("Publiée aux clients"), default=True)

    class Meta:
        verbose_name = gettext_lazy("Semaine de récolte")
        verbose_name_plural = gettext_lazy("Semaines de récolte")
        unique_together = ("exploitant", "lundi")
        ordering = ["-lundi"]

    def __str__(self):
        return gettext('Récolte du {0} — {1}').format(self.lundi, self.exploitant.nom_espace)


class LigneRecolte(models.Model):
    """Ligne de récolte : ESTIMATION indicative de quantité + prix.

    ⚠️ Les quantités saisies sont des ESTIMATIONS, pas un stock :
    elles informent le client mais ne bloquent ni ne décomptent aucune
    commande. Seules les quantités livrées dans les paniers comptent.
    """

    recolte = models.ForeignKey(SemaineRecolte, on_delete=models.CASCADE,
                                related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.CASCADE,
                                related_name="lignes_recolte")
    # Facultatifs (restauration : une carte de plats n'a pas de volume
    # estimé) — null = publié sans plafond de disponibilité.
    quantite_estimee = models.DecimalField(gettext_lazy("Quantité estimée"),
                                           max_digits=8, decimal_places=2,
                                           null=True, blank=True)
    prix_unitaire = models.DecimalField(gettext_lazy("Prix unitaire (€)"),
                                        max_digits=6, decimal_places=2,
                                        null=True, blank=True)

    class Meta:
        verbose_name = gettext_lazy("Ligne de récolte (estimation)")
        unique_together = ("recolte", "produit")

    def __str__(self):
        return f"{self.produit.nom} ~{self.quantite_estimee} @ {self.prix_unitaire}€"


class PointLivraison(models.Model):
    """Point de mise en relation avec la clientèle : livraison de
    paniers, boutique / point de vente, ou stand sur un marché. Les
    créneaux récurrents (jours, horaires, fréquence) se rattachent à
    n'importe lequel de ces types."""

    class Type(models.TextChoices):
        LIVRAISON = "LIVRAISON", gettext_lazy("Point de livraison / retrait")
        BOUTIQUE = "BOUTIQUE", gettext_lazy("Boutique / point de vente")
        MARCHE = "MARCHE", gettext_lazy("Marché")
        EMPLACEMENT = "EMPLACEMENT", gettext_lazy("Emplacement / arrêt foodtruck")

    TYPE_EMOJIS = {"LIVRAISON": "📍", "BOUTIQUE": "🏪", "MARCHE": "🎪",
                   "EMPLACEMENT": "🚚"}

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="points_livraison")
    nom = models.CharField(gettext_lazy("Nom"), max_length=150)
    adresse = models.CharField(gettext_lazy("Adresse"), max_length=255)
    ville = models.CharField(gettext_lazy("Ville"), max_length=100)
    code_postal = models.CharField(gettext_lazy("Code postal"), max_length=10)
    note = models.TextField(gettext_lazy("Précisions"), blank=True)
    # Position cartographique (Plan IGN) : géocodée depuis l'adresse ou
    # posée par clic sur la carte par le maraîcher ; transmise au client
    # dès que son panier passe en prêt/livré (lien vers la carte).
    latitude = models.FloatField(gettext_lazy("Latitude"), null=True, blank=True)
    longitude = models.FloatField(gettext_lazy("Longitude"), null=True, blank=True)
    # Type de mise en relation : livraison de paniers (maraîchers et
    # arboriculteurs), boutique / point de vente, ou marché — tout
    # producteur peut aussi déclarer des créneaux récurrents sur un
    # marché (stand hebdomadaire, bisomadaire, mensuel).
    type_point = models.CharField(
        gettext_lazy("Type de mise en relation"), max_length=12,
        choices=Type.choices, default=Type.LIVRAISON,
        help_text=gettext_lazy("Livraison de paniers, vente en boutique ou stand de "
                  "marché : les créneaux récurrents se rattachent à "
                  "n'importe lequel de ces points."))

    class Meta:
        verbose_name = gettext_lazy("Point de livraison")
        ordering = ["ville", "nom"]

    def __str__(self):
        return f"{self.nom} ({self.ville})"

    @property
    def emoji_type(self):
        return self.TYPE_EMOJIS.get(self.type_point, "📍")


class CreneauLivraison(models.Model):
    """Créneau récurrent : jour, horaires, fréquence, capacité."""

    class Frequence(models.TextChoices):
        HEBDO = "H", gettext_lazy("Chaque semaine")
        BIS = "B", gettext_lazy("Une semaine sur deux")
        MENSUEL = "M", gettext_lazy("Une fois par mois")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="creneaux")
    point_livraison = models.ForeignKey(PointLivraison,
                                        on_delete=models.CASCADE,
                                        related_name="creneaux",
                                        blank=True, null=True)
    jour = models.PositiveSmallIntegerField(
        gettext_lazy("Jour"),
        choices=[(1, gettext_lazy("Lundi")), (2, gettext_lazy("Mardi")), (3, gettext_lazy("Mercredi")), (4, gettext_lazy("Jeudi")),
                 (5, gettext_lazy("Vendredi")), (6, gettext_lazy("Samedi")), (7, gettext_lazy("Dimanche"))],
    )
    heure_debut = models.TimeField(gettext_lazy("Début"))
    heure_fin = models.TimeField(gettext_lazy("Fin"))
    frequence = models.CharField(gettext_lazy("Fréquence"), max_length=1,
                                choices=Frequence.choices,
                                default=Frequence.HEBDO)
    capacite = models.PositiveSmallIntegerField(
        gettext_lazy("Capacité (paniers/commandes)"), default=10)

    class Meta:
        verbose_name = gettext_lazy("Créneau de livraison")
        ordering = ["jour", "heure_debut"]

    def __str__(self):
        return (f"{str(self.get_jour_display())} {self.heure_debut}–{self.heure_fin} "
                f"({str(self.get_frequence_display())})")


class Carte(models.Model):
    """Carte / boutique stable d'un traiteur, foodtruck ou
    producteur en mode boutique (fromager, apiculteur, conserverie,
    micro-brasseur) : vitrine permanente EN PLUS de l'encart de la
    semaine — le côté « boutique stable » qui convient à la majorité,
    quand l'encart saisonnier reste dans l'esprit récoltes du site.

    Plusieurs cartes coexistent (brouillons, versions archivées et
    republiables) mais UNE SEULE est active à la fois."""

    class Statut(models.TextChoices):
        BROUILLON = "BROUILLON", gettext_lazy("Brouillon")
        ACTIVE = "ACTIVE", gettext_lazy("Publiée (active)")
        ARCHIVEE = "ARCHIVEE", gettext_lazy("Archivée")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="cartes")
    nom = models.CharField(
        gettext_lazy("Nom de la carte"), max_length=120,
        help_text=gettext_lazy("Ex : « Carte du moment », « Menu de fête », "
                  "« En boutique en ce moment »."))
    statut = models.CharField(gettext_lazy("Statut"), max_length=10,
                              choices=Statut.choices,
                              default=Statut.BROUILLON, db_index=True)
    creee_le = models.DateTimeField(gettext_lazy("Créée le"), auto_now_add=True)
    maj_le = models.DateTimeField(gettext_lazy("Mise à jour"), auto_now=True)

    class Meta:
        verbose_name = gettext_lazy("Carte / boutique")
        verbose_name_plural = gettext_lazy("Cartes / boutiques")
        ordering = ["-maj_le"]

    def __str__(self):
        return f"{self.nom} — {self.exploitant.nom_espace} ({self.statut})"

    def activer(self):
        """Publie cette carte : la carte active précédente passe en
        archive (une seule active à la fois)."""
        with transaction.atomic():
            (Carte.objects.filter(exploitant=self.exploitant,
                                  statut=Carte.Statut.ACTIVE)
             .exclude(pk=self.pk)
             .update(statut=Carte.Statut.ARCHIVEE))
            self.statut = Carte.Statut.ACTIVE
            self.save(update_fields=["statut", "maj_le"])


class LigneCarte(models.Model):
    """Ligne d'une carte/boutique : reprend un PRODUIT du catalogue
    de l'exploitant (copié du catalogue de référence ou perso) ou une
    ligne entièrement libre (plat du jour, menu…), avec son prix."""

    carte = models.ForeignKey(Carte, on_delete=models.CASCADE,
                              related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.SET_NULL,
                                null=True, blank=True,
                                related_name="lignes_cartes")
    nom_libre = models.CharField(
        gettext_lazy("Nom (ligne libre)"), max_length=150, blank=True, default="",
        help_text=gettext_lazy("Si la ligne ne reprend pas un produit du catalogue."))
    section = models.CharField(
        gettext_lazy("Section"), max_length=80, blank=True, default="",
        help_text=gettext_lazy("Ex : « Entrées », « Plats », « Fromages au lait cru »…"))
    description = models.TextField(gettext_lazy("Description"), blank=True)
    # Les lignes de carte reprennent l'unité du produit, y compris
    # une unité personnalisée (16 caractères max, liste par défaut).
    unite_vente = models.CharField(gettext_lazy("Unité de vente"), max_length=16,
                                   choices=Produit.Unite.choices,
                                   default=Produit.Unite.KG)
    prix = models.DecimalField(gettext_lazy("Prix (€)"), max_digits=6, decimal_places=2,
                               null=True, blank=True,
                               help_text=gettext_lazy("Vide : prix du produit lié."))
    # Stock publié sur la ligne (boutiques, cartes, menus) : vide =
    # vendu sans suivi de stock. Le restant affiché aux clients
    # décompte les quantités des commandes VALIDÉES uniquement
    # (après ajustement éventuel par l'exploitant).
    stock = models.DecimalField(
        gettext_lazy("Stock publié"), max_digits=8, decimal_places=2, null=True,
        blank=True,
        help_text=gettext_lazy("Quantité mise en vente : vide = illimité."))
    position = models.PositiveSmallIntegerField(gettext_lazy("Position"), default=0)

    class Meta:
        verbose_name = gettext_lazy("Ligne de carte")
        verbose_name_plural = gettext_lazy("Lignes de carte")
        ordering = ["section", "position", "id"]

    def __str__(self):
        return f"{self.nom} ({self.carte.nom})"

    @property
    def nom(self):
        return self.produit.nom if self.produit else (self.nom_libre or "—")

    @property
    def prix_affiche(self):
        if self.prix is not None:
            return self.prix
        return self.produit.prix if self.produit else None

    @property
    def emoji(self):
        if not self.produit:
            return ""
        if self.produit.emoji:
            return self.produit.emoji
        return (self.produit.origine_standard.emoji
                if self.produit.origine_standard else "")

    @property
    def unite_courte(self):
        return str(Produit.UNITES_COURTES.get(self.unite_vente,
                                          self.unite_vente))


class Commande(models.Model):
    """Commande client (portail ou saisie par l'exploitant), à valider.

    Porte TOUJOURS l'identité contact du client, loggué ou non :
    nom + e-mail OU téléphone (clé de regroupement « commandes par client »).
    Seules les commandes validées puis livrées persistent (purge sinon).
    """

    class Statut(models.TextChoices):
        NOUVELLE = "NOUVELLE", gettext_lazy("À valider")
        VALIDEE = "VALIDEE", gettext_lazy("Validée")
        REFUSEE = "REFUSEE", gettext_lazy("Refusée")
        ANNULEE = "ANNULEE", gettext_lazy("Annulée")

    class AnnulationPar(models.TextChoices):
        """Qui a annulé la commande : le client depuis « Mes
        commandes », ou le producteur (panier annulé en
        préparation, motif transmis au client). Les deux cas
        partagent le statut ANNULEE mais se discernent partout,
        données comme interfaces."""
        CLIENT = "CLIENT", gettext_lazy("Client")
        PRODUCTEUR = "PRODUCTEUR", gettext_lazy("Producteur")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="commandes")
    client = models.ForeignKey(User, on_delete=models.SET_NULL, null=True,
                               blank=True, related_name="commandes",
                               help_text=gettext_lazy("Null si client sans compte"))
    nom_client = models.CharField(gettext_lazy("Nom du client"), max_length=150)
    email_client = models.EmailField(gettext_lazy("E-mail du client"), blank=True)
    telephone_client = models.CharField(gettext_lazy("Téléphone du client"), max_length=20,
                                        blank=True,
                                        help_text=gettext_lazy("E-mail OU téléphone requis"))
    point_livraison = models.ForeignKey(PointLivraison,
                                       on_delete=models.SET_NULL,
                                       null=True, blank=True,
                                       related_name="commandes")
    date_livraison = models.DateField(gettext_lazy("Date de livraison souhaitée"))
    statut = models.CharField(gettext_lazy("Statut"), max_length=10,
                              choices=Statut.choices,
                              default=Statut.NOUVELLE, db_index=True)
    annulee_par = models.CharField(
        gettext_lazy("Annulée par"), max_length=12, choices=AnnulationPar.choices,
        blank=True, default="",
        help_text=gettext_lazy("Discerne l'annulation client de l'annulation "
                  "producteur (panier annulé en préparation)."))
    motif_annulation = models.CharField(
        gettext_lazy("Motif d'annulation"), max_length=200, blank=True, default="",
        help_text=gettext_lazy("Motif optionnel : saisi par le client à l'annulation, "
                  "ou repris du panier pour une annulation producteur."))
    total = models.DecimalField(gettext_lazy("Total (€)"), max_digits=8, decimal_places=2,
                                default=0)
    note = models.TextField(gettext_lazy("Message du client"), blank=True)
    motif_refus = models.TextField(
        gettext_lazy("Motif du refus"), blank=True, default="",
        help_text=gettext_lazy("Raison visible par le client quand le producteur "
                  "refuse la commande."))
    saisie_exploitant = models.BooleanField(gettext_lazy("Saisie directe de l'exploitant"),
                                           default=False)
    creee_le = models.DateTimeField(auto_now_add=True)
    validee_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = gettext_lazy("Commande")
        verbose_name_plural = gettext_lazy("Commandes")
        ordering = ["-creee_le"]

    def __str__(self):
        return (gettext('Commande #{0} — {1} → {2}').format(self.pk, self.nom_client, self.exploitant.nom_espace))

    @property
    def libelle_statut(self):
        """Statut affiché : les annulations distinguent le client du
        producteur (panier annulé) — côté pro comme côté client."""
        if self.statut == self.Statut.ANNULEE:
            if self.annulee_par == self.AnnulationPar.PRODUCTEUR:
                return gettext("Annulée (producteur)")
            return gettext("Annulée (client)")
        return str(self.get_statut_display())

    @property
    def contact_client(self):
        """Contact utilisé pour les envois e-mail/SMS (figé à l'instant t)."""
        return self.email_client or self.telephone_client


class LigneCommande(models.Model):
    """Ligne de commande : panier SOUHAITÉ, prix et quantité figés."""

    commande = models.ForeignKey(Commande, on_delete=models.CASCADE,
                                related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT,
                                related_name="lignes_commande")
    quantite = models.DecimalField(gettext_lazy("Quantité"), max_digits=8, decimal_places=2)
    prix_unitaire = models.DecimalField(gettext_lazy("Prix unitaire (€)"),
                                        max_digits=6, decimal_places=2)

    class Meta:
        verbose_name = gettext_lazy("Ligne de commande")

    def total_ligne(self):
        return self.quantite * self.prix_unitaire


class Panier(models.Model):
    """Panier numéroté (n°1..X par JOUR et par POINT DE LIVRAISON) :
    le dernier panier porte le nombre total de paniers du point ce jour-là.
    Le contenu LIVRÉ (LignePanier) est la seule source du décompte de
    production et de l'export comptable."""

    class Statut(models.TextChoices):
        PREPARATION = "PREPARATION", gettext_lazy("En préparation")
        PRET = "PRET", gettext_lazy("Prêt")
        LIVRE = "LIVRE", gettext_lazy("Livré")
        RECU = "RECU", gettext_lazy("Reçu / retiré")
        ANNULE = "ANNULE", gettext_lazy("Annulé")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="paniers")
    client = models.ForeignKey(User, on_delete=models.SET_NULL, null=True,
                               blank=True, related_name="paniers")
    nom_client = models.CharField(gettext_lazy("Nom du client"), max_length=150)
    email_client = models.EmailField(gettext_lazy("E-mail du client"), blank=True)
    telephone_client = models.CharField(gettext_lazy("Téléphone du client"), max_length=20,
                                       blank=True)
    numero = models.PositiveSmallIntegerField(gettext_lazy("N° de panier"))
    date_livraison = models.DateField(gettext_lazy("Jour de livraison"), db_index=True)
    creneau = models.ForeignKey(CreneauLivraison, on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="paniers")
    point_livraison = models.ForeignKey(PointLivraison,
                                        on_delete=models.SET_NULL,
                                        null=True, blank=True,
                                        related_name="paniers")
    commande = models.ForeignKey(Commande, on_delete=models.SET_NULL,
                                 null=True, blank=True, related_name="paniers")
    statut = models.CharField(gettext_lazy("Statut"), max_length=12,
                              choices=Statut.choices,
                              default=Statut.PREPARATION, db_index=True)
    total = models.DecimalField(gettext_lazy("Total (€)"), max_digits=8, decimal_places=2,
                                default=0)
    note = models.TextField(gettext_lazy("Commentaire du producteur"), blank=True,
                            help_text=gettext_lazy("Visible par le client (ajustements, "
                                      "remplacements éventuels)"))
    motif_annulation = models.TextField(
        gettext_lazy("Motif d'annulation"), blank=True, default="",
        help_text=gettext_lazy("Raison visible par le client quand un panier en "
                  "préparation est annulé ; la commande repasse alors "
                  "« Annulée » et peut être recommandée."))
    # Instantané FIGÉ des infos du point de retrait à la création du
    # panier : si le producteur modifie ensuite le point (nom, adresse,
    # position), l'historique des paniers déjà livrés garde les infos
    # qui avaient été transmises aux clients.
    point_nom = models.CharField(gettext_lazy("Nom du point (figé)"), max_length=150,
                                 blank=True, default="")
    point_adresse = models.CharField(gettext_lazy("Adresse du point (figée)"),
                                     max_length=255, blank=True, default="")
    point_code_postal = models.CharField(gettext_lazy("CP du point (figé)"), max_length=10,
                                         blank=True, default="")
    point_ville = models.CharField(gettext_lazy("Ville du point (figée)"), max_length=100,
                                   blank=True, default="")
    point_latitude = models.FloatField(gettext_lazy("Latitude du point (figée)"),
                                       null=True, blank=True)
    point_longitude = models.FloatField(gettext_lazy("Longitude du point (figée)"),
                                        null=True, blank=True)

    def save(self, *args, **kwargs):
        # Figure l'identité du point à la première sauvegarde du panier
        # (une seule fois : les paniers suivants voient les modifs).
        if self.point_livraison_id and not self.point_nom:
            p = self.point_livraison
            self.point_nom = p.nom
            self.point_adresse = p.adresse
            self.point_code_postal = p.code_postal
            self.point_ville = p.ville
            self.point_latitude = p.latitude
            self.point_longitude = p.longitude
        super().save(*args, **kwargs)

    @property
    def point_affiche(self):
        """Infos de retrait affichées au client : l'instantané figé à la
        création du panier, en repli sur le point courant (paniers sans
        point ou antérieurs au figage)."""
        p = self.point_livraison
        return {
            "nom": self.point_nom or (p.nom if p else ""),
            "adresse": self.point_adresse or (p.adresse if p else ""),
            "code_postal": self.point_code_postal
                           or (p.code_postal if p else ""),
            "ville": self.point_ville or (p.ville if p else ""),
            "note": p.note if p else "",
            "latitude": (self.point_latitude if self.point_nom
                         else (p.latitude if p else None)),
            "longitude": (self.point_longitude if self.point_nom
                          else (p.longitude if p else None)),
        }

    class Meta:
        verbose_name = gettext_lazy("Panier")
        unique_together = ("exploitant", "client", "date_livraison", "numero")
        ordering = ["date_livraison", "numero"]

    @property
    def destination_itineraire(self):
        """(lat, lon) du point de retrait s'il est géolocalisé, sinon
        de l'espace du producteur — base des liens de calcul
        d'itinéraire côté client (OpenStreetMap, Google Maps) quand le
        panier est marqué livré."""
        pt = self.point_livraison
        if (pt is not None and pt.latitude is not None
                and pt.longitude is not None):
            return (pt.latitude, pt.longitude)
        ex = self.exploitant
        if (ex is not None and ex.latitude is not None
                and ex.longitude is not None):
            return (ex.latitude, ex.longitude)
        return None

    def __str__(self):
        return (gettext('Panier n°{0} — {1} le {2}').format(self.numero, self.nom_client, self.date_livraison))

    @classmethod
    def prochain_numero(cls, exploitant, date_livraison, point_livraison=None,
                         client=None, nom_client=""):
        """n°1..X par jour et par point de livraison : deux clients
        commandant le même jour au même point obtiennent 1 et 2. Les
        paniers sans point dédié forment leur propre séquence."""
        qs = cls.objects.filter(exploitant=exploitant,
                                date_livraison=date_livraison,
                                point_livraison=point_livraison)
        dernier = qs.order_by("-numero").values_list("numero", flat=True).first()
        return (dernier or 0) + 1


class LignePanier(models.Model):
    """Contenu EFFECTIVEMENT livré dans un panier — LA source du décompte
    de production et de l'export comptable CSV (issue #8)."""

    panier = models.ForeignKey(Panier, on_delete=models.CASCADE,
                               related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT,
                                related_name="lignes_panier")
    quantite = models.DecimalField(gettext_lazy("Quantité livrée"), max_digits=8,
                                   decimal_places=2)
    prix_unitaire = models.DecimalField(gettext_lazy("Prix unitaire (€)"),
                                        max_digits=6, decimal_places=2)

    class Meta:
        verbose_name = gettext_lazy("Ligne de panier (livré)")

    def total_ligne(self):
        return self.quantite * self.prix_unitaire


class ModeleMessage(models.Model):
    """Modèle de message personnalisable (issue #3), placeholders
    {{ client }}, {{ panier }}, {{ espace }}, {{ creneau }}. Fallback sur le
    défaut si le modèle personnalisé est cassé."""

    class Type(models.TextChoices):
        CONFIRMATION_COMMANDE = "CONFIRMATION_COMMANDE", gettext_lazy("Confirmation de commande")
        PANIER_PRET = "PANIER_PRET", gettext_lazy("Panier prêt")
        LIVRAISON_FAITE = "LIVRAISON_FAITE", gettext_lazy("Livraison faite")
        BULLETIN = "BULLETIN", gettext_lazy("Bulletin (newsletter)")
        ANNONCE = "ANNONCE", gettext_lazy("Annonce")

    class Canal(models.TextChoices):
        EMAIL = "EMAIL", gettext_lazy("E-mail")
        SMS = "SMS", gettext_lazy("SMS")

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="modeles_message")
    type = models.CharField(gettext_lazy("Type"), max_length=25, choices=Type.choices)
    canal = models.CharField(gettext_lazy("Canal"), max_length=5, choices=Canal.choices,
                             default=Canal.EMAIL)
    objet = models.CharField(gettext_lazy("Objet"), max_length=200)
    corps = models.TextField(gettext_lazy("Corps"))
    actif = models.BooleanField(gettext_lazy("Actif"), default=True)

    class Meta:
        verbose_name = gettext_lazy("Modèle de message")
        unique_together = ("exploitant", "type", "canal")

    def __str__(self):
        return f"{str(self.get_type_display())} ({str(self.get_canal_display())}) — {self.exploitant}"


class Bulletin(models.Model):
    """Bulletin du producteur (récolte de la semaine, actualités)."""

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="bulletins")
    semaine = models.ForeignKey(SemaineRecolte, on_delete=models.SET_NULL,
                                null=True, blank=True)
    objet = models.CharField(gettext_lazy("Objet"), max_length=200)
    corps = models.TextField(gettext_lazy("Corps"))
    envoye_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = gettext_lazy("Bulletin")
        ordering = ["-envoye_le"]

    def __str__(self):
        return gettext('Bulletin — {0}').format(self.objet)


class Annonce(models.Model):
    """Annonce ponctuelle (« paniers disponibles », …)."""

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="annonces")
    objet = models.CharField(gettext_lazy("Objet"), max_length=200)
    corps = models.TextField(gettext_lazy("Corps"))
    envoye_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = gettext_lazy("Annonce")
        ordering = ["-envoye_le"]

    def __str__(self):
        return gettext('Annonce — {0}').format(self.objet)


class PreferenceContact(models.Model):
    """Préférences de contact par couple client ↔ exploitant (issue #3)."""

    class Canal(models.TextChoices):
        EMAIL = "EMAIL", gettext_lazy("E-mail")
        SMS = "SMS", gettext_lazy("SMS")

    client = models.ForeignKey(User, on_delete=models.CASCADE,
                               related_name="preferences_contact")
    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="preferences_clients")
    veut_bulletin = models.BooleanField(gettext_lazy("Recevoir le bulletin"), default=True)
    veut_annonces = models.BooleanField(gettext_lazy("Recevoir les annonces"), default=True)
    canal = models.CharField(gettext_lazy("Canal préféré"), max_length=5,
                             choices=Canal.choices, default=Canal.EMAIL)

    class Meta:
        verbose_name = gettext_lazy("Préférence de contact")
        unique_together = ("client", "exploitant")

    def __str__(self):
        return f"{self.client} ↔ {self.exploitant}"


class ConfigMessagerie(models.Model):
    """SMTP et passerelle SMS de l'exploitant (jamais centralisés, issue #3).

    ⚠️ V2 : chiffrer smtp_mot_de_passe et config_sms au repos.
    """

    class PasserelleSMS(models.TextChoices):
        FREE = "FREE", gettext_lazy("Free Mobile")
        OVH = "OVH", gettext_lazy("OVH")
        TWILIO = "TWILIO", gettext_lazy("Twilio")
        HTTP_PERSO = "HTTP_PERSO", gettext_lazy("HTTP personnalisée")

    exploitant = models.OneToOneField(Exploitant, on_delete=models.CASCADE,
                                      related_name="config_messagerie")
    smtp_hote = models.CharField(gettext_lazy("Serveur SMTP"), max_length=255, blank=True)
    smtp_port = models.PositiveSmallIntegerField(gettext_lazy("Port SMTP"), default=587)
    smtp_utilisateur = models.CharField(gettext_lazy("Utilisateur SMTP"), max_length=150,
                                       blank=True)
    smtp_mot_de_passe = models.CharField(gettext_lazy("Mot de passe SMTP"), max_length=255,
                                         blank=True)
    smtp_expediteur = models.EmailField(gettext_lazy("Adresse d'expédition"), blank=True)
    passerelle_sms = models.CharField(gettext_lazy("Passerelle SMS"), max_length=15,
                                     choices=PasserelleSMS.choices, blank=True)
    config_sms = models.JSONField(gettext_lazy("Configuration passerelle"), default=dict,
                                  blank=True)
    quota_journalier = models.PositiveSmallIntegerField(
        gettext_lazy("Quota d'envois / jour"), default=100)
    heures_calmes = models.CharField(
        gettext_lazy("Heures calmes"), max_length=11, blank=True,
        help_text=gettext_lazy("Ex : 21:00-08:00 — pas d'envoi dans cette plage"))

    class Meta:
        verbose_name = gettext_lazy("Configuration messagerie")

    def __str__(self):
        return gettext('Messagerie de {0}').format(self.exploitant)


class ParametresVitrine(models.Model):
    """Personnalisation de la vitrine publique (issue #4)."""

    exploitant = models.OneToOneField(Exploitant, on_delete=models.CASCADE,
                                      related_name="parametres_vitrine")
    titre_accroche = models.CharField(gettext_lazy("Titre d'accroche"), max_length=150,
                                      blank=True)
    texte_accroche = models.TextField(gettext_lazy("Texte d'accroche"), blank=True)
    couleur_theme = models.CharField(gettext_lazy("Couleur d'accent"), max_length=7,
                                     default="#2e7d32")
    image_banniere = models.ImageField(gettext_lazy("Bannière"), upload_to=banniere_chemin,
                                       blank=True, null=True)
    afficher_recolte = models.BooleanField(gettext_lazy("Afficher la récolte"), default=True)
    afficher_catalogue = models.BooleanField(gettext_lazy("Afficher le catalogue"), default=True)
    afficher_creneaux = models.BooleanField(gettext_lazy("Afficher les créneaux"), default=True)
    reseaux = models.JSONField(gettext_lazy("Réseaux sociaux"), default=dict, blank=True,
                               help_text=gettext_lazy('Ex : {"facebook": "https://…"}'))
    # Paramètres de messagerie du propriétaire (page Paramètres) :
    # serveur SMTP d'envoi des e-mails (newsletters, annonces,
    # confirmations) et passerelle SMS pour la disponibilité hebdo.
    messagerie = models.JSONField(gettext_lazy("Messagerie"), default=dict, blank=True,
                                  help_text=gettext_lazy('Ex : {"email_host": "smtp…"}'))
    # Blocs d'info OPTIONNELS de la vitrine publique, activés par le
    # gérant depuis Paramètres > Mon espace. Un module absent du
    # dictionnaire (ou vide) n'est pas affiché :
    #   {"apropos": {"texte": "…"},
    #    "horaires": [{"jour": "Lundi", "heures": "17:00-22:00"}, …],
    #    "faq": [{"q": "…", "r": "…"}],
    #    "carte": true}
    modules = models.JSONField(gettext_lazy("Modules vitrine"), default=dict, blank=True)

    class Meta:
        verbose_name = gettext_lazy("Paramètres de vitrine")
        verbose_name_plural = gettext_lazy("Paramètres de vitrine")

    def __str__(self):
        return gettext('Vitrine de {0}').format(self.exploitant)



class MembreExploitation(models.Model):
    """Compte individuel rattaché à une exploitation : plusieurs
    personnes (famille, salariés, associés) peuvent gérer le même
    espace pro — même SIRET — sans y être « propriétaire » du compte.

    Le propriétaire reste l'utilisateur porteur du OneToOneField
    Exploitant.user ; les membres accèdent aux mêmes espace pro,
    commandes et paniers via exploitant_pour().
    """

    class RolePublic(models.TextChoices):
        """Statut PUBLIC du membre, affiché sur la vitrine — choisi par
        le gérant au moment du rattachement (modifiable ensuite)."""
        ASSOCIE = "ASSOCIE", gettext_lazy("Associé·e")
        COLLABORATEUR = "COLLABORATEUR", gettext_lazy("Collaborateur·rice")
        SALARIE = "SALARIE", gettext_lazy("Salarié·e")
        STAGIAIRE = "STAGIAIRE", gettext_lazy("Stagiaire")

    user = models.ForeignKey(User, on_delete=models.CASCADE,
                             related_name="membres_exploitation")
    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                    related_name="membres")
    telephone = models.CharField(gettext_lazy("Téléphone"), max_length=20, blank=True)
    # Rôle affiché sur la vitrine publique (associé, collaborateur,
    # salarié, stagiaire) — le compte support n'est jamais affiché.
    role_public = models.CharField(
        gettext_lazy("Rôle affiché publiquement"), max_length=15,
        choices=RolePublic.choices, default=RolePublic.ASSOCIE,
        help_text=gettext_lazy("Statut visible sur la vitrine, choisi par le gérant."))
    ajoute_le = models.DateTimeField(gettext_lazy("Ajouté le"), auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Membre de l'espace")
        verbose_name_plural = gettext_lazy("Membres de l'espace")
        ordering = ["ajoute_le"]
        # Un compte peut être rattaché à plusieurs espaces pro (multi-
        # espace / multi-activité), mais une seule fois par espace.
        unique_together = ("user", "exploitant")

    def __str__(self):
        return (f"{self.user.get_full_name() or self.user.username}"
                f" — {self.exploitant.nom_espace}")


class Favori(models.Model):
    """Producteur favori d'un compte : accès rapide depuis
    « Mes favoris ». Les clients ajoutent simplement des producteurs ;
    les pros distinguent leurs Fournisseurs de leurs Clients pro."""

    class Nature(models.TextChoices):
        CLIENT = "CLIENT", gettext_lazy("Producteur suivi")
        FOURNISSEUR = "FOURNISSEUR", gettext_lazy("Fournisseur")
        CLIENT_PRO = "CLIENT_PRO", gettext_lazy("Client pro")

    user = models.ForeignKey(User, on_delete=models.CASCADE,
                             related_name="favoris")
    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="clients_favoris")
    nature = models.CharField(gettext_lazy("Nature du favori"), max_length=20,
                              choices=Nature.choices,
                              default=Nature.CLIENT)
    ajoute_le = models.DateTimeField(gettext_lazy("Ajouté le"), auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Producteur favori")
        verbose_name_plural = gettext_lazy("Producteurs favoris")
        unique_together = ("user", "exploitant")
        ordering = ["-ajoute_le"]

    def __str__(self):
        return (f"⭐ {self.exploitant.nom_espace}"
                f" ({self.user.username})")


class ClientImporte(models.Model):
    """Client importé en masse par l'exploitant (fichier CSV) : le
    suivi « Mes clients » part des contacts historiques de l'espace,
    AVANT même une première commande passée sur le portail. Le
    rattachement à un compte Localien est automatique quand l'e-mail
    correspond ; sinon le client reste un simple contact."""

    exploitant = models.ForeignKey(Exploitant, on_delete=models.CASCADE,
                                   related_name="clients_importes")
    client = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="clients_importes_chez",
        verbose_name=gettext_lazy("Compte Localien rattaché"),
        help_text=gettext_lazy("Renseigné automatiquement à l'import si un compte "
                  "utilise cet e-mail."))
    nom = models.CharField(gettext_lazy("Nom du client"), max_length=150)
    email = models.EmailField(gettext_lazy("E-mail"), blank=True)
    telephone = models.CharField(gettext_lazy("Téléphone"), max_length=20, blank=True)
    ajoute_le = models.DateTimeField(gettext_lazy("Importé le"), auto_now_add=True)

    class Meta:
        verbose_name = gettext_lazy("Client importé")
        verbose_name_plural = gettext_lazy("Clients importés")
        ordering = ["nom"]

    def __str__(self):
        return gettext('{0} (importé — {1})').format(self.nom, self.exploitant.nom_espace)


class Visiteur(models.Model):
    """Compteur d'audience minimaliste et RGPD-friendly : une ligne par
    session anonyme (clé de session, aucune donnée personnelle),
    créée/mise à jour à chaque rendu de page. Alimente le dénombrement
    « visiteurs » de la page de recherche."""

    session_key = models.CharField(gettext_lazy("Clé de session"), max_length=40,
                                   unique=True)
    premiere_visite = models.DateTimeField(gettext_lazy("Première visite"),
                                           auto_now_add=True)
    derniere_visite = models.DateTimeField(gettext_lazy("Dernière visite"),
                                           auto_now=True)

    class Meta:
        verbose_name = gettext_lazy("Visiteur")
        verbose_name_plural = gettext_lazy("Visiteurs")

    def __str__(self):
        return gettext('👀 Visiteur {0}…').format(self.session_key[:8])


class StatistiqueQuotidienne(models.Model):
    """Photo quotidienne des dénombrements du portail (producteurs
    visibles, clients inscrits, visiteurs) : alimente les mini-graphes
    de tendance de la page de recherche. Aucune donnée personnelle."""

    date = models.DateField(gettext_lazy("Jour"), unique=True)
    nb_producteurs = models.PositiveIntegerField(gettext_lazy("Producteurs"), default=0)
    nb_clients = models.PositiveIntegerField(gettext_lazy("Clients"), default=0)
    nb_visiteurs = models.PositiveIntegerField(gettext_lazy("Visiteurs"), default=0)
    # Variantes de la photo quotidienne : la fenêtre de stats de
    # chaque badge suit la bascule 🎃 Démo / 🧡 Réel (colonnes
    # « _reels » = sans les comptes de démonstration) et le mode de
    # visualisation (producteurs locaux, restauration, marchés).
    nb_pros_reels = models.PositiveIntegerField(gettext_lazy("Pros réels"), default=0)
    nb_locaux = models.PositiveIntegerField(gettext_lazy("Producteurs locaux"), default=0)
    nb_locaux_reels = models.PositiveIntegerField(gettext_lazy("Producteurs locaux réels"), default=0)
    nb_restauration = models.PositiveIntegerField(gettext_lazy("Pros restauration"), default=0)
    nb_restauration_reels = models.PositiveIntegerField(gettext_lazy("Pros restauration réels"), default=0)
    nb_marches = models.PositiveIntegerField(gettext_lazy("Marchés"), default=0)
    nb_boutiques = models.PositiveIntegerField(gettext_lazy("Boutiques"), default=0)
    nb_marches_reels = models.PositiveIntegerField(gettext_lazy("Marchés réels"), default=0)
    nb_boutiques_reels = models.PositiveIntegerField(gettext_lazy("Boutiques réelles"), default=0)

    class Meta:
        verbose_name = gettext_lazy("Statistique quotidienne")
        verbose_name_plural = gettext_lazy("Statistiques quotidiennes")
        ordering = ["date"]

    def __str__(self):
        return f"📊 {self.date} : {self.nb_producteurs} / " \
               f"{self.nb_clients} / {self.nb_visiteurs}"


class RetourUtilisateur(models.Model):
    """Retour d'usage volontaire — bug, avis, suggestion — saisi via la
    fenêtre « Donner mon avis » des mentions légales. RGPD :
    minimisation stricte, aucune donnée de navigation ni compte lié ;
    le profil et l'activité ne servent qu'à orienter le retour vers le
    bon axe d'amélioration de la feuille de route."""

    class Profil(models.TextChoices):
        VISITEUR = "VISITEUR", gettext_lazy("Visiteur sans compte")
        CLIENT = "CLIENT", gettext_lazy("Client Localien")
        GERANT = "GERANT", gettext_lazy("Gérant d'un espace pro")
        DEV = "DEV", gettext_lazy("Développeur / contributeur")

    class Axe(models.TextChoices):
        OBJECTIFS = "OBJECTIFS", gettext_lazy("Clarté des objectifs du portail")
        ACCES_INFOS = "ACCES_INFOS", (gettext_lazy("Accès aux informations des "
                                     "producteurs locaux"))
        CREATION_COMPTE = "CREATION_COMPTE", gettext_lazy("Facilité de création de compte")
        ERGONOMIE = "ERGONOMIE", gettext_lazy("Ergonomie générale")
        BUG = "BUG", gettext_lazy("Bug")
        INSCRIPTION_PRO = "INSCRIPTION_PRO", gettext_lazy("Inscription d'un espace pro")
        GESTION = "GESTION", gettext_lazy("Gestion des commandes et des clients")
        COMMUNICATION = ("COMMUNICATION",
                         gettext_lazy("Communication client (newsletter, annonces, SMS)"))
        VOCABULAIRE = "VOCABULAIRE", gettext_lazy("Vocabulaire adapté à mon métier")
        DASHBOARD = "DASHBOARD", gettext_lazy("Ergonomie du dashboard et des paramètres")
        AUTRE = "AUTRE", gettext_lazy("Autre sujet")

    profil = models.CharField(gettext_lazy("Profil"), max_length=10,
                              choices=Profil.choices)
    activite = models.CharField(gettext_lazy("Activité"), max_length=15, blank=True,
                                default="", choices=Exploitant.Activite.choices)
    axe = models.CharField(gettext_lazy("Sujet"), max_length=20, choices=Axe.choices)
    message = models.TextField(gettext_lazy("Votre retour"))
    email = models.EmailField(gettext_lazy("E-mail de réponse"), blank=True, default="")
    page = models.CharField(gettext_lazy("Page concernée"), max_length=200,
                            blank=True, default="")
    cree_le = models.DateTimeField(auto_now_add=True)
    traite = models.BooleanField(gettext_lazy("Traité"), default=False)

    class Meta:
        verbose_name = gettext_lazy("Retour d'usage")
        verbose_name_plural = gettext_lazy("Retours d'usage")
        ordering = ["-cree_le"]

    def __str__(self):
        return f"📣 {str(self.get_profil_display())} — {str(self.get_axe_display())}"


def nom_affiche(user):
    """Nom affiché du compte : l'alias personnalisé s'il est
    renseigné, sinon prénom + nom, sinon l'identifiant."""
    if user is None or not getattr(user, "is_authenticated", False):
        return ""
    profil = getattr(user, "profil_client", None)
    if profil is not None and profil.alias:
        return profil.alias
    return user.get_full_name() or user.username


def espaces_pro(user):
    """Tous les espaces pro accessibles à ce compte : celui dont il
    est propriétaire (Exploitant.user) puis ceux où il est membre —
    un même compte peut ainsi gérer plusieurs espaces / activités.
    Retourne [(exploitant, "GERANT" | "MEMBRE"), ...]."""
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    espaces = []
    proprietaire = getattr(user, "exploitant", None)
    pk_propriete = proprietaire.pk if proprietaire is not None else None
    if proprietaire is not None:
        espaces.append((proprietaire, "GERANT"))
    for membre in user.membres_exploitation.select_related(
            "exploitant").order_by("ajoute_le"):
        if membre.exploitant_id != pk_propriete:
            espaces.append((membre.exploitant, "MEMBRE"))
    return espaces


def espace_actif(request):
    """Espace pro choisi pour cette session, ou None (mode Localien :
    commandes au nom propre). La sélection (mppl_espace_actif en
    session) n'est valable que si le compte y a toujours accès."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    pk = request.session.get("mppl_espace_actif")
    if pk is None:
        return None
    for exploitant, _role in espaces_pro(user):
        if exploitant.pk == pk:
            return exploitant
    return None


def exploitant_actif(request):
    """Espace pro affiché côté pro : la sélection de session si elle
    est valable, sinon l'espace par défaut (propriété puis premier
    rattachement)."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    actif = espace_actif(request)
    if actif is not None:
        return actif
    return exploitant_pour(user)


def exploitant_pour(user):
    """L'espace pro PAR DÉFAUT de ce compte, ou None : celui dont il
    est propriétaire (Exploitant.user), sinon le premier rattachement
    (par date d'ajout). Pour l'espace réellement sélectionné en
    session, voir exploitant_actif(request)."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    exploitant = getattr(user, "exploitant", None)
    if exploitant is not None:
        return exploitant
    membre = user.membres_exploitation.select_related(
        "exploitant").order_by("ajoute_le").first()
    if membre is not None:
        return membre.exploitant
    return None
