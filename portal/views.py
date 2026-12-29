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
from django.utils.translation import gettext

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
        messages.success(request, "Bienvenue ! Votre compte client est "
                                  "prêt : commandez vos producteurs "
                                  "locaux.")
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
            messages.success(request, "Vous continuez en Localien : "
                             "vos commandes sont passées à votre nom.")
            return redirect("portal:my_orders")
        try:
            pk = int(request.POST.get("espace", "0"))
        except (TypeError, ValueError):
            pk = 0
        for ex, _role in espaces:
            if ex.pk == pk:
                request.session["mppl_espace_actif"] = pk
                return redirect("portal:dashboard")
        messages.error(request, "Espace introuvable : choisissez dans "
                       "la liste.")
        return redirect("portal:choix_espace_pro")
    return render(request, "portal/choix_espace_pro.html", {
        "espaces": [{
            "exploitant": ex,
            "role_libelle": ("Gérant·e / propriétaire"
                             if role == "GERANT" else "Compte rattaché"),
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
                    request, "Espace actif : " + exploitant.nom_espace + ".")
                return redirect("portal:dashboard")
        messages.error(request, "Espace introuvable.")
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
    messages.success(request, "Retour en grand public : vos commandes "
                     "sont passées à votre nom (alias).")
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
            raise Http404("Export XLSX indisponible : openpyxl absent.")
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
        raise Http404("Export ODS indisponible : odfpy absent.")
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
        messages.error(request, "Votre compte gère un espace pro : "
                       "contactez l'admin de l'instance pour sa "
                       "suppression (les clients de l'espace doivent "
                       "rester informés).")
        return redirect("portal:profil_client")
    if request.method != "POST":
        return redirect("portal:confidentialite")
    if request.POST.get("confirmation", "").strip().upper() != "SUPPRIMER":
        messages.error(request, "Tapez SUPPRIMER dans le champ de "
                       "confirmation pour valider.")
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
    messages.success(request, "Votre compte est supprimé. Vos commandes "
                     "passées sont conservées chez les producteurs, "
                     "anonymisées. À bientôt !")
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
        "activites": [(code, gettext(libelle))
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
    raise Http404("Marché ou boutique de producteurs inconnu.")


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
        return ("du " + lundi_pub.strftime("%d/%m")
                + " au " + fin.strftime("%d/%m"))
    return "semaine du " + lundi_pub.strftime("%d/%m/%Y")


def _distance_m(lat1, lon1, lat2, lon2):
    """Distance approximative en mètres entre deux positions
    (formule de l'haversine, précision largement suffisante pour
    repérer des doublons de marqueurs sur la carte)."""
    rl1, rl2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((rl2 - rl1) / 2) ** 2
         + math.cos(rl1) * math.cos(rl2)
         * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(a))


JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi",
            "samedi", "dimanche"]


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
                    return "ce soir"
                return "aujourd'hui"
            if delta == 1 and c.point_livraison_id is not None:
                return "demain"
            if c.point_livraison_id is not None:
                return "ce " + JOURS_FR[c.jour]
    types = set(exploitant.points_livraison
                .values_list("type_point", flat=True))
    if exploitant.activite == Exploitant.Activite.RESTAURANT:
        return "au restaurant"
    if exploitant.activite == Exploitant.Activite.VITICULTEUR:
        # Viticulteur : le caveau prime, les marchés complètent.
        if "BOUTIQUE" in types and "MARCHE" in types:
            return "au caveau et sur les marchés"
        if "BOUTIQUE" in types:
            return "au caveau"
        if "MARCHE" in types:
            return "sur les marchés"
        return "au domaine"
    if "MARCHE" in types and "BOUTIQUE" in types:
        return "en boutique et sur les marchés"
    if "MARCHE" in types:
        return "sur les marchés"
    if "BOUTIQUE" in types:
        return "en boutique"
    return "sur l'exploitation"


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
                   if ligne.produit.categorie else "Autres produits")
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
    gerant = _membre(exploitant.user, "Gérant")
    equipe = [_membre(m.user, m.get_role_public_display())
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
        messages.info(request, f"{exploitant.nom_espace} retiré de vos "
                       "favoris.")
    else:
        Favori.objects.create(user=request.user, exploitant=exploitant,
                              nature=nature)
        libelle = dict(Favori.Nature.choices).get(nature, "")
        messages.success(request, f"{exploitant.nom_espace} ajouté à vos "
                         f"favoris ⭐ ({libelle.lower()})")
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
        "txt": (f"{c.get_jour_display()} "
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
