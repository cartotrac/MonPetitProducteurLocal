import csv
import datetime
import io
import json
import logging
import math
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode

import django.core.mail
from django.conf import settings

logger = logging.getLogger(__name__)

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy

from .geocodage import geocoder_adresse
from .forms import (AnnonceForm, BulletinForm, InscriptionClientForm,
                    InscriptionExploitantForm, InscriptionFermeSeuleForm,
                    MessagerieForm, ProduitForm, ProfilExploitantForm,
                    ProfilGerantForm, ProfilPersonnelForm)
from .marches import identifier_marches
from .meteo import meteo_synthese
from .models import (Annonce, Bulletin, Carte, Catalogue, Categorie,
                    ClientImporte,
                    Commande, CreneauLivraison, Exploitant, Favori,
                    LigneCarte,
                    LigneCommande, LignePanier, LigneRecolte,
                    MembreExploitation, Panier,
                    ParametresVitrine, PointLivraison, PreferenceContact,
                    Produit, ProduitStandard, ProfilClient,
                    SemaineRecolte, StatistiqueQuotidienne, Visiteur,
                    espace_actif, espaces_pro, exploitant_actif,
                    exploitant_pour, nom_affiche)
from .notifications import envoyer_sms, notifier_client
from .management.commands.charger_catalogues_activites import (
    emoji_pour_nom)

# Unités vendues à la pièce : quantités entières uniquement.
UNITES_ENTIERES = ("PC", "BO", "BQ")


def apres_connexion(request):
    """Après connexion (et après inscription) : un compte pro tombe
    directement sur son dashboard ; un client sur « Mes commandes » ;
    un visiteur non connecté sur l'accueil. Un compte Google tout neuf
    (créé depuis la page de connexion) passe d'abord par le choix
    d'espace ; les parcours « Devenir Localien » et « Créer mon espace
    pro » court-circuitent ce choix : le type est déjà décidé."""
    if not request.user.is_authenticated:
        return redirect("portal:home")
    espaces = espaces_pro(request.user)
    if len(espaces) > 1:
        return redirect("portal:choix_espace_pro")
    if len(espaces) == 1:
        request.session["mppl_espace_actif"] = espaces[0][0].pk
        return redirect("portal:dashboard")
    intention = request.session.pop("mppl_google_intent", None)
    compte_neuf = request.session.pop("mppl_compte_neuf", False)
    if intention == "pro":
        return redirect("portal:register_producer")
    if intention == "client":
        return redirect("portal:my_orders")
    if compte_neuf:
        return redirect("portal:choix_espace")
    return redirect("portal:my_orders")


@login_required
def choix_espace(request):
    """Première connexion d'un compte Google tout neuf : choix entre
    devenir Localien (client) et créer un espace pro. Le choix n'est
    pas définitif — un client peut créer son espace pro plus tard, un
    pro reste un client à part entière."""
    espaces = espaces_pro(request.user)
    if len(espaces) > 1:
        return redirect("portal:choix_espace_pro")
    if len(espaces) == 1:
        request.session["mppl_espace_actif"] = espaces[0][0].pk
        return redirect("portal:dashboard")
    if request.method == "POST":
        if request.POST.get("action") == "pro":
            return redirect("portal:register_producer")
        messages.success(request, gettext("Bienvenue ! Votre compte client est "
                                  "prêt : commandez vos producteurs "
                                  "locaux."))
        return redirect("portal:my_orders")
    return render(request, "portal/choix_espace.html")


@login_required
def choix_espace_pro(request):
    """Connexion d'un compte rattaché à plusieurs espaces pro : choix
    de l'espace à gérer pour cette session — ou continuer en
    Localien (commandes au nom propre). Le choix est réversible à
    chaque connexion."""
    espaces = espaces_pro(request.user)
    if len(espaces) < 2:
        return redirect("portal:apres_connexion")
    if request.method == "POST":
        if request.POST.get("action") == "nouveau":
            # Création d'un NOUVEL espace pro rattaché au compte :
            # le formulaire « espace seul » de register_exploitant
            # reprend l'identité déjà enregistrée.
            return redirect("portal:register_producer")
        if request.POST.get("action") == "client":
            request.session.pop("mppl_espace_actif", None)
            messages.success(request, gettext("Vous continuez en Localien : "
                             "vos commandes sont passées à votre nom."))
            return redirect("portal:my_orders")
        try:
            pk = int(request.POST.get("espace", "0"))
        except (TypeError, ValueError):
            pk = 0
        for ex, _role in espaces:
            if ex.pk == pk:
                request.session["mppl_espace_actif"] = pk
                return redirect("portal:dashboard")
        messages.error(request, gettext("Espace introuvable : choisissez dans "
                       "la liste."))
        return redirect("portal:choix_espace_pro")
    return render(request, "portal/choix_espace_pro.html", {
        "espaces": [{
            "exploitant": ex,
            "role_libelle": (gettext("Gérant·e / propriétaire")
                             if role == "GERANT" else gettext("Compte rattaché")),
        } for ex, role in espaces],
        "salutation_nom": nom_affiche(request.user),
    })


@login_required
def bascule_espace(request):
    """Bascule du bandeau (bouton à côté du mode sombre) : entre
    l'espace pro — multi-espace : page de choix si besoin — et le
    grand public « Localien » (menus clients, commandes au nom
    propre / alias)."""
    if request.method != "POST":
        return redirect("portal:home")
    brut = request.POST.get("espace", "").strip()
    if brut.isdigit():
        for exploitant, _role in espaces_pro(request.user):
            if exploitant.pk == int(brut):
                request.session["mppl_espace_actif"] = exploitant.pk
                messages.success(
                    request, gettext('Espace actif : {0}.').format(exploitant.nom_espace))
                return redirect("portal:dashboard")
        messages.error(request, gettext("Espace introuvable."))
        return redirect("portal:choix_espace_pro")
    if request.POST.get("action") == "pro":
        espaces = espaces_pro(request.user)
        if not espaces:
            return redirect("portal:apres_connexion")
        if len(espaces) == 1:
            request.session["mppl_espace_actif"] = espaces[0][0].pk
            return redirect("portal:dashboard")
        return redirect("portal:choix_espace_pro")
    # Retour en grand public : plus d'espace sélectionné, bandeau et
    # menus côté client, commandes au nom propre (alias).
    request.session.pop("mppl_espace_actif", None)
    messages.success(request, gettext("Retour en grand public : vos commandes "
                     "sont passées à votre nom (alias)."))
    return redirect("portal:producer_search")


def google_entree_pro(request):
    """« Continuer avec Google » depuis « Créer mon espace pro » :
    l'intention est mémorisée en session — au retour de Google, le
    formulaire de l'exploitation (nom, activité, carte…) est proposé
    directement, le profil étant repris du compte Google."""
    request.session["mppl_google_intent"] = "pro"
    return redirect(reverse("google_login") + "?process=signup")


def google_entree_client(request):
    """« Continuer avec Google » depuis « Devenir Localien » : au
    retour de Google, le compte client est prêt et l'utilisateur tombe
    directement sur « Mes commandes »."""
    request.session["mppl_google_intent"] = "client"
    return redirect(reverse("google_login") + "?process=signup")


def mentions_legales(request):
    """Mentions légales : application libre (dépôt GitHub), instance
    hébergée par son opérateur, hébergeur technique AlwaysData."""
    return render(request, "portal/mentions.html",
                      {"retour_form": _retour_form_initial(request)})


@login_required
def export_donnees(request):
    """RGPD — droit à la portabilité : téléchargement de toutes les
    données personnelles liées au compte (profil, commandes, paniers,
    favoris, préférences de contact), aux formats usuels — JSON (par
    défaut), CSV, XLSX (Excel) ou ODS (LibreOffice) via ?format=.
    Aucune donnée des autres comptes n'y figure."""
    u = request.user
    profil = ProfilClient.objects.filter(user=u).first()
    sections = [
        ("compte", ["identifiant", "email", "prenom", "nom",
                    "date_inscription"],
         [[u.username, u.email, u.first_name, u.last_name,
           str(u.date_joined)]]),
        ("profil_client",
         ["telephone", "adresse", "ville", "code_postal", "alias",
          "photo_url"],
         ([[profil.telephone, profil.adresse, profil.ville,
            profil.code_postal, profil.alias, profil.photo_url]]
          if profil else [])),
        ("commandes",
         ["exploitant", "nom", "date_livraison", "statut", "email",
          "telephone"],
         [[c.exploitant.nom_espace, c.nom_client, str(c.date_livraison),
           c.statut, c.email_client, c.telephone_client]
          for c in u.commandes.order_by("date_livraison")]),
        ("paniers",
         ["exploitant", "nom", "date_livraison", "statut", "total"],
         [[p.exploitant.nom_espace, p.nom_client, str(p.date_livraison),
           p.statut, str(p.total)]
          for p in u.paniers.order_by("date_livraison")]),
        ("favoris", ["espace", "nature"],
         [[f.exploitant.nom_espace, f.nature] for f in u.favoris.all()]),
        ("preferences_contact",
         ["espace", "canal", "veut_bulletin", "veut_annonces"],
         [[pc.exploitant.nom_espace, pc.canal, pc.veut_bulletin,
           pc.veut_annonces] for pc in u.preferences_contact.all()]),
    ]
    # Nom de fichier : AAAA-MM-JJ_RGPD_portail_mppl_<identifiant>_<mail>
    def propre(s):
        return re.sub(r"[^A-Za-z0-9._-]", "_", s or "")
    date_jour = timezone.localtime(timezone.now()).strftime("%Y-%m-%d")
    base_nom = (propre(date_jour) + "_RGPD_portail_mppl_"
                + propre(u.username) + "_"
                + propre((u.email or "").replace("@", "_chez_")))
    format_demande = request.GET.get("format", "json").strip().lower()
    if format_demande not in ("json", "csv", "xlsx", "ods"):
        format_demande = "json"

    if format_demande == "json":
        contenu = {
            "compte": dict(zip(sections[0][1], sections[0][2][0])),
            "profil_client": (dict(zip(sections[1][1], sections[1][2][0]))
                              if sections[1][2] else None),
            "commandes": [dict(zip(sections[2][1], l))
                          for l in sections[2][2]],
            "paniers": [dict(zip(sections[3][1], l))
                        for l in sections[3][2]],
            "favoris": [dict(zip(sections[4][1], l))
                        for l in sections[4][2]],
            "preferences_contact": [dict(zip(sections[5][1], l))
                                    for l in sections[5][2]],
        }
        reponse = HttpResponse(
            json.dumps(contenu, indent=2, ensure_ascii=False),
            content_type="application/json; charset=utf-8")
        reponse["Content-Disposition"] = ('attachment; filename="'
                                          + base_nom + '.json"')
        return reponse

    if format_demande == "csv":
        # CSV multi-sections : titre, en-têtes, lignes, séparées par
        # une ligne vide — lisible dans un tableur comme en texte.
        tampon = io.StringIO()
        tampon.write("\ufeff")
        writer = csv.writer(tampon, delimiter=";")
        for titre, entetes, lignes in sections:
            writer.writerow(["# " + titre])
            writer.writerow(entetes)
            for ligne in lignes:
                writer.writerow(["" if c is None else str(c)
                                 for c in ligne])
            writer.writerow([])
        reponse = HttpResponse(tampon.getvalue(),
                               content_type="text/csv; charset=utf-8")
        reponse["Content-Disposition"] = ('attachment; filename="'
                                          + base_nom + '.csv"')
        return reponse

    if format_demande == "xlsx":
        try:
            import openpyxl
        except ImportError:
            raise Http404(gettext("Export XLSX indisponible : openpyxl absent."))
        classeur = openpyxl.Workbook()
        classeur.remove(classeur.active)
        for titre, entetes, lignes in sections:
            feuille = classeur.create_sheet(title=titre[:31])
            feuille.append(entetes)
            for ligne in lignes:
                feuille.append(["" if c is None else str(c)
                                for c in ligne])
        tampon = io.BytesIO()
        classeur.save(tampon)
        reponse = HttpResponse(tampon.getvalue(), content_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"))
        reponse["Content-Disposition"] = ('attachment; filename="'
                                          + base_nom + '.xlsx"')
        return reponse

    # ODS (LibreOffice)
    try:
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import Table, TableRow, TableCell
        from odf.text import P
    except ImportError:
        raise Http404(gettext("Export ODS indisponible : odfpy absent."))
    document = OpenDocumentSpreadsheet()
    for titre, entetes, lignes in sections:
        feuille = Table(name=titre[:31])
        for ligne in [entetes] + lignes:
            tr = TableRow()
            for cellule in ligne:
                tc = TableCell(valuetype="string")
                tc.addElement(P(text="" if cellule is None
                                else str(cellule)))
                tr.addElement(tc)
            feuille.addElement(tr)
        document.spreadsheet.addElement(feuille)
    tampon = io.BytesIO()
    document.save(tampon)
    reponse = HttpResponse(tampon.getvalue(), content_type=(
        "application/vnd.oasis.opendocument.spreadsheet"))
    reponse["Content-Disposition"] = ('attachment; filename="'
                                      + base_nom + '.ods"')
    return reponse


@login_required
def supprimer_compte(request):
    """RGPD — droit à l'effacement, en auto-service : le compte CLIENT
    (sans espace pro) est supprimé ; ses commandes et paniers sont
    ANONYMISÉS chez chaque producteur (conservation comptable, sans
    donnée personnelle) ; profil, favoris et préférences sont effacés.
    Un compte qui gère un espace pro ne peut pas s'effacer ainsi :
    l'exploitation doit rester joignable pour ses clients."""
    if espaces_pro(request.user):
        messages.error(request, gettext("Votre compte gère un espace pro : "
                       "contactez l'admin de l'instance pour sa "
                       "suppression (les clients de l'espace doivent "
                       "rester informés)."))
        return redirect("portal:profil_client")
    if request.method != "POST":
        return redirect("portal:confidentialite")
    if request.POST.get("confirmation", "").strip().upper() != "SUPPRIMER":
        messages.error(request, gettext("Tapez SUPPRIMER dans le champ de "
                       "confirmation pour valider."))
        return redirect("portal:confidentialite")
    u = request.user
    with transaction.atomic():
        u.commandes.update(
            client=None, nom_client="Client supprimé (RGPD)",
            email_client="", telephone_client="")
        u.paniers.update(
            client=None, nom_client="Client supprimé (RGPD)",
            email_client="", telephone_client="")
        ProfilClient.objects.filter(user=u).delete()
        PreferenceContact.objects.filter(client=u).delete()
        Favori.objects.filter(user=u).delete()
        User.objects.filter(pk=u.pk).delete()
    logout(request)
    messages.success(request, gettext("Votre compte est supprimé. Vos commandes "
                     "passées sont conservées chez les producteurs, "
                     "anonymisées. À bientôt !"))
    return redirect("portal:home")


def politique_confidentialite(request):
    """Politique de confidentialité : données traitées par le portail,
    connexion Google incluse (page exigée par l'écran de consentement
    OAuth de Google — URL publique à y déclarer)."""
    return render(request, "portal/confidentialite.html")


def conditions_utilisation(request):
    """Conditions d'utilisation du service (page exigée par l'écran
    de consentement OAuth de Google — URL publique à y déclarer)."""
    return render(request, "portal/cgu.html")


def charte_logo(request):
    """Charte graphique et logo du portail : symbole, déclinaisons,
    couleurs et règles d'usage — fichiers SVG téléchargeables et
    export PNG (écran de consentement Google inclus)."""
    return render(request, "portal/charte_logo.html")


ACTIVITES_RESTAURATION = (Exploitant.Activite.FOODTRUCK,
                           Exploitant.Activite.TRAITEUR,
                           Exploitant.Activite.RESTAURANT)


def _photo_quotidienne():
    """Photo quotidienne COMPLÈTE des dénombrements du portail (les
    13 colonnes de StatistiqueQuotidienne, avec et sans les comptes
    de démonstration) : enregistrée pour aujourd'hui, avec
    rattrapage UNE FOIS des lignes antérieures jamais enrichies
    (toutes colonnes à zéro). Partagée par home() et
    producer_search() : la page d'accueil ne remplissait auparavant
    que 3 champs sur 13, l'historique segmenté restait vide tant
    que la recherche n'avait pas été visitée (O2 du diagnostic)."""
    aujourdhui = timezone.localdate()
    tous_visibles = Exploitant.objects.filter(visible=True)
    reels = tous_visibles.exclude(est_demo=True)
    nb_clients = (User.objects
                  .filter(exploitant__isnull=True,
                          membres_exploitation__isnull=True).count())
    marches_tous = identifier_marches(inclure_demo=True)
    nb_marches_tous = sum(1 for m in marches_tous if m["est_marche"])
    nb_boutiques_tous = len(marches_tous) - nb_marches_tous
    marches_reels = identifier_marches(inclure_demo=False)
    nb_marches_reels = sum(1 for m in marches_reels if m["est_marche"])
    nb_boutiques_reels = len(marches_reels) - nb_marches_reels
    photo = {
        "nb_producteurs": tous_visibles.count(),
        "nb_clients": nb_clients,
        "nb_visiteurs": Visiteur.objects.count(),
        "nb_pros_reels": reels.count(),
        "nb_locaux": tous_visibles.exclude(
            activite__in=ACTIVITES_RESTAURATION).count(),
        "nb_locaux_reels": reels.exclude(
            activite__in=ACTIVITES_RESTAURATION).count(),
        "nb_restauration": tous_visibles.filter(
            activite__in=ACTIVITES_RESTAURATION).count(),
        "nb_restauration_reels": reels.filter(
            activite__in=ACTIVITES_RESTAURATION).count(),
        "nb_marches": nb_marches_tous,
        "nb_boutiques": nb_boutiques_tous,
        "nb_marches_reels": nb_marches_reels,
        "nb_boutiques_reels": nb_boutiques_reels,
    }
    StatistiqueQuotidienne.objects.update_or_create(
        date=aujourdhui, defaults=photo)
    # Compléter une seule fois les lignes antérieures au
    # déploiement de ces champs (tous à zéro = jamais enrichies) :
    # on y reporte la photo du jour pour un historique continu,
    # les jours suivants s'enrichissent naturellement.
    StatistiqueQuotidienne.objects.exclude(date=aujourdhui).filter(
        nb_pros_reels=0, nb_locaux=0, nb_restauration=0,
        nb_marches=0).update(
            nb_pros_reels=photo["nb_pros_reels"],
            nb_locaux=photo["nb_locaux"],
            nb_locaux_reels=photo["nb_locaux_reels"],
            nb_restauration=photo["nb_restauration"],
            nb_restauration_reels=photo["nb_restauration_reels"],
            nb_marches=photo["nb_marches"],
            nb_boutiques=photo["nb_boutiques"],
            nb_marches_reels=photo["nb_marches_reels"],
            nb_boutiques_reels=photo["nb_boutiques_reels"])
    return photo


def home(request):
    """Landing : bandeau, hero, présentation du portail — et les
    chiffres clés segmentés (pros par métier, marchés et boutiques
    identifiés, clients, visiteurs) avec historique 30 jours."""
    activites_restauration = ACTIVITES_RESTAURATION
    nb_pros = (Exploitant.objects.filter(visible=True).count())
    nb_visibles = Exploitant.objects.filter(visible=True).count()
    nb_producteurs_locaux = (Exploitant.objects
                             .filter(visible=True)
                             .exclude(activite__in=activites_restauration)
                             .count())
    nb_foodtrucks = (Exploitant.objects
                     .filter(visible=True,
                             activite=Exploitant.Activite.FOODTRUCK).count())
    nb_traiteurs = (Exploitant.objects
                    .filter(visible=True,
                            activite=Exploitant.Activite.TRAITEUR).count())
    nb_restaurants = (Exploitant.objects
                      .filter(visible=True,
                              activite=Exploitant.Activite.RESTAURANT)
                      .count())
    marches_identifies = identifier_marches()
    nb_marches = sum(1 for m in marches_identifies if m["est_marche"])
    nb_boutiques = len(marches_identifies) - nb_marches
    nb_clients = (User.objects
                  .filter(exploitant__isnull=True,
                          membres_exploitation__isnull=True).count())
    nb_visiteurs = Visiteur.objects.count()
    aujourdhui = timezone.localdate()
    # Photo quotidienne COMPLÈTE (13 colonnes, démo et réel) :
    # l'accueil participe à l'historique segmenté autant que la
    # recherche, au lieu de 3 champs sur 13.
    _photo_quotidienne()
    lignes_stats = list(StatistiqueQuotidienne.objects.filter(
        date__gte=aujourdhui - datetime.timedelta(days=29))
        .order_by("date"))
    graphs = {"producteurs": _serie_stats("nb_producteurs", lignes_stats),
              "clients": _serie_stats("nb_clients", lignes_stats),
              "visiteurs": _serie_stats("nb_visiteurs", lignes_stats)}
    return render(request, "portal/home.html", {
        "nb_pros": nb_pros,
        "nb_producteurs_locaux": nb_producteurs_locaux,
        "nb_foodtrucks": nb_foodtrucks,
        "nb_traiteurs": nb_traiteurs,
        "nb_restaurants": nb_restaurants,
        "nb_marches": nb_marches,
        "nb_boutiques": nb_boutiques,
        "nb_clients": nb_clients,
        "nb_visiteurs": nb_visiteurs,
        "graph_producteurs": graphs["producteurs"],
        "graph_clients": graphs["clients"],
        "graph_visiteurs": graphs["visiteurs"],
    })


def _recherche_producteurs(q, dept, modes, activites,
                           inclure_demo=True):
    """Jeu de critères -> queryset d'exploitants visibles (partagé par
    la recherche simple et par les filtres combinés enregistrés).
    « modes » et « activites » acceptent une ou plusieurs valeurs
    (listes à choix multiple) : la sélection s'additionne (ex : Bio OU
    Permaculture), les autres critères se croisent. inclure_demo=False
    exclut les exploitations fictives de démonstration : la bascule
    🎃 Démo / 🧡 Réel de la recherche filtre ainsi EN AMONT."""
    # Tolère les valeurs uniques héritées (chaîne ou listes plates)
    if isinstance(modes, str):
        modes = [modes] if modes else []
    if isinstance(activites, str):
        activites = [activites] if activites else []
    modes = [m for m in modes if m]
    activites = [a for a in activites if a]
    exploitants = Exploitant.objects.filter(visible=True)
    if not inclure_demo:
        exploitants = exploitants.exclude(est_demo=True)
    if q:
        exploitants = exploitants.filter(
            Q(nom_espace__icontains=q) | Q(ville__icontains=q)
            | Q(code_postal__icontains=q)
            | Q(departement__icontains=q)
            | Q(produits__nom__icontains=q)
            | Q(produits__categorie__nom__icontains=q)).distinct()
    if dept:
        # Département saisi (« 81 », « Tarn »…) OU code postal commençant
        # par ces chiffres : un exploitant sans champ département rempli
        # reste trouvable depuis son code postal — et les cas NOMADES
        # (foodtrucks) restent aussi trouvable par les codes postaux et
        # villes de leurs emplacements et points déclarés.
        exploitants = exploitants.filter(
            Q(departement__iexact=dept)
            | Q(code_postal__istartswith=dept)
            | Q(points_livraison__code_postal__istartswith=dept)
            | Q(points_livraison__ville__icontains=dept)).distinct()
    if modes:
        exploitants = exploitants.filter(mode_production__in=modes)
    if activites:
        exploitants = exploitants.filter(activite__in=activites)
    return exploitants


def _serie_stats(champ, lignes):
    """Série prête à dessiner (barres en %) + tendance sur ~7 jours,
    pour les mini-graphes des badges de la page de recherche."""
    if isinstance(champ, (list, tuple)):
        valeurs = [sum(getattr(s, c) or 0 for c in champ)
                   for s in lignes]
    else:
        valeurs = [getattr(s, champ) for s in lignes]
    if not valeurs:
        return {"points": [], "tendance": 0, "dernier": 0}
    maximum = max(valeurs, default=0) or 1
    points = []
    for ligne, valeur in zip(lignes, valeurs):
        points.append({
            "hauteur": round(100 * valeur / maximum),
            "valeur": valeur,
            "jour": ligne.date.strftime("%d/%m"),
            "titre": f"{ligne.date.strftime('%d/%m')} : {valeur}",
        })
    reference = valeurs[0] if len(valeurs) < 8 else valeurs[-8]
    return {"points": points, "tendance": valeurs[-1] - reference,
            "dernier": valeurs[-1] if valeurs else 0}


def producer_search(request):
    """Recherche multi-critères : texte (exploitant, produit, ville),
    activités, modes de production — plus la CARTE des résultats.
    Le champ « Département, région ou code postal » est purement
    SPATIAL : il ne filtre pas le jeu de résultats, la carte zoome
    dessus au chargement et filtre les vignettes par emprise."""
    q = request.GET.get("q", "").strip()
    dept = request.GET.get("dept", "").strip()
    # Listes à choix multiple : Ctrl/clic pour combiner plusieurs
    # modes de production ou activités dans une même recherche.
    mode_choisi = [m for m in request.GET.getlist("mode") if m.strip()]
    activite_choisie = [a for a in request.GET.getlist("activite")
                        if a.strip()]
    # Bascule 🎃 Démo / 🧡 Réel : active par défaut (comptes fictifs
    # visibles). En mode « Réel », les comptes de démonstration sont
    # filtrés EN AMONT de tout le reste — vignettes, carte, marchés
    # déduits, dénombrements et autres filtres (texte, spatial,
    # activités, modes) ne voient que le jeu filtré.
    demo = request.GET.get("demo", "1") != "0"
    visibles = Exploitant.objects.filter(visible=True)
    if not demo:
        visibles = visibles.exclude(est_demo=True)
    # Filtre d'activité HÉRITÉ d'un autre mode de visualisation
    # (bascule de mode depuis la carte alors que des cases étaient
    # cochées dans le mode précédent) : les valeurs invisibles dans
    # le mode courant sont IGNORÉES — sinon la recherche semble « ne
    # rien faire » ou renvoie une carte vide (ex. TRAITEUR coché en
    # restauration, persistant après un passage en producteurs).
    visu_filtres = request.GET.get("visu", "").strip()
    if visu_filtres == "restauration":
        activite_choisie = [
            a for a in activite_choisie
            if a in ("FOODTRUCK", "TRAITEUR", "RESTAURANT")]
    elif visu_filtres == "vins":
        activite_choisie = [
            a for a in activite_choisie
            if a in ("VITICULTEUR", "MICRO_BRASSEUR")]
    elif visu_filtres not in ("tout", "marches"):
        # Mode producteurs : vignerons et brasseurs vivent dans la
        # vue « vins », ils n'y filtrent plus.
        activite_choisie = [
            a for a in activite_choisie
            if a not in ("FOODTRUCK", "TRAITEUR", "RESTAURANT",
                         "MICRO_BRASSEUR", "VITICULTEUR")]
    # « dept » n'entre PAS dans le queryset : il pilote uniquement
    # le zoom cartographique (data-zone), la carte filtre ensuite
    # les vignettes par emprise.
    exploitants = _recherche_producteurs(q, "", mode_choisi,
                                         activite_choisie,
                                         inclure_demo=demo)
    # Mode de visualisation : « producteurs » (toutes les activités
    # sauf foodtrucks et traiteurs — ils n'ont PLUS rien à faire sur
    # cette carte), « restauration » (uniquement ces deux-là) ou
    # « marches » (marchés et boutiques de producteurs déduits de
    # leurs points et créneaux déclarés). Liste de choix, titre,
    # carte, légende et vignettes s'adaptent au mode demandé.
    visu = request.GET.get("visu", "").strip()
    visu_marches = visu == "marches"
    activites_restauration = (Exploitant.Activite.FOODTRUCK,
                              Exploitant.Activite.TRAITEUR,
                              Exploitant.Activite.RESTAURANT)
    # Mode « vins » : vignerons récoltants et micro-brasseurs —
    # vue dédiée sur le modèle de la restauration, avec ses
    # légendes carto propres (voir search-map.js, mode « vins »).
    activites_vins = (Exploitant.Activite.VITICULTEUR,
                     Exploitant.Activite.MICRO_BRASSEUR)
    if visu == "vins":
        exploitants = exploitants.filter(
            activite__in=activites_vins)
    elif visu == "restauration":
        exploitants = exploitants.filter(
            activite__in=activites_restauration)
    elif not visu_marches and visu != "tout":
        # Vue producteurs : vignerons et brasseurs sont dans la vue
        # dédiée « vins » — plus visibles ici.
        exploitants = exploitants.exclude(
            activite__in=(activites_restauration
                          + (Exploitant.Activite.MICRO_BRASSEUR,
                             Exploitant.Activite.VITICULTEUR)))
    exploitants = list(exploitants.order_by("nom_espace"))
    # Marchés & boutiques identifiés (modes marches et All-in-1) :
    # entités virtuelles recalculées à la demande ; les filtres texte
    # et département s'y appliquent aussi (nom, ville, adresse, CP).
    marches = []
    type_marche_choisi = []
    if visu_marches or visu == "tout":
        marches = identifier_marches(inclure_demo=demo)
        if q:
            marches = [m for m in marches if q.lower() in (
                f"{m['nom']} {m['ville']} {m['adresse']}".lower())]
        # Filtre « Marchés / Boutiques » propre au mode marches ;
        # tout décocher = marchés et boutiques.
        type_marche_choisi = [t for t in request.GET.getlist("type_marche")
                              if t in ("MARCHE", "BOUTIQUE")]
        if type_marche_choisi:
            marches = [m for m in marches
                       if m["type"] in type_marche_choisi]
        # Mode All-in-1, filtres HYBRIDES : les activités filtrent
        # les producteurs et la restauration, « Marchés & boutiques »
        # filtre les marchés et boutiques. Chaque famille cochée
        # SEULE masque l'autre univers ; cochées ENSEMBLE, les
        # résultats s'AJOUTENT — producteurs sélectionnés +
        # marchés/boutiques sélectionnés sur la même carte.
        if visu == "tout":
            filtres_pro = bool(activite_choisie or mode_choisi)
            if type_marche_choisi and not filtres_pro:
                exploitants = []
            if filtres_pro and not type_marche_choisi:
                marches = []
    # Dénombrements affichés à côté du titre : producteurs visibles,
    # clients inscrits (comptes non pro), visiteurs (sessions anonymes),
    # + photo quotidienne pour l'historique / tendance des badges.
    nb_producteurs = Exploitant.objects.filter(visible=True).count()
    nb_clients = (User.objects
                  .filter(exploitant__isnull=True,
                          membres_exploitation__isnull=True).count())
    nb_visiteurs = Visiteur.objects.count()
    # Badges de la page selon le mode : total des pros inscrits puis
    # dénombrements propres à chaque mode de visualisation
    # (producteurs locaux / traiteurs & foodtrucks / marchés &
    # boutiques de producteurs).
    nb_pros = visibles.count()
    nb_producteurs_locaux = (visibles
                             .exclude(
                                 activite__in=activites_restauration)
                             .count())
    nb_foodtrucks = (visibles
                     .filter(activite=Exploitant.Activite.FOODTRUCK)
                     .count())
    nb_traiteurs = (visibles
                    .filter(activite=Exploitant.Activite.TRAITEUR)
                    .count())
    nb_restaurants = (visibles
                      .filter(activite=Exploitant.Activite.RESTAURANT)
                      .count())
    tous_marches = (marches if visu_marches
                    else identifier_marches(inclure_demo=demo))
    nb_marches = sum(1 for m in tous_marches if m["est_marche"])
    nb_boutiques = len(tous_marches) - nb_marches
    aujourdhui = timezone.localdate()
    # Photo quotidienne enrichie : helper PARTAGÉ avec la page
    # d'accueil (13 colonnes, avec et sans comptes de démonstration,
    # rattrapage des lignes antérieures jamais enrichies).
    _photo_quotidienne()
    lignes_stats = list(StatistiqueQuotidienne.objects.filter(
        date__gte=aujourdhui - datetime.timedelta(days=89))
        .order_by("date"))
    # Champs des séries selon la bascule Démo / Réel : les colonnes
    # « _reels » excluent les comptes de démonstration ; le second
    # badge reçoit la série de SON mode (locaux, restauration ou
    # marchés+boutiques).
    champ_pros = "nb_producteurs" if demo else "nb_pros_reels"
    champ_locaux = "nb_locaux" if demo else "nb_locaux_reels"
    champ_resto = ("nb_restauration" if demo
                   else "nb_restauration_reels")
    champ_marches = "nb_marches" if demo else "nb_marches_reels"
    champ_boutiques = ("nb_boutiques" if demo
                       else "nb_boutiques_reels")
    graphs = {"producteurs": _serie_stats(champ_pros, lignes_stats),
              "locaux": _serie_stats(champ_locaux, lignes_stats),
              "restauration": _serie_stats(champ_resto, lignes_stats),
              "marches": _serie_stats([champ_marches, champ_boutiques],
                                      lignes_stats),
              "clients": _serie_stats("nb_clients", lignes_stats),
              "visiteurs": _serie_stats("nb_visiteurs", lignes_stats)}
    # Horaires de retrait / boutique : créneaux récurrents par espace,
    # affichés au survol des vignettes.
    horaires = {}
    for c in (CreneauLivraison.objects
              .filter(exploitant__in=exploitants)
              .select_related("point_livraison")
              .order_by("jour", "heure_debut")):
        horaires.setdefault(c.exploitant_id, []).append(
            _horaire_vignette(c))
    for e in exploitants:
        e.horaires = horaires.get(e.pk, [])
    # Favoris de l'utilisateur connecté : l'étoile des vignettes est
    # pleine pour les espaces déjà suivis.
    favoris_slugs = (
        list(Favori.objects.filter(
            user=request.user, exploitant__in=exploitants)
            .values_list("exploitant__slug", flat=True))
        if request.user.is_authenticated else [])
    # Position « chez moi » du bouton 🏠 de la carte : coordonnées de
    # l'exploitation pour un pro connecté, géolocalisation du
    # navigateur pour un client connecté, pas de bouton sinon.
    home_carte = None
    if request.user.is_authenticated:
        moi = exploitant_actif(request)
        if moi and moi.latitude is not None and moi.longitude is not None:
            home_carte = {"lat": moi.latitude, "lon": moi.longitude}
        else:
            home_carte = {"lat": None, "connecte": True}
    # « Autour de moi » (liens filtrés de la page d'accueil, ?autour=1) :
    # la carte propose de cadrer sur un rayon de 30 km autour du
    # visiteur. Priorité : géolocalisation navigateur (proposée au
    # clic, choix mémorisé en sessionStorage côté client) ; repli sur
    # l'ADRESSE DU PROFIL CLIENT si le compte est connecté — adresse
    # géocodée une seule fois par SESSION (cache) et jamais de façon
    # bloquante (échec Nominatim = pas de repli, la carte reste au
    # cadrage par défaut).
    autour = request.GET.get("autour", "") == "1"
    adresse_moi = None
    if autour and request.user.is_authenticated:
        profil = getattr(request.user, "profil_client", None)
        if profil and (profil.adresse or profil.ville):
            adresse_moi = request.session.get("mppl_adresse_moi")
            if not isinstance(adresse_moi, dict):
                adresse_moi = None
                try:
                    position = geocoder_adresse(
                        profil.adresse, profil.ville,
                        profil.code_postal)
                except Exception:
                    position = None
                if position:
                    adresse_moi = {"lat": position[0],
                                   "lon": position[1]}
                    request.session["mppl_adresse_moi"] = adresse_moi
    # Données carto : uniquement les résultats filtrés avec
    # coordonnées — en mode marches, les entités affichées sont les
    # marchés et boutiques identifiés (même bloc json_script, la clé
    # est_marche les distingue côté JS). En mode All-in-1, les
    # marchés et boutiques identifiés s'AJOUTENT aux professionnels.
    marches_carte = ([{
        "est_marche": True,
        "nom": m["nom"],
        "type": m["type"],
        "symbole": m["symbole"],
        "ville": m["ville"],
        "latitude": m["latitude"],
        "longitude": m["longitude"],
        "url": m["url"],
        "nb_producteurs": m["nb_producteurs"],
        "horaires_txt": m["horaires_txt"][:4],
    } for m in marches
        if m["latitude"] and m["longitude"]]
        if (visu_marches or visu == "tout") else [])
    if visu_marches:
        carte_data = marches_carte
    else:
        # Position dynamique des foodtrucks : emplacement du créneau
        # en cours ou du prochain arrêt s'ils sont définis, adresse
        # déclarée sinon — la carte retranscrit leur emplacement au
        # moment de la recherche (cas nomades). En mode All-in-1, la
        # carte commence par les marchés et boutiques identifiés.
        carte_data = list(marches_carte)
        for e in exploitants:
            lat, lon, libelle_position = e.latitude, e.longitude, ""
            if e.activite == Exploitant.Activite.FOODTRUCK:
                position = _position_dynamique_foodtruck(e)
                if position:
                    lat, lon, libelle_position = position
            if lat is None or lon is None:
                continue
            # Favori direct depuis le popup de la carte : l'étoile
            # du marqueur reflète l'état pour le compte connecté.
            carte_data.append({
                "nom_espace": e.nom_espace,
                "mode_production": e.mode_production,
                "activite": e.activite,
                "specialite": e.specialite if e.activite in Exploitant.ACTIVITES_AVEC_SPECIALITE else "",
                "symbole": e.emoji_vitrine,
                "ville": e.ville,
                "latitude": lat,
                "longitude": lon,
                "position_libelle": libelle_position,
                "est_demo": e.est_demo,
                "url": e.get_absolute_url(),
                "slug": e.slug,
                "connecte": request.user.is_authenticated,
                "est_favori": e.slug in favoris_slugs,
                "url_favori": reverse("portal:favoris_toggle",
                                      args=[e.slug]),
            })
    # Liste de choix d'activités adaptée au mode : seuls les deux
    # foodtruck / traiteur en mode restauration, tous les autres en
    # mode producteurs.
    if visu == "tout":
        # Mode All-in-1 : le filtre d'activités propose TOUTES les
        # activités — producteurs, restauration et foodtrucks.
        activite_cases = list(Exploitant.Activite.choices)
    elif visu == "vins":
        # Mode vins : seuls vignerons et micro-brasseurs.
        activite_cases = [
            c for c in Exploitant.Activite.choices
            if c[0] in activites_vins]
    else:
        activite_cases = [
            c for c in Exploitant.Activite.choices
            if (c[0] in activites_restauration)
            == (visu == "restauration")
            # Vue producteurs : ni vignerons ni brasseurs au
            # filtre (ils vivent dans la vue « vins »).
            and (visu == "restauration"
                 or c[0] not in (Exploitant.Activite.MICRO_BRASSEUR,
                                 Exploitant.Activite.VITICULTEUR))]
    # État initial « TOUTES les cases cochées » : les listes
    # d'AFFICHAGE reprennent les choix de l'URL, ou la totalité
    # quand aucun paramètre n'est passé — à l'arrivée sur la page
    # (mode producteurs ou vue thématique), tous les items sont
    # cochés et AUCUN bouton de retrait n'apparaît : c'est l'état
    # SANS filtre. Un jeu de cases égal à la totalité reste aussi
    # sans filtre (même requête, boutons masqués).
    toutes_activites = [c[0] for c in activite_cases]
    tous_modes = [c[0] for c in
                  Exploitant._meta.get_field(
                      "mode_production").choices]
    activite_affichee = activite_choisie or toutes_activites
    mode_affiche = mode_choisi or tous_modes
    type_marche_affiche = (type_marche_choisi
                           or ["MARCHE", "BOUTIQUE"])
    # Filtre actif seulement si un jeu DÉVIE de l'état initial
    # (ou texte / zone spatiale saisis).
    filtre_actif = bool(
        q or dept
        or (mode_choisi and set(mode_choisi) != set(tous_modes))
        or (activite_choisie
            and set(activite_choisie) != set(toutes_activites))
        or (type_marche_choisi and len(type_marche_choisi) == 1))
    # Pagination des vignettes : 25 par page par défaut, réglable
    # 10 / 25 / 50 / 100 via « par_page ». La CARTE conserve toujours
    # le jeu complet des résultats filtrés : seule la grille des
    # vignettes est découpée en pages.
    try:
        par_page = int(request.GET.get("par_page", 25))
    except (TypeError, ValueError):
        par_page = 25
    if par_page not in (10, 25, 50, 100):
        par_page = 25
    # Mode marches : les vignettes affichées sont les marchés et
    # boutiques — pagination et décompte du bas de page suivent
    # CETTE liste, pas le total des exploitants.
    # Pagination des vignettes : désormais CÔTÉ CLIENT (template
    # de la page recherche). La grille rend TOUTES les vignettes du
    # jeu filtré et le JavaScript la découpe en pages en ne comptant
    # que les vignettes VISIBLES DANS L'EMPRISE de la carte — le
    # nombre de pages suit donc le zoom (jusqu'à 1 page si tout
    # tient à l'écran), et comme aucun rechargement n'a lieu, le
    # réglage cartographique n'est JAMAIS perturbé. Le sélecteur
    # « Vignettes par page » reste réglable 10 / 25 / 50 / 100.
    nb_resultats = len(marches if visu_marches else exploitants)
    # Paramètres de l'URL courante (hors pagination) : le sélecteur
    # « par page » conserve ainsi les filtres actifs — y compris les
    # listes à choix multiple (mode, activité).
    filtres_get = [
        (cle, valeur)
        for cle in request.GET.keys()
        if cle not in ("page", "par_page")
        for valeur in request.GET.getlist(cle)]
    # Salutation : fournie par le processeur de contexte
    # instance_contexte (badge ambassadeur et stats inclus) — plus de
    # copie locale ici, le bloc session est identique sur toutes les
    # pages.
    return render(request, "portal/search_results.html", {
        "exploitants": exploitants,
        "nb_resultats": nb_resultats,
        "par_page": par_page,
        "par_page_choices": (10, 25, 50, 100),
        "filtres_get": filtres_get,
        "carte_data": carte_data,
        "activites": [(code, str(libelle))
                     for code, libelle in activite_cases],
        "visu": visu,
        "demo": demo,
        "home_carte": home_carte,
        "autour": autour,
        "adresse_moi": adresse_moi,
        "marches": marches,
        "resultats_vides": not carte_data,
        "nb_pros": nb_pros,
        "nb_producteurs_locaux": nb_producteurs_locaux,
        "nb_foodtrucks": nb_foodtrucks,
        "nb_traiteurs": nb_traiteurs,
        "nb_restaurants": nb_restaurants,
        "nb_marches": nb_marches,
        "nb_boutiques": nb_boutiques,
        "nb_producteurs": nb_producteurs,
        "nb_clients": nb_clients,
        "nb_visiteurs": nb_visiteurs,
        "graph_producteurs": graphs["producteurs"],
        "graph_clients": graphs["clients"],
        "graph_visiteurs": graphs["visiteurs"],
        "graph_locaux": graphs["locaux"],
        "graph_restauration": graphs["restauration"],
        "graph_marches": graphs["marches"],
        "q": q, "dept": dept,
        "mode_choisi": mode_choisi, "activite_choisie": activite_choisie,
        "mode_affiche": mode_affiche,
        "activite_affichee": activite_affichee,
        "type_marche_choisi": type_marche_choisi,
        "type_marche_affiche": type_marche_affiche,
        "filtre_actif": filtre_actif,
        "favoris_slugs": favoris_slugs,
    })


def producteurs_geojson(request):
    """Données carte : exploitants visibles avec coordonnées — les
    foodtrucks sont positionnés sur l'emplacement de leur créneau en
    cours ou de leur prochain arrêt au moment de la requête (adresse
    déclarée en repli)."""
    # Bascule 🎃 Démo / 🧡 Réel : paramètre « demo » (1 par défaut) —
    # la page de recherche en mode « Réel » ne charge que les vrais
    # producteurs sur la carte.
    inclure_demo = request.GET.get("demo", "1") != "0"
    exploitants = Exploitant.objects.filter(visible=True)
    if not inclure_demo:
        exploitants = exploitants.exclude(est_demo=True)
    data = []
    for e in exploitants:
        lat, lon, libelle_position = e.latitude, e.longitude, ""
        if e.activite == Exploitant.Activite.FOODTRUCK:
            position = _position_dynamique_foodtruck(e)
            if position:
                lat, lon, libelle_position = position
        if lat is None or lon is None:
            continue
        data.append({
            "slug": e.slug,
            "nom_espace": e.nom_espace,
            "mode_production": e.mode_production,
            "activite": e.activite,
            "specialite": e.specialite if e.activite in Exploitant.ACTIVITES_AVEC_SPECIALITE else "",
            "symbole": e.emoji_vitrine,
            "ville": e.ville,
            "latitude": lat,
            "longitude": lon,
            "position_libelle": libelle_position,
            "est_demo": e.est_demo,
            "url": e.get_absolute_url(),
        })
    return JsonResponse(list(data), encoder=DjangoJSONEncoder, safe=False)


def marche_detail(request, slug):
    """Fiche PUBLIQUE d'un marché ou d'une boutique de producteurs :
    entité VIRTUELLE recalculée à la demande (aucune ligne dédiée en
    base) — nom le plus probable, position moyenne, horaires déduits
    des créneaux déclarés, et les producteurs rattachés, groupés par
    catégorie d'activité."""
    for marche in identifier_marches():
        if marche["slug"] == slug:
            # États favoris des producteurs du marché : l'étoile des
            # vignettes unifiées reflète le compte connecté.
            favoris_slugs = (
                list(Favori.objects.filter(
                    user=request.user,
                    exploitant__slug__in=[p["slug"]
                                          for p in marche["producteurs"]])
                    .values_list("exploitant__slug", flat=True))
                if request.user.is_authenticated else [])
            return render(request, "portal/marche_detail.html",
                          {"marche": marche,
                           "favoris_slugs": favoris_slugs})
    raise Http404(gettext("Marché ou boutique de producteurs inconnu."))


def _libelle_periode_publication(exploitant, lundi_pub):
    """Libellé de la période publiée, adapté à la fréquence de
    publication de l'exploitant : « semaine du 09/11/2026 » en
    hebdomadaire, « du 26/10 au 08/11 » en quinzaine ou mensuel —
    vitrine et page de commande ne disent plus « semaine » quand
    la publication est moins fréquente."""
    freq = getattr(exploitant, "frequence_publication", None) or "HEBDO"
    if freq in ("QUINZAINE", "MENSUEL"):
        jours = 13 if freq == "QUINZAINE" else 29
        fin = lundi_pub + datetime.timedelta(days=jours)
        return gettext('du {0} au {1}').format(
            lundi_pub.strftime('%d/%m'), fin.strftime('%d/%m'))
    return gettext('semaine du {0}').format(lundi_pub.strftime('%d/%m/%Y'))


def _distance_m(lat1, lon1, lat2, lon2):
    """Distance approximative en mètres entre deux positions
    (formule de l'haversine, précision largement suffisante pour
    repérer des doublons de marqueurs sur la carte)."""
    rl1, rl2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((rl2 - rl1) / 2) ** 2
         + math.cos(rl1) * math.cos(rl2)
         * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(a))


def _titre_nous_trouver(exploitant, creneaux):
    """Mention du bloc carte « Nous trouver », contextualisée :
    les métiers nomades (foodtruck, traiteur) suivent leur prochain
    arrêt (aujourd'hui / ce soir / demain / ce jour de semaine) ;
    les autres selon leurs points déclarés (marché, boutique) et
    leur métier (restaurant, exploitation)."""
    if exploitant.activite in (Exploitant.Activite.FOODTRUCK,
                                Exploitant.Activite.TRAITEUR):
        today = timezone.localdate()
        prochains = sorted(
            creneaux,
            key=lambda c: ((c.jour - today.weekday()) % 7, c.heure_debut))
        for c in prochains:
            delta = (c.jour - today.weekday()) % 7
            if delta == 0 and c.point_livraison_id is not None:
                if (c.heure_debut
                        and c.heure_debut >= datetime.time(17, 0)):
                    return gettext("ce soir")
                return gettext("aujourd'hui")
            if delta == 1 and c.point_livraison_id is not None:
                return gettext("demain")
            if c.point_livraison_id is not None:
                return gettext("ce {jour}").format(jour=_jour_nom(c.jour))
    types = set(exploitant.points_livraison
                .values_list("type_point", flat=True))
    if exploitant.activite == Exploitant.Activite.RESTAURANT:
        return gettext("au restaurant")
    if exploitant.activite == Exploitant.Activite.VITICULTEUR:
        # Viticulteur : le caveau prime, les marchés complètent.
        if "BOUTIQUE" in types and "MARCHE" in types:
            return gettext("au caveau et sur les marchés")
        if "BOUTIQUE" in types:
            return gettext("au caveau")
        if "MARCHE" in types:
            return gettext("sur les marchés")
        return gettext("au domaine")
    if "MARCHE" in types and "BOUTIQUE" in types:
        return gettext("en boutique et sur les marchés")
    if "MARCHE" in types:
        return gettext("sur les marchés")
    if "BOUTIQUE" in types:
        return gettext("en boutique")
    return gettext("sur l'exploitation")


def producer_detail(request, slug):
    """Page publique d'un exploitant : récolte de la semaine + à venir,
    météo en direct sur place et bandeau des créneaux de livraison."""
    exploitant = get_object_or_404(Exploitant, slug=slug, visible=True)
    today = timezone.localdate()
    lundi = today - datetime.timedelta(days=today.weekday())
    semaines_avenir = list(
        SemaineRecolte.objects.filter(exploitant=exploitant, publiee=True,
                                      lundi__gt=lundi).order_by("lundi"))
    semaine = (SemaineRecolte.objects.filter(exploitant=exploitant,
                                             publiee=True,
                                             lundi__lte=lundi)
               .order_by("-lundi").first())

    periode_libelle = (_libelle_periode_publication(exploitant, semaine.lundi)
                       if semaine else "")
    libelles_avenir = {s.pk: _libelle_periode_publication(exploitant, s.lundi)
                       for s in semaines_avenir}
    lignes = list(semaine.lignes.select_related("produit__categorie",
                                                "produit__origine_standard")
                  if semaine else [])
    # Produits regroupés par catégorie (même présentation que côté
    # maraîcher) : tri par position de catégorie puis nom.
    lignes.sort(key=lambda l: (
        (l.produit.categorie.position if l.produit.categorie else 9999)
        or 9999,
        l.produit.categorie.nom if l.produit.categorie else "zz",
        l.produit.position if l.produit.position is not None else 9999,
        l.produit.nom))
    groupes, courant = [], None
    for ligne in lignes:
        nom_cat = (ligne.produit.categorie.nom
                   if ligne.produit.categorie else gettext("Autres produits"))
        if not groupes or groupes[-1][0] != nom_cat:
            groupes.append((nom_cat, []))
        groupes[-1][1].append(ligne)
    vitrine, _cree = ParametresVitrine.objects.get_or_create(
        exploitant=exploitant)
    # Médias des catégories (liens externes drive/cloud) : affichés
    # sous le titre de chaque catégorie de la récolte sur la vitrine.
    medias_categories = {
        c.nom: c.medias
        for c in Categorie.objects.filter(exploitant=exploitant)
        if c.medias
    }
    # Équipe affichée sur la vitrine : gérant + associés rattachés,
    # avec leur photo de profil externe si elle existe.
    def _membre(user, role):
        try:
            photo = user.profil_client.photo_url
        except Exception:
            photo = ""
        return {"nom": user.get_full_name() or user.username,
                "role": role, "photo_url": photo}
    # Vitrine publique : le GÉRANT a sa vignette dans le bloc « À
    # propos » ; la rubrique équipe ne liste plus que les membres
    # rattachés (associés, salariés, stagiaires) — et disparaît si
    # l'espace n'en a aucun. Le compte SUPPORT (superuser rattaché)
    # n'apparaît jamais.
    gerant = _membre(exploitant.user, gettext("Gérant"))
    equipe = [_membre(m.user, str(m.get_role_public_display()))
              for m in exploitant.membres.select_related("user")
              if not m.user.is_superuser]
    # Dispo restante par produit (colonne de saisie directe sur la
    # vitrine : les quantités partent pré-remplies vers la commande).
    restes = {}
    if semaine:
        offres_recolte, _mode = _offres_commande(exploitant, semaine)
        restes = {o["produit"].pk: o["reste"] for o in offres_recolte
                  if o["reste"] is not None}
    est_favori = (request.user.is_authenticated
                  and Favori.objects.filter(user=request.user,
                                            exploitant=exploitant).exists())
    nature_favori = ""
    if est_favori:
        nature_favori = (Favori.objects.filter(
            user=request.user, exploitant=exploitant)
            .values_list("nature", flat=True).first() or "")
    # Carte / boutique stable (traiteurs, foodtrucks, fromagers,
    # apiculteurs, conserveries, micro-brasseurs) : la vitrine
    # publique affiche la carte ACTIVE en plus de l'encart de la
    # semaine — sélection permanente, esprit boutique.
    carte_active = (Carte.objects.filter(
        exploitant=exploitant,
        statut=Carte.Statut.ACTIVE)
        .prefetch_related("lignes__produit",
                          "lignes__produit__origine_standard")
        .first())
    # Restant par ligne de la carte active : stock publié − quantités
    # des commandes VALIDÉES (après ajustement éventuel du pro).
    restes_carte = {}
    if carte_active:
        stocks_carte = _stocks_carte(exploitant)
        for l in carte_active.lignes.all():
            if l.produit_id is not None and l.stock is not None:
                reste = stocks_carte.get(l.produit_id, (None, None))[1]
                if reste is not None:
                    restes_carte[l.pk] = reste
    # Carte « Nous trouver » : l'établissement s'il est localisé, puis
    # chaque point de livraison/vente positionné (foodtruck : ses
    # emplacements, maraîcher : ses marchés et boutiques). Un point
    # sans position est simplement absent de la carte — le filet de
    # géocodage du lot 7 limite ce cas aux adresses introuvables.
    points_localises = [p for p in exploitant.points_livraison.all()
                        if p.latitude is not None and p.longitude is not None]
    points_geo = []
    if exploitant.latitude is not None and exploitant.longitude is not None:
        # V3.62 : pas de marqueur doublon — si un emplacement déclaré
        # (lieu du jour / à venir, ou point fixe paramétré) se trouve
        # déjà à la position de l'espace (rayon 150 m), le marqueur
        # « établissement » ne s'ajoute pas : sa position vit déjà
        # dans l'emplacement. Restauration nomade : la carte montre
        # l'emplacement du jour ou à venir s'il est déclaré, sinon
        # le point fixe home de l'espace.
        doublon = any(
            _distance_m(exploitant.latitude, exploitant.longitude,
                        p.latitude, p.longitude) < 150
            for p in points_localises)
        if not doublon:
            points_geo.append({
                "nom": exploitant.nom_espace,
                "emoji": exploitant.emoji_vitrine,
                "lat": exploitant.latitude, "lon": exploitant.longitude,
                "adresse": (f"{exploitant.adresse} — {exploitant.code_postal} "
                            f"{exploitant.ville}").strip(" —"),
            })
    points_geo += [{
        "nom": p.nom, "emoji": p.emoji_type,
        "lat": p.latitude, "lon": p.longitude,
        "adresse": (f"{p.adresse} — {p.code_postal} {p.ville}").strip(" —"),
    } for p in points_localises]
    return render(request, "portal/producer_detail.html", {
        "exploitant": exploitant,
        "restes_carte": restes_carte,
        "carte_active": carte_active,
        "vitrine": vitrine,
        "reseaux": vitrine.reseaux or {},
        "modules": vitrine.modules or {},
        "medias_categories": medias_categories,
        "equipe": equipe,
        "gerant": gerant,
        "semaine": semaine,
        "lignes": lignes,
        "groupes_categories": groupes,
        "semaines_avenir": semaines_avenir,
        "periode_libelle": periode_libelle,
        "libelles_avenir": libelles_avenir,
        "restes": restes,
        "est_favori": est_favori,
        "nature_favori": nature_favori,
        "est_compte_pro": exploitant_actif(request) is not None,
        "meteo": meteo_synthese(exploitant),
        "points_livraison": exploitant.points_livraison.all(),
        "points_localises": points_localises,
        "points_geo": points_geo,
        "creneaux": exploitant.creneaux.select_related("point_livraison"),
        "titre_nous_trouver": _titre_nous_trouver(
            exploitant,
            list(exploitant.creneaux.select_related("point_livraison"))),
    })


# ---------------------------------------------------------------- registres


@login_required
def favoris_toggle(request, slug):
    """Ajoute/retire un producteur des favoris (étoile sur la vitrine).
    Les comptes pro précisent la nature : Fournisseur ou Client pro ;
    les clients l'ajoutent simplement. Redirige vers la vitrine."""
    exploitant = get_object_or_404(Exploitant, slug=slug, visible=True)
    nature = request.POST.get("nature", Favori.Nature.CLIENT)
    if nature not in Favori.Nature.values:
        nature = Favori.Nature.CLIENT
    # Un non-pro ne peut créer que des favoris « client »
    if (nature != Favori.Nature.CLIENT
            and exploitant_actif(request) is None):
        nature = Favori.Nature.CLIENT
    favori = Favori.objects.filter(user=request.user,
                                   exploitant=exploitant).first()
    if favori:
        favori.delete()
        messages.info(request, gettext('{0} retiré de vos favoris.').format(exploitant.nom_espace))
    else:
        Favori.objects.create(user=request.user, exploitant=exploitant,
                              nature=nature)
        libelle = dict(Favori.Nature.choices).get(nature, "")
        messages.success(request, gettext('{0} ajouté à vos favoris ⭐ ({1})').format(exploitant.nom_espace, str(libelle).lower()))
    # Depuis une vignette (recherche, favoris), revenir à la page
    # d'origine au lieu de la vitrine de l'espace.
    suite = request.POST.get("next", "")
    if suite.startswith("/"):
        return redirect(suite)
    return redirect("portal:producer_detail", slug=slug)


def _horaire_vignette(c):
    """Créneau pour l'encart horaires des vignettes : texte, point
    nommé et — pour les MARCHÉS, EMPLACEMENTS et BOUTIQUES publics
    seulement —
    un lien d'itinéraire Google Maps (calcul d'itinéraire au
    survol). Les points de livraison gardent leur position exacte
    pour les clients des paniers livrés : rien ne transite sur les
    pages publiques."""
    entree = {
        "txt": (f"{str(c.get_jour_display())} "
                f"{c.heure_debut.strftime('%H:%M')}–"
                f"{c.heure_fin.strftime('%H:%M')}"),
        "point": "",
        "itineraire": "",
    }
    if c.point_livraison:
        p = c.point_livraison
        entree["point"] = f"{p.emoji_type} {p.nom}"
        if (p.type_point in (PointLivraison.Type.MARCHE,
                             PointLivraison.Type.EMPLACEMENT,
                             PointLivraison.Type.BOUTIQUE)
                and p.latitude is not None
                and p.longitude is not None):
            entree["itineraire"] = (
                "https://www.google.com/maps/dir/?api=1"
                f"&destination={p.latitude:.6f},{p.longitude:.6f}")
    return entree


def _horaires_exploitants(exploitants):
    """Créneaux récurrents de boutique / point de livraison par espace,
    pour l'encart horaires des vignettes (même présentation que la
    page de recherche)."""
    horaires = {}
    for c in (CreneauLivraison.objects
              .filter(exploitant__in=list(exploitants))
              .select_related("point_livraison")
              .order_by("jour", "heure_debut")):
        horaires.setdefault(c.exploitant_id, []).append(
            _horaire_vignette(c))
    for e in exploitants:
        e.horaires = horaires.get(e.pk, [])


@login_required
def mes_producteurs(request):
    """Les favoris du compte : côté client, les producteurs suivis et
    les espaces déjà commandés ; côté pro, distinction Fournisseurs /
    Clients pro (les espaces déjà commandés sont intégrées). Les
    vignettes reprennent la présentation de la page de recherche
    (horaires au survol inclus)."""
    favoris = list(Favori.objects.filter(user=request.user)
                   .select_related("exploitant"))
    exploitant_ids = [f.exploitant_id for f in favoris]
    deja_commandes = (Exploitant.objects.filter(
        visible=True, commandes__client=request.user)
        .exclude(pk__in=exploitant_ids)
        .distinct().order_by("nom_espace"))
    est_pro = exploitant_actif(request) is not None
    favoris_slugs = list(Favori.objects.filter(
        user=request.user).values_list("exploitant__slug", flat=True))
    if est_pro:
        # Les espaces déjà commandés sont classés « client pro »
        deja = list(deja_commandes)
        fournisseurs = [f.exploitant for f in favoris
                        if f.nature == Favori.Nature.FOURNISSEUR]
        clients_pro = [f.exploitant for f in favoris
                       if f.nature != Favori.Nature.FOURNISSEUR]
        _horaires_exploitants(fournisseurs + clients_pro + deja)
        return render(request, "portal/mes_producteurs.html", {
            "est_pro": True,
            "favoris_fournisseurs": fournisseurs,
            "favoris_clients": clients_pro,
            "deja_commandes": deja,
            "favoris_slugs": favoris_slugs,
        })
    favoris_clients = [f.exploitant for f in favoris]
    deja = list(deja_commandes)
    _horaires_exploitants(favoris_clients + deja)
    return render(request, "portal/mes_producteurs.html", {
        "est_pro": False,
        "favoris": favoris_clients,
        "deja_commandes": deja,
        "favoris_slugs": favoris_slugs,
    })


def _enregistrer_image_externe(produit, url):
    """Photo externe (drive, cloud, réseau) : stockée dans attributs
    JSONB, aucun fichier sur le serveur. Vide = lien retiré."""
    url = (url or "").strip()
    attributs = dict(produit.attributs or {})
    if url:
        attributs["image_url"] = url
    else:
        attributs.pop("image_url", None)
    produit.attributs = attributs

def register_exploitant(request):
    """Inscription pro : formulaire complet (compte + espace) pour un
    visiteur — ou « espace seul » pour un compte DÉJÀ connecté (cas
    « Continuer avec Google » : le Localien crée son espace pro sans
    retaper prénom, nom, e-mail ni photo)."""
    if request.user.is_authenticated:
        if exploitant_actif(request) is not None:
            # Déjà pro : rien à recréer ici.
            return redirect("portal:dashboard")
        if request.method == "POST":
            form = InscriptionFermeSeuleForm(request.POST)
            if form.is_valid():
                form.save(request.user)
                messages.success(
                    request, gettext("Bienvenue ! Votre espace producteur est "
                    "prêt. Complétez votre fiche (SIRET, logo, "
                    "description, points de livraison) depuis la page "
                    "⚙️ Paramètres, puis importez vos produits depuis le "
                    "catalogue de votre activité."))
                return redirect("portal:dashboard")
        else:
            form = InscriptionFermeSeuleForm()
        return render(request, "portal/registration/register_producer.html",
                      {"form": form})
    if request.method == "POST":
        form = InscriptionExploitantForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            login(request, user)
            _envoyer_verification_courriel(request, user)
            messages.success(
                request, gettext("Bienvenue ! Votre espace producteur est prêt. "
                "Complétez votre fiche (SIRET, logo, description, points de "
                "livraison) depuis la page ⚙️ Paramètres, puis importez vos "
                "produits depuis le catalogue de votre activité."))
            return redirect("portal:dashboard")
    else:
        form = InscriptionExploitantForm()
    return render(request, "portal/registration/register_producer.html",
                  {"form": form})


def _envoyer_verification_courriel(request, user):
    """Mode doux : envoie l'e-mail de vérification de l'adresse du
    compte si un serveur SMTP est configuré (sans EMAIL_HOST, le backend
    console ne réalise aucun envoi réel : le compte reste utilisable,
    le bandeau n'apparaît pas — jamais bloquant)."""
    if getattr(settings, "EMAIL_HOST", ""):
        try:
            # API stable d'allauth (toutes versions récentes) : crée
            # l'entrée EmailAddress et envoie le lien de confirmation.
            from allauth.account.models import EmailAddress
            EmailAddress.objects.add_email(
                request, user, user.email, confirm=True, signup=True)
            return True
        except Exception:
            pass
    return False


def register_client(request):
    if request.user.is_authenticated:
        # Déjà connecté (ex : retour via Google) : pas de second compte.
        return redirect("portal:apres_connexion")
    if request.method == "POST":
        form = InscriptionClientForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            if _envoyer_verification_courriel(request, user):
                messages.info(
                    request, gettext("📬 Un e-mail de vérification vous attend : "
                    "un clic sur le lien confirme votre adresse (utile "
                    "pour la récupération de mot de passe et pour la "
                    "connexion Google)."))
            messages.success(request, gettext("Compte client créé. À vous de commander !"))
            return redirect("portal:apres_connexion")
    else:
        form = InscriptionClientForm()
    return render(request, "portal/registration/register_client.html",
                  {"form": form})


@login_required
def renvoyer_verification_courriel(request):
    """Bandeau « Vérifiez votre e-mail » : renvoie l'e-mail de
    vérification à la demande (mode doux, non bloquant)."""
    if request.method == "POST" and _envoyer_verification_courriel(
            request, request.user):
        messages.success(
            request, gettext("📬 E-mail de vérification renvoyé : regardez "
            "votre boîte de réception (et vos spams)."))
    elif request.method == "POST":
        messages.error(
            request, gettext("Envoi impossible pour le moment : réessayez "
            "plus tard."))
    suivant = request.POST.get("suivant") or ""
    # Redirection interne uniquement : jamais de renvoi vers un site
    # externe, même si la valeur vient du client.
    if suivant.startswith("/") and not suivant.startswith("//"):
        return redirect(suivant)
    return redirect("portal:home")


def est_exploitant(user):
    # Propriétaire de l'exploitation OU membre rattaché (équipe).
    return exploitant_pour(user) is not None


exploitant_requis = user_passes_test(est_exploitant, login_url="portal:login")


def proprietaire_requis(fonction):
    """Réservé au gestionnaire principal (compte propriétaire de
    l'exploitation) : fiche espace/SIRET, équipe, catalogue et catégories.
    Les membres de l'équipe n'ont accès qu'à la gestion courante :
    récoltes, commandes, paniers, points de livraison. Le support —
    admin de l'instance (superuser) rattaché à l'équipe — bénéficie
    des mêmes droits que le gestionnaire principal."""
    def wrapper(request, *args, **kwargs):
        exploitant_courant = exploitant_actif(request)
        if (exploitant_courant is None
                or (exploitant_courant.user_id != request.user.id
                    and not request.user.is_superuser)):
            messages.error(
                request, gettext("Action réservée au gestionnaire principal de "
                "l'exploitation (fiche espace, SIRET, équipe, catalogue)."))
            return redirect("portal:dashboard")
        return fonction(request, *args, **kwargs)
    return wrapper


def aide_public(request):
    """Guide public et client, accessible depuis la popup d'aide."""
    return render(request, "portal/aide_public.html")


@login_required
@exploitant_requis
def aide_pro(request):
    """Guide de l'espace pro, adapté à l'exploitation active.

    Un compte pro peut arriver ici depuis le mode Localien : on active
    alors son exploitation par défaut pour que le contexte et le fragment
    pro affichent le bon vocabulaire et les bons droits.
    """
    exploitant = exploitant_actif(request)
    if exploitant is None:
        raise Http404
    if espace_actif(request) is None:
        request.session["mppl_espace_actif"] = exploitant.pk
    return render(request, "portal/aide_pro.html")


# ---------------------------------------------------------------- espace pro

JOURS_NOMS = {1: gettext_lazy("lundi"), 2: gettext_lazy("mardi"), 3: gettext_lazy("mercredi"), 4: gettext_lazy("jeudi"),
              5: gettext_lazy("vendredi"), 6: gettext_lazy("samedi"), 7: gettext_lazy("dimanche")}


def _jour_nom(jour):
    """Nom du jour traduit (lundi -> Monday en anglais)."""
    return str(JOURS_NOMS[jour])


def _heure_courte(t):
    """18:30 -> « 18h30 », 08:00 -> « 8h »."""
    return t.strftime("%Hh%M").replace("h00", "h").lstrip("0")


def _phrase_jours(jours):
    """[1..5] -> « du lundi au vendredi » ; [4] -> « le jeudi » ;
    [2, 4] -> « le mardi et le jeudi »."""
    jours = sorted(jours)
    if not jours:
        return ""
    if len(jours) == 1:
        return gettext("le {jour}").format(jour=_jour_nom(jours[0]))
    if jours == list(range(jours[0], jours[-1] + 1)):
        return gettext("du {debut} au {fin}").format(
            debut=_jour_nom(jours[0]), fin=_jour_nom(jours[-1]))
    return gettext("le {jours} et le {dernier}").format(
        jours=", ".join(_jour_nom(j) for j in jours[:-1]),
        dernier=_jour_nom(jours[-1]))


def _phrase_jours_pluriel(jours):
    """Variante « marché » : [4] -> « tous les jeudis »,
    [2, 4] -> « les mardis et les jeudis »."""
    jours = sorted(jours)
    if len(jours) == 1:
        return gettext("tous les {jour}s").format(jour=_jour_nom(jours[0]))
    if jours == list(range(jours[0], jours[-1] + 1)):
        return gettext("du {debut} au {fin}").format(
            debut=_jour_nom(jours[0]), fin=_jour_nom(jours[-1]))
    jetons = [gettext("les {jour}s").format(jour=_jour_nom(j))
              for j in jours]
    return gettext("{precedents} et {dernier}").format(
        precedents=", ".join(jetons[:-1]), dernier=jetons[-1])


def _phrases_point(point, creneaux):
    """Une phrase naturelle par point, à partir de ses créneaux :
    « Boutique X ouverte du lundi au vendredi de 8h à 12h et de 14h à
    16h30, le samedi de 8h à 11h », « Marché Y tous les jeudis de 8h à
    12h », « Retirez vos colis Place Z le vendredi soir de 18h30 à 20h ».
    Les jours partageant les mêmes plages horaires sont regroupés."""
    # Par jour : plages (début, fin) triées ; signature = plages du jour
    par_jour = {}
    for c in creneaux:
        par_jour.setdefault(c.jour, []).append(
            (c.heure_debut, c.heure_fin, c.frequence))
    groupes = {}
    for jour, plages in par_jour.items():
        signature = tuple(sorted((d, f) for d, f, _ in plages))
        groupes.setdefault(signature, {"jours": [], "freqs": []})
        groupes[signature]["jours"].append(jour)
        groupes[signature]["freqs"].extend(
            f for *_, f in plages)
    est_marche = (point is not None
                  and point.type_point == PointLivraison.Type.MARCHE)
    parties = []
    for signature, groupe in groupes.items():
        texte = (_phrase_jours_pluriel(groupe["jours"]) if est_marche
                 else _phrase_jours(groupe["jours"]))
        # « soir » si toutes les plages commencent à 17h ou plus tard
        if all(d.hour >= 17 for d, _ in signature):
            texte = gettext("{texte} soir").format(texte=texte)
        sep_et = " " + gettext("et") + " "
        plages_txt = sep_et.join(
            gettext("de {debut} à {fin}").format(
                debut=_heure_courte(d), fin=_heure_courte(f))
            for d, f in signature)
        partie = f"{texte} {plages_txt}"
        freqs = set(groupe["freqs"])
        if freqs and freqs != {CreneauLivraison.Frequence.HEBDO}:
            libelles = [str(dict(CreneauLivraison.Frequence.choices)[fr]).lower()
                        for fr in freqs]
            partie += " (" + ", ".join(libelles) + ")"
        parties.append(partie)
    horaires = ", ".join(parties)
    if point is None:
        return gettext("📍 Retirez vos colis sur place {horaires}").format(
            horaires=horaires)
    if point.type_point == PointLivraison.Type.BOUTIQUE:
        return gettext("🏪 {nom} ({ville}) : ouverte {horaires}").format(
            nom=point.nom, ville=point.ville, horaires=horaires)
    if est_marche:
        return gettext("🎪 {nom} ({ville}) : {horaires}").format(
            nom=point.nom, ville=point.ville, horaires=horaires)
    if (point.type_point
            == PointLivraison.Type.EMPLACEMENT):
        return gettext("🚚 Emplacement « {nom} » ({ville}) : installé {horaires}").format(
            nom=point.nom, ville=point.ville, horaires=horaires)
    return gettext("📍 Retirez vos colis à « {nom} » ({ville}) {horaires}").format(
        nom=point.nom, ville=point.ville, horaires=horaires)


def _phrases_livraison(exploitant):
    """Bandeau des livraisons du dashboard : un message par point
    (boutique, marché, point de livraison), créneaux regroupés."""
    phrases = []
    points = exploitant.points_livraison.prefetch_related("creneaux") \
        .order_by("ville", "nom")
    for point in points:
        creneaux = list(point.creneaux.all())
        if creneaux:
            phrases.append(_phrases_point(point, creneaux))
    sans_point = list(exploitant.creneaux
                      .filter(point_livraison__isnull=True))
    if sans_point:
        phrases.append(_phrases_point(None, sans_point))
    return phrases


# Libellés de mois en français pour la ligne de publication mensuelle.
MOIS_FR = [gettext_lazy("janvier"), gettext_lazy("février"), gettext_lazy("mars"), gettext_lazy("avril"), gettext_lazy("mai"), gettext_lazy("juin"),
           gettext_lazy("juillet"), gettext_lazy("août"), gettext_lazy("septembre"), gettext_lazy("octobre"), gettext_lazy("novembre"),
           gettext_lazy("décembre")]


def _calendrier_recoltes(exploitant, ancre=None):
    """Ligne chronologique des publications saisonnières (dashboard),
    au rythme de la FRÉQUENCE de publication de l'espace : périodes
    hebdomadaires, de quinzaine ou mensuelles. Chaque période part
    d'un lundi ; les quinzaines démarrent sur les semaines ISO
    IMPAIRES (n° 1, 3, 5…) pour un découpage stable d'une année sur
    l'autre. ancre (?cal=AAAA-MM-JJ) décale la fenêtre affichée :
    défilement ←/→ de la ligne. Retourne (calendrier, precedent,
    suivant) — chaque entrée porte libelle (sem. n°X, quinzaine,
    mois), lundi, fin, semaine, nb_lignes, passe, etat."""
    aujourd_hui = timezone.localdate()
    lundi_courant = aujourd_hui - datetime.timedelta(
        days=aujourd_hui.weekday())
    freq = exploitant.frequence_publication
    if freq == Exploitant.FrequencePublication.MENSUEL:
        duree, pas = 31, 31

        def premier_lundi_du_mois(date_courante):
            debut = date_courante.replace(day=1)
            return debut + datetime.timedelta(
                days=(7 - debut.weekday()) % 7)

        def periode_de(date_courante):
            courant = premier_lundi_du_mois(date_courante)
            if courant > date_courante:
                courant = premier_lundi_du_mois(
                    date_courante - datetime.timedelta(days=31))
            return courant

        base = periode_de(ancre if ancre else aujourd_hui)
    elif freq == Exploitant.FrequencePublication.QUINZAINE:
        duree, pas = 14, 14

        def lundi_quinzaine(date_courante):
            # Départ des quinzaines sur les semaines ISO impaires, ou
            # PAIRES si le gérant l'a choisi (quinzaine_paire) —
            # modifiable sans affecter les publications existantes.
            lundi = date_courante - datetime.timedelta(
                days=date_courante.weekday())
            cible = 0 if exploitant.quinzaine_paire else 1
            while lundi.isocalendar()[1] % 2 != cible:
                lundi -= datetime.timedelta(days=7)
            return lundi

        base = lundi_quinzaine(ancre if ancre else aujourd_hui)
    else:
        duree, pas = 7, 7
        base = (ancre - datetime.timedelta(days=ancre.weekday())
                if ancre else lundi_courant)

    # Fenêtre de 6 périodes, défilement par pas de 3 (moitié de
    # fenêtre : on garde toujours un repère visible).
    debuts = [base + datetime.timedelta(days=pas * i)
              for i in range(-1, 5)]
    precedent = debuts[0] - datetime.timedelta(days=pas * 3)
    suivant = debuts[0] + datetime.timedelta(days=pas * 3)

    semaines = (SemaineRecolte.objects
                .filter(exploitant=exploitant,
                        lundi__gte=debuts[0]
                        - datetime.timedelta(days=7),
                        lundi__lte=debuts[-1])
                .annotate(nb_lignes=Count("lignes")))
    par_lundi = {s.lundi: s for s in semaines}
    calendrier = []
    for i, lundi in enumerate(debuts):
        s = par_lundi.get(lundi)
        fin = (debuts[i + 1] - datetime.timedelta(days=1)
               if i + 1 < len(debuts)
               else lundi + datetime.timedelta(days=duree - 1))
        if freq == Exploitant.FrequencePublication.MENSUEL:
            libelle = (str(MOIS_FR[lundi.month - 1]) + " " + str(lundi.year))
        elif freq == Exploitant.FrequencePublication.QUINZAINE:
            libelle = gettext("Quinzaine (sem. n°{num})").format(
                num=lundi.isocalendar()[1])
        else:
            libelle = gettext("Sem. n°{num}").format(
                num=lundi.isocalendar()[1])
        calendrier.append({
            "lundi": lundi,
            "fin": fin,
            "libelle": libelle,
            "semaine": s,
            "nb_lignes": s.nb_lignes if s else 0,
            "passe": fin < aujourd_hui,
            # Code couleur : bleu passé, vert période CONTENANT le
            # jour courant (quinzaine ou mois entiers), orange à venir.
            "etat": ("passe" if fin < aujourd_hui
                     else "courante" if lundi <= aujourd_hui <= fin
                     else "avenir"),
        })
    return calendrier, precedent, suivant


def _groupes_publication(groupes, ordre):
    """Sections de saisie d'une publication (saisonnière ou vitrine) :
    une par catégorie du CATALOGUE ACTIF, avec ses médias héros et
    deux listes de produits — ceux retenus dans la publication
    (quantité/prix saisis ou repris) et ceux encore disponibles à
    l'import sélectif (➕, préchargés du prix de référence, de
    l'unité, du descriptif et du média du catalogue)."""
    paires = []
    for cat in ordre:
        rows = groupes[cat]
        nb_choisis = sum(1 for r in rows if r.get("choisi"))
        paires.append({
            "categorie": cat,
            "nom": cat.nom if cat else gettext("Sans catégorie"),
            "emoji": next((r["produit"].emoji for r in rows
                           if r["produit"].emoji), ""),
            "medias": list(cat.medias) if cat else [],
            "rows": rows,
            "nb_choisis": nb_choisis,
            "nb_dispo": len(rows) - nb_choisis,
        })
    return paires


def _edition_recolte(exploitant, semaine, lundi_defaut):
    """Données de la zone d'édition d'une publication saisonnière :
    lignes par catégorie, valeurs préremplies depuis la publication
    précédente (marquées « reprise »), prix de RÉFÉRENCE du catalogue
    en secours. Sert au dashboard (édition en ligne sous la ligne de
    publication) et à la page de saisie."""
    reference = semaine.lundi if semaine else lundi_defaut
    source = (SemaineRecolte.objects
              .filter(exploitant=exploitant, lundi__lt=reference)
              .order_by("-lundi").first())
    valeurs = {}
    if semaine:
        for l in semaine.lignes.select_related("produit"):
            valeurs[l.produit_id] = (l.quantite_estimee, l.prix_unitaire,
                                     False)
    if source and source.pk != (semaine.pk if semaine else None):
        for l in source.lignes.select_related("produit"):
            if l.produit_id not in valeurs:
                valeurs[l.produit_id] = (l.quantite_estimee,
                                         l.prix_unitaire, True)
    # Produits du CATALOGUE ACTIF uniquement : les publications
    # partent du catalogue ✅ de l'espace (produits et catégories,
    # prix de référence, unités, descriptifs et médias préchargés).
    catalogue = _catalogue_actif(exploitant)
    produits = (exploitant.produits.filter(actif=True, catalogue=catalogue)
                .select_related("categorie", "origine_standard")
                .order_by("categorie__position", "categorie__nom",
                          "position", "id", "nom"))
    groupes, ordre = {}, []
    for p in produits:
        cat = p.categorie
        if cat not in groupes:
            groupes[cat] = []
            ordre.append(cat)
        v = valeurs.get(p.pk)
        prix_affiche = (v[1] if v and v[1] is not None else None) or p.prix
        groupes[cat].append({
            "produit": p,
            "qty": v[0] if v else None,
            "price": prix_affiche,
            "reprise": bool(v and v[2]),
            "choisi": v is not None,
            "step": "0.01" if p.unite_vente == "KG" else "1",
        })
    return _groupes_publication(groupes, ordre), source


@login_required
@exploitant_requis
@proprietaire_requis
def frequence_publication(request):
    """Fréquence des publications saisonnières (sélecteur de la
    ligne de publication du dashboard) : hebdomadaire, quinzaine ou
    mensuelle — gérant et support uniquement."""
    if request.method == "POST":
        freq = request.POST.get("frequence", "").strip()
        if freq in Exploitant.FrequencePublication.values:
            exploitant = exploitant_actif(request)
            exploitant.frequence_publication = freq
            if freq == Exploitant.FrequencePublication.QUINZAINE:
                exploitant.quinzaine_paire = bool(
                    request.POST.get("quinzaine_paire"))
            exploitant.save(update_fields=["frequence_publication",
                                           "quinzaine_paire"])
            messages.success(request, gettext("Fréquence de publication mise à jour."))
        else:
            messages.error(request, gettext("Fréquence inconnue."))
    # Revenir à la rubrique 🗓️ de la ligne de publication, pas en
    # haut de page.
    return redirect(reverse("portal:dashboard") + "#recoltes")


@login_required
@exploitant_requis
def dashboard(request):
    """Page centrale de l'espace pro : ventes en tête, puis la
    ligne chronologique des publications saisonnières (fréquence
    variable, édition en ligne de la période choisie) et la rubrique
    boutique / produits fixes ; aperçu de la vitrine en direct. Le
    catalogue d'articles se gère depuis sa page dédiée (gérant et
    support), plus aucune édition de produits ici."""
    exploitant = exploitant_actif(request)
    if espace_actif(request) is None and exploitant is not None:
        # Accès direct au dashboard depuis le mode Localien : on
        # repasse en mode espace pro pour la cohérence des menus.
        request.session["mppl_espace_actif"] = exploitant.pk
    produits = (exploitant.produits.filter(actif=True)
                .select_related("categorie", "origine_standard")
                .order_by("categorie__position", "categorie__nom",
                          "position", "nom"))

    # Défilement de la ligne de publication : ?cal=AAAA-MM-JJ est le
    # lundi de la 1re période affichée (flèches ←/→ du calendrier).
    ancre_cal = None
    brut_cal = request.GET.get("cal", "").strip()
    try:
        ancre_cal = (datetime.date.fromisoformat(brut_cal)
                     if brut_cal else None)
    except ValueError:
        ancre_cal = None

    # Période choisie sur la ligne chronologique : ?publication=<pk>
    # ouvre l'édition d'une publication existante ; ?lundi=AAAA-MM-JJ
    # prépare la création d'une nouvelle période.
    publication = None
    lundi_edition = None
    pk = request.GET.get("publication", "").strip()
    if pk.isdigit():
        publication = (SemaineRecolte.objects
                       .filter(exploitant=exploitant, pk=pk).first())
    if publication is None:
        brut = request.GET.get("lundi", "").strip()
        try:
            lundi_edition = (datetime.date.fromisoformat(brut)
                            if brut else None)
        except ValueError:
            lundi_edition = None
        if lundi_edition is not None:
            publication = (SemaineRecolte.objects
                           .filter(exploitant=exploitant,
                                   lundi=lundi_edition).first())
    if publication is not None:
        lundi_edition = publication.lundi
    edition_paires, edition_source = None, None
    if publication is not None or lundi_edition is not None:
        edition_paires, edition_source = _edition_recolte(
            exploitant, publication,
            lundi_edition or timezone.localdate())

    carte_active, nb_cartes = None, 0
    if exploitant.a_carte_boutique:
        cartes = exploitant.cartes.annotate(nb_lignes=Count("lignes"))
        nb_cartes = cartes.count()
        carte_active = next(
            (c for c in cartes if c.statut == Carte.Statut.ACTIVE), None)

    # Check-list d'accueil (espaces neufs) : elle disparaît dès que
    # les trois fondamentaux sont en place. Un compteur d'étapes
    # reste à faire guide le gérant ; rien ne s'affiche une fois
    # l'espace rodé, le dashboard reprend toute la place.
    onboarding = []
    if (exploitant.user_id == request.user.id
            or request.user.is_superuser):
        # La fiche d'abord (REVUE V4.8) : SIRET, logo et description
        # conditionnent la crédibilité de la vitrine (badge SIRET
        # vérifié côté client) et sont cités en premier dans le
        # message d'inscription. Réservée au propriétaire : un membre
        # ne peut pas éditer la fiche de l'espace.
        onboarding.append(("fiche", bool(
            exploitant.siret.strip() and exploitant.description.strip()
            and exploitant.logo)))
        onboarding.append(("catalogue", len(produits) > 0))
    onboarding.extend([
        ("publication", SemaineRecolte.objects.filter(
            exploitant=exploitant, publiee=True).exists()),
        ("livraison", exploitant.points_livraison.exists()),
    ])
    onboarding_reste = sum(1 for _, fait in onboarding if not fait)

    # Rappel de rythme : la derniere publication publiee prend de l'age
    # par rapport a la frequence reglee (hebdomadaire, quinzaine,
    # mensuelle) -> bandeau discret sur le dashboard.
    retard_publication = None
    seuils_frequence = {"HEBDO": 7, "QUINZAINE": 14, "MENSUEL": 31}
    seuil = seuils_frequence.get(
        getattr(exploitant, "frequence_publication", "") or "", 0)
    if seuil:
        derniere = (SemaineRecolte.objects.filter(
            exploitant=exploitant, publiee=True)
            .order_by("-lundi").first())
        if derniere is not None:
            ecart = (timezone.localdate() - derniere.lundi).days
            if ecart > seuil:
                retard_publication = ecart

    return render(request, "portal/pro/dashboard.html", {
        "exploitant": exploitant,
        "nb_produits": len(produits),
        "meteo": meteo_synthese(exploitant),
        "calendrier": _calendrier_recoltes(exploitant, ancre_cal)[0],
        "cal_prec": _calendrier_recoltes(exploitant, ancre_cal)[1],
        "cal_suiv": _calendrier_recoltes(exploitant, ancre_cal)[2],
        "publication_choisie": publication,
        "lundi_edition": lundi_edition,
        "edition_paires": edition_paires,
        "edition_source": edition_source,
        "edition_lundi_defaut": (publication.lundi if publication
                                 else lundi_edition),
        "carte_active": carte_active,
        "nb_cartes": nb_cartes,
        "points": exploitant.points_livraison.all(),
        "creneaux": exploitant.creneaux.select_related("point_livraison"),
        "phrases_livraison": _phrases_livraison(exploitant),
        "commandes_attente": exploitant.commandes
                             .filter(statut=Commande.Statut.NOUVELLE)
                             .order_by("-creee_le")[:10],
        "paniers_en_cours": exploitant.paniers
                            .exclude(statut=Panier.Statut.RECU).count(),
        "onboarding": onboarding,
        "onboarding_reste": onboarding_reste,
        "retard_publication": retard_publication,
    })

def _catalogue_actif(exploitant):
    """Catalogue ACTIF de l'espace pro — un seul à la fois : celui
    proposé à l'édition rapide et qui alimente les publications
    (récoltes, cartes, boutiques). Créé au besoin (espace antérieur
    à la migration 0012 ou espace neuf), auquel tout l'existant est
    rattaché."""
    catalogue = (Catalogue.objects
                 .filter(exploitant=exploitant, actif=True, archive=False)
                 .first())
    if catalogue is None:
        catalogue = (Catalogue.objects
                     .filter(exploitant=exploitant, archive=False)
                     .order_by("position", "id").first())
    if catalogue is None:
        catalogue = Catalogue.objects.create(
            exploitant=exploitant, nom="Catalogue principal",
            actif=True, position=1)
        Categorie.objects.filter(exploitant=exploitant).update(
            catalogue=catalogue)
        Produit.objects.filter(exploitant=exploitant).update(
            catalogue=catalogue)
    return catalogue


@login_required
@exploitant_requis
@proprietaire_requis
def product_list(request):
    """Page « Catalogues » (bandeau pro → Gestion → Catalogue) :
    le CATALOGUE ACTIF de l'espace pro — un seul à la fois — édité
    en place (libellés, unités, prix, descriptifs, médias, ordre),
    avec le sélecteur des autres catalogues (activation, renommage,
    archivage réversible) et l'ajout de produits ou de catégories
    en tête de page. Réservée au gérant de l'espace (ou support) :
    les comptes rattachés travaillent dans les pages publications."""
    exploitant = exploitant_actif(request)
    catalogue_actif = _catalogue_actif(exploitant)
    # Onglet affiché : ?cat=<pk> (n'importe quel catalogue non
    # archivé de l'espace, éditable même inactif) — défaut : actif.
    catalogue = catalogue_actif
    brut = request.GET.get("cat", "")
    if brut.isdigit():
        choix = (Catalogue.objects.filter(
            pk=int(brut), exploitant=exploitant,
            archive=False).first())
        if choix is not None:
            catalogue = choix
    produits = (exploitant.produits.filter(actif=True,
                                           catalogue=catalogue)
                .select_related("categorie", "origine_standard")
                .order_by("categorie__position", "categorie__nom",
                          "position", "nom"))
    groupes, ordre = {}, []
    for p in produits:
        cat = p.categorie
        if cat not in groupes:
            groupes[cat] = []
            ordre.append(cat)
        groupes[cat].append(p)
    paires = [(cat, groupes[cat]) for cat in ordre]
    return render(request, "portal/pro/produits.html", {
        "exploitant": exploitant,
        "catalogue": catalogue,
        "catalogue_actif": catalogue_actif,
        "catalogues": list(Catalogue.objects.filter(
            exploitant=exploitant, archive=False)
            .order_by("position", "id")),
        "catalogues_archives": list(Catalogue.objects.filter(
            exploitant=exploitant, archive=True)
            .order_by("position", "id")),
        "paires": paires,
        "categories": list(Categorie.objects.filter(
            exploitant=exploitant, catalogue=catalogue)
            .order_by("position", "nom")),
        "unite_choices": Produit.Unite.choices,
        "sans_present": any(cat is None for cat, _ in paires),
    })


@login_required
@exploitant_requis
@proprietaire_requis
def produit_modifier(request, pk):
    produit = get_object_or_404(Produit, pk=pk,
                                exploitant=exploitant_actif(request))
    if request.method == "POST":
        form = ProduitForm(request.POST, request.FILES, instance=produit,
                           exploitant=exploitant_actif(request))
        if form.is_valid():
            produit = form.save(commit=False)
            _enregistrer_image_externe(produit,
                                        request.POST.get("image_externe", ""))
            produit.save()
            messages.success(request, gettext("Produit mis à jour."))
            return redirect("portal:product_list")
    else:
        form = ProduitForm(instance=produit,
                           exploitant=exploitant_actif(request))
    return render(request, "portal/pro/product_form.html",
                  {"form": form, "titre": gettext("Modifier le produit")})


@login_required
@exploitant_requis
@proprietaire_requis
def produit_edition_rapide(request):
    """Page Catalogue : libellé, unité, prix, descriptif et médias
    modifiés en place, ET ergonomie complète — ajout de produit, ajout
    de catégorie, reclassement des produits (▲▼, glisser-déposer,
    changement de catégorie) et des catégories, gestion des
    catalogues (activation, renommage, archivage) — sans quitter
    la page. Tout porte sur le catalogue ACTIF de l'espace."""
    exploitant = exploitant_actif(request)
    actif = _catalogue_actif(exploitant)
    # Catalogue de travail : celui de l'onglet édité (champ caché
    # « catalogue_courant », validé et non archivé) — défaut : actif.
    catalogue = actif
    brut = request.POST.get("catalogue_courant", "")
    if brut.isdigit():
        choix = Catalogue.objects.filter(
            pk=int(brut), exploitant=exploitant, archive=False).first()
        if choix is not None:
            catalogue = choix

    def _produits_de_la_categorie(categorie):
        qs = exploitant.produits.filter(actif=True, catalogue=catalogue)
        if categorie:
            qs = qs.filter(categorie=categorie)
        else:
            qs = qs.filter(categorie__isnull=True)
        return list(qs.order_by("position", "nom"))

    def _unite_publiee(pk):
        """Unité saisie pour ce produit : code de la liste par défaut
        ou libellé « Autre » personnalisé (16 caractères max)."""
        u = request.POST.get(f"unite_{pk}", "").strip()
        if u == "__autre__":
            u = request.POST.get(f"unite_autre_{pk}", "").strip()
        return u

    def _unite_valide(u):
        return u in Produit.Unite.values or bool(u and len(u) <= 16)

    # Page de retour après l'action : la page « Produits » dédiée
    # (retour=produits) ou le dashboard (défaut).
    retour_produits = request.POST.get("retour", "") == "produits"

    def _destination(cible_pk=None):
        """Page de retour : la page Catalogues sur l'ONGLET du
        catalogue visé (l'onglet édité par défaut), le dashboard
        quand l'action vient d'une autre page."""
        if not retour_produits:
            return "portal:dashboard"
        if cible_pk is None:
            cible_pk = catalogue.pk
        return reverse("portal:product_list") + "?cat=" + str(cible_pk)

    destination = _destination()

    def _voisin(liste, produit, sens):
        """Produit à échanger avec `produit` dans l'ordre affiché."""
        index = next((i for i, p in enumerate(liste) if p.pk == produit.pk),
                     None)
        if index is None:
            return None
        voisin = index - 1 if sens == "haut" else index + 1
        if 0 <= voisin < len(liste):
            return liste[voisin]
        return None

    if request.method == "POST":
        # Actions de gestion : renommer/supprimer une catégorie,
        # retirer un ou plusieurs produits du catalogue. Le pk est
        # porté par la valeur du bouton (« action:pk »).
        action = request.POST.get("action", "")
        nature_action, _, cible_pk = action.partition(":")

        def _cible_categorie():
            try:
                pk = int(cible_pk)
            except ValueError:
                return None
            return Categorie.objects.filter(
                pk=pk, exploitant=exploitant,
                catalogue=catalogue).first()

        def _cible_catalogue():
            try:
                pk = int(cible_pk)
            except ValueError:
                return None
            return Catalogue.objects.filter(pk=pk,
                                            exploitant=exploitant).first()

        if nature_action == "catalogue_creer":
            nom = request.POST.get("nouveau_catalogue", "").strip()
            if not nom:
                messages.error(request, gettext("Nom de catalogue vide."))
                return redirect(destination)
            if Catalogue.objects.filter(exploitant=exploitant,
                                        nom__iexact=nom).exists():
                messages.error(request, gettext('Un catalogue nommé « {0} » existe déjà : choisissez un autre nom.').format(nom))
                return redirect(destination)
            position = (Catalogue.objects.filter(exploitant=exploitant)
                        .aggregate(m=Max("position"))["m"] or 0)
            catalogue_nouveau = Catalogue.objects.create(
                exploitant=exploitant, nom=nom[:120],
                position=position + 1)
            messages.success(request, gettext("Catalogue « {0} » créé (inactif) : vous l'éditez ; ⚡ pour en faire le catalogue des publications.").format(catalogue_nouveau.nom))
            return redirect(_destination(catalogue_nouveau.pk))
        if nature_action == "catalogue_renommer":
            cible = _cible_catalogue()
            if cible is None:
                messages.error(request, gettext("Catalogue introuvable."))
                return redirect(destination)
            nom = (request.POST.get(f"nom_catalogue_{cible.pk}", "")
                   or "").strip()
            if nom:
                cible.nom = nom[:120]
                cible.save()
                messages.success(request, gettext('Catalogue renommé « {0} ».').format(cible.nom))
            else:
                messages.error(request, gettext("Nom de catalogue vide."))
            return redirect(_destination(cible.pk))
        if nature_action == "catalogue_dupliquer":
            cible = _cible_catalogue()
            if cible is None:
                messages.error(request, gettext("Catalogue introuvable."))
                return redirect(destination)
            nom = request.POST.get("nom_duplicata", "").strip()
            if not nom:
                messages.error(request, gettext("Indiquez un nom pour le "
                               "duplicata (champ prévu à côté du "
                               "bouton)."))
                return redirect(_destination(cible.pk))
            if Catalogue.objects.filter(exploitant=exploitant,
                                        nom__iexact=nom).exists():
                messages.error(request, gettext('Un catalogue nommé « {0} » existe déjà : choisissez un autre nom.').format(nom))
                return redirect(_destination(cible.pk))
            position = (Catalogue.objects.filter(exploitant=exploitant)
                        .aggregate(m=Max("position"))["m"] or 0)
            # Copie ATOMIQUE : catalogue, catégories et produits dans
            # une seule transaction — en cas d'imprévu (contrainte,
            # erreur SQL), rien n'est laissé à moitié copié.
            with transaction.atomic():
                copie = Catalogue.objects.create(
                    exploitant=exploitant, nom=nom[:120],
                    position=position + 1)
                correspondances = {}
                for cat in cible.categories.order_by("position", "id"):
                    correspondances[cat.pk] = Categorie.objects.create(
                        exploitant=exploitant, nom=cat.nom,
                        position=cat.position, catalogue=copie,
                        attributs=cat.attributs)
                nb = 0
                for p in cible.produits.order_by("position", "id"):
                    produit = Produit.objects.create(
                        exploitant=exploitant, nom=p.nom,
                        unite_vente=p.unite_vente, prix=p.prix,
                        description=p.description,
                        emoji=p.emoji,
                        perso=p.perso, origine_standard=p.origine_standard,
                        position=p.position, actif=p.actif,
                        categorie=correspondances.get(p.categorie_id),
                        catalogue=copie)
                    # image_externe est une PROPRIÉTÉ du modèle Produit
                    # (média externe rangé dans les attributs), pas un
                    # champ : passage par le helper dédié après create().
                    _enregistrer_image_externe(produit, p.image_externe)
                    produit.save()
                    nb += 1
            messages.success(request, gettext("Catalogue « {0} » dupliqué en « {1} » ({2} produit(s), catégories et médias compris) — il est inactif : ⚡ pour l'activer.").format(cible.nom, copie.nom, nb))
            return redirect(_destination(copie.pk))
        if nature_action == "catalogue_activer":
            cible = _cible_catalogue()
            if cible is None:
                messages.error(request, gettext("Catalogue introuvable."))
                return redirect(destination)
            (Catalogue.objects.filter(exploitant=exploitant)
             .update(actif=False))
            cible.actif = True
            cible.archive = False
            cible.save()
            messages.success(request, gettext('Catalogue actif : « {0} » — il alimente maintenant vos publications.').format(cible.nom))
            return redirect(_destination(cible.pk))
        if nature_action == "catalogue_archiver":
            cible = _cible_catalogue()
            if cible is None:
                messages.error(request, gettext("Catalogue introuvable."))
                return redirect(destination)
            if (Catalogue.objects
                    .filter(exploitant=exploitant, archive=False)
                    .count() <= 1):
                messages.error(request, gettext("Impossible d'archiver votre "
                               "seul catalogue : créez-en un autre (ou "
                               "dupliquez celui-ci) d'abord, puis "
                               "archivez celui-ci."))
                return redirect(_destination(cible.pk))
            cible.archive = True
            cible.actif = False
            cible.save()
            suivant = (Catalogue.objects
                      .filter(exploitant=exploitant, archive=False)
                      .order_by("position", "id").first())
            if suivant is not None:
                suivant.actif = True
                suivant.save()
            messages.info(request, gettext("Catalogue « {0} » archivé (réactivable à tout moment, rien n'est supprimé).").format(cible.nom))
            return redirect(_destination(
                suivant.pk if suivant is not None else None))
        if nature_action == "catalogue_supprimer":
            cible = _cible_catalogue()
            if cible is None:
                messages.error(request, gettext("Catalogue introuvable."))
                return redirect(destination)
            if cible.actif and not cible.archive:
                messages.error(request, gettext("Activez un autre catalogue "
                               "avant de supprimer celui-ci."))
                return redirect(_destination(cible.pk))
            nom = cible.nom
            nb = 0
            conserves = 0
            with transaction.atomic():
                for p in cible.produits.all():
                    nb += 1
                    if p.lignes_commande.exists() or p.lignes_panier.exists():
                        # Produit cité dans l'historique des commandes /
                        # paniers livrés : détaché et conservé hors
                        # catalogue (il ne paraît plus nulle part),
                        # l'historique reste intact.
                        p.categorie = None
                        p.catalogue = None
                        p.actif = False
                        p.save()
                        conserves += 1
                cible.delete()
            message = (gettext('Catalogue « {0} » supprimé définitivement ({1} produit(s), catégories comprises).').format(nom, nb))
            if conserves:
                message += (gettext(" {0} produit(s) déjà commandés conservé(s) hors catalogue pour l'historique.").format(conserves))
            messages.info(request, message)
            if not retour_produits:
                return redirect("portal:dashboard")
            return redirect(reverse("portal:product_list"))
        if nature_action == "categorie_medias":
            cat = _cible_categorie()
            if cat is None:
                messages.error(request, gettext("Catégorie introuvable."))
                return redirect(destination)
            medias = [u.strip() for u in
                      request.POST.getlist(f"medias_cat_{cat.pk}")
                      if u.strip()]
            attributs = dict(cat.attributs or {})
            if medias:
                attributs["medias"] = medias
            else:
                attributs.pop("medias", None)
            cat.attributs = attributs
            cat.save()
            messages.success(request, gettext('Médias de « {0} » enregistrés.').format(cat.nom))
            return redirect(destination)

        if nature_action == "categorie_renommer":
            cat = _cible_categorie()
            if cat is None:
                messages.error(request, gettext("Catégorie introuvable."))
                return redirect(destination)
            nom = request.POST.get(f"nom_cat_{cat.pk}", "").strip()
            if nom:
                cat.nom = nom[:80]
                cat.save()
                messages.success(request, gettext('Catégorie renommée « {0} ».').format(cat.nom))
            else:
                messages.error(request, gettext("Nom de catégorie vide."))
            return redirect(destination)
        if nature_action == "categorie_supprimer":
            cat = _cible_categorie()
            if cat is None:
                messages.error(request, gettext("Catégorie introuvable."))
                return redirect(destination)
            nb = cat.produits.count()
            Produit.objects.filter(categorie=cat).update(categorie=None,
                                                         position=0)
            cat.delete()
            message = gettext('Catégorie « {0} » supprimée').format(cat.nom)
            if nb:
                message += (gettext(' — {0} produit(s) désormais sans catégorie (reclassez-les dans la colonne Catégorie).').format(nb))
            messages.info(request, message + ".")
            return redirect(destination)
        if nature_action == "categorie_ajouter":
            nom = request.POST.get("nouvelle_categorie_seule",
                                   "").strip()
            if not nom:
                messages.error(request, gettext("Nom de catégorie vide."))
                return redirect(destination)
            categorie = (Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue,
                nom__iexact=nom).first())
            if categorie:
                messages.info(request, gettext('La catégorie « {0} » existe déjà.').format(categorie.nom))
                return redirect(destination)
            position = (Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue)
                .aggregate(m=Max("position"))["m"] or 0)
            categorie = Categorie.objects.create(
                exploitant=exploitant, nom=nom[:80], position=position + 1,
                catalogue=catalogue)
            messages.success(request, gettext('Catégorie « {0} » créée.').format(categorie.nom))
            return redirect(destination)
        if nature_action == "produit_retirer":
            try:
                pk = int(cible_pk)
            except ValueError:
                pk = None
            produit = (Produit.objects.filter(pk=pk,
                                              exploitant=exploitant).first()
                       if pk else None)
            if produit is None:
                messages.error(request, gettext("Produit introuvable."))
            else:
                produit.actif = False
                produit.save()
                messages.info(request, gettext("« {0} » retiré du catalogue (l'historique des commandes passées est conservé).").format(produit.nom))
            return redirect(destination)
        if nature_action == "produits_retirer":
            pks = request.POST.getlist("supprimer")
            concernes = Produit.objects.filter(pk__in=pks,
                                               exploitant=exploitant)
            nb = concernes.update(actif=False)
            if nb:
                messages.info(request, gettext("{0} produit(s) retiré(s) du catalogue (l'historique des commandes est conservé).").format(nb))
            else:
                messages.error(request, gettext("Cochez d'abord les produits à "
                               "retirer."))
            return redirect(destination)

        # ▲▼ : déplacement d'un produit ou d'une catégorie
        mouvement = request.POST.get("mouvement", "")
        if mouvement:
            try:
                nature, pk, sens = mouvement.split(":")
                pk = int(pk)
            except ValueError:
                messages.error(request, gettext("Requête de reclassement invalide."))
                return redirect(destination)
            if nature == "categorie":
                cat = get_object_or_404(Categorie, pk=pk,
                                        exploitant=exploitant)
                voisines = list(Categorie.objects.filter(
                    exploitant=exploitant,
                    catalogue=catalogue).order_by("position", "nom"))
                autre = _voisin(voisines, cat, sens)
                if autre:
                    cat.position, autre.position = autre.position, cat.position
                    autre.save()
                    cat.save()
                    messages.success(request, gettext("Catégorie déplacée."))
            else:
                produit = get_object_or_404(Produit, pk=pk,
                                           exploitant=exploitant)
                voisin = _voisin(_produits_de_la_categorie(produit.categorie),
                                 produit, sens)
                if voisin:
                    (produit.position,
                     voisin.position) = voisin.position, produit.position
                    voisin.save()
                    produit.save()
                    messages.success(
                        request, gettext('« {0} » déplacé.').format(produit.nom))
            return redirect(destination)

        # Changement de catégorie d'un produit
        cible = request.POST.get("appliquer_categorie", "")
        if cible:
            produit = get_object_or_404(Produit, pk=cible,
                                        exploitant=exploitant)
            cat_pk = request.POST.get(f"categorie_cible_{produit.pk}", "")
            if not cat_pk:
                produit.categorie = None
                produit.position = 0
                produit.save()
                messages.info(request, gettext('« {0} » placé hors catégorie.').format(produit.nom))
            else:
                cat = get_object_or_404(Categorie, pk=cat_pk,
                                        exploitant=exploitant,
                                        catalogue=catalogue)
                produit.categorie = cat
                dernier = _produits_de_la_categorie(cat)
                produit.position = (max((p.position for p in dernier),
                                        default=0) + 1)
                produit.save()
                messages.success(request, gettext('« {0} » déplacé dans « {1} ».').format(produit.nom, cat.nom))
            return redirect(destination)

        # ➕ Ajout d'un produit (avec catégorie nouvelle ou existante)
        if request.POST.get("action") == "produit_ajouter":
            nom = request.POST.get("nouveau_nom", "").strip()
            unite = request.POST.get("nouveau_unite", "").strip()
            if unite == "__autre__":
                unite = request.POST.get("nouveau_unite_autre",
                                         "").strip()
            cat_pk = request.POST.get("nouvelle_categorie", "").strip()
            nouvelle_cat = request.POST.get("nom_nouvelle_categorie",
                                           "").strip()
            brut_prix = request.POST.get("nouveau_prix", "").strip()
            erreurs = []
            prix = None
            if not nom:
                erreurs.append(gettext("Nom du produit requis."))
            if not _unite_valide(unite):
                erreurs.append(gettext("Unité inconnue."))
            if brut_prix:
                try:
                    prix = Decimal(brut_prix)
                except InvalidOperation:
                    erreurs.append(gettext("Prix invalide."))
            categorie = None
            if nouvelle_cat:
                categorie = (Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue,
                    nom__iexact=nouvelle_cat).first())
                if not categorie:
                    position = (Categorie.objects.filter(
                        exploitant=exploitant, catalogue=catalogue)
                        .aggregate(m=Max("position"))["m"] or 0)
                    categorie = Categorie.objects.create(
                        exploitant=exploitant, nom=nouvelle_cat[:80],
                        position=position + 1, catalogue=catalogue)
            elif cat_pk:
                categorie = get_object_or_404(Categorie, pk=cat_pk,
                                              exploitant=exploitant,
                                              catalogue=catalogue)
            if erreurs:
                messages.error(request, " ".join(erreurs))
            else:
                position = (max(
                    (p.position
                     for p in _produits_de_la_categorie(categorie)),
                    default=0) + 1)
                nouveau_emoji = (request.POST.get("nouveau_emoji", "")
                                  or "").strip()[:8]
                produit = Produit.objects.create(
                    exploitant=exploitant, nom=nom[:150],
                    categorie=categorie, catalogue=catalogue,
                    unite_vente=unite, prix=prix, position=position,
                    perso=True,
                    emoji=(nouveau_emoji
                           or emoji_pour_nom(nom[:150])))
                messages.success(request, gettext('Produit « {0} » ajouté.').format(produit.nom))
            return redirect(destination)

        # Sauvegarde unifiée 💾 : les CATÉGORIES (libellés, médias)
        # suivent le même bouton que les produits.
        if request.POST.get("enregistrer", ""):
            nb_cats = 0
            for cat in Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue):
                nom = (request.POST.get(f"nom_cat_{cat.pk}", "") or "").strip()
                medias = [u.strip() for u in
                          request.POST.getlist(f"medias_cat_{cat.pk}")
                          if u.strip()]
                anciens = (cat.attributs or {}).get("medias", [])
                modifie = False
                if nom and nom != cat.nom:
                    cat.nom = nom[:80]
                    modifie = True
                if medias != anciens:
                    attributs = dict(cat.attributs or {})
                    if medias:
                        attributs["medias"] = medias
                    else:
                        attributs.pop("medias", None)
                    cat.attributs = attributs
                    modifie = True
                if modifie:
                    cat.save()
                    nb_cats += 1
            if nb_cats:
                messages.success(request, gettext('{0} catégorie(s) mise(s) à jour (libellés, médias).').format(nb_cats))

        # 🖱 Glisser-déposer : ordre complet sérialisé par la page
        # (« cat_pk:p1,p2,… | sans:p3 ») : catégories ET produits
        # replacés d'un coup, en même temps que les modifications.
        brut_ordre = request.POST.get("ordre", "")
        if brut_ordre and request.POST.get("enregistrer", ""):
            cats = {c.pk: c for c in Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue)}
            for index, bloc_ordre in enumerate(brut_ordre.split("|")):
                cle, _, liste_pk = bloc_ordre.partition(":")
                try:
                    categorie = None if cle == "sans" else cats[int(cle)]
                except (KeyError, ValueError):
                    continue
                try:
                    pks = [int(x) for x in liste_pk.split(",") if x]
                except ValueError:
                    continue
                for rang, pk in enumerate(pks, start=1):
                    Produit.objects.filter(pk=pk,
                                           exploitant=exploitant).update(
                        categorie=categorie, position=rang)
                if categorie is not None:
                    Categorie.objects.filter(pk=categorie.pk).update(
                        position=index + 1)
            messages.success(request, gettext("Ordre du catalogue enregistré."))

        # Enregistrement en masse : libellé, unité, prix, média
        erreurs, modifies = [], 0
        for produit in exploitant.produits.filter(actif=True,
                                                  catalogue=catalogue):
            if f"nom_{produit.pk}" not in request.POST:
                continue
            nom = request.POST.get(f"nom_{produit.pk}", "").strip()
            unite = _unite_publiee(produit.pk)
            brut_prix = request.POST.get(f"prix_{produit.pk}", "").strip()
            brut_desc = request.POST.get(f"desc_{produit.pk}", None)
            desc_cible = (produit.description if brut_desc is None
                          else brut_desc.strip())
            brut_emoji = request.POST.get(f"emoji_{produit.pk}", None)
            emoji_cible = (produit.emoji if brut_emoji is None
                           else brut_emoji.strip()[:8])
            if not nom:
                erreurs.append(gettext('« {0} » : nom vide, non modifié.').format(produit.nom))
                continue
            if not _unite_valide(unite):
                erreurs.append(gettext('« {0} » : unité inconnue, non modifié.').format(nom))
                continue
            prix_cible = None
            if brut_prix:
                try:
                    prix_cible = Decimal(brut_prix)
                except InvalidOperation:
                    erreurs.append(gettext('« {0} » : prix invalide, non modifié.').format(nom))
                    continue
            media_cible = produit.image_externe
            if f"media_{produit.pk}" in request.POST:
                media_cible = (request.POST.get(f"media_{produit.pk}",
                                                "") or "").strip()
            if (nom != produit.nom or unite != produit.unite_vente
                    or prix_cible != produit.prix
                    or desc_cible != produit.description
                    or emoji_cible != produit.emoji
                    or media_cible != produit.image_externe):
                produit.nom = nom[:150]
                produit.unite_vente = unite
                produit.prix = prix_cible
                produit.description = desc_cible
                produit.emoji = emoji_cible
                _enregistrer_image_externe(produit, media_cible)
                produit.save()
                modifies += 1
        if erreurs:
            messages.error(request, " ".join(erreurs))
        if modifies:
            messages.success(request, gettext('{0} produit(s) mis à jour.').format(modifies))
        elif not erreurs:
            messages.info(request, gettext("Aucune modification à enregistrer."))
    return redirect(destination)


@login_required
@exploitant_requis
@proprietaire_requis
def catalogue_organiser(request):
    """Réorganisation graphique DEPUIS la saisie d'une publication :
    GLISSER-DÉPOSER une ligne la déplace dans sa rubrique ou vers une
    autre rubrique (créée à la volée si son nom est inconnu). La
    structure modifiée est celle du CATALOGUE ACTIF — la publication
    en hérite : un seul endroit structure, tout le reste affiche.

    POST : op="ordonner" avec pks = liste ordonnée des
    produits déplacés et rubrique_pk (rubrique cible, "" = sans
    rubrique) ou rubrique_nom (création à la volée) ; ou les boutons
    historiques op="monter|descendre|rubrique:<produit.pk>" ;
    « suivant » est le retour (chemin interne). L'appel JavaScript
    utilise fetch : pas de rechargement, les saisies en cours
    (quantités, prix) ne sont pas perdues."""
    if request.method != "POST":
        return redirect("portal:dashboard")
    exploitant = exploitant_actif(request)
    catalogue = _catalogue_actif(exploitant)
    suivant = request.POST.get("suivant") or ""
    if not suivant.startswith("/") or suivant.startswith("//"):
        suivant = reverse("portal:dashboard")
    op = request.POST.get("op", "")
    action, _, pk = op.partition(":")

    if action == "ordonner":
        # Glisser-déposer : la page renvoie les lignes retenues de
        # la rubrique cible DANS LEUR ORDRE AFFICHÉ ; elles prennent
        # les positions 1..n, les autres produits de la rubrique
        # suivent derrière (leur ordre relatif est conservé).
        cible = None
        nom = (request.POST.get("rubrique_nom") or "").strip()
        if nom:
            cible = (Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue,
                nom__iexact=nom).first())
            if cible is None:
                derniere = (Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue)
                    .aggregate(m=Max("position"))["m"] or 0)
                cible = Categorie.objects.create(
                    exploitant=exploitant, catalogue=catalogue,
                    nom=nom[:80], position=derniere + 1)
        elif "rubrique_pk" in request.POST:
            brut = request.POST.get("rubrique_pk") or ""
            if brut.isdigit():
                cible = (Categorie.objects.filter(
                    pk=brut, exploitant=exploitant,
                    catalogue=catalogue).first())
        pks = []
        for morceau in (request.POST.get("pks") or "").split(","):
            morceau = morceau.strip()
            if morceau.isdigit() and int(morceau) not in pks:
                pks.append(int(morceau))
        par_pk = {p.pk: p for p in Produit.objects.filter(
            pk__in=pks, exploitant=exploitant, catalogue=catalogue,
            actif=True)}
        deplaces = [par_pk[x] for x in pks if x in par_pk]
        if not deplaces:
            messages.error(request, gettext("Articles introuvables : "
                                    "rafraîchissez la page."))
        else:
            deplaces_ids = {p.pk for p in deplaces}
            autres = (Produit.objects.filter(
                exploitant=exploitant, catalogue=catalogue, actif=True,
                categorie=cible).exclude(pk__in=deplaces_ids)
                .order_by("position", "id"))
            with transaction.atomic():
                for i, prod in enumerate(deplaces, 1):
                    prod.categorie = cible
                    prod.position = i
                    prod.save(update_fields=["categorie", "position"])
                for j, prod in enumerate(autres, len(deplaces) + 1):
                    if prod.position != j:
                        prod.position = j
                        prod.save(update_fields=["position"])
            rubetiquette = (cible.nom if cible
                            else gettext("sans rubrique"))
            messages.success(
                request, gettext('{0} article(s) classé(s) dans « {1} » (catalogue mis à jour, affichage suivi partout).').format(str(len(deplaces)), rubetiquette))
        return redirect(suivant)

    if action == "cats_ordonner":
        # Glisser-déposer d'un TITRE de rubrique : la page renvoie
        # les rubriques de la liste principale dans leur ordre
        # affiché ; celles absentes (la publication n'en affiche
        # aucune retenue, ou la liste est partielle) passent après,
        # dans leur ordre relatif actuel.
        id_cats = []
        for morceau in (request.POST.get("pks") or "").split(","):
            morceau = morceau.strip()
            if morceau.isdigit() and int(morceau) not in id_cats:
                id_cats.append(int(morceau))
        vues = list(Categorie.objects.filter(
            pk__in=id_cats, exploitant=exploitant, catalogue=catalogue))
        par_pk = {c.pk: c for c in vues}
        classees = [par_pk[x] for x in id_cats if x in par_pk]
        autres = (Categorie.objects.filter(
            exploitant=exploitant, catalogue=catalogue)
            .exclude(pk__in={c.pk for c in classees})
            .order_by("position", "id"))
        if not classees:
            messages.error(request, gettext("Rubriques introuvables : "
                                    "rafraîchissez la page."))
        else:
            with transaction.atomic():
                for i, cat_ in enumerate(classees, 1):
                    if cat_.position != i:
                        cat_.position = i
                        cat_.save(update_fields=["position"])
                for j, cat_ in enumerate(autres, len(classees) + 1):
                    if cat_.position != j:
                        cat_.position = j
                        cat_.save(update_fields=["position"])
            messages.success(
                request, gettext("Rubriques réordonnées : l'ordre est suivi "
                "partout (catalogue, publications, vitrine)."))
        return redirect(suivant)

    if action == "cat_renommer":
        # ✏️ renommage en place ; répercuté au catalogue actif et
        # donc à toutes les publications et à la vitrine.
        cat_ = (Categorie.objects.filter(
            pk=(pk if pk.isdigit() else None), exploitant=exploitant,
            catalogue=catalogue).first())
        nom = (request.POST.get("nom") or "").strip()
        if cat_ is None:
            return JsonResponse({"statut": "erreur",
                                 "erreur": gettext("Rubrique introuvable : "
                                           "rafraîchissez la page.")})
        if not nom:
            return JsonResponse({"statut": "erreur",
                                 "erreur": gettext("Nom vide : renommage annulé.")})
        if Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue,
                nom__iexact=nom).exclude(pk=cat_.pk).exists():
            return JsonResponse({"statut": "erreur",
                                 "erreur": gettext('Une rubrique « {0} » existe déjà dans ce catalogue.').format(nom)})
        cat_.nom = nom[:80]
        cat_.save(update_fields=["nom"])
        return JsonResponse({"statut": "ok", "nom": cat_.nom})

    if action == "produit_creer":
        # ➕ du bloc « ✨ Nouveau » : création immédiate dans le
        # catalogue actif (fetch). La ligne retournée est insérée
        # dans la page sans rechargement ; ses quantité/prix seront
        # enregistrées par le 💾 habituel, comme tout le reste.
        np_nom = (request.POST.get("np_nom", "") or "").strip()
        if not np_nom:
            return JsonResponse({"statut": "erreur",
                                 "erreur": gettext("Nom vide : article non créé.")})
        np_unite = (request.POST.get("np_unite", "") or "").strip()
        if np_unite == "__perso":
            np_unite = (request.POST.get("np_unite_nom", "")
                        or "").strip()
        if not (np_unite in Produit.Unite.values
                or (np_unite and len(np_unite) <= 16)):
            return JsonResponse({"statut": "erreur",
                                 "erreur": gettext("Unité inconnue : choisissez "
                                           "dans la liste ou saisissez un "
                                           "libellé personnalisé.")})
        np_prix = None
        np_brut = (request.POST.get("np_prix", "") or "").strip().replace(",", ".")
        if np_brut:
            try:
                np_prix = Decimal(np_brut)
            except InvalidOperation:
                return JsonResponse({"statut": "erreur",
                                     "erreur": gettext("Prix invalide.")})
        np_qty = None
        np_qty_brut = (request.POST.get("np_qty", "")
                       or "").strip().replace(",", ".")
        if np_qty_brut:
            try:
                np_qty = Decimal(np_qty_brut)
            except InvalidOperation:
                return JsonResponse({"statut": "erreur",
                                     "erreur": gettext("Quantité invalide.")})
        np_cat = None
        brut_cat = (request.POST.get("np_cat_pk", "") or "").strip()
        if brut_cat.isdigit():
            np_cat = (Categorie.objects.filter(
                pk=brut_cat, exploitant=exploitant,
                catalogue=catalogue).first())
        np_cat_nom = (request.POST.get("np_cat_nom", "") or "").strip()
        if np_cat is None and np_cat_nom:
            np_cat = (Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue,
                nom__iexact=np_cat_nom).first())
            if np_cat is None:
                position_cat = (Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue)
                    .aggregate(m=Max("position"))["m"] or 0)
                np_cat = Categorie.objects.create(
                    exploitant=exploitant, nom=np_cat_nom[:80],
                    position=position_cat + 1, catalogue=catalogue)
        np_emoji = (request.POST.get("np_emoji", "") or "").strip()
        position_p = ((Produit.objects.filter(
            exploitant=exploitant, catalogue=catalogue, actif=True,
            categorie=np_cat).aggregate(
            m=Max("position"))["m"] or 0) + 1)
        produit = Produit.objects.create(
            exploitant=exploitant, nom=np_nom[:150], categorie=np_cat,
            catalogue=catalogue, unite_vente=np_unite, prix=np_prix,
            position=position_p, perso=True,
            emoji=(np_emoji or emoji_pour_nom(np_nom[:150])))
        produit = (Produit.objects
                   .select_related("categorie", "origine_standard")
                   .get(pk=produit.pk))
        row = {
            "produit": produit, "qty": np_qty, "price": np_prix,
            "reprise": False, "choisi": True,
            "step": ("0.01" if produit.unite_vente == "KG" else "1"),
        }
        ligne_html = render_to_string(
            "portal/pro/_saisie_ligne.html",
            {"row": row, "est_proprietaire": True,
             "user": request.user}, request)
        return JsonResponse({
            "statut": "ok",
            "produit": produit.pk,
            "row": ligne_html,
            "categorie": ({"pk": np_cat.pk, "nom": np_cat.nom}
                          if np_cat else {"pk": None, "nom": gettext("Sans catégorie")}),
            "emoji_categorie": (np_cat.produits.filter(actif=True)
                                .exclude(emoji="").values_list(
                                    "emoji", flat=True).first()
                                if np_cat else ""),
        })

    produit = (Produit.objects
               .filter(pk=pk, exploitant=exploitant, catalogue=catalogue,
                       actif=True).first())
    if produit is None:
        messages.error(request, gettext("Article introuvable : rafraîchissez "
                                "la page."))
        return redirect(suivant)

    def ordre(cat):
        return list(Produit.objects.filter(
            exploitant=exploitant, catalogue=catalogue, actif=True,
            categorie=cat).order_by("position", "id"))

    if action in ("monter", "descendre"):
        lignes = ordre(produit.categorie)
        # Positions séquencées au premier déplacement (catalogues
        # historiques où tout est à 0) : l'ordre affiché fait loi.
        if len({p.position for p in lignes}) != len(lignes):
            for i, p in enumerate(lignes):
                if p.position != i + 1:
                    p.position = i + 1
                    p.save(update_fields=["position"])
            lignes = ordre(produit.categorie)
        i = lignes.index(produit)
        j = i - 1 if action == "monter" else i + 1
        if 0 <= j < len(lignes):
            autre = lignes[j]
            produit.position, autre.position = autre.position, produit.position
            if produit.position == autre.position:
                # égalité résiduelle : décaler de part et d'autre
                produit.position = min(i, j) + 1
                autre.position = min(i, j) + 2
            Produit.objects.filter(pk=produit.pk).update(
                position=produit.position)
            Produit.objects.filter(pk=autre.pk).update(
                position=autre.position)
    elif action == "rubrique":
        cible = None
        nom = (request.POST.get("rubrique_nom") or "").strip()
        if nom:
            cible = (Categorie.objects.filter(
                exploitant=exploitant, catalogue=catalogue,
                nom__iexact=nom).first())
            if cible is None:
                derniere = (Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue)
                    .aggregate(m=Max("position"))["m"] or 0)
                cible = Categorie.objects.create(
                    exploitant=exploitant, catalogue=catalogue,
                    nom=nom[:80], position=derniere + 1)
        elif request.POST.get("rubrique_pk"):
            cible = (Categorie.objects.filter(
                pk=request.POST.get("rubrique_pk"), exploitant=exploitant,
                catalogue=catalogue).first())
        if cible is None:
            messages.error(request, gettext("Rubrique inconnue : indiquez une "
                                    "rubrique existante ou un nouveau "
                                    "nom."))
        elif cible.pk == produit.categorie_id:
            messages.info(request, gettext('« {0} » est déjà dans la rubrique « {1} ».').format(produit.nom, cible.nom))
        else:
            dernier = (ordre(cible)[-1].position if ordre(cible) else 0)
            produit.categorie = cible
            produit.position = dernier + 1
            produit.save(update_fields=["categorie", "position"])
            messages.success(
                request, gettext('« {0} » déplacé vers la rubrique « {1} ».').format(produit.nom, cible.nom))
    return redirect(suivant)


@login_required
@exploitant_requis
def harvest_list(request):
    """Toutes les récoltes de l'exploitant (fréquence libre : hebdo,
    moins souvent… c'est lui qui choisit). Publication / dépublication
    en un clic (impact immédiat sur la vitrine), suppression possible."""
    exploitant = exploitant_actif(request)
    today = timezone.localdate()
    lundi_courant = today - datetime.timedelta(days=today.weekday())

    if request.method == "POST":
        semaine = get_object_or_404(SemaineRecolte,
                                    pk=request.POST.get("pk"),
                                    exploitant=exploitant)
        action = request.POST.get("action")
        if action == "publier":
            semaine.publiee = True
            semaine.save()
            messages.success(request, gettext('Récolte du {0} publiée : visible sur la vitrine.').format(semaine.lundi.strftime('%d/%m/%Y')))
        elif action == "depublier":
            semaine.publiee = False
            semaine.save()
            messages.info(request, gettext('Récolte du {0} masquée de la vitrine.').format(semaine.lundi.strftime('%d/%m/%Y')))
        elif action == "supprimer":
            lundi_sup = semaine.lundi
            semaine.delete()
            messages.info(request, gettext('Récolte du {0} supprimée.').format(lundi_sup.strftime('%d/%m/%Y')))
        elif action == "dupliquer":
            # 📑 Duplication (récurrences, cartes de fête annuelles) :
            # copie sur la prochaine période LIBRE après le lundi
            # d'origine, en BROUILLON relu avant publication, lignes
            # reprises telles quelles (produits, quantités, prix).
            cible = semaine.lundi + datetime.timedelta(days=7)
            while SemaineRecolte.objects.filter(
                    exploitant=exploitant, lundi=cible).exists():
                cible = cible + datetime.timedelta(days=7)
            with transaction.atomic():
                copie = SemaineRecolte.objects.create(
                    exploitant=exploitant, lundi=cible,
                    note=semaine.note, publiee=False)
                for l in semaine.lignes.all():
                    LigneRecolte.objects.create(
                        recolte=copie, produit=l.produit,
                        quantite_estimee=l.quantite_estimee,
                        prix_unitaire=l.prix_unitaire)
            messages.success(
                request, gettext("📑 Brouillon créé pour le {0} à partir de la publication du {1} : relisez-le puis publiez quand c'est prêt.").format(cible.strftime('%d/%m/%Y'), semaine.lundi.strftime('%d/%m/%Y')))
            return redirect("portal:harvest_manage", copie.pk)
        return redirect("portal:harvest_list")

    semaines = list(SemaineRecolte.objects
                    .filter(exploitant=exploitant)
                    .annotate(nb_lignes=Count("lignes"))
                    .order_by("-lundi"))
    courante, a_venir, passees = None, [], []
    for s in semaines:
        if s.lundi == lundi_courant:
            courante = s
        elif s.lundi > lundi_courant:
            a_venir.append(s)
        else:
            passees.append(s)
    return render(request, "portal/pro/harvest_list.html", {
        "exploitant": exploitant,
        "courante": courante,
        "a_venir": a_venir,
        "passees": passees,
        "lundi_courant": lundi_courant,
    })


@login_required
@exploitant_requis
def harvest_manage(request, semaine_id=None, nouvelle=False):
    """Saisie d'une récolte (ESTIMATIONS) : quantité estimée + prix, produits
    regroupés par catégorie.

    Ergonomie : les valeurs sont pré-remplies depuis la semaine précédente
    (ou la semaine source choisie) ; les lignes reprises sont signalées.
    Le PRIX DE RÉFÉRENCE du catalogue préremplit les prix manquants.
    La date (lundi) est modifiable : déplacer la récolte change la semaine
    affichée sur la vitrine (refus propre si déjà existante).
    """
    exploitant = exploitant_actif(request)
    today = timezone.localdate()
    lundi = today - datetime.timedelta(days=today.weekday())
    semaine = None
    if semaine_id:
        semaine = get_object_or_404(SemaineRecolte, pk=semaine_id,
                                   exploitant=exploitant)

    lundi_defaut = lundi
    if nouvelle and not semaine:
        derniere = (SemaineRecolte.objects.filter(exploitant=exploitant)
                   .order_by("-lundi").first())
        if derniere:
            lundi_defaut = derniere.lundi + datetime.timedelta(days=7)

    if request.method == "POST":
        try:
            lundi_saisi = datetime.date.fromisoformat(
                request.POST.get("lundi") or lundi.isoformat())
        except ValueError:
            lundi_saisi = lundi
        if semaine is not None and lundi_saisi != semaine.lundi:
            autre = (SemaineRecolte.objects
                     .filter(exploitant=exploitant, lundi=lundi_saisi)
                     .exclude(pk=semaine.pk).first())
            if autre:
                messages.error(
                    request, gettext('Une récolte existe déjà pour la semaine du {0} : elle a été ouverte à la place.').format(lundi_saisi.strftime('%d/%m/%Y')))
                return redirect("portal:harvest_manage", autre.pk)
            semaine.lundi = lundi_saisi
            semaine.save()
        if semaine is None:
            semaine, _cree = SemaineRecolte.objects.get_or_create(
                exploitant=exploitant,
                lundi=lundi_saisi,
                defaults={"note": request.POST.get("note", "")})
        semaine.note = request.POST.get("note", "")
        semaine.publiee = bool(request.POST.get("publiee"))
        semaine.save()
        catalogue = _catalogue_actif(exploitant)
        # ✨ Création EN DIRECT (sans quitter la publication) : le
        # produit est créé dans le catalogue ACTIF et rejoint la
        # publication en cours — même geste que « Mes catalogues »,
        # sans aller-retour. La rubrique saisie est rattachée si
        # elle existe (ou créée sinon) ; prix et quantité restent
        # facultatifs, comme pour tout produit de la publication.
        produits_directs = set()
        np_nom = (request.POST.get("np_nom", "") or "").strip()
        if np_nom:
            erreurs_np = []
            np_unite = (request.POST.get("np_unite", "") or "").strip()
            if not _unite_valide(np_unite):
                erreurs_np.append(gettext("Unité inconnue : choisissez dans la "
                                  "liste."))
            np_emoji = (request.POST.get("np_emoji", "") or "").strip()
            np_prix = None
            np_brut = (request.POST.get("np_prix", "")
                       or "").strip().replace(",", ".")
            if np_brut:
                try:
                    np_prix = Decimal(np_brut)
                except InvalidOperation:
                    erreurs_np.append(gettext("Prix invalide."))
            np_cat = None
            np_cat_nom = (request.POST.get("np_cat_nom", "") or "").strip()
            if np_cat_nom:
                np_cat = (Categorie.objects.filter(
                    exploitant=exploitant, catalogue=catalogue,
                    nom__iexact=np_cat_nom).first())
                if np_cat is None:
                    position_cat = (Categorie.objects.filter(
                        exploitant=exploitant, catalogue=catalogue)
                        .aggregate(m=Max("position"))["m"] or 0)
                    np_cat = Categorie.objects.create(
                        exploitant=exploitant, nom=np_cat_nom[:80],
                        position=position_cat + 1, catalogue=catalogue)
            if erreurs_np:
                messages.error(request, " ".join(erreurs_np))
            else:
                position_p = (max(
                    (p.position
                     for p in _produits_de_la_categorie(np_cat)),
                    default=0) + 1)
                produit_direct = Produit.objects.create(
                    exploitant=exploitant, nom=np_nom[:150],
                    categorie=np_cat, catalogue=catalogue,
                    unite_vente=np_unite, prix=np_prix,
                    position=position_p, perso=True,
                    emoji=(np_emoji or emoji_pour_nom(np_nom[:150])))
                produits_directs.add(produit_direct.pk)
                np_qty = None
                np_qty_brut = (request.POST.get("np_qty", "")
                               or "").strip().replace(",", ".")
                if np_qty_brut:
                    try:
                        np_qty = Decimal(np_qty_brut)
                    except InvalidOperation:
                        np_qty = None
                if np_qty is not None or np_prix is not None:
                    LigneRecolte.objects.update_or_create(
                        recolte=semaine, produit=produit_direct,
                        defaults={"quantite_estimee": np_qty,
                                  "prix_unitaire": np_prix})
                    detail = (gettext(" et à la publication (relu dans la "
                              "liste de sa rubrique)"))
                else:
                    detail = (gettext(' ; il vous attend ci-dessous parmi les produits disponibles à la rubrique « {0} »)').format(( np_cat.nom if np_cat else gettext('Sans catégorie') )))
                messages.success(
                    request, gettext('✨ « {0} » ajouté au catalogue actif{1}.').format(produit_direct.nom, detail))
        for produit in exploitant.produits.filter(
                actif=True, catalogue=catalogue):
            qty = request.POST.get(f"qty_{produit.pk}", "").strip()
            prix = request.POST.get(f"price_{produit.pk}", "").strip()
            # Quantite et prix FACULTATIFS (restauration : une carte
            # de plats n'a pas de volume estime) : le produit entre dans
            # la publication des qu'un des deux est saisi, l'autre
            # prend la valeur du catalogue (prix) ou reste libre (qty).
            if not qty and not prix:
                continue
            try:
                qty_d = Decimal(qty) if qty else None
            except InvalidOperation:
                continue
            try:
                prix_d = (Decimal(prix) if prix
                          else (produit.prix if produit.prix is not None
                                else None))
            except InvalidOperation:
                continue
            if qty_d is None and prix_d is None:
                continue
            LigneRecolte.objects.update_or_create(
                recolte=semaine, produit=produit,
                defaults={"quantite_estimee": qty_d,
                          "prix_unitaire": prix_d})
        for ligne in semaine.lignes.all():
            vide = (not request.POST.get(
                        f"qty_{ligne.produit_id}", "").strip()
                    and not request.POST.get(
                        f"price_{ligne.produit_id}", "").strip())
            if (ligne.produit_id not in produits_directs
                    and (f"qty_{ligne.produit_id}" not in request.POST
                         or vide)):
                ligne.delete()
        # 🔍 Le flash dit maintenant combien d'articles sont
        # réellement retenus, et prévient les publications vides :
        # une récolte publiée sans ligne s'affiche « 0 produit » sur
        # le dashboard et la vitrine sans explication.
        nb_lignes = semaine.lignes.count()
        if nb_lignes == 0 and semaine.publiee:
            messages.warning(
                request, gettext("Publication publiée SANS article : elle "
                "apparaît vide sur la vitrine (rubrique « publiée · "
                "0 » du dashboard)."))
        if nb_lignes:
            if nb_lignes > 1:
                message = gettext('Récolte du {0} enregistrée : {1} articles retenus.').format(
                    semaine.lundi.strftime('%d/%m/%Y'), str(nb_lignes))
            else:
                message = gettext('Récolte du {0} enregistrée : {1} article retenu.').format(
                    semaine.lundi.strftime('%d/%m/%Y'), str(nb_lignes))
            messages.success(request, message)
        else:
            messages.success(
                request, gettext('Récolte du {0} enregistrée — AUCUN article retenu (les valeurs « reprise » affichées ne sont pas encore enregistrées).').format(semaine.lundi.strftime('%d/%m/%Y')))
        if request.POST.get("retour") == "dashboard":
            return redirect(reverse("portal:dashboard")
                            + "?publication=" + str(semaine.pk))
        return redirect("portal:harvest_list")

    # ---- Pré-remplissage : semaine source des valeurs reprises ----
    source = None
    if request.method == "GET":
        copier = request.GET.get("copier", "").strip()
        if copier:
            source = (SemaineRecolte.objects
                      .filter(exploitant=exploitant, pk=copier).first())
        if source is None:
            reference = semaine.lundi if semaine else lundi_defaut
            source = (SemaineRecolte.objects
                      .filter(exploitant=exploitant, lundi__lt=reference)
                      .order_by("-lundi").first())
        if source is None:
            source = (SemaineRecolte.objects
                      .filter(exploitant=exploitant)
                      .exclude(pk=semaine.pk if semaine else -1)
                      .order_by("-lundi").first())

    valeurs = {}   # produit_id -> (quantite, prix, reprise)
    if semaine:
        for l in semaine.lignes.all():
            valeurs[l.produit_id] = (l.quantite_estimee, l.prix_unitaire,
                                     False)
    if source and source.pk != (semaine.pk if semaine else None):
        for l in source.lignes.all():
            if l.produit_id not in valeurs:
                valeurs[l.produit_id] = (l.quantite_estimee,
                                         l.prix_unitaire, True)

    # ---- Produits regroupés par catégorie DU CATALOGUE ACTIF : la
    # publication part du catalogue ✅ ; les produits non retenus
    # restent importables (➕) avec prix, unité, descriptif et média
    # préchargés du catalogue. ----
    catalogue = _catalogue_actif(exploitant)
    produits = (exploitant.produits.filter(actif=True, catalogue=catalogue)
                .select_related("categorie", "origine_standard")
                .order_by("categorie__position", "categorie__nom",
                          "position", "id", "nom"))
    groupes, ordre = {}, []
    for p in produits:
        cat = p.categorie
        if cat not in groupes:
            groupes[cat] = []
            ordre.append(cat)
        v = valeurs.get(p.pk)
        # Prix de la ligne de récolte, sinon prix de RÉFÉRENCE du
        # catalogue (saisi à l'import/création) : préremplit la colonne
        # prix, reste éditable à cet endroit.
        prix_affiche = (v[1] if v and v[1] is not None else None) or p.prix
        groupes[cat].append({
            "produit": p,
            "qty": v[0] if v else None,
            "price": prix_affiche,
            "reprise": bool(v and v[2]),
            "choisi": v is not None,
            "step": "0.01" if p.unite_vente == "KG" else "1",
        })
    paires = _groupes_publication(groupes, ordre)

    if semaine:
        lundi_defaut = semaine.lundi
    autres = (SemaineRecolte.objects.filter(exploitant=exploitant)
              .exclude(pk=semaine.pk if semaine else -1)
              .order_by("-lundi"))
    return render(request, "portal/pro/harvest_form.html", {
        "semaine": semaine,
        "source": source if source and not semaine else None,
        "autres": autres,
        "paires": paires,
        "catalogue_actif": catalogue,
        "lundi_defaut": lundi_defaut,
        "est_proprietaire": (exploitant.user_id == request.user.id
                             or request.user.is_superuser),
    })


def _groupes_lignes(lignes):
    """Lignes de commande (ou de panier) triées et regroupées par
    catégorie du produit — même présentation que la vitrine :
    [(nom_categorie, [lignes…]), …]."""
    lignes = sorted(lignes, key=lambda l: (
        (l.produit.categorie.position
         if l.produit.categorie else 9999) or 9999,
        l.produit.categorie.nom if l.produit.categorie else "zz",
        l.produit.nom))
    groupes = []
    for ligne in lignes:
        nom = (ligne.produit.categorie.nom
               if ligne.produit.categorie else gettext("Sans catégorie"))
        if not groupes or groupes[-1][0] != nom:
            groupes.append((nom, []))
        groupes[-1][1].append(ligne)
    return groupes


def _profils_clients(user_ids):
    """Photos et téléphones des clients concernés, SANS lever l'erreur
    « profil client inexistant » (un compte pro qui commande chez un
    confrère n'a pas de ProfilClient : c'est ce qui provoquait les
    erreurs 500 sur les listes commandes/paniers)."""
    profils = {p.user_id: p for p in ProfilClient.objects.filter(
        user_id__in=user_ids)}
    return ({i: profils[i].photo_url for i in profils
             if profils[i].photo_url},
            {i: profils[i].telephone for i in profils
             if profils[i].telephone})


def _badges_par_jour(objets, champ_statut, statuts):
    """Pour l'en-tête de chaque jour (commandes, paniers) : comptage par
    statut, ordonné, avec libellé — [(statut, nombre, libellé), …]."""
    comptes = {}
    for objet in objets:
        statut = getattr(objet, champ_statut)
        par_statut = comptes.setdefault(getattr(objet, "date_livraison"), {})
        par_statut[statut] = par_statut.get(statut, 0) + 1
    libelles = dict(statuts)
    return {jour: [(statut, par[statut], str(libelles[statut]))
                  for statut, _libelle in statuts if statut in par]
            for jour, par in comptes.items()}


def _notifier_sans_echec(request, panier, type_msg):
    """Notification client qui ne peut JAMAIS faire échouer l'action en
    cours (validation, changement de statut, annulation) : tout échec
    devient un simple message informatif — la commande/le panier sont
    déjà créés à ce stade."""
    try:
        return notifier_client(request, panier, type_msg)
    except Exception as err:
        messages.info(request, gettext("ℹ️ Notification client non envoyée ({0}). L'action, elle, est bien enregistrée — rien n'est perdu.").format(str(err)))
        return False


@login_required
@exploitant_requis
def order_list(request, statut=None):
    exploitant = exploitant_actif(request)
    contexte = _contexte_commandes(
        exploitant, statut, request.GET.get("annulation", "").strip())
    # Vue alternative « calendrier » (?vue=calendrier)
    contexte.update(_contexte_calendrier(request, contexte["commandes"]))
    return render(request, "portal/pro/orders.html", contexte)


def _contexte_calendrier(request, commandes):
    """Vue alternative « calendrier » de la semaine (7 cases), côté
    pro comme côté client : construite à partir des commandes triées
    par date de livraison. Retourne {} si la vue demandée n'est pas
    le calendrier — la page retombe alors sur la liste par jour."""
    if request.GET.get("vue", "liste").strip() != "calendrier":
        return {}
    try:
        ref = datetime.date.fromisoformat(
            request.GET.get("sem", "").strip())
    except ValueError:
        ref = timezone.localdate()
    lundi = ref - datetime.timedelta(days=ref.weekday())
    jours_cal = []
    for i in range(7):
        jour = lundi + datetime.timedelta(days=i)
        jours_cal.append({
            "date": jour,
            "commandes": [c for c in commandes
                          if c.date_livraison == jour],
        })
    return {
        "vue": "calendrier",
        "jours_cal": jours_cal,
        "semaine_debut": lundi,
        "semaine_fin": lundi + datetime.timedelta(days=6),
        "sem_prec": (lundi - datetime.timedelta(days=7)).isoformat(),
        "sem_suiv": (lundi + datetime.timedelta(days=7)).isoformat(),
    }


def _contexte_commandes(exploitant, statut=None, annulation=""):
    """Commandes reçues, avec contact client (e-mail, téléphone, canal
    préféré si le client en a exprimé un). Produits rangés par
    catégorie ; pour les commandes validées, les ajustements faits à
    la validation (contenu du panier) sont affichés. Partagé par la
    page « Commandes » et la rubrique de la page Ventes."""
    # Une commande VALIDÉE vit désormais côté « Paniers » : ici ne
    # restent que les commandes à traiter, refusées et annulées.
    commandes = exploitant.commandes.exclude(
        statut=Commande.Statut.VALIDEE).order_by(
        "-date_livraison", "-creee_le")
    if statut:
        commandes = commandes.filter(statut=statut)
    if annulation in (Commande.AnnulationPar.CLIENT,
                      Commande.AnnulationPar.PRODUCTEUR):
        commandes = commandes.filter(annulee_par=annulation)
    canaux = {p.client_id: str(p.get_canal_display())
              for p in PreferenceContact.objects.filter(exploitant=exploitant)}
    commandes = list(commandes.prefetch_related(
        "lignes__produit__categorie", "lignes__produit__origine_standard"))
    # Ajustements de la validation : quantités retenues dans le panier
    paniers_valides = {p.commande_id: p for p in Panier.objects.filter(
        commande_id__in=[c.pk for c in commandes],
        exploitant=exploitant).prefetch_related("lignes")}
    ajustements = {cid: {ligne.produit_id: ligne.quantite
                         for ligne in panier.lignes.all()}
                   for cid, panier in paniers_valides.items()}
    photos, telephones = _profils_clients(
        {c.client_id for c in commandes if c.client_id})
    for c in commandes:
        # Panier suivi de la commande (créé à la validation) : horaire
        # du créneau retenu + itinéraire dès que le panier est livré.
        c.panier_suivi = paniers_valides.get(c.pk)
        c.motif_annul = (c.motif_annulation
                         or (c.panier_suivi.motif_annulation
                             if c.panier_suivi else ""))
        c.canal_pref = canaux.get(c.client_id) if c.client_id else None
        c.photo_client = photos.get(c.client_id, "")
        c.tel_client = telephones.get(c.client_id, "")
        c.groupes_lignes = _groupes_lignes(list(c.lignes.all()))
        c.ajustements = ajustements.get(c.pk)
        if c.statut == Commande.Statut.NOUVELLE:
            c.dispos = _dispos_lignes(c, c.lignes.all())
    return {
        "commandes": commandes, "filtre_statut": statut,
        "filtre_annulation": annulation,
        "points": exploitant.points_livraison.all(),
        "today": timezone.localdate(),
        "jours_badges": _badges_par_jour(commandes, "statut",
                                         Commande.Statut.choices),
    }


def _quantite_ajustee(brut, quantite_commandee, produit):
    """Valide une quantité ajustée : Decimal, positive, entière si l'unité
    se vend à la pièce. Retourne (quantite, erreur_ou_None)."""
    if brut == "":
        qty = quantite_commandee
    else:
        try:
            qty = Decimal(brut)
        except InvalidOperation:
            return None, gettext('« {0} » : quantité invalide.').format(produit.nom)
    if qty <= 0:
        return None, None  # ligne retirée volontairement
    if (produit.unite_vente in UNITES_ENTIERES
            and qty != qty.to_integral_value()):
        return None, (gettext('« {0} » se vend à la pièce : quantité entière requise.').format(produit.nom))
    return qty, None


@login_required
@exploitant_requis
def order_direct_create(request):
    """Saisie directe d'une commande par l'exploitant (issue #2) : au
    téléphone, au marché… La commande est immédiatement validée et le
    panier numéroté créé (contenu ajustable ensuite). Les prix de
    référence du catalogue s'appliquent."""
    exploitant = exploitant_actif(request)
    produits = list(exploitant.produits.filter(actif=True)
                    .select_related("categorie", "origine_standard")
                    .order_by("categorie__position", "nom"))
    points = exploitant.points_livraison.all()
    creneaux = exploitant.creneaux.select_related("point_livraison")

    # Estimations de la récolte publiée la plus récente (mêmes règles
    # que la vitrine) : guide la saisie, l'exploitant reste libre de
    # enregistrer plus (il ajustera à la préparation).
    jour = timezone.localdate()
    lundi_courant = jour - datetime.timedelta(days=jour.weekday())
    semaine = (SemaineRecolte.objects.filter(exploitant=exploitant,
                                             publiee=True,
                                             lundi__lte=lundi_courant)
               .order_by("-lundi").first())
    restes, mode = {}, "catalogue"
    if semaine:
        offres_semaine, mode = _offres_commande(exploitant, semaine)
        restes = {o["produit"].pk: (o["estime"], o["reste"])
                  for o in offres_semaine
                  if (o["estime"] is not None
                      or o["reste"] is not None)}
    # Produits regroupés par catégorie (même présentation que la
    # vitrine et la page de commande client).
    groupes_produits, ordre_cats = {}, []
    for p in produits:
        cat = p.categorie
        if cat not in groupes_produits:
            groupes_produits[cat] = []
            ordre_cats.append(cat)
        groupes_produits[cat].append(p)
    paires = [(cat, groupes_produits[cat]) for cat in ordre_cats]

    if request.method == "POST":
        nom_client = request.POST.get("nom_client", "").strip()
        email_client = request.POST.get("email_client", "").strip()
        telephone_client = request.POST.get("telephone_client", "").strip()
        point = exploitant.points_livraison.filter(
            pk=request.POST.get("point_livraison")).first()
        creneau_id = request.POST.get("creneau", "").strip()
        creneau = (exploitant.creneaux.filter(pk=creneau_id).first()
                   if creneau_id.isdigit() else None)
        try:
            date_livraison = datetime.date.fromisoformat(
                request.POST["date_livraison"])
        except (KeyError, ValueError):
            date_livraison = None
        note = request.POST.get("note", "").strip()

        erreurs = []
        if not nom_client:
            erreurs.append(gettext("Nom du client requis."))
        if not email_client and not telephone_client:
            erreurs.append(gettext("E-mail ou téléphone requis (identité contact)."))
        if (date_livraison is None
                or date_livraison < timezone.localdate()):
            erreurs.append(gettext("Date de livraison invalide "
                           "(aujourd'hui ou plus tard)."))
        # Un point de livraison est obligatoire pour numéroter le panier :
        # soit celui choisi, soit — s'il n'en existe aucun — un message
        # invitant à en créer un d'abord (menu « Livraison »).
        if point is None:
            if points:
                erreurs.append(gettext("Point de livraison requis : "
                               "choisissez un point pour cette commande."))
            else:
                erreurs.append(gettext("Aucun point de livraison : créez-en un "
                               "d'abord dans « Livraison » "
                               "(Points & créneaux)."))

        lignes, total = [], Decimal("0")
        for produit in produits:
            brut = request.POST.get(f"qty_{produit.pk}", "").strip()
            if not brut:
                continue
            try:
                qty = Decimal(brut)
            except InvalidOperation:
                erreurs.append(gettext('« {0} » : quantité invalide.').format(produit.nom))
                continue
            if qty <= 0:
                continue
            if (produit.unite_vente in UNITES_ENTIERES
                    and qty != qty.to_integral_value()):
                erreurs.append(gettext('« {0} » se vend à la pièce : quantité entière requise.').format(produit.nom))
                continue
            if produit.prix is None:
                erreurs.append(gettext('« {0} » : aucun prix de référence dans le catalogue.').format(produit.nom))
                continue
            lignes.append((produit, qty, produit.prix))
            total += qty * produit.prix
        if not lignes:
            erreurs.append(gettext("Aucun produit commandé."))

        if erreurs:
            messages.error(request, " ".join(erreurs))
        else:
            client = None
            if email_client:
                client = User.objects.filter(
                    email__iexact=email_client).first()
            with transaction.atomic():
                commande = Commande.objects.create(
                    exploitant=exploitant, client=client,
                    nom_client=nom_client[:150],
                    email_client=email_client,
                    telephone_client=telephone_client,
                    point_livraison=point,
                    date_livraison=date_livraison,
                    statut=Commande.Statut.VALIDEE,
                    validee_le=timezone.now(),
                    total=total, saisie_exploitant=True, note=note)
                panier = Panier.objects.create(
                    exploitant=exploitant, client=client,
                    nom_client=nom_client[:150],
                    email_client=email_client,
                    telephone_client=telephone_client,
                    numero=Panier.prochain_numero(
                        exploitant, date_livraison,
                        point_livraison=point),
                    date_livraison=date_livraison, creneau=creneau,
                    point_livraison=point, commande=commande,
                    statut=Panier.Statut.PREPARATION,
                    total=total, note=note)
                for produit, qty, prix in lignes:
                    LigneCommande.objects.create(
                        commande=commande, produit=produit,
                        quantite=qty, prix_unitaire=prix)
                    LignePanier.objects.create(
                        panier=panier, produit=produit,
                        quantite=qty, prix_unitaire=prix)
            messages.success(request, gettext('Commande de {0} enregistrée → panier n°{1} créé.').format(nom_client, str(panier.numero)))
            _notifier_sans_echec(request, panier, "CONFIRMATION_COMMANDE")
            return redirect("portal:panier_detail", panier.pk)

    return render(request, "portal/pro/order_direct.html", {
        "produits": produits,
        "paires": paires,
        "restes": restes,
        "mode": mode,
        "semaine": semaine,
        "points": points,
        "creneaux": creneaux,
        "date_defaut": timezone.localdate().isoformat(),
    })


@login_required
@exploitant_requis
def order_validate(request, commande_id):
    """Validation / refus d'une commande.

    L'exploitant peut AJUSTER les quantités au moment de valider (0 ou vide =
    retirer la ligne) et laisser un commentaire visible par le client.
    Le panier numéroté est créé avec le contenu ajusté : point de départ
    du contenu livré (DATA_MODEL v0.3). Le client est notifié.
    """
    exploitant = exploitant_actif(request)
    commande = get_object_or_404(Commande, pk=commande_id, exploitant=exploitant)
    if (request.method == "POST"
            and commande.statut == Commande.Statut.NOUVELLE):
        action = request.POST.get("action")
        if action == "validate":
            # Point de livraison obligatoire pour créer le panier numéroté :
            # par défaut celui de la commande, sinon celui choisi au moment
            # de la validation.
            point = commande.point_livraison
            if point is None:
                point = exploitant.points_livraison.filter(
                    pk=request.POST.get("point_livraison")).first()
            if point is None and exploitant.points_livraison.exists():
                messages.error(
                    request, gettext("Un point de livraison est requis pour "
                    "valider : choisissez-en un puis validez à nouveau."))
                return redirect("portal:order_list")
            if point is None:
                messages.error(
                    request, gettext("Aucun point de livraison : créez-en un "
                    "d'abord dans « Livraison » (Points & créneaux)."))
                return redirect("portal:order_list")
            ajustees, erreurs, total = [], [], Decimal("0")
            for ligne in commande.lignes.select_related("produit"):
                brut = request.POST.get(f"qty_{ligne.pk}", "").strip()
                qty, erreur = _quantite_ajustee(brut, ligne.quantite,
                                                ligne.produit)
                if erreur:
                    erreurs.append(erreur)
                    continue
                if qty is None:
                    continue  # ligne retirée
                ajustees.append((ligne, qty))
                total += qty * ligne.prix_unitaire
            if erreurs:
                messages.error(request, " ".join(erreurs))
                return redirect("portal:order_list")
            if not ajustees:
                messages.error(
                    request, gettext("Impossible de valider : toutes les lignes "
                    "auraient été retirées."))
                return redirect("portal:order_list")
            with transaction.atomic():
                commande.statut = Commande.Statut.VALIDEE
                commande.validee_le = timezone.now()
                commande.point_livraison = point
                commande.save()
                panier = Panier.objects.create(
                    exploitant=exploitant,
                    client=commande.client,
                    nom_client=commande.nom_client,
                    email_client=commande.email_client,
                    telephone_client=commande.telephone_client,
                    numero=Panier.prochain_numero(
                        exploitant, commande.date_livraison,
                        point_livraison=point),
                    date_livraison=commande.date_livraison,
                    point_livraison=point,
                    commande=commande,
                    statut=Panier.Statut.PREPARATION,
                    total=total,
                    note=request.POST.get("note", "").strip())
                for ligne, qty in ajustees:
                    LignePanier.objects.create(
                        panier=panier, produit=ligne.produit,
                        quantite=qty,
                        prix_unitaire=ligne.prix_unitaire)
            messages.success(
                request, gettext('Commande #{0} validée → panier n°{1} créé pour {2}.').format(commande.pk, panier.numero, panier.nom_client))
            _notifier_sans_echec(request, panier, "CONFIRMATION_COMMANDE")
        elif action == "refuse":
            # Motif de refus proposé à l'exploitant (phrase au choix ou
            # motif libre) : visible par le client, il l'incite à
            # recomposer sa commande pour une autre semaine.
            motif = request.POST.get("motif_refus", "").strip()
            libre = request.POST.get("motif_refus_libre", "").strip()
            if motif == "__libre__":
                motif = libre
            if not motif and libre:
                motif = libre
            if not motif:
                messages.error(
                    request, gettext("Indiquez un motif de refus (phrase proposée "
                    "ou motif libre) : il est visible par le client."))
                return redirect("portal:order_list")
            commande.statut = Commande.Statut.REFUSEE
            commande.motif_refus = motif
            commande.save()
            messages.info(request, gettext('Commande #{0} refusée.').format(commande.pk))
    return redirect("portal:order_list")


@login_required
@exploitant_requis
def panier_list(request):
    exploitant = exploitant_actif(request)
    contexte = _contexte_paniers(
        exploitant,
        request.GET.get("statut", "").strip(),
        request.GET.get("point", "").strip())
    # Vue alternative « calendrier » (?vue=calendrier) : même
    # mécanique que la page Commandes — le choix Liste/Calendrier
    # s'applique aux deux rubriques, filtres conservés.
    contexte.update(_contexte_calendrier(request, contexte["paniers"]))
    return render(request, "portal/pro/paniers.html", contexte)


def _contexte_paniers(exploitant, statut="", point_id=""):
    """Liste des paniers, regroupés visuellement par jour de livraison
    (en-tête du jour : comptage par statut, code couleur associé).
    Partagé par la page « Paniers » et la rubrique de la page Ventes."""
    paniers = (exploitant.paniers
               .select_related("client", "point_livraison", "creneau")
               .prefetch_related("lignes__produit__categorie",
                                 "lignes__produit__origine_standard"))
    if statut in Panier.Statut.values:
        paniers = paniers.filter(statut=statut)
    if point_id:
        paniers = paniers.filter(point_livraison_id=point_id)
    paniers = paniers.order_by("-date_livraison", "numero")
    paniers = list(paniers)
    photos, telephones = _profils_clients(
        {p.client_id for p in paniers if p.client_id})
    for panier in paniers:
        panier.photo_client = photos.get(panier.client_id, "")
        panier.tel_client = telephones.get(panier.client_id, "")
        panier.groupes_lignes = _groupes_lignes(list(panier.lignes.all()))
        panier.dispos = _dispos_lignes(panier, panier.lignes.all())
    return {
        "paniers": paniers,
        "filtre_statut": statut,
        "filtre_point": point_id,
        "points": exploitant.points_livraison.all(),
        "today": timezone.localdate(),
        "jours_badges": _badges_par_jour(paniers, "statut",
                                         Panier.Statut.choices),
    }


@login_required
@exploitant_requis
def ventes(request):
    """🧾 Ventes : UNE page, DEUX rubriques — commandes reçues puis
    paniers, avec les mêmes contenus que les deux pages historiques
    (les filtres détaillés restent sur celles-ci)."""
    exploitant = exploitant_actif(request)
    commandes = _contexte_commandes(exploitant)
    paniers = _contexte_paniers(exploitant)
    contexte = {
        "commandes": commandes["commandes"],
        "jours_badges_commandes": commandes["jours_badges"],
        "filtre_statut_commandes": commandes["filtre_statut"],
        "paniers": paniers["paniers"],
        "jours_badges_paniers": paniers["jours_badges"],
        "filtre_statut_paniers": paniers["filtre_statut"],
        "filtre_point_paniers": paniers["filtre_point"],
        "points": paniers["points"],
        "today": commandes["today"],
    }
    # Vue alternative « calendrier » des commandes (?vue=calendrier) :
    # les paniers restent en liste dessous.
    contexte.update(_contexte_calendrier(request, commandes["commandes"]))
    return render(request, "portal/pro/ventes.html", contexte)


@login_required
@exploitant_requis
def panier_export_csv(request):
    """Export CSV (issue #8). Deux modes :
    - detail (défaut) : ligne par ligne, chaque panier avec son client ;
    - production : récapitulatif par produit des paniers LIVRÉS/REÇUS
      (seule source du décompte de production). Filtre date optionnel."""
    exploitant = exploitant_actif(request)
    date_filter = request.GET.get("date", "").strip()
    mode = request.GET.get("mode", "detail")
    paniers = (exploitant.paniers.select_related("client", "point_livraison")
               .prefetch_related("lignes__produit")
               .order_by("date_livraison", "numero"))
    if date_filter:
        try:
            date_filter = datetime.date.fromisoformat(date_filter).isoformat()
        except ValueError:
            date_filter = ""
        else:
            paniers = paniers.filter(date_livraison=date_filter)
    paniers = list(paniers)

    tampon = io.StringIO()
    writer = csv.writer(tampon, delimiter=";")
    if mode == "production":
        writer.writerow([gettext("Produit"), gettext("Unite"), gettext("Quantite livree"),
                         gettext("Total (EUR)"), gettext("Nb paniers")])
        agg = {}
        for panier in paniers:
            if panier.statut not in (Panier.Statut.LIVRE,
                                     Panier.Statut.RECU):
                continue
            for ligne in panier.lignes.all():
                e = agg.setdefault(ligne.produit_id,
                                   {"produit": ligne.produit,
                                    "qte": Decimal("0"),
                                    "total": Decimal("0"),
                                    "paniers": set()})
                e["qte"] += ligne.quantite
                e["total"] += ligne.quantite * ligne.prix_unitaire
                e["paniers"].add(panier.pk)
        for e in sorted(agg.values(), key=lambda x: x["produit"].nom):
            writer.writerow([
                e["produit"].nom, e["produit"].unite_courte,
                str(e["qte"]).replace(".", ","),
                str(e["total"]).replace(".", ","),
                len(e["paniers"])])
    else:
        writer.writerow([gettext("Panier"), gettext("Date"), gettext("Statut"),
                         gettext("Client"), gettext("E-mail"),
                         gettext("Telephone"), gettext("Point de livraison"),
                         gettext("Produit"), gettext("Unite"), gettext("Quantite livree"),
                         gettext("Prix unitaire (EUR)"), gettext("Total ligne (EUR)"),
                         gettext("Total panier (EUR)")])
        for panier in paniers:
            lignes = list(panier.lignes.all())
            if not lignes:
                writer.writerow([gettext('n°{0}').format(panier.numero),
                                 panier.date_livraison.strftime("%d/%m/%Y"),
                                 str(panier.get_statut_display()),
                                 panier.nom_client, panier.email_client,
                                 panier.telephone_client,
                                 panier.point_livraison.nom
                                 if panier.point_livraison else "",
                                 "", "", "", "", "",
                                 str(panier.total).replace(".", ",")])
            for ligne in lignes:
                writer.writerow([
                    gettext('n°{0}').format(panier.numero),
                    panier.date_livraison.strftime("%d/%m/%Y"),
                    str(panier.get_statut_display()),
                    panier.nom_client, panier.email_client,
                    panier.telephone_client,
                    panier.point_livraison.nom
                    if panier.point_livraison else "",
                    ligne.produit.nom,
                    ligne.produit.unite_courte,
                    str(ligne.quantite).replace(".", ","),
                    str(ligne.prix_unitaire).replace(".", ","),
                    str(ligne.total_ligne()).replace(".", ","),
                    str(panier.total).replace(".", ",")])

    nom = "paniers_" + (date_filter or "tous") + "_" + mode + ".csv"
    reponse = HttpResponse("\ufeff" + tampon.getvalue(),
                           content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
    return reponse


@login_required
@exploitant_requis
def panier_detail(request, panier_id):
    """Préparation du panier : ajustement du contenu EFFECTIVEMENT livré,
    comparé côte à côte aux quantités souhaitées par le client, avec
    commentaire visible par le client. Chaque changement de statut notifie
    le client (panier prêt, livraison faite) selon son canal préféré."""
    exploitant = exploitant_actif(request)
    panier = get_object_or_404(Panier, pk=panier_id, exploitant=exploitant)
    verrouille = panier.statut in (Panier.Statut.LIVRE,
                                   Panier.Statut.RECU,
                                   Panier.Statut.ANNULE)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "lignes":
            if verrouille:
                messages.warning(
                    request, gettext("🔒 Panier n°%d livré : le contenu livré est "
                    "verrouillé (lecture seule). Repassez le statut à "
                    "« Prêt » ou « En préparation » pour le modifier."
                    ) % panier.numero)
                return redirect("portal:panier_detail", panier.pk)
            ajustes, erreurs, total = {}, [], Decimal("0")
            for ligne in panier.lignes.select_related("produit"):
                brut = request.POST.get(f"qty_{ligne.pk}", "").strip()
                if brut == "":
                    ajustes[ligne.pk] = ligne.quantite  # vide = conserver
                    continue
                try:
                    qty = Decimal(brut)
                except InvalidOperation:
                    erreurs.append(gettext('« {0} » : quantité invalide.').format(ligne.produit.nom))
                    continue
                if qty <= 0:
                    ajustes[ligne.pk] = None
                    continue
                if (ligne.produit.unite_vente in UNITES_ENTIERES
                        and qty != qty.to_integral_value()):
                    erreurs.append(gettext('« {0} » se vend à la pièce : quantité entière requise.').format(ligne.produit.nom))
                    continue
                ajustes[ligne.pk] = qty
            pid = request.POST.get("produit_ajout", "").strip()
            qadd = request.POST.get("qty_ajout", "").strip()
            ajout = None
            if pid and qadd:
                produit = exploitant.produits.filter(
                    pk=pid, actif=True).first()
                try:
                    qadd = Decimal(qadd)
                except InvalidOperation:
                    produit = None
                if produit and qadd > 0:
                    if (produit.unite_vente in UNITES_ENTIERES
                            and qadd != qadd.to_integral_value()):
                        erreurs.append(gettext('« {0} » se vend à la pièce : quantité entière requise.').format(produit.nom))
                    else:
                        ajout = (produit, qadd)
            if erreurs:
                messages.error(request, " ".join(erreurs))
                return redirect("portal:panier_detail", panier.pk)
            with transaction.atomic():
                for ligne in panier.lignes.select_related("produit"):
                    qty = ajustes.get(ligne.pk, ligne.quantite)
                    if qty is None:
                        ligne.delete()
                        continue
                    ligne.quantite = qty
                    ligne.save()
                    total += qty * ligne.prix_unitaire
                if ajout:
                    produit, qadd = ajout
                    prix = produit.prix or Decimal("0")
                    LignePanier.objects.create(
                        panier=panier, produit=produit,
                        quantite=qadd, prix_unitaire=prix)
                    total += qadd * prix
                panier.total = total
                panier.note = request.POST.get("note", "").strip()
                panier.save()
            messages.success(
                request, gettext('Panier n°{0} mis à jour ({1} €).').format(panier.numero, panier.total))

        elif action == "statut":
            nouveau = request.POST.get("statut", "")
            if nouveau in Panier.Statut.values:
                panier.statut = nouveau
                panier.save()
                messages.success(
                    request, gettext('Panier n°{0} : {1}.').format(panier.numero, str(panier.get_statut_display())))
                if panier.statut == Panier.Statut.PRET:
                    _notifier_sans_echec(request, panier, "PANIER_PRET")
                elif panier.statut in (Panier.Statut.LIVRE,
                                       Panier.Statut.RECU):
                    _notifier_sans_echec(request, panier, "LIVRAISON_FAITE")

        elif action == "annuler":
            if panier.statut != Panier.Statut.PREPARATION:
                messages.error(
                    request, gettext("Seul un panier en préparation peut être "
                    "annulé."))
            else:
                panier.statut = Panier.Statut.ANNULE
                panier.motif_annulation = (request.POST.get(
                    "motif", "").strip() or "Annulé par le producteur.")
                panier.save()
                if panier.commande_id:
                    panier.commande.statut = Commande.Statut.ANNULEE
                    panier.commande.annulee_par = (
                        Commande.AnnulationPar.PRODUCTEUR)
                    panier.commande.save()
                    messages.info(
                        request, gettext('Panier n°{0} annulé : la commande repasse « Annulée » — le client peut la recommander depuis « Mes commandes » (quantités, date et point de livraison repris).').format(panier.numero))
                else:
                    messages.info(
                        request, gettext('Panier n°{0} annulé (commande saisie directement, sans compte client).').format(panier.numero))
                _notifier_sans_echec(request, panier, "PANIER_ANNULE")

        return redirect("portal:panier_detail", panier.pk)

    # Comparatif souhaité (client) / livré, ligne par ligne
    souhaitees = {}
    if panier.commande_id:
        souhaitees = {lc.produit_id: lc.quantite
                     for lc in panier.commande.lignes.all()}
    lignes = list(panier.lignes.select_related(
        "produit__categorie", "produit__origine_standard"))
    lignes.sort(key=lambda l: (
        (l.produit.categorie.position
         if l.produit.categorie else 9999) or 9999,
        l.produit.categorie.nom if l.produit.categorie else "zz",
        l.produit.nom))
    rows = []
    dispos = _dispos_lignes(panier, lignes)
    for ligne in lignes:
        souh = souhaitees.get(ligne.produit_id)
        dispo = dispos.get(ligne.pk)
        rows.append({
            "ligne": ligne,
            "souhaite": souh,
            "ajuste": souh is not None and souh != ligne.quantite,
            "step": "0.01" if ligne.produit.unite_vente == "KG" else "1",
            "dispo": dispo["dispo"] if dispo else None,
            "depasse": bool(dispo and dispo["depasse"]),
        })
    if panier.client_id:
        photos, telephones = _profils_clients([panier.client_id])
    else:
        photos, telephones = {}, {}
    return render(request, "portal/pro/panier_detail.html", {
        "panier": panier,
        "rows": rows,
        "photo_client": photos.get(panier.client_id, ""),
        "tel_client": telephones.get(panier.client_id, ""),
        "verrouille": verrouille,
        "produits": (exploitant.produits.filter(actif=True)
                     .select_related("origine_standard")),
    })


@login_required
@exploitant_requis
def clients_suivi(request):
    """Suivi « Mes clients » : regroupement par identité contact (compte
    client ou nom + e-mail/téléphone), cumul des commandes, paniers et
    chiffre d'affaires, canal de contact préféré."""
    exploitant = exploitant_actif(request)
    q = request.GET.get("q", "").strip().lower()
    registre = {}

    def enregistrer(client_id, nom, email, tel):
        cle = ("u%d" % client_id if client_id
               else "c:%s|%s" % ((nom or "").lower(), (email or "").lower()))
        if cle not in registre:
            registre[cle] = {
                "nom": nom, "email": email or "", "telephone": tel or "",
                "client_id": client_id,
                "nb_commandes": 0, "nb_paniers": 0,
                "total": Decimal("0"), "derniere": None,
                "importe": False,
            }
        return registre[cle]

    for c in exploitant.commandes.all():
        e = enregistrer(c.client_id, c.nom_client, c.email_client,
                        c.telephone_client)
        e["nb_commandes"] += 1
        if not e["derniere"] or c.date_livraison > e["derniere"]:
            e["derniere"] = c.date_livraison
    for p in exploitant.paniers.all():
        e = enregistrer(p.client_id, p.nom_client, p.email_client,
                        p.telephone_client)
        e["nb_paniers"] += 1
        e["total"] += p.total
        if not e["derniere"] or p.date_livraison > e["derniere"]:
            e["derniere"] = p.date_livraison

    # Clients importés en CSV : ils rejoignent le registre même sans
    # commande — fusion par e-mail (ou nom) si une entrée existe déjà.
    for imp in exploitant.clients_importes.all():
        cle = None
        for k, e in registre.items():
            if (imp.email and e["email"]
                    and e["email"].lower() == imp.email.lower()):
                cle = k
                break
            if not imp.email and e["nom"].lower() == (imp.nom or "").lower():
                cle = k
                break
        if cle is None:
            cle = "i:%s|%s" % ((imp.nom or "").lower(),
                              (imp.email or "").lower())
            registre[cle] = {
                "nom": imp.nom, "email": imp.email or "",
                "telephone": imp.telephone or "",
                "client_id": imp.client_id,
                "nb_commandes": 0, "nb_paniers": 0,
                "total": Decimal("0"), "derniere": None,
                "importe": False,
            }
        e = registre[cle]
        e["importe"] = True
        if imp.client_id and not e["client_id"]:
            e["client_id"] = imp.client_id
    canaux = {pc.client_id: pc for pc in
              PreferenceContact.objects.filter(exploitant=exploitant)}
    rows = []
    for e in registre.values():
        pref = canaux.get(e["client_id"]) if e["client_id"] else None
        e["canal"] = str(pref.get_canal_display()) if pref else "E-mail"
        rows.append(e)
    rows.sort(key=lambda e: (-e["total"], e["nom"].lower()))
    if q:
        rows = [e for e in rows
                if q in e["nom"].lower() or q in e["email"].lower()
                or q in e["telephone"].lower()]
    return render(request, "portal/pro/clients.html",
                  {"rows": rows, "q": request.GET.get("q", "")})


@login_required
@exploitant_requis
def _lignes_tableau(fichier):
    """Lignes (listes de cellules) d'un fichier téléversé CSV, XLSX ou
    ODS : les imports du portail acceptent les formats usuels. CSV :
    UTF-8 (BOM accepté) puis latin-1, séparateur ; ou , détecté."""
    nom = (fichier.name or "").lower()
    brut = fichier.read()
    if nom.endswith(".xlsx"):
        import openpyxl
        classeur = openpyxl.load_workbook(
            io.BytesIO(brut), read_only=True, data_only=True)
        return [[("" if cellule is None else str(cellule))
                 for cellule in ligne]
                for feuille in classeur.worksheets
                for ligne in feuille.iter_rows(values_only=True)]
    if nom.endswith(".ods"):
        from odf import teletype
        from odf.opendocument import load
        from odf.table import Table, TableRow, TableCell
        document = load(io.BytesIO(brut))
        lignes = []
        for feuille in document.spreadsheet.getElementsByType(Table):
            for tr in feuille.getElementsByType(TableRow):
                lignes.append([
                    teletype.extractText(tc)
                    for tc in tr.getElementsByType(TableCell)])
        return lignes
    try:
        contenu = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        contenu = brut.decode("latin-1")
    echantillon = contenu[:2048]
    delim = ";" if echantillon.count(";") >= echantillon.count(",") else ","
    return [l for l in csv.reader(io.StringIO(contenu), delimiter=delim)]


def clients_modele_csv(request):
    """Modèle de l'import clients (nom ; e-mail ; téléphone) aux
    formats usuels : CSV (défaut, ; UTF-8 BOM), XLSX (?format=xlsx)
    ou ODS (?format=ods) — une ligne d'en-tête et un exemple."""
    entetes = ["nom", "email", "telephone"]
    exemple = [["Marie Dupont", "marie.dupont@example.fr",
                "06 12 34 56 78"]]
    format_demande = request.GET.get("format", "csv").strip().lower()
    if format_demande == "xlsx":
        import openpyxl
        classeur = openpyxl.Workbook()
        feuille = classeur.active
        feuille.title = "clients"
        feuille.append(entetes)
        for ligne in exemple:
            feuille.append(ligne)
        tampon = io.BytesIO()
        classeur.save(tampon)
        reponse = HttpResponse(tampon.getvalue(), content_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"))
        reponse["Content-Disposition"] = \
            'attachment; filename="clients_modele.xlsx"'
        return reponse
    if format_demande == "ods":
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import Table, TableRow, TableCell
        from odf.text import P
        document = OpenDocumentSpreadsheet()
        feuille = Table(name="clients")
        for ligne in [entetes] + exemple:
            tr = TableRow()
            for cellule in ligne:
                tc = TableCell(valuetype="string")
                tc.addElement(P(text=cellule))
                tr.addElement(tc)
            feuille.addElement(tr)
        document.spreadsheet.addElement(feuille)
        tampon = io.BytesIO()
        document.save(tampon)
        reponse = HttpResponse(tampon.getvalue(), content_type=(
            "application/vnd.oasis.opendocument.spreadsheet"))
        reponse["Content-Disposition"] = \
            'attachment; filename="clients_modele.ods"'
        return reponse
    reponse = HttpResponse(content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = 'attachment; filename="clients_modele.csv"'
    reponse.write("\ufeff")
    writer = csv.writer(reponse, delimiter=";")
    writer.writerow(entetes)
    for ligne in exemple:
        writer.writerow(ligne)
    return reponse


@login_required
@exploitant_requis
def clients_import_csv(request):
    """Import du fichier CSV de clients (nom ; e-mail ; téléphone) :
    chaque ligne rejoint le suivi « Mes clients » même sans commande.
    Rattachement AUTOMATIQUE au compte Localien dont l'e-mail
    correspond (badge « compte ») ; e-mails invalides, lignes sans
    nom ni contact et doublons ignorés — compte-rendu détaillé."""
    exploitant = exploitant_actif(request)
    if request.method != "POST":
        return redirect("portal:clients_suivi")
    fichier = request.FILES.get("fichier")
    if not fichier:
        messages.error(request, gettext("Aucun fichier reçu : choisissez un "
                       "fichier CSV, XLSX ou ODS (le modèle est "
                       "téléchargeable)."))
        return redirect("portal:clients_suivi")
    try:
        lignes = [l for l in _lignes_tableau(fichier)
                  if any((c or "").strip() for c in l)]
    except Exception:
        messages.error(request, gettext("Fichier illisible : formats acceptés "
                       "— CSV, XLSX et ODS (le modèle est "
                       "téléchargeable)."))
        return redirect("portal:clients_suivi")
    if not lignes:
        messages.error(request, gettext("Le fichier est vide."))
        return redirect("portal:clients_suivi")
    # Ligne d'en-tête optionnelle (nom ; email ; téléphone)
    if lignes[0] and lignes[0][0].strip().lower() in ("nom", "client",
                                                      "name"):
        lignes = lignes[1:]
    existants = {}
    for c in exploitant.clients_importes.all():
        existants[(c.email or "").lower() or c.nom.lower()] = True
    crees, rattaches, doublons, ignores, invalides = 0, 0, 0, 0, []
    for num, ligne in enumerate(lignes, 1):
        champs = (list(ligne) + ["", "", ""])[:3]
        nom = champs[0].strip()[:150]
        email = champs[1].strip()[:254]
        tel = champs[2].strip()[:20]
        if not nom or (not email and not tel):
            ignores += 1
            continue
        if email:
            try:
                validate_email(email)
            except ValidationError:
                invalides.append(gettext('ligne {0}').format(num))
                continue
        cle = (email or nom).lower()
        if cle in existants:
            doublons += 1
            continue
        compte = (User.objects.filter(email__iexact=email).first()
                  if email else None)
        if compte is not None and compte.pk == request.user.pk:
            compte = None  # le pro n'est pas son propre client
        ClientImporte.objects.create(
            exploitant=exploitant, nom=nom, email=email,
            telephone=tel, client=compte)
        existants[cle] = True
        crees += 1
        if compte is not None:
            rattaches += 1
    message = (gettext('📥 Import terminé : {0} client(s) ajouté(s), {1} rattaché(s) à un compte Localien, {2} déjà connu(s), {3} ignoré(s).').format(crees, rattaches, doublons, ignores))
    if invalides:
        message += gettext(' E-mails invalides : {0}.').format(', '.join(invalides))
        messages.warning(request, message)
    else:
        messages.success(request, message)
    return redirect("portal:clients_suivi")


def _latlon(brut):
    """Latitude/longitude saisie ou reçue du widget carte : None si vide
    ou invalide (la position reste optionnelle)."""
    try:
        valeur = float((brut or "").strip().replace(",", "."))
        return valeur if -180 <= valeur <= 180 else None
    except (TypeError, ValueError):
        return None


def _sauver_lignes_carte(request, carte):
    """Sauvegarde EN PLACE des lignes d'une carte (édition type
    « Catalogues ») : prix, stocks, sections, descriptifs et noms des
    lignes libres. Appliquée par le 💾 Enregistrer ET par les actions
    de ligne (▲ ▼ ✕) : aucun ajustement n'est perdu en réordonnant ou
    en retirant une ligne. Saisie invalide = valeur précédent gardée."""
    nb = 0
    for ligne in carte.lignes.all():
        modifie = False
        brut_prix = (request.POST.get(f"prix_{ligne.pk}", "")
                     .strip().replace(",", "."))
        brut_stock = (request.POST.get(f"stock_{ligne.pk}", "")
                      .strip().replace(",", "."))
        try:
            prix = Decimal(brut_prix) if brut_prix else None
        except InvalidOperation:
            prix = ligne.prix
        try:
            stock = Decimal(brut_stock) if brut_stock else None
        except InvalidOperation:
            stock = ligne.stock
        if prix != ligne.prix:
            ligne.prix = prix
            modifie = True
        if stock != ligne.stock:
            ligne.stock = stock
            modifie = True
        section = (request.POST.get(f"section_{ligne.pk}", "")
                   or "").strip()
        if section != ligne.section:
            ligne.section = section[:80]
            modifie = True
        desc = (request.POST.get(f"desc_{ligne.pk}", "") or "").strip()
        if desc != ligne.description:
            ligne.description = desc
            modifie = True
        if ligne.produit is None:
            nom_libre = (request.POST.get(f"nom_{ligne.pk}", "")
                         or "").strip()
            if nom_libre and nom_libre != ligne.nom_libre:
                ligne.nom_libre = nom_libre[:150]
                modifie = True
        if modifie:
            ligne.save()
            nb += 1
    return nb


@login_required
@exploitant_requis
def cartes_manage(request):
    """Cartes / boutique stable : traiteurs, foodtrucks et producteurs
    en mode boutique (fromager, apiculteur, conserverie, micro-brasseur)
    composent des cartes versionnées — brouillons, archives
    republiables — dont UNE SEULE est active : la vitrine publique
    l'affiche en plus de l'encart de la semaine. Les lignes reprennent
    les produits du catalogue (de référence ou perso) ou restent
    libres (plat du jour, menu…)."""
    exploitant = exploitant_actif(request)
    if not exploitant.a_carte_boutique:
        messages.info(request, gettext("Les cartes / boutiques concernent les "
                      "traiteurs, restaurants, foodtrucks et producteurs en mode "
                      "boutique (fromager, apiculteur, conserverie, "
                      "micro-brasseur, éleveur)."))
        return redirect("portal:dashboard")

    if request.method == "POST":
        action = request.POST.get("action", "")
        carte = Carte.objects.filter(
            exploitant=exploitant,
            pk=request.POST.get("carte_id") or 0).first()
        nouvelle_carte = None
        carte_apres = carte.pk if carte is not None else 0
        if action == "creer":
            nom = request.POST.get("nom", "").strip()
            if nom:
                nouvelle_carte = Carte.objects.create(
                    exploitant=exploitant, nom=nom)
                carte_apres = nouvelle_carte.pk
                messages.success(request, gettext('Carte « {0} » créée en brouillon : ajoutez vos lignes, puis publiez-la.').format(nom))
            else:
                messages.error(request, gettext("Donnez un nom à la carte."))
        elif action == "dupliquer" and carte is not None:
            # 📑 Copie de la carte en BROUILLON (l'originale reste en
            # place) : toutes ses lignes sont reprises telles quelles,
            # prêtes à être ajustées puis publiées.
            copie = Carte.objects.create(
                exploitant=exploitant,
                nom=(carte.nom + " (copie)")[:120])
            LigneCarte.objects.bulk_create([
                LigneCarte(carte=copie,
                           produit_id=l.produit_id,
                           nom_libre=l.nom_libre,
                           section=l.section,
                           description=l.description,
                           unite_vente=l.unite_vente,
                           prix=l.prix,
                           stock=l.stock,
                           position=l.position)
                for l in carte.lignes.all().order_by("section", "position", "id")
            ])
            messages.success(request, gettext('📑 Carte dupliquée en brouillon (« {0} ») : ajustez-la puis publiez-la.').format(copie.nom))
            return redirect(reverse("portal:cartes_manage")
                             + "?carte=" + str(copie.pk))
        elif carte is None:
            messages.error(request, gettext("Carte introuvable."))
        elif action == "renommer":
            # Le nom d'une carte publiée reste modifiable à tout moment
            # (il apparaît sur la vitrine) — même logique que le
            # renommage des catalogues.
            nom = request.POST.get("nouveau_nom", "").strip()
            if nom:
                carte.nom = nom
                carte.save(update_fields=["nom"])
                messages.success(request, gettext('Carte renommée en « {0} ».').format(nom))
            else:
                messages.error(request, gettext("Le nom de la carte ne peut "
                               "pas être vide."))
        elif action == "enregistrer" or action.startswith("ligne_"):
            # Édition en place : le 💾 ET les actions de ligne (▲ ▼ ✕)
            # appliquent d'abord tous les champs édités de la carte.
            nb_modifs = _sauver_lignes_carte(request, carte)
            morceaux = action.split(":", 1)
            pk_ligne = morceaux[1] if len(morceaux) > 1 else "0"
            ligne = LigneCarte.objects.filter(pk=pk_ligne or 0,
                                              carte=carte).first()
            if morceaux[0] == "enregistrer":
                messages.success(request, gettext('Carte « {0} » enregistrée : {1} ligne(s) modifiée(s) — prix, stocks, sections, descriptifs.').format(carte.nom, str(nb_modifs)))
            elif ligne is None:
                messages.error(request, gettext("Ligne introuvable sur la carte."))
            elif morceaux[0] == "ligne_supprimer":
                nom_ligne = ligne.nom
                ligne.delete()
                messages.info(request, gettext('Ligne « {0} » retirée de la carte (vos autres saisies ont été appliquées).').format(nom_ligne))
            else:
                voisines = list(carte.lignes.order_by("position", "id"))
                i = voisines.index(ligne)
                j = (max(0, i - 1) if morceaux[0] == "ligne_monter"
                     else min(len(voisines) - 1, i + 1))
                voisines[i], voisines[j] = voisines[j], voisines[i]
                for n, l in enumerate(voisines, 1):
                    l.position = n
                    l.save(update_fields=["position"])
        elif action == "activer":
            carte.activer()
            messages.success(request, gettext("Carte « {0} » publiée : elle s'affiche sur votre vitrine (la précédente est archivée).").format(carte.nom))
        elif action == "archiver":
            carte.statut = Carte.Statut.ARCHIVEE
            carte.save(update_fields=["statut", "maj_le"])
            messages.info(request, gettext('Carte « {0} » archivée — republiez-la quand vous voulez.').format(carte.nom))
        elif action == "dupliquer":
            copie = Carte.objects.create(exploitant=exploitant,
                                         nom=carte.nom + " (copie)")
            for ligne in carte.lignes.all():
                ligne.pk = None
                ligne.carte_id = copie.pk
                ligne.save()
            messages.success(request, gettext("Copie créée en brouillon : "
                             "modifiez-la puis publiez-la."))
        elif action == "supprimer":
            nom = carte.nom
            carte.delete()
            messages.info(request, gettext('Carte « {0} » supprimée.').format(nom))
        elif action == "ajouter_ligne":
            produit = Produit.objects.filter(
                exploitant=exploitant,
                pk=request.POST.get("produit_id") or 0).first()
            nom_libre = request.POST.get("nom_libre", "").strip()
            if not produit and not nom_libre:
                messages.error(request, gettext("Choisissez un produit du "
                               "catalogue OU saisissez un nom libre."))
            else:
                brut = request.POST.get("prix", "").strip().replace(",", ".")
                prix = None
                if brut:
                    try:
                        prix = Decimal(brut)
                    except InvalidOperation:
                        prix = None
                brut_stock = (request.POST.get("stock", "")
                              .strip().replace(",", "."))
                stock = None
                if brut_stock:
                    try:
                        stock = Decimal(brut_stock)
                    except InvalidOperation:
                        stock = None
                LigneCarte.objects.create(
                    carte=carte,
                    produit=produit,
                    nom_libre="" if produit else nom_libre,
                    section=request.POST.get("section", "").strip(),
                    description=(request.POST.get("description", "")
                                 .strip()
                                 or (produit.description
                                     if produit else "")),
                    unite_vente=(produit.unite_vente if produit
                                 else Produit.Unite.PIECE),
                    prix=prix,
                    stock=stock,
                    position=(carte.lignes.aggregate(
                        Max("position"))["position__max"] or 0) + 1)
                messages.success(request, gettext('Ligne ajoutée à la carte « {0} ».').format(carte.nom))
        elif action == "importer_categorie":
            # Import sélectif : TOUTE une catégorie du catalogue actif
            # d'un coup — chaque ligne reprend le prix de référence,
            # l'unité, le descriptif et le média du produit catalogue,
            # tout reste éditable ensuite. Les produits déjà présents
            # sur la carte ne sont pas dupliqués.
            catalogue = _catalogue_actif(exploitant)
            cat = (Categorie.objects
                   .filter(exploitant=exploitant, catalogue=catalogue,
                           pk=request.POST.get("categorie_id") or 0)
                   .first())
            if cat is None:
                messages.error(request, gettext("Catégorie introuvable dans le "
                               "catalogue actif."))
            else:
                existants = set(carte.lignes.exclude(produit=None)
                                .values_list("produit_id", flat=True))
                a_ajouter = [p for p in exploitant.produits.filter(
                    actif=True, categorie=cat)
                    if p.pk not in existants]
                position = (carte.lignes.aggregate(
                    Max("position"))["position__max"] or 0)
                for p in a_ajouter:
                    position += 1
                    LigneCarte.objects.create(
                        carte=carte, produit=p, section=cat.nom,
                        description=p.description,
                        unite_vente=p.unite_vente, prix=p.prix,
                        position=position)
                if a_ajouter:
                    messages.success(
                        request, gettext('{0} produit(s) de la catégorie « {1} » importé(s) dans la carte « {2} » : prix, unités et descriptifs repris du catalogue, ajustez-les librement ensuite.').format(len(a_ajouter), cat.nom, carte.nom))
                else:
                    messages.info(request, gettext('Tous les produits de la catégorie « {0} » sont déjà sur la carte.').format(cat.nom))
        elif action == "supprimer_ligne":
            ligne = LigneCarte.objects.filter(
                pk=request.POST.get("ligne_id") or 0, carte=carte).first()
            if ligne:
                ligne.delete()
                messages.info(request, gettext("Ligne retirée de la carte."))
        elif action in ("monter", "descendre"):
            ligne = LigneCarte.objects.filter(
                pk=request.POST.get("ligne_id") or 0, carte=carte).first()
            if ligne:
                voisines = list(carte.lignes.order_by("position", "id"))
                i = voisines.index(ligne)
                j = (max(0, i - 1) if action == "monter"
                     else min(len(voisines) - 1, i + 1))
                voisines[i], voisines[j] = voisines[j], voisines[i]
                for n, l in enumerate(voisines, 1):
                    l.position = n
                    l.save(update_fields=["position"])
        elif action == "maj_stock":
            ligne = LigneCarte.objects.filter(
                pk=request.POST.get("ligne_id") or 0, carte=carte).first()
            if ligne is None:
                messages.error(request, gettext("Ligne introuvable."))
            else:
                brut = (request.POST.get("stock", "")
                        .strip().replace(",", "."))
                if not brut:
                    ligne.stock = None
                    ligne.save(update_fields=["stock"])
                    messages.info(request, gettext('Stock retiré : « {0} » est vendu sans limite.').format(ligne.nom))
                else:
                    try:
                        ligne.stock = Decimal(brut)
                        ligne.save(update_fields=["stock"])
                        messages.success(request, gettext('Stock de « {0} » mis à jour : {1}.').format(ligne.nom, brut))
                    except InvalidOperation:
                        messages.error(request, gettext('Stock invalide : {0}.').format(brut))
        # Après chaque action, revenir sur l'ONGLET de la carte traitée
        # (pas en haut de la page) : la carte courante est conservée.
        if carte_apres:
            return redirect(reverse("portal:cartes_manage")
                            + "?carte=" + str(carte_apres))
        return redirect("portal:cartes_manage")

    ordre = {Carte.Statut.ACTIVE: 0, Carte.Statut.BROUILLON: 1,
             Carte.Statut.ARCHIVEE: 2}
    cartes = sorted(
        exploitant.cartes.prefetch_related("lignes__produit"),
        key=lambda c: (ordre.get(c.statut, 3), -c.pk))
    # Onglets : UNE carte affichée à la fois, choisie par ?carte=
    # (même logique que les onglets de la page Mes catalogues) —
    # par défaut la publiée, sinon le brouillon le plus récent.
    try:
        carte_demandee = int(request.GET.get("carte", "") or 0)
    except (TypeError, ValueError):
        carte_demandee = 0
    carte_courante = next(
        (c for c in cartes if c.pk == carte_demandee), None)
    if carte_courante is None and cartes:
        carte_courante = cartes[0]
    catalogue = _catalogue_actif(exploitant)
    return render(request, "portal/pro/cartes.html", {
        "exploitant": exploitant,
        "cartes": cartes,
        "carte_courante": carte_courante,
        "catalogue_actif": catalogue,
        "produits": (exploitant.produits
                     .filter(actif=True, catalogue=catalogue)
                     .select_related("categorie")
                     .order_by("categorie__position",
                               "categorie__nom", "nom")),
        "categories": [c for c in catalogue.categories.all()
                       if c.produits.filter(actif=True).exists()],
    })


@login_required
@exploitant_requis
def points_manage(request):
    """Points de livraison & créneaux (issue #9) : création, suppression,
    créneaux récurrents (jour, horaires, fréquence, capacité)."""
    exploitant = exploitant_actif(request)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "point_creer":
            nom = request.POST.get("nom", "").strip()
            adresse = request.POST.get("adresse", "").strip()
            ville = request.POST.get("ville", "").strip()
            code_postal = request.POST.get("code_postal", "").strip()
            note = request.POST.get("note", "").strip()
            latitude = _latlon(request.POST.get("latitude"))
            longitude = _latlon(request.POST.get("longitude"))
            type_point = request.POST.get("type_point", "")
            if type_point not in PointLivraison.Type.values:
                type_point = (
                    PointLivraison.Type.BOUTIQUE
                    if exploitant.en_mode_boutique
                    else PointLivraison.Type.LIVRAISON)
            if not nom or not ville:
                messages.error(request, gettext("Nom et ville du point requis."))
            else:
                position_auto = None
                if latitude is None or longitude is None:
                    # Géocodage automatique depuis l'adresse saisie
                    # (filet de sécurité : la carte reste le geste
                    # précis, l'adresse seule suffit ici).
                    position_auto = geocoder_adresse(
                        adresse, ville, code_postal)
                    if position_auto:
                        latitude, longitude = position_auto
                PointLivraison.objects.create(
                    exploitant=exploitant, nom=nom[:150],
                    adresse=adresse[:255], ville=ville[:100],
                    code_postal=code_postal[:10], note=note,
                    latitude=latitude, longitude=longitude,
                    type_point=type_point)
                libelle_type = dict(
                    PointLivraison.Type.choices).get(type_point, "")
                messages.success(request,
                                 gettext('{0} « {1} » créé.{2}').format(str(libelle_type), nom, ( gettext(" Position géocodée automatiquement depuis l'adresse.") if position_auto else '' )))
        elif action == "point_geo":
            # Position du point : géocodée (Nominatim) ou posée sur la
            # carte par le maraîcher — transmise au client au moment de
            # la mise en prêt/livré du panier.
            point = get_object_or_404(PointLivraison,
                                      pk=request.POST.get("pk"),
                                      exploitant=exploitant)
            point.latitude = _latlon(request.POST.get("latitude"))
            point.longitude = _latlon(request.POST.get("longitude"))
            # Déplacement sur la carte : l'adresse déduite du géocodage
            # inverse accompagne la position (éditable dans la fenêtre
            # de confirmation, ou plus tard dans « Modifier le point »).
            adresse = (request.POST.get("adresse", "") or "").strip()
            ville = (request.POST.get("ville", "") or "").strip()
            code_postal = (request.POST.get("code_postal", "") or "").strip()
            if adresse:
                point.adresse = adresse[:255]
            if ville:
                point.ville = ville[:100]
            if code_postal:
                point.code_postal = code_postal[:10]
            point.save()
            messages.success(request,
                             gettext('Position de « {0} » enregistrée.{1}').format(point.nom, ( gettext(' Adresse mise à jour.') if adresse else '' )))
        elif action == "point_modifier":
            # Modifier un point existant (nom, adresse, position) SANS
            # toucher à l'historique : les paniers déjà livrés portent
            # un instantané figé du nom et de la localisation transmis
            # aux clients à l'époque.
            point = get_object_or_404(PointLivraison,
                                      pk=request.POST.get("pk"),
                                      exploitant=exploitant)
            nom = request.POST.get("nom", "").strip()
            if not nom:
                messages.error(request, gettext("Le nom du point est requis."))
            else:
                # Type modifiable après création (règle métier :
                # « emplacement / arrêt foodtruck » réservé aux
                # exploitants foodtruck — déjà filtré dans
                # types_points, donc rejeté ici silencieusement).
                type_point = request.POST.get("type_point", "")
                type_change = ""
                if (type_point and type_point != point.type_point
                        and type_point in [v for v, _ in types_points]):
                    point.type_point = type_point
                    type_change = gettext(" Type mis à jour.")
                point.nom = nom[:150]
                for champ, limite in (("adresse", 255),
                                      ("ville", 100),
                                      ("code_postal", 10)):
                    valeur = (request.POST.get(champ, "") or "").strip()
                    setattr(point, champ, valeur[:limite])
                nouvelle_lat = _latlon(request.POST.get("latitude"))
                nouvelle_lon = _latlon(request.POST.get("longitude"))
                if nouvelle_lat is not None:
                    point.latitude = nouvelle_lat
                if nouvelle_lon is not None:
                    point.longitude = nouvelle_lon
                position_auto = None
                if point.latitude is None or point.longitude is None:
                    # Filet de sécurité : le point n'a jamais été
                    # positionné sur la carte — on géocode l'adresse
                    # (nouvelle ou ancienne) pour qu'il n'apparaisse
                    # plus comme « non localisé ».
                    position_auto = geocoder_adresse(
                        point.adresse, point.ville, point.code_postal)
                    if position_auto:
                        point.latitude, point.longitude = position_auto
                point.save()
                messages.success(request,
                                 gettext('Point « {0} » mis à jour (les paniers déjà livrés conservent les infos transmises aux clients).{1}{2}').format(point.nom, type_change, ( gettext(" Position géocodée automatiquement depuis l'adresse.") if position_auto else '' )))
        elif action == "point_supprimer":
            point = get_object_or_404(PointLivraison,
                                     pk=request.POST.get("pk"),
                                     exploitant=exploitant)
            nb = point.creneaux.count()
            point.delete()
            message = gettext('Point « {0} » supprimé').format(point.nom)
            if nb:
                message += gettext(' (et {0} créneau(x) rattaché(s))').format(nb)
            messages.info(request, message + ".")
        elif action == "creneau_ajouter":
            brut_point = request.POST.get("point", "").strip()
            point = (exploitant.points_livraison
                     .filter(pk=brut_point).first() if brut_point else None)
            try:
                jours_choisis = [int(j) for j in
                                 request.POST.getlist("jours")
                                 if j.strip().isdigit()]
                capacite = int(request.POST.get("capacite") or 10)
                heure_debut = datetime.time.fromisoformat(
                    request.POST.get("heure_debut", ""))
                heure_fin = datetime.time.fromisoformat(
                    request.POST.get("heure_fin", ""))
            except (TypeError, ValueError):
                messages.error(request, gettext("Créneau invalide "
                               "(jours, horaires ou capacité)."))
                return redirect("portal:points_manage")
            # La capacité (nombre de paniers) n'a de sens que pour les
            # points de livraison : sur une boutique ou un marché, le
            # créneau décrit seulement une présence récurrente.
            if point and point.type_point in (
                    PointLivraison.Type.BOUTIQUE,
                    PointLivraison.Type.MARCHE):
                capacite = 0
            frequence = request.POST.get("frequence", "")
            if not jours_choisis:
                messages.error(request, gettext("Cochez au moins un jour de la "
                               "semaine pour ce créneau."))
            elif any(not (1 <= j <= 7) for j in jours_choisis):
                messages.error(request, gettext("Créneau invalide : jour entre "
                               "lundi et dimanche."))
            elif heure_debut >= heure_fin:
                messages.error(request, gettext("Créneau invalide : la fin doit "
                               "arriver après le début."))
            elif frequence not in CreneauLivraison.Frequence.values:
                messages.error(request, gettext("Fréquence inconnue."))
            else:
                for jour in jours_choisis:
                    CreneauLivraison.objects.create(
                        exploitant=exploitant, point_livraison=point,
                        jour=jour, heure_debut=heure_debut,
                        heure_fin=heure_fin, frequence=frequence,
                        capacite=capacite)
                messages.success(
                    request, gettext('Créneau ajouté : {0} {1}–{2}.').format(', '.join((str(dict(CreneauLivraison._meta.get_field('jour').choices)[j]) for j in jours_choisis)), heure_debut, heure_fin))
        elif action == "creneau_modifier":
            creneau = get_object_or_404(CreneauLivraison,
                                        pk=request.POST.get("pk"),
                                        exploitant=exploitant)
            try:
                heure_debut = datetime.time.fromisoformat(
                    request.POST.get("heure_debut", ""))
                heure_fin = datetime.time.fromisoformat(
                    request.POST.get("heure_fin", ""))
                jour = int(request.POST.get("jour"))
                capacite = int(request.POST.get("capacite")
                                or creneau.capacite)
            except (TypeError, ValueError):
                messages.error(request, gettext("Créneau invalide "
                               "(jour, horaires ou capacité)."))
                return redirect("portal:points_manage")
            frequence = request.POST.get("frequence", "")
            if not (1 <= jour <= 7):
                messages.error(request, gettext("Jour inconnu."))
            elif heure_debut >= heure_fin:
                messages.error(request, gettext("Créneau invalide : la fin doit "
                               "arriver après le début."))
            elif frequence not in CreneauLivraison.Frequence.values:
                messages.error(request, gettext("Fréquence inconnue."))
            else:
                creneau.jour = jour
                creneau.heure_debut = heure_debut
                creneau.heure_fin = heure_fin
                creneau.frequence = frequence
                # La capacité ne concerne que les points de livraison
                if (creneau.point_livraison is None
                        or creneau.point_livraison.type_point
                        == PointLivraison.Type.LIVRAISON):
                    creneau.capacite = capacite
                creneau.save()
                messages.success(request, gettext('Créneau mis à jour : {0} {1}–{2}.').format(str(creneau.get_jour_display()), heure_debut, heure_fin))
        elif action == "creneau_supprimer":
            creneau = get_object_or_404(CreneauLivraison,
                                        pk=request.POST.get("pk"),
                                        exploitant=exploitant)
            creneau.delete()
            messages.info(request, gettext("Créneau supprimé."))
        return redirect("portal:points_manage")

    points = (exploitant.points_livraison
              .prefetch_related("creneaux").order_by("ville", "nom"))
    # Emplacement / arrêt foodtruck : réservé aux foodtrucks.
    est_foodtruck = (exploitant.activite
                     == Exploitant.Activite.FOODTRUCK)
    types_points = [
        (valeur, libelle) for valeur, libelle in PointLivraison.Type.choices
        if est_foodtruck or valeur != PointLivraison.Type.EMPLACEMENT]
    # Tableau de bord de la page : compteurs d'en-tête, planning
    # hebdomadaire trié par heure (colonne du jour courant surlignée),
    # statistiques par point (créneaux, capacité, localisation) et
    # liens croisés carte ↔ fiches.
    aujourdhui_dt = timezone.localdate()
    aujourdhui = aujourdhui_dt.isoweekday()
    lundi_semaine = (aujourdhui_dt
                     - datetime.timedelta(days=aujourdhui_dt.weekday()))
    dimanche_semaine = lundi_semaine + datetime.timedelta(days=6)
    num_semaine = aujourdhui_dt.isocalendar()[1]
    lundi_prochain = lundi_semaine + datetime.timedelta(days=7)
    dimanche_prochain = lundi_prochain + datetime.timedelta(days=6)
    num_semaine_prochaine = lundi_prochain.isocalendar()[1]
    creneaux_tous = list(
        exploitant.creneaux.select_related("point_livraison"))

    def _occurrence(creneau, lundi):
        """Date de l'occurrence du créneau dans la semaine du lundi
        donné, None s'il ne tombe pas cette semaine-là. « Une semaine
        sur deux » suit les semaines ISO (paires) ; mensuel = premier
        <jour> du mois."""
        jour_date = lundi + datetime.timedelta(days=creneau.jour - 1)
        if creneau.frequence == CreneauLivraison.Frequence.HEBDO:
            return jour_date
        if creneau.frequence == CreneauLivraison.Frequence.BIS:
            return (jour_date
                    if jour_date.isocalendar()[1] % 2 == 0 else None)
        premier = jour_date.replace(day=1)
        occ = premier + datetime.timedelta(
            days=(creneau.jour - premier.isoweekday()) % 7)
        if occ < lundi:
            apres = premier.replace(day=28) + datetime.timedelta(days=4)
            premier = apres.replace(day=1)
            occ = premier + datetime.timedelta(
                days=(creneau.jour - premier.isoweekday()) % 7)
        fin = lundi + datetime.timedelta(days=6)
        return occ if lundi <= occ <= fin else None

    def _puce(c, occ):
        return {
            "creneau": c, "occ": occ,
            "freq_libelle": str(c.get_frequence_display()).lower(),
            "date_str": occ.strftime("%d/%m") if occ else ""}

    planning, planning_prochain = [], []
    for valeur, libelle in CreneauLivraison._meta.get_field("jour").choices:
        date_jour = lundi_semaine + datetime.timedelta(days=valeur - 1)
        cellule, cellule_prochaine = [], []
        for c in creneaux_tous:
            if c.jour != valeur:
                continue
            occ = _occurrence(c, lundi_semaine)
            suivi = _occurrence(c, lundi_prochain)
            if occ is not None:
                cellule.append(_puce(c, occ))
            elif suivi is not None:
                cellule_prochaine.append(_puce(c, suivi))
        planning.append({
            "valeur": valeur, "libelle": libelle, "date": date_jour,
            "aujourdhui": (date_jour == aujourdhui_dt),
            "creneaux": cellule})
        planning_prochain.append({
            "valeur": valeur, "libelle": libelle,
            "date": date_jour + datetime.timedelta(days=7),
            "creneaux": cellule_prochaine})
    planning_prochain_actif = any(
        j["creneaux"] for j in planning_prochain)
    points_liste = list(points)
    nb_points = len(points_liste)
    nb_localises = sum(1 for p in points_liste
                       if p.latitude is not None
                       and p.longitude is not None)
    for p in points_liste:
        creneaux_point = list(p.creneaux.all())
        p.nb_creneaux = len(creneaux_point)
        p.capacite_totale = (sum(c.capacite for c in creneaux_point)
                             if p.type_point == PointLivraison.Type.LIVRAISON
                             else None)
    nb_creneaux = len(creneaux_tous)
    capacite_hebdo = sum(
        c.capacite for c in creneaux_tous
        if c.point_livraison_id
        and c.point_livraison.type_point == PointLivraison.Type.LIVRAISON)
    jours_couverts = len({c.jour for c in creneaux_tous})
    return render(request, "portal/pro/points.html", {
        "exploitant": exploitant,
        "points": points_liste,
        "jours": CreneauLivraison._meta.get_field("jour").choices,
        "frequences": CreneauLivraison.Frequence.choices,
        "types_points": types_points,
        "est_foodtruck": est_foodtruck,
        "planning": planning,
        "planning_prochain": planning_prochain,
        "planning_prochain_actif": planning_prochain_actif,
        "num_semaine": num_semaine,
        "num_semaine_prochaine": num_semaine_prochaine,
        "lundi_semaine": lundi_semaine,
        "dimanche_semaine": dimanche_semaine,
        "lundi_prochain": lundi_prochain,
        "dimanche_prochain": dimanche_prochain,
        "nb_points": nb_points,
        "nb_localises": nb_localises,
        "nb_creneaux": nb_creneaux,
        "capacite_hebdo": capacite_hebdo,
        "jours_couverts": jours_couverts,
        "creneaux": creneaux_tous,
        "creneaux_sans_point": exploitant.creneaux
                              .filter(point_livraison__isnull=True),
        # Points localisés : affichés sur la carte de création avec
        # leur symbole propre, cadrage automatique sur leur emprise.
        # Cartographie complète : position + type + créneaux de chaque
        # point (popup de la carte, mode édition, création sur la carte).
        "points_geo": [{
            "pk": p.pk, "nom": p.nom,
            "type": p.type_point,
            "type_libelle": str(p.get_type_point_display()),
            "adresse": p.adresse, "code_postal": p.code_postal,
            "ville": p.ville, "note": (p.note or "")[:200],
            "latitude": p.latitude, "longitude": p.longitude,
            "creneaux": [
                str(c.get_jour_display()) + " "
                + f"{c.heure_debut:%H:%M}–{c.heure_fin:%H:%M}"
                + ("" if c.frequence == CreneauLivraison.Frequence.HEBDO
                   else " (" + str(c.get_frequence_display()).lower() + ")")
                for c in p.creneaux.all()],
        } for p in points_liste
            if p.latitude is not None and p.longitude is not None],
    })


# ------------------------------------------------- catalogue & catégories

@login_required
@exploitant_requis
@proprietaire_requis
def catalogue_standard(request):
    """Catalogues embarqués de produits types (issue #1), un par
    activité : par défaut celui de l'activité de l'exploitant, tous les
    autres restant accessibles (onglets)."""
    exploitant = exploitant_actif(request)
    activite_courante = (request.GET.get("activite", "")
                         or exploitant.activite)
    if activite_courante not in Exploitant.Activite.values:
        activite_courante = Exploitant.Activite.MARAICHER
    standards = (ProduitStandard.objects.filter(activite=activite_courante)
                 .order_by("categorie", "nom"))
    deja_copies = set(Produit.objects.filter(
        exploitant=exploitant,
        origine_standard__isnull=False
    ).values_list("origine_standard_id", flat=True))
    groupes, ordre = {}, []
    for std in standards:
        if std.categorie not in groupes:
            groupes[std.categorie] = []
            ordre.append(std.categorie)
        groupes[std.categorie].append({
            "std": std,
            "deja": std.pk in deja_copies,
        })
    paires = [{
        "categorie": cat,
        "items": groupes[cat],
        "nb_deja": sum(1 for it in groupes[cat] if it["deja"]),
        "nb_choisissables": sum(1 for it in groupes[cat]
                                if not it["deja"]),
    } for cat in ordre]
    return render(request, "portal/pro/catalogue_standard.html",
                  {"paires": paires,
                   "activite_courante": activite_courante,
                   "activites": Exploitant.Activite.choices,
                   "emoji_activite": Exploitant.ACTIVITE_EMOJIS})


@login_required
@exploitant_requis
@proprietaire_requis
def catalogue_copier(request):
    """Copie les produits types sélectionnés dans le catalogue de
    l'exploitant : catégorie créée si besoin, prix optionnel, traçabilité
    origine_standard (issue #1)."""
    exploitant = exploitant_actif(request)
    catalogue = _catalogue_actif(exploitant)
    if request.method == "POST":
        ids = request.POST.getlist("std")
        copies = 0
        for std in ProduitStandard.objects.filter(pk__in=ids):
            if Produit.objects.filter(exploitant=exploitant,
                                      origine_standard=std,
                                      catalogue=catalogue).exists():
                continue
            cat, _cree = Categorie.objects.get_or_create(
                exploitant=exploitant, nom=std.categorie,
                defaults={"catalogue": catalogue})
            if _cree:
                cat.position = exploitant.categories.count()
                cat.save()
            prix = None
            brut = request.POST.get(f"prix_{std.pk}", "").strip()
            if brut:
                try:
                    prix = Decimal(brut)
                except InvalidOperation:
                    prix = None
            if prix is None and std.prix_indicatif is not None:
                prix = std.prix_indicatif
            Produit.objects.create(
                exploitant=exploitant, nom=std.nom, categorie=cat,
                catalogue=catalogue,
                description="", unite_vente=std.unite_vente,
                attributs={"saisons": std.saisons},
                origine_standard=std, prix=prix, actif=True,
                emoji=std.emoji or emoji_pour_nom(std.nom))
            copies += 1
        if copies:
            messages.success(request, gettext('{0} produit(s) copié(s) dans votre catalogue — complétez les prix si besoin.').format(copies))
        else:
            messages.info(request, gettext("Aucun nouveau produit copié."))
        activite = request.POST.get("activite", "") or ""
        if activite in Exploitant.Activite.values:
            return redirect(f"{reverse('portal:catalogue_standard')}"
                            f"?activite={activite}")
    return redirect("portal:catalogue_standard")


# ---------------------------------------------------------------- client

# Téléphone français : 0X XX XX XX XX, +33 ou 0033, séparateurs tolérés.
RE_TEL = re.compile(
    r"^(?:\+33|0033|0)[\s.-]*[1-9]"
    r"(?:[\s.-]*\d{2}){4}$")


def _tel_valide(numero):
    """Numéro français fixe ou mobile, avec ou sans préfixe international."""
    return bool(RE_TEL.match((numero or "").strip()))


def _stocks_carte(exploitant):
    """Stocks publiés par produit sur la carte ACTIVE (boutique,
    carte, menus) : retourne {produit_id: (stock, restant)} où
    restant = stock − quantités des commandes VALIDÉES — la commande
    n'est décomptée qu'une fois validée par l'exploitant, après son
    ajustement éventuel. Les lignes sans stock (illimitées) et les
    lignes libres (sans produit lié) sont absentes du résultat."""
    lignes = list(LigneCarte.objects
                  .filter(carte__exploitant=exploitant,
                          carte__statut=Carte.Statut.ACTIVE,
                          stock__isnull=False,
                          produit__isnull=False)
                  .values_list("produit_id", "stock"))
    if not lignes:
        return {}
    consomme = {}
    qs = (LigneCommande.objects
          .filter(commande__exploitant=exploitant,
                  commande__statut=Commande.Statut.VALIDEE,
                  produit_id__in=[l[0] for l in lignes]))
    for ligne in qs:
        consomme[ligne.produit_id] = (
            consomme.get(ligne.produit_id, Decimal("0")) + ligne.quantite)
    return {p: (s, s - consomme.get(p, Decimal("0")))
            for p, s in lignes}


def _offres_carte_active(exploitant):
    """Produits commandables de la carte ACTIVE (« carte du moment » :
    boutiques, cartes, menus des métiers non récolte) : lignes liées
    à un produit actif du catalogue, au prix de la ligne (ou du
    produit), avec le stock publié éventuel et son restant (stock −
    commandes VALIDÉES). Les lignes libres (sans produit lié : plat
    du jour…) ne sont pas commandables en ligne — à demander sur
    place. Retour trié par catégorie puis position de la carte."""
    stocks = _stocks_carte(exploitant)
    offres = []
    for l in (LigneCarte.objects
              .filter(carte__exploitant=exploitant,
                      carte__statut=Carte.Statut.ACTIVE,
                      produit__isnull=False,
                      produit__actif=True)
              .select_related("produit__categorie",
                              "produit__origine_standard")
              .order_by("position", "id")):
        prix = l.prix if l.prix is not None else l.produit.prix
        if prix is None:
            continue
        stock, reste = stocks.get(l.produit_id, (None, None))
        offres.append({"cle": f"carte_{l.pk}", "produit": l.produit,
                       "prix": prix, "estime": stock, "reste": reste})
    offres.sort(key=lambda o: (
        (o["produit"].categorie.position
         if o["produit"].categorie else 9999) or 9999,
        o["produit"].categorie.nom
        if o["produit"].categorie else "zz",
        o["produit"].nom))
    return offres


JOURS_COURTS = [gettext_lazy("lun."), gettext_lazy("mar."),
                gettext_lazy("mer."), gettext_lazy("jeu."),
                gettext_lazy("ven."), gettext_lazy("sam."),
                gettext_lazy("dim.")]


def _position_dynamique_foodtruck(exploitant):
    """Position d'un foodtruck AU MOMENT DE LA REQUÊTE : emplacement du
    créneau en cours s'il y en a un, sinon celui du prochain arrêt
    hebdomadaire (7 jours à venir), sinon adresse déclarée (None si le
    camion n'est ni géolocalisé ni programmé). Les fréquences
    bisomadaire/mensuelle ne sont pas projetées dans le futur (aucun
    repère absolu en base) : seul leur créneau en cours compte.
    Retourne (latitude, longitude, libellé) ou None."""
    maintenant = timezone.localtime()
    aujourdhui = maintenant.date()
    creneaux = list(
        CreneauLivraison.objects
        .filter(exploitant=exploitant,
                point_livraison__latitude__isnull=False,
                point_livraison__longitude__isnull=False)
        .select_related("point_livraison"))
    heure = maintenant.time()
    for c in creneaux:
        if (c.jour == aujourdhui.isoweekday()
                and c.heure_debut <= heure <= c.heure_fin):
            p = c.point_livraison
            return (p.latitude, p.longitude,
                    gettext("Maintenant : {0} ({1}) jusqu'à {2}").format(p.nom, p.ville, c.heure_fin.strftime('%H:%M')))
    futurs = []
    for c in creneaux:
        if c.frequence != CreneauLivraison.Frequence.HEBDO:
            continue
        ecart = (c.jour - aujourdhui.isoweekday()) % 7
        date_c = aujourdhui + datetime.timedelta(days=ecart)
        if date_c == aujourdhui and c.heure_debut <= heure:
            continue  # déjà passé aujourd'hui
        debut = datetime.datetime.combine(date_c, c.heure_debut)
        if timezone.is_naive(debut):
            debut = timezone.make_aware(debut)
        if debut >= maintenant:
            futurs.append((debut, date_c, c))
    if futurs:
        debut, date_c, c = min(futurs, key=lambda x: x[0])
        p = c.point_livraison
        return (p.latitude, p.longitude,
                gettext('Prochain arrêt : {0} {1} {2} — {3} ({4})').format(str(JOURS_COURTS[date_c.weekday()]), date_c.strftime('%d/%m'), c.heure_debut.strftime('%H:%M'), p.nom, p.ville))
    return None


def _offres_commande(exploitant, semaine):
    """Offre proposée sur la page de commande :
    - avec une récolte publiée : ses lignes (prix de la récolte) et la
      disponibilité restante = volume estimé − quantités déjà
      commandées sur la semaine (commandes VALIDÉES uniquement,
      après ajustement éventuel de l'exploitant) ;
    - sans récolte : les produits actifs au prix de référence, la
      disponibilité n'étant pas publiée (quantités soumises à la
      validation et aux disponibilités réelles du cultivateur).
    Retourne (offres, mode) — mode : "recolte" ou "catalogue"."""
    offres = []
    if semaine:
        dimanche = semaine.lundi + datetime.timedelta(days=6)
        consomme = {}
        commandes_semaine = LigneCommande.objects.filter(
            commande__exploitant=exploitant,
            commande__statut=Commande.Statut.VALIDEE,
            commande__date_livraison__gte=semaine.lundi,
            commande__date_livraison__lte=dimanche)
        for produit_id, quantite in commandes_semaine.values_list(
                "produit_id", "quantite"):
            consomme[produit_id] = (consomme.get(produit_id, Decimal("0"))
                                    + quantite)
        for ligne in semaine.lignes.select_related("produit__categorie"):
            # Quantite estimee facultative : sans volume publie, le
            # restant n'est pas plafonne (None), jamais "complet".
            reste = (None if ligne.quantite_estimee is None
                     else (ligne.quantite_estimee
                           - consomme.get(ligne.produit_id, Decimal("0"))))
            offres.append({"cle": f"qty_{ligne.pk}",
                           "produit": ligne.produit,
                           "prix": ligne.prix_unitaire,
                           "estime": ligne.quantite_estimee,
                           "reste": reste})
        # Regroupement par catégorie à l'affichage : tri identique au
        # catalogue (position et nom de catégorie, puis nom du produit).
        offres.sort(key=lambda o: (
            (o["produit"].categorie.position
             if o["produit"].categorie else 9999) or 9999,
            o["produit"].categorie.nom
            if o["produit"].categorie else "zz",
            o["produit"].nom))
        # Carte « du moment » publiée : ses produits s'ajoutent à
        # l'offre de la semaine (les produits déjà proposés par la
        # récolte ne sont pas dupliqués).
        deja = {o["produit"].pk for o in offres}
        offres += [o for o in _offres_carte_active(exploitant)
                   if o["produit"].pk not in deja]
        return offres, "recolte"
    # Carte « du moment » publiée : l'offre de commande reprend ses
    # produits liés (prix de la ligne, stock publié, restant sur
    # commandes VALIDÉES). Sans carte publiée : catalogue complet.
    offres_carte = _offres_carte_active(exploitant)
    if offres_carte:
        return offres_carte, "carte"
    stocks = _stocks_carte(exploitant)
    for produit in (exploitant.produits.filter(actif=True)
                    .select_related("categorie", "origine_standard")
                    .order_by("categorie__position", "categorie__nom",
                              "position", "nom")):
        if produit.prix is None:
            continue  # sans prix de référence : non commandable
        stock, reste = stocks.get(produit.pk, (None, None))
        offres.append({"cle": f"qty_{produit.pk}", "produit": produit,
                       "prix": produit.prix, "estime": stock, "reste": reste})
    return offres, "catalogue"


def _groupes_offres(offres):
    """Offres regroupées par catégorie (les produits sans catégorie
    forment le groupe « Autres produits » en fin de liste)."""
    groupes = []
    for offre in offres:
        cat = offre["produit"].categorie
        if not groupes or groupes[-1][0] != cat:
            groupes.append((cat, []))
        groupes[-1][1].append(offre)
    sans = [g for g in groupes if g[0] is None]
    groupes = [g for g in groupes if g[0] is not None] + sans
    return groupes


def _valeurs_prefill(request, offres, exploitant):
    """Quantités pré-remplies : saisies sur la vitrine du producteur
    (q_<produit>) ou reprise d'une commande (annulée, ou nouvelle) du
    client connecté — sans repartir de zéro."""
    valeurs = {}
    par_produit = {}
    for offre in offres:
        par_produit[offre["produit"].pk] = offre["cle"]
    for key, brut in request.GET.items():
        if not key.startswith("q_"):
            continue
        try:
            pk = int(key[2:])
        except ValueError:
            continue
        brut = (brut or "").strip()
        if brut and pk in par_produit:
            valeurs[par_produit[pk]] = brut
    reprise = request.GET.get("reprise", "")
    if reprise and request.user.is_authenticated:
        commande = (Commande.objects.filter(
            pk=reprise, client=request.user,
            exploitant=exploitant)
            .prefetch_related("lignes__produit").first())
        if commande is not None:
            for ligne in commande.lignes.all():
                cle = par_produit.get(ligne.produit_id)
                if cle:
                    valeurs[cle] = str(ligne.quantite)
            valeurs["__date"] = commande.date_livraison.isoformat()
            valeurs["__point"] = str(commande.point_livraison_id or "")
    return valeurs


def order_create(request, slug):
    """Le client choisit produits/quantités/date et soumet sa commande.

    Produits regroupés par catégorie. Avec une récolte publiée : les
    quantités affichées sont les disponibilités restantes (estimation
    − commandes de la semaine). Sans récolte : le catalogue au prix de
    référence, quantités soumises à validation et disponibilité.
    Un exploitant ne peut pas se commander à lui-même via la vitrine.

    En cas d'erreur, le formulaire est ré-affiché avec les valeurs
    saisies (rien n'est perdu). La reprise d'une commande annulée
    pré-remplit quantités, date et point de livraison.
    """
    exploitant = get_object_or_404(Exploitant, slug=slug, visible=True)
    if (exploitant_actif(request) is not None
            and exploitant_actif(request).pk == exploitant.pk):
        messages.info(request, gettext("Vous êtes le producteur de cet espace : "
                     "utilisez « Saisir une commande » dans votre espace "
                     "pro pour enregistrer une commande (la vôtre par "
                     "exemple)."))
        return redirect("portal:producer_detail", slug=slug)
    today = timezone.localdate()
    lundi = today - datetime.timedelta(days=today.weekday())
    semaine = (SemaineRecolte.objects.filter(exploitant=exploitant,
                                             publiee=True,
                                             lundi__lte=lundi)
               .order_by("-lundi").first())
    offres, mode = _offres_commande(exploitant, semaine)
    periode_libelle = (_libelle_periode_publication(exploitant, semaine.lundi)
                       if semaine else "")
    carte_active = (Carte.objects.filter(
        exploitant=exploitant, statut=Carte.Statut.ACTIVE).first())
    dates = _dates_livraison(exploitant, today)
    # Jour (lundi=1…dimanche=7) de chaque date proposée + jours de
    # créneau de chaque point : le formulaire client filtre les dates
    # selon le point de livraison choisi.
    dates_aff = [(d, d.isoweekday()) for d in dates]
    points_jours = {
        p.pk: ",".join(str(c.jour)
                       for c in p.creneaux.all())
        for p in exploitant.points_livraison.all()
        if p.creneaux.exists()}

    def _afficher(soumis=None):
        valeurs = dict(_valeurs_prefill(request, offres, exploitant))
        date_pre = valeurs.pop("__date", "")
        point_pre = valeurs.pop("__point", "")
        contexte = {"exploitant": exploitant, "semaine": semaine,
                    "offres": offres, "groupes": _groupes_offres(offres),
                    "mode": mode,
                    "periode_libelle": periode_libelle,
                    "carte_active": carte_active,
                    "points_livraison": exploitant.points_livraison.all(),
                    "dates": dates_aff, "points_jours": points_jours}
        contexte["valeurs"] = (soumis or {}).get("valeurs", valeurs)
        contexte["date_choisie"] = ((soumis or {}).get("date_livraison", "")
                                    or date_pre)
        contexte["point_choisi"] = ((soumis or {}).get("point", "")
                                    or point_pre)
        contexte["invit"] = (soumis or {}).get("invit", "")
        for cle in ("nom_client", "email_client", "telephone_client",
                    "note"):
            contexte[cle] = (soumis or {}).get(cle, "")
        return render(request, "portal/order_create.html", contexte)

    if request.method == "POST":
        lignes_souhaitees, total = [], Decimal("0")
        for offre in offres:
            brut = request.POST.get(offre["cle"], "").strip()
            if not brut:
                continue
            try:
                qty = Decimal(brut)
            except InvalidOperation:
                continue
            if qty <= 0:
                continue
            produit = offre["produit"]
            if (produit.unite_vente in UNITES_ENTIERES
                    and qty != qty.to_integral_value()):
                messages.error(
                    request, gettext('« {0} » se vend à la pièce : merci de commander un nombre entier.').format(produit.nom))
                return _afficher(_soumis(request, offres))
            # Récolte publiée : au-delà de la dispo restante, la ligne
            # passe en orange côté client ; la commande reste possible
            # (estimation indicative), le producteur ajustera en
            # validant.
            lignes_souhaitees.append((produit, offre["prix"], qty))
            total += qty * offre["prix"]
        point = exploitant.points_livraison.filter(
            pk=request.POST.get("point_livraison")).first()
        if point is None and exploitant.points_livraison.exists():
            messages.error(request, gettext("Merci de choisir un point de "
                           "livraison pour votre commande."))
            return _afficher(_soumis(request, offres))
        try:
            date_livraison = datetime.date.fromisoformat(
                request.POST["date_livraison"])
        except (KeyError, ValueError):
            date_livraison = None
        if (not lignes_souhaitees or date_livraison is None
                or date_livraison < today):
            messages.error(request,
                           gettext("Commande invalide : vérifiez les quantités et la date."))
            return _afficher(_soumis(request, offres))
        if request.user.is_authenticated:
            client = request.user
            actif = espace_actif(request)
            if actif is not None:
                # Mode espace pro : la commande est passée au nom de
                # la structure, avec les coordonnées de la fiche pro.
                nom_client = actif.nom_espace
                email_client = actif.user.email
                telephone_client = actif.telephone
            else:
                # Mode client : nom propre ou alias, coordonnées perso.
                nom_client = nom_affiche(request.user)
                email_client = request.user.email
                profil_courant = getattr(request.user, "profil_client",
                                         None)
                telephone_client = (profil_courant.telephone
                                    if profil_courant else "")
        else:
            client = None
            nom_client = request.POST.get("nom_client", "").strip()
            email_client = request.POST.get("email_client", "").strip()
            telephone_client = request.POST.get(
                "telephone_client", "").strip()
            # Sans compte, le téléphone est le canal de contact du
            # producteur : obligatoire et au format français (fixe/mobile).
            if not nom_client:
                messages.error(request, gettext("Merci d'indiquer votre nom."))
                return _afficher(_soumis(request, offres))
            if not _tel_valide(telephone_client):
                messages.error(
                    request, gettext("Merci d'indiquer un numéro de téléphone "
                    "valide (ex : 06 12 34 56 78) : c'est le moyen de "
                    "contact du producteur pour valider votre commande."))
                return _afficher(_soumis(request, offres))
        with transaction.atomic():
            commande = Commande.objects.create(
                exploitant=exploitant, client=client,
                nom_client=nom_client[:150], email_client=email_client,
                telephone_client=telephone_client,
                point_livraison=point, date_livraison=date_livraison,
                note=request.POST.get("note", ""), total=total)
            for produit, prix, qty in lignes_souhaitees:
                LigneCommande.objects.create(
                    commande=commande, produit=produit,
                    quantite=qty, prix_unitaire=prix)
        # M2 : confirmation e-mail au client (jamais bloquant).
        _envoyer_confirmation_commande(commande, request)
        if client:
            messages.success(
                request, gettext("Commande envoyée ! Le producteur va la valider, "
                "vous la retrouverez dans « Mes commandes »."))
            return redirect("portal:my_orders")
        contact = email_client or telephone_client
        messages.success(
            request, gettext('Commande envoyée ! Le producteur vous recontactera via {0} pour valider votre commande.').format(contact))
        return redirect("portal:producer_detail", slug=slug)

    return _afficher()


def _soumis(request, offres):
    """Capture des valeurs saisies (POST) pour ré-afficher le
    formulaire sans rien perdre en cas d'erreur."""
    valeurs = {}
    for offre in offres:
        brut = (request.POST.get(offre["cle"], "") or "").strip()
        if brut:
            valeurs[offre["cle"]] = brut
    return {
        "valeurs": valeurs,
        "date_livraison": request.POST.get("date_livraison", ""),
        "point": request.POST.get("point_livraison", ""),
        "nom_client": request.POST.get("nom_client", ""),
        "email_client": request.POST.get("email_client", ""),
        "telephone_client": request.POST.get("telephone_client", ""),
        "note": request.POST.get("note", ""),
        "invit": "",
    }


def _dates_livraison(exploitant, today):
    """Dates futures correspondant aux jours de créneaux (28 jours)."""
    jours = {c.jour for c in exploitant.creneaux.all()}
    dates = []
    for i in range(0, 29):
        d = today + datetime.timedelta(days=i)
        if d.isoweekday() in jours or not jours:
            dates.append(d)
    return dates


def _restes_semaine(objet):
    """Disponibilités restantes de la semaine de livraison d'une
    commande OU d'un panier (par produit) : estimation de la récolte
    publiée − quantités déjà commandées sur la semaine. Dict vide si
    aucune récolte publiée ne couvre cette semaine."""
    lundi = (objet.date_livraison
             - datetime.timedelta(days=objet.date_livraison.weekday()))
    semaine = (SemaineRecolte.objects.filter(
        exploitant=objet.exploitant, publiee=True, lundi=lundi).first())
    if not semaine:
        return {}
    offres, mode = _offres_commande(objet.exploitant, semaine)
    if mode != "recolte":
        return {}
    return {o["produit"].pk: o["reste"] for o in offres
            if o["reste"] is not None}


def _marges_ajustement(commande):
    """Marge de manœuvre du client sur SA commande non validée :
    pour chaque ligne, dispo restante de la semaine + sa propre
    quantité (elle se libère en baissant sa commande). None = pas de
    récolte publiée (pas de contrainte de disponibilité)."""
    restes = _restes_semaine(commande)
    return {ligne.pk: (restes[ligne.produit_id] + ligne.quantite
                      if ligne.produit_id in restes else None)
            for ligne in commande.lignes.all()}


def _dispos_lignes(objet, lignes):
    """Pour l'affichage pro (validation, paniers) : dispo estimée à côté
    de chaque ligne — la marge incluant la quantité de la ligne elle-
    même — et drapeau « dépassé » quand la semaine est sur-commandée
    (reste < 0 : toutes commandes confondues, on dépasse l'estimé)."""
    restes = _restes_semaine(objet)
    dispos = {}
    for ligne in lignes:
        reste = restes.get(ligne.produit_id)
        if reste is not None:
            dispos[ligne.pk] = {"dispo": reste + ligne.quantite,
                                 "depasse": reste < 0}
    return dispos


@login_required
def my_orders(request):
    """Commandes du client ; les paniers validés montrent le contenu
    livré côte à côte du souhaité, avec le commentaire du producteur.
    Tant que la commande n'est pas validée, le client peut ajuster ses
    quantités dans la marge des disponibilités restantes. Filtres :
    statut de la commande (refusées et annulées regroupées en rouge),
    paniers prêts / retirés, et vue alternative « calendrier » de la
    semaine."""
    filtre = request.GET.get("filtre", "").strip()
    vue = request.GET.get("vue", "liste").strip()

    # Modes « paniers » : ne montrer QUE les paniers, dépliés, avec
    # validation de la réception quand le panier est prêt.
    if filtre in ("panier_pret", "panier_recu"):
        statut_panier = (Panier.Statut.PRET if filtre == "panier_pret"
                         else Panier.Statut.RECU)
        paniers = list((request.user.paniers
                        .select_related("exploitant", "point_livraison")
                        .filter(statut=statut_panier)
                        .prefetch_related("lignes__produit")
                        .order_by("-date_livraison", "numero")))
        for panier in paniers:
            panier.groupes_lignes = _groupes_lignes(list(panier.lignes.all()))
        return render(request, "portal/my_orders.html", {
            "mode": "paniers", "filtre": filtre,
            "today": timezone.localdate(), "paniers": paniers})

    commandes = (request.user.commandes.select_related("exploitant")
                 .prefetch_related("lignes__produit")
                 .order_by("-date_livraison", "-creee_le"))
    if filtre in (Commande.Statut.NOUVELLE, Commande.Statut.VALIDEE):
        commandes = commandes.filter(statut=filtre)
    elif filtre == "cloturees":
        # Refus producteur et annulation client regroupés (rouge).
        commandes = commandes.filter(
            statut__in=[Commande.Statut.REFUSEE, Commande.Statut.ANNULEE])
    commandes = list(commandes)

    if vue == "calendrier":
        try:
            ref = datetime.date.fromisoformat(
                request.GET.get("sem", "").strip())
        except ValueError:
            ref = timezone.localdate()
        lundi = ref - datetime.timedelta(days=ref.weekday())
        jours_cal = []
        for i in range(7):
            jour = lundi + datetime.timedelta(days=i)
            jours_cal.append({
                "date": jour,
                "commandes": [c for c in commandes
                              if c.date_livraison == jour],
            })
        return render(request, "portal/my_orders.html", {
            "mode": "calendrier", "filtre": filtre, "vue": "calendrier",
            "today": timezone.localdate(),
            "jours_cal": jours_cal,
            "semaine_debut": lundi,
            "semaine_fin": lundi + datetime.timedelta(days=6),
            "sem_prec": (lundi - datetime.timedelta(days=7)).isoformat(),
            "sem_suiv": (lundi + datetime.timedelta(days=7)).isoformat(),
        })

    resultats = []
    for commande in commandes:
        panier = (Panier.objects.filter(commande=commande)
                  .prefetch_related("lignes__produit").first())
        lignes_panier = []
        if panier:
            souhaitees = {lc.produit_id: lc.quantite
                          for lc in commande.lignes.all()}
            for lp in panier.lignes.all():
                souh = souhaitees.get(lp.produit_id)
                lignes_panier.append({
                    "ligne": lp,
                    "souhaite": souh,
                    "ajuste": souh is not None and souh != lp.quantite,
                })
        marges = (_marges_ajustement(commande)
                  if commande.statut == Commande.Statut.NOUVELLE else {})
        commande.groupes_lignes = _groupes_lignes(
            list(commande.lignes.all()))
        if panier:
            panier.groupes_lignes = _groupes_lignes(list(panier.lignes.all()))
            # Mêmes lignes que groupes_lignes, mais enrichies des
            # quantités souhaitées / ajustées pour l'affichage client.
            par_cat = {}
            for row in lignes_panier:
                cat = (row["ligne"].produit.categorie.nom
                       if row["ligne"].produit.categorie
                       else gettext("Sans catégorie"))
                par_cat.setdefault(cat, []).append(row)
            ordre = [nom for nom, _ in panier.groupes_lignes]
            panier.groupes_contenu = [(nom, par_cat.get(nom, []))
                                      for nom in ordre]
            panier.groupes_contenu += [(nom, rows)
                                       for nom, rows in par_cat.items()
                                       if nom not in ordre]
        resultats.append({"commande": commande, "panier": panier,
                          "lignes_panier": lignes_panier,
                          "marges": marges})
    # En-têtes de jour : comptage par statut (« à traiter » plutôt que
    # « nouvelle » côté client) — même habillage que l'espace pro.
    statuts_client = [
        (code, gettext("à traiter") if code == Commande.Statut.NOUVELLE
         else str(libelle).lower())
        for code, libelle in Commande.Statut.choices]
    # Deux rubriques : commandes et paniers EN COURS (à traiter,
    # en préparation ou prêts) vs HISTORIQUE (livrés, retirés,
    # refusés, annulés).
    en_cours, historique = [], []
    for resultat in resultats:
        commande = resultat["commande"]
        panier = resultat["panier"]
        active = (commande.statut in (Commande.Statut.NOUVELLE,
                                     Commande.Statut.VALIDEE)
                  and (panier is None
                       or panier.statut in (Panier.Statut.PREPARATION,
                                            Panier.Statut.PRET)))
        (en_cours if active else historique).append(resultat)
    sections = [
        {"titre": gettext("🔄 Commandes et paniers en cours"),
         "resultats": en_cours,
         "vide": gettext("Aucune commande en cours : trouvez un producteur "
                 "et passez votre première commande !")},
        {"titre": gettext("🗄️ Historique des commandes et paniers"),
         "resultats": historique,
         "vide": gettext("Pas encore d'historique : vos commandes livrées, "
                 "paniers retirés et commandes clôturées "
                 "apparaîtront ici.")},
    ]
    return render(request, "portal/my_orders.html", {
        "mode": "liste", "filtre": filtre,
        "today": timezone.localdate(),
        "resultats": resultats,
        "sections": sections,
        "jours_badges": _badges_par_jour(commandes, "statut", statuts_client),
    })


@login_required
def order_cancel(request, commande_id):
    commande = get_object_or_404(Commande, pk=commande_id, client=request.user)
    if (request.method == "POST"
            and commande.statut == Commande.Statut.NOUVELLE):
        commande.statut = Commande.Statut.ANNULEE
        commande.annulee_par = Commande.AnnulationPar.CLIENT
        commande.motif_annulation = request.POST.get("motif", "").strip()
        commande.save()
        messages.info(request, gettext('Commande #{0} annulée.').format(commande.pk))
    return redirect("portal:my_orders")


@login_required
def panier_recu(request, panier_id):
    """Le client confirme avoir retiré son panier « Prêt » : dernier
    statut du processus (Reçu / retiré), verrouillé en lecture seule
    côté producteur et compté dans l'export production."""
    panier = get_object_or_404(Panier, pk=panier_id, client=request.user)
    # Un panier « Prêt » OU « Livré » (marqué livré par le producteur)
    # peut être confirmé reçu/retiré par le client : dernier statut du
    # processus, il notifie le producteur et verrouille la fiche en
    # lecture seule côté pro.
    if (request.method == "POST"
            and panier.statut in (Panier.Statut.PRET,
                                  Panier.Statut.LIVRE)):
        panier.statut = Panier.Statut.RECU
        panier.save()
        messages.success(
            request, gettext('Panier n°{0} marqué comme reçu — merci, et bon appétit ! 🧺').format(panier.numero))
    return redirect("portal:my_orders")


@login_required
def order_ajuster(request, commande_id):
    """Le client ajuste les quantités de SA commande tant que le
    producteur ne l'a pas validée (statut NOUVELLE) : dans la marge des
    disponibilités restantes (dispo de la semaine + sa quantité
    actuelle, qui se libère en baissant). Dès la validation, la
    commande devient un panier et n'est plus modifiable ici."""
    commande = get_object_or_404(Commande, pk=commande_id,
                                  client=request.user)
    if commande.statut != Commande.Statut.NOUVELLE:
        messages.error(
            request, gettext("Cette commande a déjà été traitée par le "
            "producteur : elle n'est plus modifiable. Utilisez "
            "« 🔁 Recommander » si besoin."))
        return redirect("portal:my_orders")
    marges = _marges_ajustement(commande)
    if request.method == "POST":
        lignes = list(commande.lignes.select_related("produit"))
        ajustees, total, erreurs = [], Decimal("0"), []
        for ligne in lignes:
            brut = request.POST.get(f"qaj_{ligne.pk}", "").strip()
            if not brut:
                qty = ligne.quantite  # champ vide = quantité inchangée
            else:
                try:
                    qty = Decimal(brut)
                except InvalidOperation:
                    erreurs.append(
                        gettext('« {0} » : quantité invalide.').format(ligne.produit.nom))
                    continue
                if qty < 0:
                    qty = Decimal("0")
                if (ligne.produit.unite_vente in UNITES_ENTIERES
                        and qty != qty.to_integral_value()):
                    erreurs.append(
                        gettext('« {0} » se vend à la pièce : nombre entier attendu.').format(ligne.produit.nom))
                    continue
                marge = marges.get(ligne.pk)
                if marge is not None and qty > marge:
                    erreurs.append(
                        gettext('« {0} » : disponibilité limitée à {1} {2} pour cette semaine (votre commande incluse).').format(ligne.produit.nom, marge, ligne.produit.unite_courte))
                    continue
            if qty > 0:
                ajustees.append((ligne, qty))
                total += qty * ligne.prix_unitaire
        if erreurs:
            messages.error(request, " ".join(erreurs))
            return redirect("portal:my_orders")
        if not ajustees:
            messages.error(
                request, gettext("Impossible : toutes les lignes seraient "
                "supprimées (utilisez plutôt « Annuler »)."))
            return redirect("portal:my_orders")
        with transaction.atomic():
            conservees = {ligne.pk: qty for ligne, qty in ajustees}
            for ligne in lignes:
                if ligne.pk not in conservees:
                    ligne.delete()
                elif conservees[ligne.pk] != ligne.quantite:
                    ligne.quantite = conservees[ligne.pk]
                    ligne.save()
            commande.total = total
            commande.save()
        messages.success(request,
                         gettext('Commande #{0} mise à jour : le producteur validera les quantités finales.').format(commande.pk))
        return redirect("portal:my_orders")
    return redirect("portal:my_orders")


# ----------------------------------------------------------- editions profil

def _enregistrer_infos_perso(request, redirect_vers, **redirect_kwargs):
    """Enregistre prenom / nom du compte courant, et son telephone dans
    ProfilClient (commun clients et maraichers) — l'e-mail et
    l'identifiant de connexion se gèrent dans la section Sécurité."""
    profil, _cree = ProfilClient.objects.get_or_create(user=request.user)
    form = ProfilPersonnelForm(request.POST)
    if form.is_valid():
        user = request.user
        user.first_name = form.cleaned_data["prenom"]
        user.last_name = form.cleaned_data["nom"]
        user.save()
        profil.telephone = form.cleaned_data["telephone"]
        profil.alias = (form.cleaned_data.get("alias", "") or "").strip()
        profil.photo_url = form.cleaned_data.get("photo_externe", "")
        profil.save()
        # Propager l'identité aux commandes et paniers déjà enregistrés
        # (y compris validés) : les snapshots nom/e-mail/téléphone suivent
        # le profil, pour l'affichage comme pour les contacts producteur.
        nom_complet = nom_affiche(user)[:150]
        maj = {"nom_client": nom_complet, "email_client": user.email}
        telephone = (form.cleaned_data.get("telephone") or "")[:20]
        if telephone:
            maj["telephone_client"] = telephone
        # Les commandes passées au nom d'une structure (mode espace
        # pro) gardent leur identité : seules celles au nom propre
        # suivent l'alias / le nom du compte.
        noms_structure = [ex.nom_espace
                          for ex, _role in espaces_pro(user)]
        hors_structure = (Q(nom_client__in=noms_structure)
                          if noms_structure else Q())
        Commande.objects.filter(client=user).exclude(
            hors_structure).update(**maj)
        Panier.objects.filter(client=user).exclude(
            hors_structure).update(**maj)
        messages.success(request, gettext("Vos informations personnelles ont été "
                         "mises à jour (commandes et paniers inclus)."))
        return redirect(redirect_vers, **redirect_kwargs)
    return form


def _libelles_mot_de_passe(form):
    """Libellés français du formulaire de changement de mot de passe."""
    form.fields["old_password"].label = gettext("Mot de passe actuel")
    form.fields["new_password1"].label = gettext("Nouveau mot de passe")
    form.fields["new_password1"].help_text = (
        gettext("Au moins 8 caractères. Évitez les mots de passe trop courants."))
    form.fields["new_password2"].label = gettext("Nouveau mot de passe (retapez-le)")
    return form


def _form_motdepasse(user):
    """Section « Sécurité » : formulaire vierge de changement de mot
    de passe, libellé en français."""
    return _libelles_mot_de_passe(PasswordChangeForm(user))


def _enregistrer_mot_de_passe(request, redirect_vers, **redirect_kwargs):
    """Section « Sécurité » des pages Mon profil : change le mot de
    passe du compte courant — et enregistre l'e-mail et l'identifiant
    de connexion si ces champs ont été modifiés (données sensibles :
    l'e-mail sert à la récupération du compte en cas de mot de passe
    perdu). La session reste ouverte
    (mise à jour du hachage de session après enregistrement).
    Retourne la redirection, ou le formulaire en erreur à
    re-présenter."""
    form = _libelles_mot_de_passe(
        PasswordChangeForm(request.user, request.POST))
    email = (request.POST.get("email") or "").strip().lower()
    email_change = bool(email) and email != request.user.email.lower()
    if email_change:
        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, gettext("E-mail non enregistré : adresse "
                           "invalide."))
            return form
        if User.objects.exclude(pk=request.user.pk).filter(
                Q(email__iexact=email)
                | Q(username__iexact=email)).exists():
            messages.error(request, gettext("E-mail non enregistré : un autre "
                           "compte utilise déjà cette adresse."))
            return form
    username = (request.POST.get("username") or "").strip()
    username_change = bool(username) and username != request.user.username
    if username_change:
        try:
            UnicodeUsernameValidator()(username)
        except ValidationError:
            messages.error(request, gettext("Identifiant non enregistré : "
                           "lettres, chiffres et @/./+/-/_ uniquement."))
            return form
        if User.objects.exclude(pk=request.user.pk).filter(
                username__iexact=username).exists():
            messages.error(request, gettext("Identifiant non enregistré : cet "
                           "identifiant est déjà utilisé par un autre "
                           "compte."))
            return form
    if form.is_valid():
        if email_change or username_change:
            if email_change:
                request.user.email = email
                # Les snapshots e-mail des commandes et paniers suivent
                # le compte (contacts producteur), comme sur le profil.
                Commande.objects.filter(client=request.user).update(
                    email_client=email)
                Panier.objects.filter(client=request.user).update(
                    email_client=email)
            if username_change:
                request.user.username = username
            request.user.save(update_fields=["email", "username"])
        form.save()
        update_session_auth_hash(request, form.user)
        messages.success(
            request, gettext('Votre mot de passe a été modifié.{0}{1}').format(( gettext(' E-mail mis à jour.') if email_change else '' ), ( gettext(' Identifiant mis à jour.') if username_change else '' )))
        return redirect(redirect_vers, **redirect_kwargs)
    return form


def _photo_google(user):
    """Photo de profil du compte Google connecté (flux « Continuer
    avec Google »), proposée en un clic sur la page Mon profil.
    L'image reste servie par Google — rien n'est hébergé par le
    portail."""
    try:
        compte = user.socialaccount_set.first()
        if compte:
            return (compte.extra_data or {}).get("picture") or ""
    except Exception:
        pass
    return ""


@login_required
def identifiant_dispo(request):
    """Vérification en direct de l'identifiant de connexion (section
    🔐 Sécurité des pages Mon profil) : disponibilité contrôlée
    pendant la frappe, avant la soumission — la décision finale reste
    au moment de l'enregistrement (concurrence possible)."""
    valeur = (request.GET.get("username") or "").strip()
    if not valeur:
        return JsonResponse({"disponible": False, "message": ""})
    try:
        UnicodeUsernameValidator()(valeur)
    except ValidationError:
        return JsonResponse({
            "disponible": False,
            "message": gettext("Lettres, chiffres et @/./+/-/_ uniquement.")})
    pris = (User.objects.exclude(pk=request.user.pk)
            .filter(username__iexact=valeur).exists())
    return JsonResponse({
        "disponible": not pris,
        "message": (gettext("Identifiant disponible.") if not pris else
                    gettext("Cet identifiant est déjà utilisé par un autre "
                    "compte."))})


@login_required
def profil_client(request):
    """Le client édite ses informations : prenom, nom, e-mail,
    telephone — et son mot de passe (section Sécurité)."""
    profil, _cree = ProfilClient.objects.get_or_create(user=request.user)
    form = None
    form_motdepasse = None
    if request.method == "POST":
        if request.POST.get("section") == "motdepasse":
            resultat = _enregistrer_mot_de_passe(
                request, "portal:profil_client")
            if not hasattr(resultat, "is_valid"):
                return resultat  # redirection déjà émise
            form_motdepasse = resultat
        else:
            form = _enregistrer_infos_perso(request, "portal:my_orders")
            if not hasattr(form, "is_valid"):
                return form  # redirection déjà émise
    if form is None:
        form = ProfilPersonnelForm(initial={
            "prenom": request.user.first_name,
            "nom": request.user.last_name,
            "alias": profil.alias,
            "telephone": profil.telephone,
            "photo_externe": profil.photo_url,
        })
    if form_motdepasse is None:
        form_motdepasse = _form_motdepasse(request.user)
    return render(request, "portal/profil_client.html",
                  {"form": form, "form_motdepasse": form_motdepasse,
             "photo_google": _photo_google(request.user)})


def _admins_instance():
    """Comptes admins de l'instance (superusers actifs) : le support
    à rattacher en un clic pour les pros — identifiés par le drapeau
    superuser, pas par le nom du compte ; il peut y en avoir
    plusieurs (la page propose alors une liste de choix)."""
    return list(User.objects.filter(is_superuser=True,
                                    is_active=True))


@login_required
@exploitant_requis
@proprietaire_requis
def equipe_manage(request):
    """Gestion de l'équipe de l'exploitation : page dédiée du menu
    « Gestion » (ajout / retrait des comptes rattachés)."""
    exploitant = exploitant_actif(request)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "ajouter":
            cle = request.POST.get("membre", "").strip()
            if not cle:
                messages.error(request, gettext("Renseignez l'e-mail ou "
                               "l'identifiant du compte à rattacher."))
            else:
                user = (User.objects.filter(email__iexact=cle).first()
                        or User.objects.filter(
                            username__iexact=cle).first())
                if user is None:
                    messages.error(request, gettext("Aucun compte « {0} » : la personne doit d'abord créer un compte sur le portail.").format(cle))
                elif MembreExploitation.objects.filter(
                        user=user, exploitant=exploitant).exists():
                    messages.error(request, gettext('« {0} » est déjà membre de cette exploitation.').format(cle))
                else:
                    role = request.POST.get("role_public", "").strip()
                    if role not in MembreExploitation.RolePublic.values:
                        role = MembreExploitation.RolePublic.ASSOCIE
                    MembreExploitation.objects.create(
                        user=user, exploitant=exploitant,
                        role_public=role,
                        telephone=request.POST.get(
                            "telephone", "").strip())
                    messages.success(
                        request, gettext("{0} rattaché(e) à l'exploitation.").format(user.get_full_name() or user.username))
        elif action == "retirer":
            # Le compte gérant (propriétaire) n'est pas dans la liste
            # des membres : impossible à retirer — tous les autres
            # comptes rattachés (support inclus) le sont.
            membre = exploitant.membres.filter(
                pk=request.POST.get("membre_id")).first()
            if membre:
                nom = (membre.user.get_full_name()
                       or membre.user.username)
                membre.delete()
                messages.info(request, gettext("{0} n'est plus membre de l'exploitation.").format(nom))
        elif action == "role":
            # Changement du rôle public (associé, collaborateur,
            # salarié, stagiaire) affiché sur la vitrine.
            membre = exploitant.membres.filter(
                pk=request.POST.get("membre_id")).first()
            role = request.POST.get("role_public", "").strip()
            if membre and role in MembreExploitation.RolePublic.values:
                membre.role_public = role
                membre.save(update_fields=["role_public"])
                messages.success(request, gettext("Rôle public mis à jour."))
            else:
                messages.error(request, gettext("Membre ou rôle inconnu."))
        elif action == "support":
            # 🛟 Rattachement du support : l'admin de l'instance
            # rejoint l'équipe avec les mêmes droits que le gérant
            # (sauf la propriété), retirable à tout moment.
            admins = _admins_instance()
            pk_brut = request.POST.get("admin", "").strip()
            admin = None
            if pk_brut:
                admin = next((u for u in admins
                              if str(u.pk) == pk_brut), None)
            if admin is None and len(admins) == 1:
                admin = admins[0]
            if admin is None:
                messages.error(request, gettext("Choisissez le compte support "
                               "à rattacher."))
            elif admin.id == exploitant.user_id:
                messages.error(request, gettext("Le support est déjà le "
                               "gérant de cette exploitation."))
            elif MembreExploitation.objects.filter(
                    user=admin, exploitant=exploitant).exists():
                messages.info(request, gettext("Le support est déjà rattaché "
                              "à cette exploitation."))
            else:
                MembreExploitation.objects.create(
                    user=admin, exploitant=exploitant)
                messages.success(
                    request, gettext("🛟 {0} rattaché(e) au support : mêmes droits que le gérant, retirable à tout moment dans l'équipe.").format(admin.get_full_name() or admin.username))
        return redirect("portal:equipe_manage")
    admins_instance = [
        u for u in _admins_instance()
        if u.id != exploitant.user_id
        and not MembreExploitation.objects.filter(
            user=u, exploitant=exploitant).exists()]
    return render(request, "portal/pro/equipe.html", {
        "exploitant": exploitant,
        "membres": exploitant.membres.select_related("user"),
        "roles_public": MembreExploitation.RolePublic.choices,
        "est_proprietaire": True,
        "admins_instance": admins_instance,
    })


@login_required
@exploitant_requis
def parametres(request):
    """Ancienne page unique de paramètres : redirige vers la rubrique
    « Mon profil » du menu déroulant Paramètres."""
    return redirect("portal:param_rubrique", rubrique="profil")


@login_required
@exploitant_requis
def param_rubrique(request, rubrique):
    """Rubriques indépendantes du menu Paramètres : « Mon profil »
    (compte individuel, tout compte rattaché), « Profil gérant »
    (identité publique du gérant de l'espace — support uniquement),
    « Mon espace » (vitrine publique) et « Messagerie » — ces deux
    dernières réservées au gérant de l'espace et au support (SMTP
    d'envoi des e-mails, passerelle SMS). Chaque page s'enregistre
    séparément."""
    if rubrique not in ("profil", "gerant", "espace", "messagerie"):
        return redirect("portal:param_rubrique", rubrique="profil")
    exploitant = exploitant_actif(request)
    vitrine, _cree = ParametresVitrine.objects.get_or_create(
        exploitant=exploitant)
    est_proprietaire = (exploitant.user_id == request.user.id
                       or request.user.is_superuser)
    if rubrique in ("espace", "messagerie") and not est_proprietaire:
        return redirect("portal:param_rubrique", rubrique="profil")
    if rubrique == "gerant" and not request.user.is_superuser:
        return redirect("portal:param_rubrique", rubrique="profil")
    messagerie = vitrine.messagerie or {}
    form_motdepasse = None
    form_gerant = None

    if request.method == "POST":
        section = request.POST.get("section", "")

        if section == "espace" and rubrique == "espace":
            form_espace = ProfilExploitantForm(request.POST, request.FILES,
                                             instance=exploitant)
            if form_espace.is_valid():
                form_espace.save()
                reseaux = dict(vitrine.reseaux or {})
                url = form_espace.cleaned_data.get("logo_externe", "").strip()
                if url:
                    reseaux["logo_url"] = url
                else:
                    reseaux.pop("logo_url", None)
                forme = (form_espace.cleaned_data.get("logo_forme", "")
                         or "ROND").strip().upper()
                if forme in ("ROND", "CARRE", "ARRONDI"):
                    reseaux["logo_forme"] = forme
                else:
                    reseaux.pop("logo_forme", None)
                for cle in ("site_web", "facebook", "instagram"):
                    valeur = form_espace.cleaned_data.get(cle, "").strip()
                    if valeur:
                        reseaux[cle] = valeur
                    else:
                        reseaux.pop(cle, None)
                vitrine.reseaux = reseaux
                # Modules / blocs optionnels de la vitrine (à propos,
                # horaires, FAQ, carte) : champs texte libres, une
                # entrée par ligne ; un champ vide retire le module.
                modules = {}
                texte_apropos = request.POST.get(
                    "modules_apropos", "").strip()
                if texte_apropos:
                    modules["apropos"] = {"texte": texte_apropos}
                horaires = []
                for ligne_h in request.POST.get(
                        "modules_horaires", "").splitlines():
                    if ":" not in ligne_h:
                        continue
                    jour, heures = ligne_h.split(":", 1)
                    if jour.strip() and heures.strip():
                        horaires.append({"jour": jour.strip(),
                                         "heures": heures.strip()})
                if horaires:
                    modules["horaires"] = horaires
                faq = []
                for ligne_f in request.POST.get(
                        "modules_faq", "").splitlines():
                    if "|" not in ligne_f:
                        continue
                    question, reponse = ligne_f.split("|", 1)
                    if question.strip() and reponse.strip():
                        faq.append({"q": question.strip(),
                                    "r": reponse.strip()})
                if faq:
                    modules["faq"] = faq
                if request.POST.get("modules_carte") == "on":
                    modules["carte"] = True
                vitrine.modules = modules
                vitrine.save()
                if exploitant.siret and not exploitant.siret_valide:
                    messages.warning(
                        request, gettext("Fiche enregistrée, mais le numéro SIRET "
                        "n'est pas valide (14 chiffres attendus) : votre "
                        "vitrine affichera « Producteur particulier »."))
                else:
                    messages.success(request,
                                     gettext("Votre fiche a été mise à jour."))
                return redirect("portal:param_rubrique", rubrique="espace")

        elif section == "profil" and rubrique == "profil":
            resultat = _enregistrer_infos_perso(
                request, "portal:param_rubrique", rubrique="profil")
            if not hasattr(resultat, "is_valid"):
                return resultat

        elif section == "motdepasse" and rubrique == "profil":
            resultat = _enregistrer_mot_de_passe(
                request, "portal:param_rubrique", rubrique="profil")
            if not hasattr(resultat, "is_valid"):
                return resultat
            form_motdepasse = resultat

        elif section == "gerant" and rubrique == "gerant":
            form_gerant = ProfilGerantForm(request.POST)
            if form_gerant.is_valid():
                gerant = exploitant.user
                gerant.first_name = form_gerant.cleaned_data["prenom"]
                gerant.last_name = form_gerant.cleaned_data["nom"]
                gerant.save(update_fields=["first_name", "last_name"])
                profil_gerant, _cree = (
                    ProfilClient.objects.get_or_create(user=gerant))
                profil_gerant.telephone = form_gerant.cleaned_data[
                    "telephone"]
                profil_gerant.photo_url = form_gerant.cleaned_data[
                    "photo_externe"]
                profil_gerant.save()
                messages.success(
                    request, gettext("Profil du gérant mis à jour — la vitrine "
                    "affiche ces informations immédiatement."))
                return redirect("portal:param_rubrique", rubrique="gerant")

        elif section == "messagerie" and rubrique == "messagerie":
            form_messagerie = MessagerieForm(request.POST)
            if form_messagerie.is_valid():
                # On ne conserve que les valeurs renseignées (les champs
                # vides retirent le paramètre correspondant).
                vitrine.messagerie = {
                    cle: valeur for cle, valeur in
                    form_messagerie.cleaned_data.items() if valeur}
                vitrine.save()
                messages.success(
                    request, gettext("Paramètres de messagerie enregistrés.")
                    if vitrine.messagerie.get("email_host")
                    else gettext("Paramètres de messagerie effacés."))
                return redirect("portal:param_rubrique",
                                rubrique="messagerie")

        elif section == "test_email" and rubrique == "messagerie":
            destinataire = request.user.email
            if not destinataire:
                messages.error(request, gettext("Votre compte n'a pas d'adresse "
                               "e-mail : renseignez-la d'abord dans « Mon "
                               "profil », puis revenez tester ici."))
            else:
                connexion = _connexion_email(vitrine)
                expediteur = ((vitrine.messagerie or {}).get("email_from")
                              or settings.DEFAULT_FROM_EMAIL)
                try:
                    django.core.mail.EmailMessage(
                        gettext('[Test] Votre messagerie — {0}').format(
                            exploitant.nom_espace),
                        gettext("Ceci est un e-mail de test envoyé depuis la page "
                        "Messagerie. Si vous le lisez, votre configuration "
                        "SMTP fonctionne : newsletters et annonces "
                        "partiront au nom de votre espace."),
                        expediteur, [destinataire],
                        connection=connexion).send()
                    messages.success(request, gettext('✉️ E-mail de test envoyé à {0} : vérifiez votre boîte de réception (et les indésirables).').format(destinataire))
                except Exception as err:
                    messages.error(request, gettext("❌ Échec de l'envoi de test : {0}").format(str(err)))
            return redirect("portal:param_rubrique", rubrique="messagerie")

        elif section == "test_sms" and rubrique == "messagerie":
            ok, info = envoyer_sms(
                exploitant,
                gettext('Test SMS {0} : votre passerelle SMS fonctionne.').format(exploitant.nom_espace))
            if ok:
                messages.success(request, gettext("📱 SMS de test envoyé ({0}) : il part vers VOTRE numéro Free Mobile configuré dans l'admin.").format(info))
            else:
                messages.error(request, gettext('❌ SMS de test non envoyé ({0}).').format(info))
            return redirect("portal:param_rubrique", rubrique="messagerie")

        if form_motdepasse is None:
            return redirect("portal:param_rubrique", rubrique=rubrique)

    # Affichage de la rubrique (ou re-affichage après erreur de
    # formulaire : on reprend les valeurs initiales).
    if rubrique == "profil":
        profil, _cree = ProfilClient.objects.get_or_create(
            user=request.user)
        form_profil = ProfilPersonnelForm(initial={
            "prenom": request.user.first_name,
            "nom": request.user.last_name,
            "alias": profil.alias,
            "telephone": profil.telephone,
            "photo_externe": profil.photo_url,
        })
        if form_motdepasse is None:
            form_motdepasse = _form_motdepasse(request.user)
        return render(request, "portal/pro/param_profil.html", {
            "exploitant": exploitant,
            "form_profil": form_profil,
            "form_motdepasse": form_motdepasse,
            "photo_google": _photo_google(request.user),
        })

    if rubrique == "gerant":
        gerant = exploitant.user
        if form_gerant is None:
            profil_gerant, _cree = ProfilClient.objects.get_or_create(
                user=gerant)
            form_gerant = ProfilGerantForm(initial={
                "prenom": gerant.first_name,
                "nom": gerant.last_name,
                "telephone": profil_gerant.telephone,
                "photo_externe": profil_gerant.photo_url,
            })
        return render(request, "portal/pro/param_gerant.html", {
            "exploitant": exploitant,
            "gerant": gerant,
            "form_gerant": form_gerant,
        })

    if rubrique == "espace":
        reseaux = dict(vitrine.reseaux or {})
        nb_equipe_hors_support = exploitant.membres.filter(user__is_superuser=False).count() + 1
        form_espace = ProfilExploitantForm(
            instance=exploitant,
            initial={"logo_externe": reseaux.get("logo_url", ""),
                     "logo_forme": reseaux.get("logo_forme", "ROND"),
                     "site_web": reseaux.get("site_web", ""),
                     "facebook": reseaux.get("facebook", ""),
                     "instagram": reseaux.get("instagram", "")})
        return render(request, "portal/pro/param_ferme.html", {
            "exploitant": exploitant,
            "form_espace": form_espace,
            "vitrine": vitrine,
            "modules_vitrine": vitrine.modules or {},
            "nb_equipe_hors_support": nb_equipe_hors_support,
        })

    form_messagerie = MessagerieForm(initial=messagerie)
    return render(request, "portal/pro/param_messagerie.html", {
        "exploitant": exploitant,
        "form_messagerie": form_messagerie,
        "est_proprietaire": est_proprietaire,
    })


def _envoyer_confirmation_commande(commande, request):
    """M2 du diagnostic : e-mail de confirmation au client dès que sa
    commande est enregistrée (order_create). Jamais bloquant : la
    commande est déjà en base, un échec d'envoi n'entraîne qu'un
    avertissement journalisé (le producteur recontacte de toute
    façon son client pour valider). Expédié via la messagerie SMTP
    de l'exploitation si elle est configurée, sinon le backend du
    serveur (console sans EMAIL_HOST)."""
    if not commande.email_client:
        return
    exploitant = commande.exploitant
    vitrine = ParametresVitrine.objects.filter(
        exploitant=exploitant).first()
    lignes = "\n".join(
        gettext('  - {0} × {1} ({2} €/u)').format(l.produit.nom, l.quantite, l.prix_unitaire)
        for l in commande.lignes.select_related("produit"))
    corps = (gettext('Bonjour {0},\n\nVotre commande pour {1} est bien enregistrée (n° {2}).\nLe producteur va la valider et vous recontactera en cas de besoin.\n\nRécapitulatif :\n{3}\n\nTotal : {4} €\n').format(commande.nom_client, exploitant.nom_espace, commande.pk, lignes, commande.total))
    if commande.date_livraison:
        corps += (gettext('Livraison souhaitée le : {0:%d/%m/%Y}\n').format(commande.date_livraison))
    point = commande.point_livraison
    if point:
        adresse_point = ", ".join(
            m for m in (point.adresse,
                        f"{point.code_postal} {point.ville}".strip())
            if m)
        corps += (gettext('Point de retrait : {0}{1}\n').format(point.nom, ( gettext(' — {0}').format(adresse_point) if adresse_point else '' )))
    if commande.note:
        corps += gettext('Votre note : {0}\n').format(commande.note)
    corps += (gettext('\nMerci de votre confiance !\n{0}').format(exploitant.nom_espace))
    expediteur = (((vitrine.messagerie if vitrine else None) or {})
                  .get("email_from")) or settings.DEFAULT_FROM_EMAIL
    connexion = _connexion_email(vitrine) if vitrine else None
    try:
        django.core.mail.EmailMessage(
            gettext('[{0}] Votre commande est enregistrée').format(exploitant.nom_espace),
            corps, expediteur, [commande.email_client],
            connection=connexion).send()
        messages.info(request, gettext("✉️ Un e-mail de confirmation vous a "
                      "été envoyé."))
    except Exception as err:
        logger.warning(
            "Confirmation de commande n° %s non envoyée à %s : %s",
            commande.pk, commande.email_client, err)


def _connexion_email(vitrine):
    """Connexion SMTP propre à l'exploitation (page Paramètres) :
    retourne None pour utiliser le backend par défaut du serveur
    (console si EMAIL_HOST n'est pas configuré)."""
    m = vitrine.messagerie or {}
    if not m.get("email_host"):
        return None
    try:
        port = int(m.get("email_port") or 25)
    except (TypeError, ValueError):
        port = 25
    return django.core.mail.get_connection(
        host=m["email_host"], port=port,
        username=m.get("email_user") or None,
        password=m.get("email_password") or None,
        use_tls=bool(m.get("email_tls")), fail_silently=False)


@login_required
@exploitant_requis
def publications_manage(request):
    """Ancienne page unique : redirige vers la rubrique Newsletter du
    menu déroulant Publications."""
    return redirect("portal:pub_rubrique", rubrique="newsletter")


@login_required
@exploitant_requis
def pub_rubrique(request, rubrique):
    """Rubriques indépendantes du menu Publications : « Newsletter »
    (bulletins de récolte) et « Annonces » ponctuelles — création,
    suppression et diffusion aux clients (e-mail des comptes clients
    ET des commandes sans compte qui en ont laissé un)."""
    if rubrique not in ("newsletter", "annonces"):
        return redirect("portal:pub_rubrique", rubrique="newsletter")
    exploitant = exploitant_actif(request)
    nb_destinataires = (exploitant.commandes.exclude(email_client="")
                        .values("email_client").distinct().count())

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "bulletin" and rubrique == "newsletter":
            form_b = BulletinForm(request.POST, exploitant=exploitant)
            if form_b.is_valid():
                bulletin = form_b.save(commit=False)
                bulletin.exploitant = exploitant
                bulletin.save()
                messages.success(request, gettext('Newsletter « {0} » créée.').format(bulletin.objet))
                return redirect("portal:pub_rubrique",
                                rubrique="newsletter")
        elif action == "annonce" and rubrique == "annonces":
            form_a = AnnonceForm(request.POST)
            if form_a.is_valid():
                annonce = form_a.save(commit=False)
                annonce.exploitant = exploitant
                annonce.save()
                messages.success(request, gettext('Annonce « {0} » créée.').format(annonce.objet))
                return redirect("portal:pub_rubrique", rubrique="annonces")
        elif action == "diffuser":
            modele = (Bulletin
                      if request.POST.get("type") == "bulletin"
                      else Annonce)
            publication = modele.objects.filter(
                exploitant=exploitant,
                pk=request.POST.get("publication_id"),
                envoye_le__isnull=True).first()
            if publication is None:
                messages.error(request, gettext("Publication introuvable ou déjà "
                               "diffusée."))
            else:
                vitrine, _cree = ParametresVitrine.objects.get_or_create(
                    exploitant=exploitant)
                connexion = _connexion_email(vitrine)
                expediteur = ((vitrine.messagerie or {}).get("email_from")
                              or settings.DEFAULT_FROM_EMAIL)
                destinataires = list(
                    exploitant.commandes.exclude(email_client="")
                    .values_list("email_client", flat=True).distinct())
                envoyes, echecs = 0, []
                for email in destinataires:
                    try:
                        message = django.core.mail.EmailMessage(
                            f"[{exploitant.nom_espace}] {publication.objet}",
                            publication.corps, expediteur, [email],
                            connection=connexion)
                        message.send()
                        envoyes += 1
                    except Exception:
                        echecs.append(email)
                publication.envoye_le = timezone.now()
                publication.save()
                message = (gettext('Diffusion terminée : {0} envoi(s) vers les clients ayant un e-mail.').format(envoyes))
                if echecs:
                    message += gettext(' Échecs : {0}.').format(', '.join(echecs))
                messages.success(request, message)
        elif action == "supprimer":
            for modele in (Bulletin, Annonce):
                objet = modele.objects.filter(
                    exploitant=exploitant,
                    pk=request.POST.get("publication_id")).first()
                if objet:
                    objet.delete()
                    messages.info(request, gettext("Publication supprimée."))
                    break
        return redirect("portal:pub_rubrique", rubrique=rubrique)

    if rubrique == "newsletter":
        return render(request, "portal/pro/pub_newsletter.html", {
            "exploitant": exploitant,
            "bulletins": (exploitant.bulletins.order_by(
                "-id").select_related("semaine")),
            "form_bulletin": BulletinForm(exploitant=exploitant),
            "nb_destinataires": nb_destinataires,
        })
    return render(request, "portal/pro/pub_annonces.html", {
        "exploitant": exploitant,
        "annonces": exploitant.annonces.order_by("-id"),
        "form_annonce": AnnonceForm(),
        "nb_destinataires": nb_destinataires,
    })


# ---- Fenêtre « Donner mon avis » (mentions légales, section retours) ----

from .forms import RetourUtilisateurForm  # noqa: E402
from .models import RetourUtilisateur  # noqa: E402


def _retour_form_initial(request):
    """Formulaire de retour pré-rempli d'après le mode de NAVIGATION
    courant : gérant de l'espace pro actif (avec son activité) en
    navigation pro, client connecté en navigation publique — même si
    le compte gère aussi un espace —, visiteur sans compte sinon."""
    if not request.user.is_authenticated:
        return RetourUtilisateurForm(
            initial={"profil": RetourUtilisateur.Profil.VISITEUR})
    espace = espace_actif(request)
    if espace is not None:
        return RetourUtilisateurForm(
            initial={"profil": RetourUtilisateur.Profil.GERANT,
                     "activite": espace.activite,
                     "email": request.user.email})
    return RetourUtilisateurForm(
        initial={"profil": RetourUtilisateur.Profil.CLIENT,
                 "email": request.user.email})


def retour_create(request):
    """Réception de la fenêtre « Donner mon avis », présente sur
    TOUTES les pages : l'utilisateur reste sur la page courante
    (champ « suivant »), la fenêtre se rouvre avec les valeurs
    saisies en cas d'erreur (transitoire en session). Retour
    d'usage segmenté par profil — et par activité pour les gérants.
    Honeypot : un robot qui remplit le champ invisible repart avec
    un merci, sans rien écrire en base."""
    if request.method != "POST":
        return redirect("portal:mentions_legales")
    # Rester sur la page courante : chemin relatif interne seulement.
    suivant = request.POST.get("suivant") or ""
    if not suivant.startswith("/") or suivant.startswith("//"):
        suivant = reverse("portal:mentions_legales")
    form = RetourUtilisateurForm(request.POST)
    if form.is_valid():
        if not form.cleaned_data.get("piege"):
            form.save()
        messages.success(request, gettext("✅ Merci ! Votre retour est "
                          "enregistré — il oriente directement la "
                          "feuille de route."))
        return redirect(suivant)
    # Erreur : les valeurs saisies reprennent le temps d'un
    # ré-affichage (transitoire en session), la fenêtre se rouvre.
    request.session["mppl_retour_form"] = {
        champ: request.POST.get(champ, "")
        for champ in ("profil", "activite", "axe", "message",
                      "email", "page")}
    messages.warning(request, gettext("Votre retour n'a pas pu être "
                     "enregistré : vérifiez la fenêtre « Donner mon "
                     "avis »."))
    separateur = "&" if "?" in suivant else "?"
    return redirect(suivant + separateur + "avis=1")
