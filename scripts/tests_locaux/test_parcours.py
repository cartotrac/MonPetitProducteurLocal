#!/usr/bin/env python3
"""Tests à froid des parcours clés du portail (volet « docs & qualité »).

Reconstruit une base sqlite jetable (schéma portal via schema_editor :
la migration 0001 de portal est spécifique PostgreSQL, on la marque
« appliquée » puis on crée les tables directement), y sème deux espaces
(maraîcher et foodtruck) et vérifie de bout en bout :

  1. vitrine publique (carte du moment, bloc « Nous trouver ») ;
  2. commande client + e-mail de confirmation (jamais bloquant) ;
  3. panier passé en « prêt » + notification e-mail au client ;
  4. page de recherche (données de la carte présentes, clustering câblé) ;
  5. photo quotidienne des statistiques (13 colonnes) ;
  6. géocodage serveur à l'adresse + commande de rattrapage ;
  7. panier livré (e-mail « livraison faite »), annulation producteur ;
  8. validation / refus d'une commande, annulation côté client.

Usage, depuis la racine du dépôt (dépendances requirements.txt incluses) :

    python3 scripts/tests_locaux/test_parcours.py

Aucun accès réseau, aucune écriture hors du dossier du script : la base
sqlite et les e-mails restent locaux. Code de sortie : 0 si tout passe,
1 sinon (chaque échec affiché par « KO »).
"""
import datetime
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
CHEMIN_ICI = os.path.dirname(os.path.abspath(__file__))
if RACINE not in sys.path:
    sys.path.insert(0, RACINE)
if CHEMIN_ICI not in sys.path:
    sys.path.insert(0, CHEMIN_ICI)
os.environ.setdefault("DJANGO_DEBUG", "1")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings_test")

import django  # noqa: E402

django.setup()

# ------------------------------------------------------------ base jetable
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
import django.db.models as dm  # noqa: E402

BASE = os.path.join(CHEMIN_ICI, "base_test.sqlite3")
if os.path.exists(BASE):
    os.remove(BASE)

call_command("migrate", "contenttypes", interactive=False, verbosity=0)
call_command("migrate", "auth", interactive=False, verbosity=0)
call_command("migrate", "sessions", interactive=False, verbosity=0)
call_command("migrate", "sites", interactive=False, verbosity=0)
call_command("migrate", "admin", interactive=False, verbosity=0)
call_command("migrate", "portal", "--fake", interactive=False, verbosity=0)

import importlib  # noqa: E402

with connection.schema_editor() as se:
    for module_nom in ("portal.models", "allauth.account.models",
                      "allauth.socialaccount.models"):
        module = importlib.import_module(module_nom)
        for nom in dir(module):
            obj = getattr(module, nom)
            if (isinstance(obj, type) and issubclass(obj, dm.Model)
                    and obj.__module__ == module_nom):
                se.create_model(obj)

from django.contrib.sites.models import Site  # noqa: E402

Site.objects.get_or_create(pk=1, defaults=dict(domain="example.com",
                                               name="example"))

# ------------------------------------------------------------------ seeds
from decimal import Decimal  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core import mail  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402
from portal.models import (Categorie, Carte, CreneauLivraison,  # noqa: E402
                           Exploitant, LigneCarte, Panier, ParametresVitrine,
                           PointLivraison, Produit)

OK, KO = [], []


def check(nom, cond, info=""):
    (OK if cond else KO).append(
        nom + (" :: " + str(info) if info and not cond else ""))


User = get_user_model()

# Un espace maraîcher et un foodtruck, chacun avec produit commandable,
# carte active, point géolocalisé et créneau récurrent.
SEEDS = [("ferme", "MARAICHER", "Ferme des Tests", 43.60, 2.15),
         ("truck", "FOODTRUCK", "Camion des Tests", 43.61, 2.16)]
for login, activite, nom_espace, lat, lon in SEEDS:
    u = User.objects.create_user(username=login, password="pw12345!",
                                 email=f"{login}@example.fr")
    e = Exploitant.objects.create(
        user=u, nom_espace=nom_espace, slug=login, activite=activite,
        visible=True, ville="Castres", code_postal="81100",
        telephone="0563221100", latitude=lat, longitude=lon)
    cat = Categorie.objects.create(exploitant=e, nom="Cat", position=1)
    prod = Produit.objects.create(exploitant=e, categorie=cat,
                                  nom="Article", prix=Decimal("3.00"),
                                  actif=True)
    carte = Carte.objects.create(exploitant=e, nom="Carte du moment",
                                 statut=Carte.Statut.ACTIVE)
    LigneCarte.objects.create(carte=carte, produit=prod,
                              prix=Decimal("3.00"))
    pt = PointLivraison.objects.create(
        exploitant=e, nom="Point principal", type_point="MARCHE",
        adresse="Place de la Mairie", ville="Castres",
        code_postal="81100", latitude=lat, longitude=lon)
    CreneauLivraison.objects.create(
        exploitant=e, point_livraison=pt, jour=3,
        heure_debut=datetime.time(10, 0), heure_fin=datetime.time(12, 0),
        frequence=CreneauLivraison.Frequence.HEBDO)
    if login == "ferme":
        e.description = ("Ferme maraîchère de test : légumes de saison "
                         "cultivés en agriculture raisonnée.")
        e.save()
    v, _ = ParametresVitrine.objects.get_or_create(exploitant=e)
    v.modules = {"carte": True}
    if login == "ferme":
        v.reseaux = {"site_web": "https://ferme.example.fr"}
    v.save()

# ------------------------------------------------- 1. vitrines publiques
c = Client()
for login, activite, nom_espace, *_ in SEEDS:
    r = c.get(f"/exploitant/{login}/")
    html = r.content.decode()
    check(f"[{login}] vitrine 200", r.status_code == 200, r.status_code)
    check(f"[{login}] carte du moment", "Carte du moment" in html)
    check(f"[{login}] bloc Nous trouver", "vitrine-points-geo" in html)
    check(f"[{login}] créneau bandeau", "Point principal" in html)

# --------------------------- 2. commande + e-mail de confirmation (M2)
r = c.get("/commander/ferme/")
cle = re.search(r'name="((?:qty_|carte_)[^"]+)"',
                r.content.decode()).group(1)
mail.outbox = []
r = c.post("/commander/ferme/", {
    cle: "2", "nom_client": "Camille Client",
    "email_client": "camille@example.fr",
    "telephone_client": "0612345678",
    "date_livraison": str(timezone.localdate() + datetime.timedelta(days=3)),
    "point_livraison": str(PointLivraison.objects.get(
        exploitant__slug="ferme").pk)})
check("commande créée", Panier.objects.count() == 0
      and __import__("portal.models", fromlist=["Commande"]).Commande
      .objects.exists(), r.status_code)
check("e-mail de confirmation parti", len(mail.outbox) == 1,
      len(mail.outbox))
if mail.outbox:
    check("confirmation : récap produit", "Article" in mail.outbox[0].body)
    check("confirmation : total", "6.00" in mail.outbox[0].body)

# ----------------------------------- 3. panier « prêt » + notification
from portal.models import Commande  # noqa: E402

e_ferme = Exploitant.objects.get(slug="ferme")
prod = Produit.objects.filter(exploitant=e_ferme).first()
panier = Panier.objects.create(
    exploitant=e_ferme, nom_client="Camille Client",
    email_client="camille@example.fr", telephone_client="0612345678",
    numero=Panier.prochain_numero(e_ferme, timezone.localdate()),
    date_livraison=timezone.localdate(), statut=Panier.Statut.PREPARATION,
    total=Decimal("6.00"))
from portal.models import LignePanier  # noqa: E402

LignePanier.objects.create(panier=panier, produit=prod,
                           quantite=Decimal("2"),
                           prix_unitaire=Decimal("3.00"))
c_pro = Client()
c_pro.login(username="ferme", password="pw12345!")
mail.outbox = []
r = c_pro.post(f"/espace-paniers/{panier.pk}/", {
    "action": "statut", "statut": "PRET"})
panier.refresh_from_db()
check("panier passé en prêt", panier.statut == Panier.Statut.PRET,
      panier.statut)
check("notification e-mail au client", len(mail.outbox) == 1,
      len(mail.outbox))
if mail.outbox:
    check("notification : adresse du client",
          mail.outbox[0].to == ["camille@example.fr"], mail.outbox[0].to)
    check("notification : contenu panier",
          "panier" in mail.outbox[0].subject.lower()
          or "panier" in mail.outbox[0].body.lower(),
          mail.outbox[0].subject)

# --------------------------------------------- 4. page de recherche (L4)
r = c.get("/recherche/")
html = r.content.decode()
check("recherche 200", r.status_code == 200, r.status_code)
check("clustering câblé (CDN)", "leaflet.markercluster" in html)
m = re.search(r'<script[^>]*id="donnees-carte"[^>]*>(.*?)</script>',
              html, re.S)
check("données de la carte présentes", m is not None)
if m:
    import json  # noqa: E402

    donnees = json.loads(m.group(1))
    localises = [d for d in donnees if d.get("latitude") is not None]
    check("marqueurs géolocalisés", len(localises) >= 1, len(localises))

# ------------------------------------------------------- échec SMTP doux
from portal import views  # noqa: E402


class MailCasse:
    def __init__(self, *a, **k):
        pass

    def send(self):
        raise RuntimeError("SMTP down")


mail_orig = views.django.core.mail.EmailMessage
views.django.core.mail.EmailMessage = MailCasse
mail.outbox = []
r = c.post("/commander/ferme/", {
    cle: "1", "nom_client": "Client Sans SMTP",
    "email_client": "sans-smtp@example.fr",
    "telephone_client": "0611223344",
    "date_livraison": str(timezone.localdate() + datetime.timedelta(days=4)),
    "point_livraison": str(PointLivraison.objects.get(
        exploitant__slug="ferme").pk)})
views.django.core.mail.EmailMessage = mail_orig
check("échec SMTP : commande créée quand même",
      Commande.objects.count() == 2, Commande.objects.count())

# ------------------------------------- 5. photo quotidienne enrichie (O2)
from portal.models import StatistiqueQuotidienne  # noqa: E402

StatistiqueQuotidienne.objects.all().delete()
r = c.get("/")
check("accueil 200", r.status_code == 200, r.status_code)
auj = timezone.localdate()
try:
    stats = StatistiqueQuotidienne.objects.get(date=auj)
except StatistiqueQuotidienne.DoesNotExist:
    stats = None
check("photo du jour créée", stats is not None)
if stats:
    check("photo : nb_producteurs == 2", stats.nb_producteurs == 2,
          stats.nb_producteurs)
    check("photo : nb_pros_reels == 2", stats.nb_pros_reels == 2,
          stats.nb_pros_reels)
    check("photo : nb_restauration == 1", stats.nb_restauration == 1,
          stats.nb_restauration)
    check("photo : nb_marches >= 1", (stats.nb_marches or 0) >= 1,
          stats.nb_marches)
r = c.get("/recherche/")
check("recherche 200 (photo partagée)", r.status_code == 200,
      r.status_code)

# ---------------------------------------- 6. géocodage serveur (O6, lot 7)
from portal import views as vues  # noqa: E402

APPELS = []
COORD = (43.7, 1.9)


def geo_faux(adresse, ville, code_postal, timeout=4):
    APPELS.append((adresse, ville, code_postal))
    return COORD


vues.geocoder_adresse = geo_faux
c_pro.post("/points-livraison/", {
    "action": "point_creer", "nom": "Point géocodé",
    "type_point": "MARCHE", "adresse": "1 rue Neuve",
    "ville": "Castres", "code_postal": "81100"})
pt_geo = PointLivraison.objects.filter(nom="Point géocodé").first()
check("géocodage : point créé", pt_geo is not None)
check("géocodage : position déduite",
      pt_geo is not None and (pt_geo.latitude, pt_geo.longitude) == COORD,
      (pt_geo.latitude, pt_geo.longitude) if pt_geo else None)
# Un point déjà positionné n'est JAMAIS re-géocodé.
APPELS.clear()
pt_fixe = PointLivraison.objects.filter(
    exploitant__slug="ferme").first()
PointLivraison.objects.filter(pk=pt_fixe.pk).update(latitude=10.0,
                                                    longitude=20.0)
c_pro.post("/points-livraison/", {
    "action": "point_modifier", "pk": pt_fixe.pk,
    "nom": pt_fixe.nom, "type_point": pt_fixe.type_point,
    "adresse": pt_fixe.adresse, "ville": pt_fixe.ville,
    "code_postal": pt_fixe.code_postal})
pt_fixe.refresh_from_db()
check("géocodage : point localisé intact",
      (pt_fixe.latitude, pt_fixe.longitude) == (10.0, 20.0),
      (pt_fixe.latitude, pt_fixe.longitude))
check("géocodage : pas de re-géocodage", len(APPELS) == 0, APPELS)

# --------------------------- 7. commande sans e-mail : rien ne part
mail.outbox = []
r = c.post("/commander/ferme/", {
    cle: "1", "nom_client": "Client Sans Mail",
    "telephone_client": "0699887766",
    "date_livraison": str(timezone.localdate() + datetime.timedelta(days=5)),
    "point_livraison": str(PointLivraison.objects.filter(
        exploitant__slug="ferme").first().pk)})
check("commande sans e-mail créée", Commande.objects.count() == 3,
      Commande.objects.count())
check("aucun e-mail sans adresse", len(mail.outbox) == 0, len(mail.outbox))

# ------------------------- 8. livraison faite : dernier e-mail (LIVRE)
mail.outbox = []
r = c_pro.post(f"/espace-paniers/{panier.pk}/", {
    "action": "statut", "statut": "LIVRE"})
panier.refresh_from_db()
check("panier passé en livré", panier.statut == Panier.Statut.LIVRE,
      panier.statut)
check("e-mail « livraison faite » parti", len(mail.outbox) == 1,
      len(mail.outbox))
if mail.outbox:
    check("livraison : destinataire client",
          mail.outbox[0].to == ["camille@example.fr"], mail.outbox[0].to)
    check("livraison : remerciement",
          "merci" in mail.outbox[0].body.lower()
          or "livre" in mail.outbox[0].body.lower(),
          mail.outbox[0].subject)

# ------------------- 9. annulation producteur : panier + commande liée
cmd_annul = Commande.objects.create(
    exploitant=e_ferme, nom_client="Léa Liée",
    email_client="lea@example.fr", telephone_client="0655443322",
    date_livraison=timezone.localdate(),
    statut=Commande.Statut.VALIDEE, total=Decimal("3.00"))
panier_annul = Panier.objects.create(
    exploitant=e_ferme, nom_client="Léa Liée",
    email_client="lea@example.fr", telephone_client="0655443322",
    numero=Panier.prochain_numero(e_ferme, timezone.localdate()),
    date_livraison=timezone.localdate(),
    statut=Panier.Statut.PREPARATION, commande=cmd_annul,
    total=Decimal("3.00"))
mail.outbox = []
r = c_pro.post(f"/espace-paniers/{panier_annul.pk}/", {
    "action": "annuler", "motif": "Plus de stock cette semaine."})
panier_annul.refresh_from_db()
cmd_annul.refresh_from_db()
check("annulation : panier annulé",
      panier_annul.statut == Panier.Statut.ANNULE, panier_annul.statut)
check("annulation : motif conservé",
      "stock" in panier_annul.motif_annulation, panier_annul.motif_annulation)
check("annulation : commande repassée annulée",
      cmd_annul.statut == Commande.Statut.ANNULEE, cmd_annul.statut)
check("annulation : imputée au producteur",
      cmd_annul.annulee_par == Commande.AnnulationPar.PRODUCTEUR,
      cmd_annul.annulee_par)
check("annulation : e-mail PANIER_ANNULE au client",
      len(mail.outbox) == 1 and mail.outbox[0].to == ["lea@example.fr"],
      [m.to for m in mail.outbox])
if mail.outbox:
    check("annulation : motif dans l'e-mail",
          "stock" in mail.outbox[0].body.lower(), mail.outbox[0].subject)
# Un panier déjà livré ne peut PAS être annulé (garde-fou du statut).
r = c_pro.post(f"/espace-paniers/{panier.pk}/", {
    "action": "annuler", "motif": "trop tard"})
panier.refresh_from_db()
check("annulation refusée si hors préparation",
      panier.statut == Panier.Statut.LIVRE, panier.statut)

# ------------------------- 10. commande geocoder_points (O6, rattrapage)
from portal.management.commands import geocoder_points  # noqa: E402
from portal import geocodage  # noqa: E402

APPELS_CMD = []


def geo_cmd(adresse, ville, code_postal, timeout=4):
    APPELS_CMD.append((adresse, ville, code_postal))
    return (43.85, 2.05)


geocoder_points.geocoder_adresse = geo_cmd
pt_sans_pos = PointLivraison.objects.create(
    exploitant=e_ferme, nom="Marché du rattrapage",
    type_point="MARCHE", adresse="Avenue de la Gare",
    ville="Castres", code_postal="81100")  # volontairement sans lat/lon
pt_sans_adr = PointLivraison.objects.create(
    exploitant=e_ferme, nom="Point muet", type_point="AUTRE")
from io import StringIO  # noqa: E402

sortie = StringIO()
call_command("geocoder_points", stdout=sortie, verbosity=0)
pt_sans_pos.refresh_from_db()
pt_sans_adr.refresh_from_db()
pt_fixe2 = PointLivraison.objects.get(nom="Point principal",
                                      exploitant__slug="ferme")
bilan_txt = sortie.getvalue()
check("geocoder_points : point géocodé",
      (pt_sans_pos.latitude, pt_sans_pos.longitude) == (43.85, 2.05),
      (pt_sans_pos.latitude, pt_sans_pos.longitude))
check("geocoder_points : appel à l'adresse",
      len(APPELS_CMD) == 1 and APPELS_CMD[0][1] == "Castres", APPELS_CMD)
check("geocoder_points : point sans adresse ignoré",
      pt_sans_adr.latitude is None and pt_sans_adr.longitude is None,
      (pt_sans_adr.latitude, pt_sans_adr.longitude))
check("geocoder_points : point localisé intact",
      (pt_fixe2.latitude, pt_fixe2.longitude) == (43.60, 2.15),
      (pt_fixe2.latitude, pt_fixe2.longitude))
check("geocoder_points : bilan affiché",
      "geocode" in bilan_txt.replace("é", "e").lower(), bilan_txt[:80])

# ------------------- 11. validation commande par le producteur (M2)
cmd_val = Commande.objects.get(email_client="sans-smtp@example.fr",
                               statut=Commande.Statut.NOUVELLE)
paniers_avant = Panier.objects.count()
mail.outbox = []
r = c_pro.post(f"/espace-commandes/{cmd_val.pk}/decision/",
               {"action": "validate"})
cmd_val.refresh_from_db()
panier_val = cmd_val.paniers.first()
check("validation : commande validée",
      cmd_val.statut == Commande.Statut.VALIDEE, cmd_val.statut)
check("validation : panier créé et lié",
      panier_val is not None and Panier.objects.count() == paniers_avant + 1,
      Panier.objects.count() - paniers_avant)
if panier_val:
    check("validation : panier en préparation",
          panier_val.statut == Panier.Statut.PREPARATION,
          panier_val.statut)
    check("validation : total repris",
          panier_val.total == Decimal("3.00"), panier_val.total)
    check("validation : point de retrait figé",
          panier_val.point_nom == "Point principal", panier_val.point_nom)
    check("validation : numéro unique du jour",
          panier_val.numero > 0, panier_val.numero)
check("validation : e-mail de confirmation parti",
      len(mail.outbox) == 1 and mail.outbox[0].to
      == ["sans-smtp@example.fr"], [m.to for m in mail.outbox])
if mail.outbox:
    check("validation : n° de panier dans l'e-mail",
          str(panier_val.numero) in mail.outbox[0].body,
          mail.outbox[0].subject)

# -------------------------- 12. refus de commande : motif obligatoire
cmd_refus = Commande.objects.get(nom_client="Client Sans Mail")
paniers_avant = Panier.objects.count()
mail.outbox = []
r = c_pro.post(f"/espace-commandes/{cmd_refus.pk}/decision/",
               {"action": "refuse"})  # sans motif : doit être refusé
cmd_refus.refresh_from_db()
check("refus sans motif : commande inchangée",
      cmd_refus.statut == Commande.Statut.NOUVELLE, cmd_refus.statut)
r = c_pro.post(f"/espace-commandes/{cmd_refus.pk}/decision/",
               {"action": "refuse", "motif_refus_libre":
                "Récolte emportée par le gel."})
cmd_refus.refresh_from_db()
check("refus : commande refusée",
      cmd_refus.statut == Commande.Statut.REFUSEE, cmd_refus.statut)
check("refus : motif visible par le client",
      "gel" in cmd_refus.motif_refus, cmd_refus.motif_refus)
check("refus : aucun panier créé",
      Panier.objects.count() == paniers_avant, Panier.objects.count())

# -------------------- 13. côté client : « Mes commandes » (annulation)
u_cli = User.objects.create_user(username="client", password="pw12345!",
                                 email="client@example.fr")
cmd_cli = Commande.objects.create(
    exploitant=e_ferme, client=u_cli, nom_client="Client Compte",
    email_client="client@example.fr",
    date_livraison=timezone.localdate(),
    statut=Commande.Statut.NOUVELLE, total=Decimal("3.00"))
cmd_cli2 = Commande.objects.create(
    exploitant=e_ferme, client=u_cli, nom_client="Client Compte",
    email_client="client@example.fr",
    date_livraison=timezone.localdate(),
    statut=Commande.Statut.VALIDEE, total=Decimal("3.00"))
c_cli = Client()
c_cli.login(username="client", password="pw12345!")
r = c_cli.post(f"/mes-commandes/{cmd_cli.pk}/annuler/",
               {"motif": "Finalement absent ce jour-là."})
cmd_cli.refresh_from_db()
check("client : commande annulée",
      cmd_cli.statut == Commande.Statut.ANNULEE, cmd_cli.statut)
check("client : annulation imputée au client",
      cmd_cli.annulee_par == Commande.AnnulationPar.CLIENT,
      cmd_cli.annulee_par)
check("client : motif enregistré",
      "absent" in cmd_cli.motif_annulation, cmd_cli.motif_annulation)
# Garde-fou : une commande déjà validée par le producteur n'est plus
# annulable côté client (elle est devenue un panier en préparation).
r = c_cli.post(f"/mes-commandes/{cmd_cli2.pk}/annuler/",
                {"motif": "trop tard"})
cmd_cli2.refresh_from_db()
check("client : commande validée non annulable",
      cmd_cli2.statut == Commande.Statut.VALIDEE, cmd_cli2.statut)

# ------------------ 14. « Autour de moi » (?autour=1, liens accueil)
# Les liens filtrés de l'accueil portent ?autour=1 : la page de
# recherche propose alors le cadrage 30 km (bandeau géoloc / adresse).
r = c.get("/")
html_acc = r.content.decode()
check("accueil : liens filtrés autour=1",
      html_acc.count("autour=1") >= 7, html_acc.count("autour=1"))
r = c.get("/recherche/?visu=marches&autour=1")
html = r.content.decode()
check("autour : page 200", r.status_code == 200, r.status_code)
check("autour : bandeau présent",
      'id="bandeau-autour"' in html)
check("autour : bouton géoloc proposé", 'id="autour-geoloc"' in html)
check("autour : refus possible", 'id="autour-non"' in html)
check("autour : script carte à jour (v21)",
      "search-map.js?v=21" in html, "bump de version attendu")
# Anti-régression : un commentaire de template {# #} ne peut PAS
# s'étendre sur plusieurs lignes (Django le rendrait tel quel dans
# la page). Le texte de commentaire ne doit jamais fuiter.
check("autour : aucun commentaire template rendu",
      "Caché par défaut" not in html and "{#" not in html)
r = c.get("/recherche/?visu=marches")
check("sans autour : pas de bandeau",
      'id="bandeau-autour"' not in r.content.decode())
# Visiteur anonyme : pas de repli par adresse (pas de profil).
r = c.get("/recherche/?visu=producteurs&autour=1")
check("autour : anonyme sans bouton adresse",
      'id="autour-adresse"' not in r.content.decode())
# Client connecté AVEC adresse de profil : repli « mon adresse »
# (géocodage serveur une fois par session, jamais bloquant).
from portal.models import ProfilClient  # noqa: E402

ProfilClient.objects.create(
    user=u_cli, adresse="12 rue des Lilas", ville="Castres",
    code_postal="81100")
APPELS_AUTOUR = []


def geo_autour(adresse, ville, code_postal, timeout=4):
    APPELS_AUTOUR.append((adresse, ville, code_postal))
    return (43.95, 2.02)


vues.geocoder_adresse = geo_autour
r = c_cli.get("/recherche/?visu=producteurs&autour=1")
html = r.content.decode()
check("autour : client avec adresse → bouton mon adresse",
      'id="autour-adresse"' in html)
check("autour : adresse géocodée transmise",
      "adresse-moi" in html and "43.95" in html, None)
check("autour : un seul appel Nominatim",
      len(APPELS_AUTOUR) == 1, APPELS_AUTOUR)
# Second chargement dans la même session : cache, pas de re-géocodage.
APPELS_AUTOUR.clear()
r = c_cli.get("/recherche/?visu=marches&autour=1")
check("autour : adresse en cache de session",
      len(APPELS_AUTOUR) == 0 and "43.95" in r.content.decode(),
      APPELS_AUTOUR)
# Échec Nominatim : la page reste fonctionnelle, sans repli adresse.


def geo_casse(adresse, ville, code_postal, timeout=4):
    raise RuntimeError("Nominatim down")


vues.geocoder_adresse = geo_casse
# Nouvelle session : forcer le re-géocodage en vidant le cache.
c_cli2 = Client()
c_cli2.login(username="client", password="pw12345!")
r = c_cli2.get("/recherche/?visu=producteurs&autour=1")
html = r.content.decode()
check("autour : échec géocodage non bloquant",
      r.status_code == 200 and 'id="autour-adresse"' not in html,
      r.status_code)
vues.geocoder_adresse = geo_faux  # restauration pour la suite

# ------------- 15. vitrine V3.54/55 : grille, en-tête, gérant, équipe
r = c.get("/exploitant/ferme/")
html = r.content.decode()
check("vitrine : bloc À propos fusionné présent (V3.60)",
      'class="apropos-flex"' in html)
check("vitrine : grille modules absente si ni horaires ni FAQ",
      'class="vitrine-modules"' not in html)
check("vitrine : en-tête et carte côte à côte",
      'class="vitrine-top"' in html and 'class="vitrine-top-carte"' in html)
check("vitrine : carte Nous trouver à droite de l'en-tête",
      html.find("vitrine-top-gauche") < html.find("vitrine-top-carte")
      < html.find("vitrine-points-geo"), None)
check("vitrine : vignette gérant dans À propos",
      "apropos-gerant" in html and "Gérant de l'espace" in html)
check("vitrine : rubrique équipe absente sans membres",
      "<h2>👥" not in html)
check("vitrine : aucun commentaire template rendu",
      "{#" not in html)
# Un espace AVEC un membre rattaché : la rubrique équipe revient,
# sans le gérant (déplacé dans « À propos »), avatars carrés.
from portal.models import MembreExploitation  # noqa: E402

u_membre = User.objects.create_user(username="associe", password="pw12345!",
                                    email="associe@example.fr",
                                    first_name="Ali", last_name="Socié")
MembreExploitation.objects.create(
    user=u_membre, exploitant=Exploitant.objects.get(slug="truck"),
    role_public=MembreExploitation.RolePublic.ASSOCIE)
r = c.get("/exploitant/truck/")
html = r.content.decode()
check("vitrine : rubrique équipe présente avec un membre",
      "<h2>👥" in html and "Ali Socié" in html)
check("vitrine : membre affiché, gérant exclu de l'équipe",
      "Ali Socié" in html and html.count("Gérant de l'espace") == 1)
check("vitrine : avatars carrés (gérant + équipe)",
      "avatar-carre" in html and "avatar-equipe" in html)
# V3.56 : itinéraire Google Maps + zoom molette sur la mini-carte.
check("vitrine : lien itinéraire Google Maps",
      "google.com/maps/dir" in html and
      "Itinéraire Google Maps" in html)
check("vitrine : zoom molette mini-carte actif",
      "scrollWheelZoom: false" not in html)
# V3.57 : badge SIRET en coin, adresse hors en-tête, téléphone
# inline, bouton recadrage.
check("vitrine : badge SIRET en coin du bloc en-tête",
      "badge-verif-coin" in html)
# V3.62 : titre du bloc (activité) tout en haut à gauche, au-dessus
# du logo et du nom de l'espace ; badge d'activité retiré de la rangée.
check("vitrine : titre de bloc en haut du hero, avant le contenu",
      html.find("titre-bloc-activite") < html.find("producer-hero-main")
      and html.find("titre-bloc-activite") < html.find("producer-title"))
check("vitrine : badge d'activité retiré de la rangée de badges",
      "badge-activite" not in html)
check("vitrine : adresse retirée de l'en-tête",
      "producer-address" not in html)
check("vitrine : téléphone inline avec commander",
      "producer-tel" not in html and html.find("producer-cta")
      < html.find("btn-tel-protege"))
check("vitrine : bouton recadrage mini-carte",
      'id="vitrine-carte-recadrer"' in html)
# V3.58/V3.59 : carte à hauteur de la colonne gauche, Recadrer
# superposé et contextuel, réseaux hors du bloc gérant.
check("vitrine : bouton recadrage masqué au départ",
      'class="btn-recadrer-mini" hidden' in html)
check("vitrine : carte enveloppée pour l'étirement",
      'class="mini-carte-wrap"' in html)
# Réseaux + rangée À propos / Présentation : vérifiés sur la ferme
# (elle seule a un site web et une description en seed).
r = c.get("/exploitant/ferme/")
html_ferme = r.content.decode()
check("vitrine : plus de bloc Présentation séparé (V3.60)",
      "module-presentation" not in html_ferme
      and "📝 Présentation" not in html_ferme)
check("vitrine : description dans le bloc À propos fusionné",
      "légumes de saison" in html_ferme
      and html_ferme.find("apropos-flex")
      < html_ferme.find("légumes de saison"))
check("vitrine : vignette gérant accollée au texte (colonne étroite)",
      html_ferme.find("apropos-gerant")
      < html_ferme.find("apropos-textes")
      and 'max-width: 120px' not in html_ferme)
check("vitrine : réseaux hors du bloc gérant, après le bloc",
      "reseaux-vitrine" in html_ferme
      and html_ferme.find("module-apropos")
      < html_ferme.find("reseaux-vitrine"))
check("vitrine : un seul bloc réseaux (centré sur la page)",
      html_ferme.count("reseaux-bloc") == 1,
      html_ferme.count("reseaux-bloc"))
# V3.62 : pas de marqueur doublon — le point seedé occupe déjà la
# position de l'espace, le marqueur établissement ne doit pas s'ajouter.
import json as _json
import re as _re
mgeo = _re.search(r'<script id="vitrine-points-geo" type="application/json">'
                  r'(.*?)</script>', html_ferme, _re.DOTALL)
pts = _json.loads(mgeo.group(1))
noms_pts = sorted(p["nom"] for p in pts)
check("carte vitrine : point affiché, établissement doublon retiré",
      "Point principal" in noms_pts
      and "Ferme des Tests" not in noms_pts, noms_pts)
# Cas inverse : espace sans aucun point localisé -> le marqueur
# établissement (home) reste seul sur la carte.
PointLivraison.objects.all().update(latitude=None, longitude=None)
r = c.get("/exploitant/truck/")
html_sans_pt = r.content.decode()
mgeo2 = _re.search(r'<script id="vitrine-points-geo" type="application/json">'
                   r'(.*?)</script>', html_sans_pt, _re.DOTALL)
pts2 = _json.loads(mgeo2.group(1))
check("carte vitrine : sans point localisé, home de l'espace affiché",
      len(pts2) == 1 and pts2[0]["nom"] == "Camion des Tests", len(pts2))
PointLivraison.objects.all().update(latitude=43.6, longitude=2.15)

r = c.get("/")
html = r.content.decode()
# V3.63 : mention « Nous trouver » contextualisée.
import re as _re2
r = c.get("/exploitant/truck/")
html_truck = r.content.decode().replace("&#x27;", "'")
check("vitrine : mention Nous trouver nomade (jour/soir/demain)",
      _re2.search(r"📍 Nous trouver (aujourd'hui|ce soir|demain|"
                  r"ce (lundi|mardi|mercredi|jeudi|vendredi|samedi|"
                  r"dimanche))", html_truck) is not None)
# Cas « ce soir » : créneau du jour démarrant en soirée.
import datetime as _dt
creneau_soir = CreneauLivraison.objects.get(
    exploitant__slug="truck")
creneau_soir.jour = timezone.localdate().weekday()
creneau_soir.heure_debut = _dt.time(18, 0)
creneau_soir.heure_fin = _dt.time(21, 0)
creneau_soir.save()
r = c.get("/exploitant/truck/")
check("vitrine : nomade avec arrêt du soir -> « ce soir »",
      "📍 Nous trouver ce soir" in r.content.decode())
creneau_soir.jour = 3
creneau_soir.heure_debut = _dt.time(10, 0)
creneau_soir.heure_fin = _dt.time(12, 0)
creneau_soir.save()
check("vitrine : ferme (point marché) -> « sur les marchés »",
      "📍 Nous trouver sur les marchés" in html_ferme)

r = c.get("/")
html = r.content.decode()
check("nav : bouton burger présent (repli < 961px)",
      'id="nav-burger"' in html)
check("nav : zone liens présente", 'id="nav-principal"' in html)

# ------------- 17. viticulteur (nouveau métier 🍇)
u_viti = User.objects.create_user(username="viti", password="pw12345!",
                                  email="viti@example.fr")
e_viti = Exploitant.objects.create(
    user=u_viti, nom_espace="Domaine des Tests", slug="viti",
    activite=Exploitant.Activite.VITICULTEUR,
    specialite=Exploitant.Specialite.ROUGE,
    mode_production=Exploitant.ModeProduction.AB,
    visible=True, ville="Gaillac", code_postal="81600",
    telephone="0563000004", latitude=43.9, longitude=1.89,
    description="Vignoble familial récoltant : cuvées rouges et "
                "blanches vendues au caveau.")
v_viti, _ = ParametresVitrine.objects.get_or_create(exploitant=e_viti)
v_viti.modules = {"carte": True}
v_viti.save()
cat_v = Categorie.objects.create(exploitant=e_viti, nom="Vins", position=1)
prod_v = Produit.objects.create(exploitant=e_viti, categorie=cat_v,
                                nom="Vin rouge du domaine",
                                prix=Decimal("9.50"), actif=True)
carte_v = Carte.objects.create(exploitant=e_viti, nom="Cuvée du moment",
                              statut=Carte.Statut.ACTIVE)
LigneCarte.objects.create(carte=carte_v, produit=prod_v,
                          prix=Decimal("9.50"))
pt_caveau = PointLivraison.objects.create(
    exploitant=e_viti, nom="Boutique du caveau", type_point="BOUTIQUE",
    adresse="Route de Técou", ville="Gaillac", code_postal="81600",
    latitude=43.9, longitude=1.89)
CreneauLivraison.objects.create(
    exploitant=e_viti, point_livraison=pt_caveau, jour=5,
    heure_debut=datetime.time(16, 0), heure_fin=datetime.time(19, 0),
    frequence=CreneauLivraison.Frequence.HEBDO)
r = c.get("/exploitant/viti/")
html_v = r.content.decode()
check("viticulteur : vitrine 200", r.status_code == 200, r.status_code)
check("viticulteur : titre de bloc activité + spécialité",
      "🍇🍷 Viticulteur·rice — Vins rouges" in html_v)
check("viticulteur : bouton Commander au domaine",
      "Commander au domaine" in html_v)
check("viticulteur : mention Nous trouver au caveau",
      "📍 Nous trouver au caveau" in html_v)
check("viticulteur : carte du moment affichée",
      "Cuvée du moment" in html_v and "Vin rouge du domaine" in html_v)
check("viticulteur : vocabulaire cuvée (titre semaine)",
      e_viti.vocab["recolte"] == "cuvée"
      and e_viti.libelle_fiche == "Mon domaine"
      and e_viti.emoji_vitrine == "🍇🍷", e_viti.vocab["recolte"])
check("viticulteur : titre de semaine aux cuvées",
      e_viti.titre_semaine == "Mes cuvées du mois", e_viti.titre_semaine)
# Recherche : le filtre viticulteur vit dans la vue vins uniquement.
r = c.get("/recherche/?visu=vins")
html_r = r.content.decode()
check("viticulteur : filtre d'activité proposé dans la vue vins",
      "Viticulteur·rice" in html_r)
r = c.get("/recherche/")
check("viticulteur : absent de la vue producteurs",
      "Viticulteur·rice" not in r.content.decode())

# ------------- 18. courbe stats : gros dénombrements (bug IndexError)
# La branche « dernier recours » de courbe() (total > 12/jour x
# fenêtre) retournait une liste trop courte : plus de point « jour
# même », IndexError sur courbes[cle][jours] en production ( constaté
# avec nb_visiteurs > 720). La courbe doit toujours compter jours+1
# points, finir EXACTEMENT sur le total et rester non décroissante.
_mod_stats = importlib.import_module(
    "portal.management.commands.simuler_stats_demo")
import random as _random
for _gros in (720, 2000, 5432):
    _cv = _mod_stats.courbe(_gros, 60, _random.Random(42))
    check(f"stats : courbe jours+1, dernier point exact (total {_gros})",
          len(_cv) == 61 and _cv[-1] == _gros
          and all(_cv[i] <= _cv[i + 1] for i in range(60)), len(_cv))

# ------------- 19. vue « vins » : vignerons & brasseurs
r = c.get("/recherche/?visu=vins")
html_vins = r.content.decode()
check("vins : page 200", r.status_code == 200, r.status_code)
check("vins : titre de page demandé",
      "Trouver mes vignerons et brasseurs" in html_vins)
check("vins : titre de carte demandé",
      "Vignerons/Brasseurs trouvés" in html_vins)
check("vins : mode carte dédié",
      'data-mode="vins"' in html_vins
      and "search-map.js?v=21" in html_vins)
check("vins : filtre limité aux deux métiers",
      "Micro-brasseur·euse" in html_vins
      and "Fromager·ère" not in html_vins)
check("vins : seul le viticulteur apparaît",
      "Domaine des Tests" in html_vins
      and "Ferme des Tests" not in html_vins)
r = c.get("/")
html_acc = r.content.decode()
check("vins : pilule d'accès sur la page d'accueil",
      "visu=vins" in html_acc and "Vignerons &amp; Brasseurs" in html_acc)
check("accueil : pilule vignerons AVANT marchés & boutiques",
      html_acc.find("?visu=vins&amp;autour=1")
      < html_acc.find("?visu=marches&amp;autour=1"))
check("vins : vignette métier sur la page d'accueil",
      "Vignerons &amp; Brasseurs</h3>" in html_acc
      and "Caveaux &amp; brasseries" in html_acc
      and "?visu=vins&amp;autour=1" in html_acc)
check("accueil : vignette vignerons AVANT marchés & boutiques",
      html_acc.find("Vignerons &amp; Brasseurs</h3>")
      < html_acc.find("Marchés &amp; Boutiques</h3>"))
check("vins : lien pied de page",
      'href="/recherche/?visu=vins"' in html_acc)

# ------------- 20. vue vins V4.2 : exclusions, icône filtre, logo AB
r = c.get("/recherche/")
html_prod = r.content.decode()
check("producteurs : micro-brasseur absent du filtre",
      "Micro-brasseur·euse" not in html_prod)
check("producteurs : viticulteur absent du filtre (vue vins)",
      "Viticulteur·rice" not in html_prod)
check("vins : icône filtre 🍇 (plus de repli 🌾)",
      "🍇</span> Viticulteur·rice" in html_vins)
check("vins : vignette viticulteur avec logo AB",
      "logo-ab.svg" in html_vins)
check("all-in-1 : page 200 (légende à 4 groupes côté JS)",
      c.get("/recherche/?visu=tout").status_code == 200)

# ------------- 21. i18n phase 1 : FR par défaut, EN sous /en/
r = c.get("/en/")
html_en = r.content.decode()
check("i18n : accueil EN 200 avec hero traduit",
      r.status_code == 200 and "Find my producers" in html_en,
      r.status_code)
check("i18n : FR par défaut intact",
      "Trouver mes producteurs" in c.get("/").content.decode())
check("i18n : sélecteur FR/EN présent (pied de page)",
      "i18n/setlang/" in html_en
      and 'name="language" value="fr"' in html_en
      and 'name="language" value="en"' in html_en)
check("i18n : bascule EN pointe vers l'URL anglaise",
      'value="/en/"' in c.get("/").content.decode())
check("i18n : bascule FR pointe vers l'URL française (depuis /en/)",
      'value="/"' in html_en)

# ------------- 22. i18n phase 1 : page recherche traduite en EN
r = c.get("/en/recherche/")
html_re = r.content.decode()
check("i18n : recherche EN — titre et carte traduits",
      "Find my local producer" in html_re
      and "Producers found" in html_re,
      r.status_code)
check("i18n : recherche EN — filtres et placeholders traduits",
      "Organic (AB)" in html_re
      and "Product, farm…" in html_re
      and "Where? Department, region or postcode…" in html_re)
check("i18n : recherche EN — mode vins traduit",
      "Find my winegrowers and brewers" in
      c.get("/en/recherche/?visu=vins").content.decode())

# ------------- 23. i18n phase 1 : pied de page traduit en EN
html_en = c.get("/en/").content.decode()
check("i18n : pied de page EN — colonnes et liens traduits",
      "Consumers" in html_en and "Professionals" in html_en
      and "All producers" in html_en
      and "Legal notice &amp; GDPR" in html_en)
check("i18n : pied de page EN — baseline traduite",
      "Free, decentralised software" in html_en)

# ------------- 24. i18n phase 1 : navigation publique traduite en EN
html_en = c.get("/en/").content.decode()
check("i18n : nav EN — boutons session et accès traduits",
      "Log in" in html_en and "Become a Localien" in html_en
      and "Pro space" in html_en)
check("i18n : nav EN — burger et recherche traduits",
      'aria-label="Open the menu"' in html_en
      and 'data-libelle="Find"' in html_en
      and "Find my local producers" in html_en)

# ------------- 25. i18n phase 1 : carte JavaScript (djangojs)
r = c.get("/jsi18n/")
check("i18n : catalogue JavaScript servi (gettext)",
      r.status_code == 200 and "gettext" in r.content.decode(),
      r.status_code)
html_recherche = c.get("/recherche/").content.decode()
check("i18n : catalogue chargé avant la carte",
      'src="/jsi18n/"' in html_recherche
      and html_recherche.find("/jsi18n/")
      < html_recherche.find("search-map.js?v=21"))

# ------------- 26. i18n phase 1 : landing complète + pied de page pro
html_en = c.get("/en/").content.decode()
check("i18n : landing EN — entrées métiers traduites",
      "Career Gateways" in html_en
      and "All the local flavours in one place" in html_en
      and "Explore the producers" in html_en)
check("i18n : landing EN — fonctionnement et valeurs traduits",
      "How it works" in html_en
      and "A digital commons serving the local area" in html_en
      and "Ready to switch to short supply chains?" in html_en)
check("i18n : landing EN — chiffres clés traduits",
      "Registered pros" in html_en
      and "Latest day:" in html_en)
check("i18n : pied de page EN — colonne professionnels traduite",
      "Join the Pro network" in html_en
      and "Log in to my space" in html_en)

# ------------- 27. i18n phase 1 : catalogues complets + déploiement
import glob as _glob  # noqa: E402

po_txt = open(os.path.join(RACINE, "locale", "en", "LC_MESSAGES", "django.po"),
              encoding="utf-8").read()
_trans_re = re.compile(r'{%\s*trans\s+"((?:[^"\\]|\\.)*)"\s*%}')
manquants = []
for _tpl in _glob.glob(os.path.join(RACINE, "templates", "**", "*.html"),
                       recursive=True):
    _src = open(_tpl, encoding="utf-8").read()
    for _s in _trans_re.findall(_src):
        if 'msgid "' + _s + '"' not in po_txt:
            manquants.append(os.path.basename(_tpl) + " :: " + _s[:60])
check("i18n : chaque {% trans %} des templates a son msgid dans django.po",
      not manquants, str(manquants[:3]))
check("i18n : entrées blocktrans/pluriel présentes dans django.po",
      all(f in po_txt for f in [
          'msgid "<strong>%(n)s professionnel</strong> fait vivre le réseau sur le terrain"',
          'msgid "Dernier jour : %(n)s professionnel"',
          'msgid "Dernier jour : %(n)s inscrit"',
          'msgid "Dernier jour : %(n)s visiteur"']))

deploy_txt = open(os.path.join(RACINE, "scripts", "deploy_prod.sh"),
                  encoding="utf-8").read()
check("i18n : deploy_prod.sh recompile les catalogues (.po -> .mo)",
      "compacter_catalogues" in deploy_txt)
gitignore_txt = open(os.path.join(RACINE, ".gitignore"), encoding="utf-8").read()
check("i18n : .gitignore exclut les .mo (régénérés, non versionnés)",
      "*.mo" in gitignore_txt)

html_en = c.get("/en/").content.decode()
check("i18n : pied de page EN — lien Restauration traduit",
      "Dining &amp; Foodtrucks" in html_en)
r = c.get("/en/recherche/?visu=marches")
check("i18n : titre d'onglet EN — visu « marches » traduit",
      r.status_code == 200 and "Markets &amp; Shops" in r.content.decode(),
      r.status_code)

# ------------- 28. i18n : catalogue JavaScript localisé (/en/jsi18n/)
r = c.get("/en/jsi18n/")
js_en = r.content.decode()
check("i18n : /en/jsi18n/ sert le catalogue JS anglais (métiers, légende)",
      r.status_code == 200 and "Market gardener" in js_en
      and "Winegrowers & brewers" in js_en and "Switch to: " in js_en,
      r.status_code)
check("i18n : /jsi18n/ (FR) ne contient pas les traductions anglaises",
      "Market gardener" not in c.get("/jsi18n/").content.decode())
html_re_en = c.get("/en/recherche/").content.decode()
check("i18n : page recherche EN charge /en/jsi18n/ avant la carte",
      'src="/en/jsi18n/"' in html_re_en
      and html_re_en.find("/en/jsi18n/")
      < html_re_en.find("search-map.js?v=21"))
check("i18n : page recherche FR charge toujours /jsi18n/",
      'src="/jsi18n/"' in c.get("/recherche/").content.decode())

# ------------- 29. i18n : panneau filtres EN (activités + modes de production)
html_re_en = c.get("/en/recherche/").content.decode()
check("i18n : recherche EN — libellés d'activités traduits côté serveur",
      "Market gardener" in html_re_en and "Livestock farmer" in html_re_en)
check("i18n : recherche EN — mode tout : traiteur traduit",
      "Caterer" in c.get("/en/recherche/?visu=tout").content.decode())
check("i18n : recherche EN — filtre « modes de production » traduit",
      "Production methods" in html_re_en
      and "Modes de production" not in html_re_en)
check("i18n : recherche EN — boutons du panneau filtres traduits",
      "Apply" in html_re_en and "Uncheck all" in html_re_en)
html_re_fr = c.get("/recherche/").content.decode()
check("i18n : recherche FR — activités et modes de production en français",
      "Maraîcher·ère" in html_re_fr and "Modes de production" in html_re_fr)


# ------------- 30. i18n : castillan, occitan, catalan (3 langues complètes)
html_es = c.get("/es/").content.decode()
check("i18n : /es/ répond 200 avec le hero espagnol",
      "Encontrar mis productores" in html_es and "Modes de producció" not in html_es,
      c.get("/es/").status_code)
html_oc = c.get("/oc/").content.decode()
check("i18n : /oc/ répond 200 avec le hero occitan",
      "Trobar mos productors" in html_oc, c.get("/oc/").status_code)
html_ca = c.get("/ca/").content.decode()
check("i18n : /ca/ répond 200 avec le hero catalan",
      "Trobar els meus productors" in html_ca, c.get("/ca/").status_code)
html_fr_home = c.get("/").content.decode()
check("i18n : sélecteur de langue du footer = 11 langues (FR EN ES OC CA IT GL PT EU DE NL)",
      all(b in html_fr_home for b in ('name="language" value="fr"', 'name="language" value="en"', 'name="language" value="es"', 'name="language" value="oc"', 'name="language" value="ca"', 'name="language" value="it"', 'name="language" value="gl"', 'name="language" value="pt"', 'name="language" value="eu"', 'name="language" value="de"', 'name="language" value="nl"')))
check("i18n : sélecteur FR — next de ES = /es/ (préfixe calculé)",
      'name="next" value="/es/"' in html_fr_home)
html_en_home = c.get("/en/").content.decode()
check("i18n : sélecteur EN — next de FR = / (retrait du préfixe)",
      'name="next" value="/"' in html_en_home and 'name="next" value="/es/"' in html_en_home)
js_es = c.get("/es/jsi18n/").content.decode()
check("i18n : /es/jsi18n/ sert le catalogue JS espagnol",
      "\u697c" in js_es or "Hortelano" in js_es, c.get("/es/jsi18n/").status_code)
html_re_es = c.get("/es/recherche/").content.decode()
check("i18n : recherche ES — panneau filtres traduit (activités + modes)",
      "Modos de producción" in html_re_es and "Modes de production" not in html_re_es
      and "Hortelano" in html_re_es)
check("i18n : recherche OC — filtre modes traduit en occitan",
      "Mòdes de produccion" in c.get("/oc/recherche/").content.decode())
check("i18n : recherche CA — filtre modes traduit en catalan",
      "Modes de producció" in c.get("/ca/recherche/").content.decode())
check("i18n : sélecteur EN — aucun préfixe /fr/ (langue par défaut à la racine)",
      "/fr/" not in html_en_home and 'name="next" value="/"' in html_en_home)
check("i18n : FR et EN inchangés (hero + filtres)",
      "Trouver mes producteurs" in html_fr_home and "Find my producers" in html_en_home
      and "Modes de production" in c.get("/recherche/").content.decode()
      and "Production methods" in c.get("/en/recherche/").content.decode())


# ------------- 31. i18n : italien + drapeau de la langue active
html_it = c.get("/it/").content.decode()
check("i18n : /it/ répond 200 avec le hero italien",
      "Trova i miei producteurs" in html_it or "Trova i miei produttori" in html_it,
      c.get("/it/").status_code)
html_fr_home = c.get("/").content.decode()
check("i18n : sélecteur = 11 langues (FR EN ES OC CA IT GL PT EU DE NL)",
      all(b in html_fr_home for b in ('name="language" value="fr"', 'name="language" value="en"', 'name="language" value="es"', 'name="language" value="oc"', 'name="language" value="ca"', 'name="language" value="it"', 'name="language" value="gl"', 'name="language" value="pt"', 'name="language" value="eu"', 'name="language" value="de"', 'name="language" value="nl"')))
check("i18n : sélecteur FR — next de IT = /it/ et image du drapeau actif FR",
      'name="next" value="/it/"' in html_fr_home
      and '<img class="drapeau-actif-image" src="https://upload.wikimedia.org/wikipedia/commons/a/a4/Animated-Flag-France.gif"'
      in html_fr_home
      and '<span class="drapeau-actif"' not in html_fr_home)
html_it_home = c.get("/it/").content.decode()
check("i18n : page /it/ — image du drapeau actif IT, next FR = /, boutons avec icône et code",
      '<img class="drapeau-actif-image" src="https://upload.wikimedia.org/wikipedia/commons/a/a4/Animated-Flag-Italy.gif"'
      in html_it_home
      and 'name="next" value="/"' in html_it_home and "/fr/" not in html_it_home
      and '<span class="drapeau-actif"' not in html_it_home)
check("i18n : /it/jsi18n/ sert le catalogue JS italien",
      "Ortolano" in c.get("/it/jsi18n/").content.decode())
check("i18n : recherche IT — filtre modes traduit en italien",
      "Modalità di produzione" in c.get("/it/recherche/").content.decode())


# ------------- 32. i18n JS de la carte (zoom, 🎯🏠🌍) + sélecteur de langue fixe
js_src = open(os.path.join(RACINE, "static", "js", "search-map.js"), encoding="utf-8").read()
check("carte : contrôles (+/− 🎯🏠🌍) traduits via gettext dans search-map.js",
      'zoomInTitle: traduire("Zoom in")' in js_src
      and 'traduire("Me géolocaliser")' in js_src
      and 'traduire("Chez moi")' in js_src
      and 'traduire("Revoir tous les résultats")' in js_src
      and 'traduire(e.est_favori ? "Retirer %(nom)s des favoris"' in js_src)
js_oc = c.get("/oc/jsi18n/").content.decode()
check("i18n : /oc/jsi18n/ — nouveaux libellés carte traduits (oc)",
      "Me localizatz" in js_oc and "Agrandir" in js_oc and ("Sètz aquí" in js_oc or "S\\u00e8tz aqu\\u00ed" in js_oc))
js_it = c.get("/it/jsi18n/").content.decode()
check("i18n : /it/jsi18n/ — libellés carte italiens",
      "Localizzami" in js_it and "Ingrandisci" in js_it)
check("i18n : /en/jsi18n/ — « Locate me » présent",
      "Locate me" in c.get("/en/jsi18n/").content.decode())
css_src = open(os.path.join(RACINE, "static", "css", "append.min.css"), encoding="utf-8").read()
check("footer : barre du bas (langues + drapeau actif) fixée en permanence (position:fixed)",
      ".footer-bottom-bar{position:fixed" in css_src)
check("footer : la barre du bas reste dans le HTML de la page d'accueil",
      'class="footer-bottom-bar"' in c.get("/").content.decode())


# ------------- 33. contraste darkmode des badges (régression va r( --ocre) invalide)
css_min = open(os.path.join(RACINE, "static", "css", "style.min.css"), encoding="utf-8").read()
check("badge paysan : fond ocre valide dans style.min.css (plus de va r( --ocre) invalide)",
      ".badge-paysan{background:var(--ocre)" in css_min and "va r(" not in css_min)
css_src = open(os.path.join(RACINE, "static", "css", "style.css"), encoding="utf-8").read()
check("badge paysan : source style.css avec var(--ocre) valide",
      "var(--ocre)" in css_src and "va\\nr(" not in css_src)
css_dark = open(os.path.join(RACINE, "static", "css", "append.min.css"), encoding="utf-8").read()
check("darkmode : badges lisibles (texte clair sur fond sombre, paysan sombre sur ocre)",
      "html.dark .badge{filter:saturate(0.9);color:#e2ead9}" in css_dark
      and "html.dark .badge-paysan{color:#4e342e}" in css_dark)

# ------------- 34. commande directe mobile : tableau sans débordement de page
order_direct_txt = open(os.path.join(RACINE, "templates", "portal", "pro",
                                    "order_direct.html"), encoding="utf-8").read()
check("commande directe mobile : tableau dans une région défilable accessible",
      'class="table-scroll"' in order_direct_txt
      and 'tabindex="0"' in order_direct_txt
      and 'role="region"' in order_direct_txt)
append_css_txt = open(os.path.join(RACINE, "static", "css", "append.css"),
                      encoding="utf-8").read()
check("commande directe mobile : débordement horizontal confiné au tableau",
      re.search(r"\.table-scroll\s*\{[^}]*overflow-x:\s*auto",
                append_css_txt, re.S) is not None)
client_direct = Client(raise_request_exception=False)
client_direct.login(username="ferme", password="pw12345!")
espace_direct = Exploitant.objects.get(slug="ferme")
client_direct.session["mppl_espace_actif"] = espace_direct.pk
client_direct.session.save()
produit_direct = Produit.objects.filter(
    exploitant=espace_direct, nom="Article").first()
point_direct = PointLivraison.objects.filter(exploitant=espace_direct).first()
r = client_direct.post("/espace-commandes/directe/", {
    "nom_client": "Client direct mobile",
    "email_client": "direct.mobile@example.fr",
    "telephone_client": "",
    "date_livraison": timezone.localdate().isoformat(),
    "point_livraison": str(point_direct.pk),
    "creneau": "",
    "note": "",
    f"qty_{produit_direct.pk}": "1",
})
commande_direct = Commande.objects.filter(
    nom_client="Client direct mobile").first()
check("commande directe : créneau vide accepté et panier créé",
      r.status_code == 302 and commande_direct is not None
      and commande_direct.paniers.filter(creneau__isnull=True).exists(),
      r.status_code)

# ------------- 35. bouton de session compact, sans pseudo-libellé
append_css_txt = open(os.path.join(RACINE, "static", "css", "append.css"),
                      encoding="utf-8").read()
session_marker = "/* ===== REVUE V4.7 — Session compacte 34 px ===== */"
session_compact_css = (append_css_txt.split(session_marker, 1)[1]
                       if session_marker in append_css_txt else "")
check("session : bouton et formulaire limités à 34 px, y compris à 820 px",
      bool(session_compact_css)
      and ".nav-links .btn-session" in session_compact_css
      and ".nav-links form.inline:has(> .btn-session)" in session_compact_css
      and session_compact_css.count("width: 34px") >= 2
      and session_compact_css.count("height: 34px") >= 2
      and "flex: 0 0 34px" in session_compact_css
      and "@media (max-width: 820px)" in session_compact_css)
check("session : aucun pseudo-libellé ne réapparaît dans le burger",
      bool(session_compact_css)
      and re.search(r"\.nav-links \.btn-session::after\s*\{[^}]*"
                    r"content:\s*none\s*!important;[^}]*"
                    r"display:\s*none\s*!important",
                    session_compact_css, re.S) is not None
      and "content: attr(data-libelle)" not in session_compact_css)

# ------------- 36. i18n des 4 pages légales (mentions, CGU, confidentialité, charte)
PAGES_LEGALES = [
    ("/mentions-legales/", "⚖️ Mentions légales",
     {"en": "⚖️ Legal notice", "es": "⚖️ Aviso legal", "oc": "⚖️ Aviís legal", "ca": "⚖️ Avís legal", "it": "⚖️ Note legali",
      "gl": "⚖️ Mencións legais", "pt": "⚖️ Menções legais", "eu": "⚖️ Lege-oharrak", "de": "⚖️ Impressum", "nl": "⚖️ Juridische vermeldingen"}),
    ("/conditions-utilisation/", "📋 Conditions d'utilisation",
     {"en": "📋 Terms of use", "es": "📋 Condiciones de uso", "oc": "📋 Condicions d'utilizacion", "ca": "📋 Condicions d'ús", "it": "📋 Condizioni d'uso",
      "gl": "📋 Condicións de utilización", "pt": "📋 Condições de utilização", "eu": "📋 Erabilera-baldintzak", "de": "📋 Nutzungsbedingungen", "nl": "📋 Gebruiksvoorwaarden"}),
    ("/confidentialite/", "🔒 Politique de confidentialité",
     {"en": "🔒 Privacy policy", "es": "🔒 Política de privacidad", "oc": "🔒 Politica de confidencialitat", "ca": "🔒 Política de privacitat", "it": "🔒 Informativa sulla privacy",
      "gl": "🔒 Política de privacidade", "pt": "🔒 Política de privacidade", "eu": "🔒 Pribatutasun-politika", "de": "🔒 Datenschutzerklärung", "nl": "🔒 Privacybeleid"}),
    ("/charte-logo/", "🌱 Charte &amp; logo — « la Pousse &amp; la Boucle »",
     {"en": "🌱 Brand guidelines &amp; logo — « the Sprout &amp; the Loop »", "es": "🌱 Carta de marca &amp; logotipo — « el Brote &amp; el Bucle »", "oc": "🌱 Charta &amp; logò — « la Pòussa &amp; la Bocla »", "ca": "🌱 Carta de marca &amp; logotip — « el Brot &amp; el Bucle »", "it": "🌱 Linee guida del brand &amp; logo — « il Germoglio &amp; il Loop »",
      "gl": "🌱 Carta &amp; logotipo — «o Brotón &amp; o Laño»", "pt": "🌱 Carta &amp; logótipo — «o Rebento &amp; o Laço»", "eu": "🌱 Gut gutuna &amp; logoa — «Kimua &amp; begizta»", "de": "🌱 Charta &amp; Logo — „die Spross &amp; die Schleife“", "nl": "🌱 Charter &amp; logo — „de Spruit &amp; de Lus“"}),
]
for url, fr_h1, trads in PAGES_LEGALES:
    c36 = Client()  # client neuf à chaque page : le cookie de langue posé par les GET préfixés ne doit pas polluer le rendu FR
    rep_fr = c36.get(url)
    html_fr = rep_fr.content.decode()
    check(f"i18n : {url} FR — h1 « {fr_h1[:16]}… » et statut 200",
          rep_fr.status_code == 200 and fr_h1 in html_fr)
    for lang, h1 in trads.items():
        rep = c36.get("/" + lang + url)
        html = rep.content.decode()
        check(f"i18n : /{lang}{url} — h1 traduite ({lang}) et h1 FR absente",
              rep.status_code == 200 and h1 in html and fr_h1 not in html)
for tpl in ["mentions", "cgu", "confidentialite", "charte_logo"]:
    src_tpl = open(os.path.join(RACINE, "templates", "portal", tpl + ".html"), encoding="utf-8").read()
    ids_tpl = []
    for m in re.finditer(r'\{%\s*trans\s+"((?:[^"\\]|\\.)*)"\s*(?:as\s+\w+\s*)?%\}', src_tpl):
        if m.group(1) not in ids_tpl:
            ids_tpl.append(m.group(1))
    for lang in ["en", "es", "oc", "ca", "it", "gl", "pt", "eu", "de", "nl"]:
        po = open(os.path.join(RACINE, "locale", lang, "LC_MESSAGES", "django.po"), encoding="utf-8").read()
        manquants = [i for i in ids_tpl if ('msgid "' + i + '"') not in po]
        check(f"i18n : {tpl}.html — {len(ids_tpl)} msgids présents dans django.po ({lang})",
              not manquants)


# ------------- 37. darkmode de la barre de pied de page fixée (footer-bottom-bar)
css_min37 = open(os.path.join(RACINE, "static", "css", "append.min.css"), encoding="utf-8").read()
check("footer : la barre fixée bascule en darkmode (fond sombre) dans append.min.css",
      "html.dark .footer-bottom-bar{background:#10160d" in css_min37)
check("footer : texte .muted de la barre lisible en darkmode dans append.min.css",
      "html.dark .site-footer .footer-bottom-bar .muted{color:#aab599!important}" in css_min37)
css_src37 = open(os.path.join(RACINE, "static", "css", "append.css"), encoding="utf-8").read()
check("footer : règles dark de la barre présentes dans la source append.css",
      "html.dark .footer-bottom-bar" in css_src37
      and "html.dark .site-footer .footer-bottom-bar .muted" in css_src37)
check("footer : la règle .muted de la barre a une spécificité SUPÉRIEURE à .site-footer .muted (0,3,0 > 0,2,0) — la barre est DANS le <footer> vert mais a son fond clair",
      ".site-footer .footer-bottom-bar .muted{color:#5a6b52!important}" in css_min37
      and ".site-footer .muted{color:#cfe0c2!important}" in css_min37
      and ".site-footer .footer-bottom-bar .muted" in css_src37)


def _lum(hexc):
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = f(r), f(g), f(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(fg, bg):
    lf, lb = _lum(fg), _lum(bg)
    return (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)


_regles_light37 = re.findall(r"(?<!html\.dark )\.site-footer \.footer-bottom-bar \.muted\{color:(#[0-9a-fA-F]{6})", css_min37)
_regles_dark37 = re.findall(r"html\.dark \.site-footer \.footer-bottom-bar \.muted\{color:(#[0-9a-fA-F]{6})", css_min37)
check("footer : une seule règle .muted en mode clair (le #8c9d82 trop clair ne doit plus écraser #5a6b52)",
      _regles_light37 == ["#5a6b52"] and "#8c9d82" not in css_min37 and "#8c9d82" not in css_src37,
      str(_regles_light37))
check("footer : contraste WCAG AA (>= 4.5) du texte de la barre en mode clair sur fond #efe9df",
      bool(_regles_light37) and _contraste(_regles_light37[-1], "#efe9df") >= 4.5,
      f"ratio={_contraste(_regles_light37[-1], '#efe9df'):.2f}:1" if _regles_light37 else "pas de règle")
check("footer : contraste WCAG AA (>= 4.5) du texte de la barre en darkmode sur fond #10160d",
      bool(_regles_dark37) and _contraste(_regles_dark37[-1], "#10160d") >= 4.5,
      f"ratio={_contraste(_regles_dark37[-1], '#10160d'):.2f}:1" if _regles_dark37 else "pas de règle")
# ------------- 38. i18n 11 langues + popup aide ℹ️ traduit + ordre des liens du pied de page
TOUTES_LANGUES = ["en", "es", "oc", "ca", "it", "gl", "pt", "eu", "de", "nl"]
for lang in ["gl", "pt", "eu", "de", "nl"]:
    r38 = c.get("/" + lang + "/")
    check(f"i18n : /{lang}/ répond 200 (nouvelle langue activée)",
          r38.status_code == 200, r38.status_code)
    check(f"i18n : /{lang}/ — hero non français (pas le texte FR)",
          "Trouver mes producteurs" not in r38.content.decode())
for lang in TOUTES_LANGUES:
    po38 = open(os.path.join(RACINE, "locale", lang, "LC_MESSAGES", "django.po"),
                encoding="utf-8").read()
    check(f"i18n : locale/{lang}/django.po contient les nouveaux msgids (popup aide, pied de page)",
          'msgid "Fermer ✕"' in po38 and 'msgid "🧺 Le portail en bref"' in po38
          and 'msgid "Vignerons &amp; Brasseurs"' in po38 and 'msgid "Marchés &amp; Boutiques"' in po38)
js_de = c.get("/de/jsi18n/").content.decode()
check("i18n : /de/jsi18n/ sert le catalogue JS allemand",
      "Produzent" in js_de, c.get("/de/jsi18n/").status_code)
html_en38 = c.get("/en/").content.decode()
check("i18n : popup aide ℹ️ EN — « The portal at a glance » présent, « Le portail en bref » absent",
      "The portal at a glance" in html_en38 and "Le portail en bref" not in html_en38
      and "Close ✕" in html_en38)
html_fr38 = c.get("/").content.decode()
check("i18n : popup aide ℹ️ FR — « Le portail en bref » et « Fermer ✕ » présents",
      "Le portail en bref" in html_fr38 and "Fermer ✕" in html_fr38)
for lang in ["fr"] + TOUTES_LANGUES:
    url38 = "/" if lang == "fr" else "/" + lang + "/"
    h38 = c.get(url38).content.decode()
    pied38 = h38[h38.find("<footer"):]  # le hero contient aussi des liens ?visu= : on ne regarde que le pied de page
    i_rest = pied38.find("visu=restauration")
    i_vins = pied38.find("visu=vins")
    i_mar = pied38.find("visu=marches")
    check(f"i18n : pied de page {lang} — Vignerons & Brasseurs AVANT Marchés & Boutiques, et aucun ?visu= après marches",
          -1 < i_rest < i_vins < i_mar and "visu=" not in pied38[i_mar + len("visu=marches"):])

# ------------- 39. navigation pro : restauration des contrôles V4.5/V4.6
# (REVUE V4.8) : les tests UI documentés dans docs/REVUE_PARCOURS_PRO.md
# avaient été perdus lors des ajouts i18n, et le correctif JS V4.6
# (seuil 960 px) était absent de base.html — il est rétabli ici.
base39 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
check("nav tablette : les deux gestionnaires JS du menu suivent le seuil du burger (960 px), plus de 820 px résiduel",
      base39.count('matchMedia("(max-width: 960px)")') >= 2
      and 'matchMedia("(max-width: 820px)")' not in base39)
append39 = open(os.path.join(RACINE, "static", "css", "append.css"),
                encoding="utf-8").read()
check("nav tablette : la plage CSS 821-960 px de l'accordéon V4.6 est présente",
      "@media (min-width: 821px) and (max-width: 960px)" in append39
      and ".nav-gestion.ouvert > .nav-gestion-menu" in append39
      and ".nav-gestion:not(.ouvert) > .nav-gestion-menu" in append39)
dash39 = open(os.path.join(RACINE, "templates", "portal", "pro",
                           "dashboard.html"), encoding="utf-8").read()
check("dashboard : le raccourci G (catalogues) est conditionné au propriétaire/support",
      re.search(r"\{%\s*if est_proprietaire or user\.is_superuser\s*%\}\s*\[\"G\"",
                dash39) is not None)
# Un membre rattaché ne voit ni étape catalogue ni raccourci G (V4.5).
c39 = Client()
c39.login(username="associe", password="pw12345!")
espace_truck = Exploitant.objects.get(slug="truck")
c39.session["mppl_espace_actif"] = espace_truck.pk
c39.session.save()
r39 = c39.get("/espace-pro/")
html39 = r39.content.decode()
check("dashboard membre : pas d'étape catalogue dans la check-list ni de raccourci G (V4.5)",
      r39.status_code == 200
      and "Créez votre catalogue" not in html39
      and "Gérer les catalogues" not in html39,
      r39.status_code)
# Le propriétaire, lui, les voit.
c39p = Client()
c39p.login(username="ferme", password="pw12345!")
espace_ferme = Exploitant.objects.get(slug="ferme")
c39p.session["mppl_espace_actif"] = espace_ferme.pk
c39p.session.save()
r39p = c39p.get("/espace-pro/")
check("dashboard propriétaire : étape catalogue et raccourci G présents (V4.5)",
      r39p.status_code == 200
      and "Créez votre catalogue" in r39p.content.decode()
      and "Gérer les catalogues" in r39p.content.decode(),
      r39p.status_code)

# ------------- 40. onboarding pro : étape « fiche complète » (REVUE V4.8)
r40 = c39p.get("/espace-pro/")
html40 = r40.content.decode()
check("onboarding : l'étape « fiche » est proposée au propriétaire, fiche incomplète (⬜)",
      r40.status_code == 200
      and re.search(r'<li class="[^"]*">\s*⬜\s*Complétez votre fiche',
                    html40) is not None)
# Compléter la fiche : SIRET + logo (la description est semée pour « ferme »).
espace_ferme.siret = "12345678901234"
espace_ferme.logo = "logos/ferme_test.png"
espace_ferme.save()
r40b = c39p.get("/espace-pro/")
html40b = r40b.content.decode()
check("onboarding : l'étape « fiche » est validée (✅) avec SIRET + logo + description",
      re.search(r'<li class="onboarding-fait">\s*✅\s*Complétez votre fiche',
                html40b) is not None)
check("onboarding : l'étape « fiche » est réservée au propriétaire",
      "Complétez votre fiche" not in c39.get("/espace-pro/").content.decode())

# ------------- 41. catalogue rapide : champ média confiné à 390 px (V4.8)
check("catalogue rapide mobile : le champ média passe en pleine largeur sous 480 px (V4.8)",
      "REVUE V4.8" in append39
      and re.search(r"@media \(max-width: 480px\)\s*\{[^@]*\.gestion-media-champ",
                    append39, re.S) is not None
      and re.search(r"\.gestion-media-champ\s*\{[^}]*flex-wrap:\s*wrap",
                    append39, re.S) is not None)
css_min41 = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                 encoding="utf-8").read()
check("catalogue rapide mobile : les règles V4.8 sont aussi dans append.min.css",
      "@media (max-width:480px){.gestion-champ-large{flex:1 1 100%}"
      in css_min41 and ".gestion-media-champ{flex-wrap:wrap;max-width:100%}"
      in css_min41)


# ------------- 42. points : pluriel « créneaux » + darkmode des badges (V4.9)
points42 = open(os.path.join(RACINE, "templates", "portal", "pro",
                             "points.html"), encoding="utf-8").read()
check("points : pluriel blocktrans « créneau/créneaux » dans les stats et les badges",
      '{% blocktrans count nb_creneaux as n %}créneau{% plural %}créneaux{% endblocktrans %}' in points42
      and '{% blocktrans count point.nb_creneaux as n %}créneau{% plural %}créneaux{% endblocktrans %}' in points42
      and 'pluralize:"x"' not in points42)
# Rendu réel : deux créneaux sur le point principal de la ferme.
pt_pluriel = PointLivraison.objects.get(
    exploitant__slug="ferme", nom="Point principal")
CreneauLivraison.objects.create(
    exploitant=e_ferme, point_livraison=pt_pluriel, jour=4,
    heure_debut=datetime.time(14, 0), heure_fin=datetime.time(16, 0),
    frequence=CreneauLivraison.Frequence.HEBDO)
r42 = c39p.get("/points-livraison/")
html42 = r42.content.decode()
check("points : « 2 créneaux » au lieu de « 2 créneaus » (V4.9)",
      r42.status_code == 200 and "2 créneaux" in html42
      and "2 créneaus" not in html42, r42.status_code)
r42en = c39p.get("/en/points-livraison/")
html42en = r42en.content.decode()
check("points : pluriel anglais « 2 time slots »",
      r42en.status_code == 200 and "2 time slots" in html42en
      and "time slotx" not in html42en, r42en.status_code)
append42 = open(os.path.join(RACINE, "static", "css", "append.css"),
                encoding="utf-8").read()
check("darkmode : les badges à fond clair ont un fond sombre et un texte clair (V4.9)",
      "REVUE V4.9" in append42
      and "html.dark .badge-ok" in append42
      and "html.dark .badge-VALIDATED" in append42
      and "html.dark .badge-PENDING" in append42
      and "html.dark .badge-REFUSED" in append42
      and "html.dark .badge-DONE" in append42
      and "html.dark .badge-marche" in append42
      and "html.dark .badge-boutique" in append42)
css_min42 = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                 encoding="utf-8").read()
check("darkmode : les règles V4.9 sont aussi dans append.min.css",
      "html.dark .badge-ok,html.dark .badge-VALIDATED{background:#2e5b31;color:#d6f5d6}"
      in css_min42
      and "html.dark .badge-PENDING,html.dark .badge-encours,"
      "html.dark .badge-PREPARATION,html.dark .badge-LIVRE{background:#4a4232;color:#ffd54f}"
      in css_min42)
check("darkmode V4.9 : contrastes WCAG AA >= 4.5 des badges corrigés",
      _contraste("#d6f5d6", "#2e5b31") >= 4.5
      and _contraste("#e6e4da", "#3a3f35") >= 4.5
      and _contraste("#ffd54f", "#4a4232") >= 4.5
      and _contraste("#ffcdd2", "#5b2c30") >= 4.5
      and _contraste("#b2ebf2", "#164e5b") >= 4.5
      and _contraste("#ffcc80", "#4a3520") >= 4.5
      and _contraste("#f48fb1", "#4a2333") >= 4.5)

# ------------- 43. dashboard pro : i18n FR/EN (V5.1)
from django.utils.translation import override  # noqa: E402

with override("en"):
    check("i18n pro : vocab EN — points de livraison traduits",
          espace_ferme.vocab["points"] == "Delivery points",
          espace_ferme.vocab["points"])
    check("i18n pro : titre des publications EN",
          espace_ferme.titre_publications.startswith("Posts"),
          espace_ferme.titre_publications)
with override("fr"):
    check("i18n pro : vocab FR inchangé",
          espace_ferme.vocab["points"] == "Points de livraison",
          espace_ferme.vocab["points"])
r43 = c39p.get("/en/espace-pro/")
html43 = r43.content.decode()
check("i18n pro : /en/espace-pro/ répond 200", r43.status_code == 200,
      r43.status_code)
check("i18n pro : dashboard EN — titre Bienvenue et Mes clients traduits",
      r43.status_code == 200 and "<h1>Welcome" in html43
      and "My customers" in html43 and "<h1>Bienvenue" not in html43,
      r43.status_code)
check("i18n pro : dashboard EN — vocabulaire Points de livraison traduit",
      r43.status_code == 200 and "Delivery points" in html43)
r43fr = c39p.get("/espace-pro/")
check("i18n pro : dashboard FR inchangé",
      r43fr.status_code == 200 and "Bienvenue" in r43fr.content.decode()
      and "Mes clients" in r43fr.content.decode())


# ------------- 44. livraison, météo et publication : i18n FR/EN (V5.2)
import time  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from django.utils.translation import gettext  # noqa: E402
from portal import meteo as meteo_v52  # noqa: E402
from portal.views import _phrase_jours, _phrase_jours_pluriel  # noqa: E402

# Le cache météo doit conserver le libellé source et traduire à chaque lecture.
exploitant_meteo_v52 = SimpleNamespace(
    latitude=12.3456, longitude=98.7654, ville="Test", nom_espace="Test")
cle_meteo_v52 = ("meteo", 12.3456, 98.7654)
meteo_v52._cache[cle_meteo_v52] = (
    time.time(), {"libelle": "Ciel dégagé"})
try:
    with override("en"):
        check("i18n pro V5.2 : cache météo EN — libellé traduit à la lecture",
              meteo_v52.meteo_synthese(exploitant_meteo_v52)["libelle"]
              == "Clear sky")
    with override("fr"):
        check("i18n pro V5.2 : cache météo FR — même cache, libellé source",
              meteo_v52.meteo_synthese(exploitant_meteo_v52)["libelle"]
              == "Ciel dégagé")
finally:
    meteo_v52._cache.pop(cle_meteo_v52, None)

with override("en"):
    check("i18n pro V5.2 : phrase de livraison EN — le jeudi",
          _phrase_jours([4]) == "on Thursday", _phrase_jours([4]))
    check("i18n pro V5.2 : phrase de marché EN — tous les jeudis",
          _phrase_jours_pluriel([4]) == "every Thursday",
          _phrase_jours_pluriel([4]))
    check("i18n pro V5.2 : météo EN — Ciel dégagé",
          gettext("Ciel dégagé") == "Clear sky", gettext("Ciel dégagé"))
with override("fr"):
    check("i18n pro V5.2 : phrase de livraison FR inchangée",
          _phrase_jours([4]) == "le jeudi", _phrase_jours([4]))
    check("i18n pro V5.2 : phrase de marché FR inchangée",
          _phrase_jours_pluriel([4]) == "tous les jeudis",
          _phrase_jours_pluriel([4]))
    check("i18n pro V5.2 : météo FR inchangée",
          gettext("Ciel dégagé") == "Ciel dégagé")

r44 = c39p.get("/en/espace-pro/")
html44 = r44.content.decode()
check("i18n pro V5.2 : dashboard EN — livraisons et créneau du marché traduits",
      r44.status_code == 200 and "Deliveries" in html44
      and "every Wednesday" in html44 and "tous les mercredis" not in html44,
      r44.status_code)
r44fr = c39p.get("/espace-pro/")
html44fr = r44fr.content.decode()
check("i18n pro V5.2 : dashboard FR inchangé — livraisons et marché",
      r44fr.status_code == 200 and "Livraisons" in html44fr
      and "tous les mercredis" in html44fr, r44fr.status_code)

r44form = c39p.get("/en/espace-pro/?lundi=2026-12-28")
html44form = r44form.content.decode()
check("i18n pro V5.2 : formulaire de publication EN traduit",
      r44form.status_code == 200 and "Week of" in html44form
      and "Visible to customers" in html44form
      and "Publiée aux clients" not in html44form, r44form.status_code)
r44formfr = c39p.get("/espace-pro/?lundi=2026-12-28")
check("i18n pro V5.2 : formulaire de publication FR inchangé",
      r44formfr.status_code == 200
      and "Semaine du" in r44formfr.content.decode()
      and "Publiée aux clients" in r44formfr.content.decode(),
      r44formfr.status_code)


# ------------- 45. gabarits pro et badge de langue (V5.3)
base45 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
contexte45 = open(os.path.join(RACINE, "portal", "context.py"),
                  encoding="utf-8").read()
css45 = open(os.path.join(RACINE, "static", "css", "append.css"),
             encoding="utf-8").read()
check("i18n pro V5.3 : badge de langue dans le bandeau et ancre du sélecteur",
      'class="langue-courante langue-{{ request.LANGUAGE_CODE }}"' in base45
      and 'href="#selecteur-langue"' in base45
      and 'id="selecteur-langue"' in base45)
check("i18n pro V5.3 : GIF Wikimedia FR/EN et styles du badge",
      "Animated-Flag-France.gif" in contexte45
      and "Union_Jack.gif" in contexte45
      and "Animated-Flag-France.gif" in css45
      and "Union_Jack.gif" in css45
      and ".langue-courante" in css45)
check("i18n pro V5.3 : attribution des drapeaux animés",
      "Drapeaux :" in base45 and "Dave Johnston" in base45
      and "George Dingwall" in base45 and "CC BY 3.0" in base45)

noms45 = [
    "_rubrique_commandes.html", "_rubrique_paniers.html", "cartes.html",
    "catalogue_standard.html", "clients.html", "equipe.html",
    "harvest_form.html", "harvest_list.html", "order_direct.html",
    "orders.html", "panier_detail.html", "paniers.html", "param_ferme.html",
    "param_gerant.html", "param_messagerie.html", "param_profil.html",
    "parametres.html", "points.html", "product_form.html", "produits.html",
    "pub_annonces.html", "pub_newsletter.html", "publications.html",
    "ventes.html",
]
chemins45 = [os.path.join(RACINE, "templates", "portal", "pro", nom)
             for nom in noms45]
chemins45.append(os.path.join(RACINE, "templates", "portal",
                              "_form_profil.html"))
check("i18n pro V5.3 : les 25 gabarits pro chargent i18n",
      all(os.path.exists(chemin)
          and "{% load i18n %}" in open(chemin, encoding="utf-8").read()
          for chemin in chemins45))

r45en = c39p.get("/en/espace-pro/")
html45en = r45en.content.decode()
check("i18n pro V5.3 : badge EN sur le dashboard pro",
      r45en.status_code == 200
      and 'class="langue-courante langue-en"' in html45en
      and '<span class="langue-courante-code">EN</span>' in html45en,
      r45en.status_code)
r45fr = c39p.get("/espace-pro/")
html45fr = r45fr.content.decode()
check("i18n pro V5.3 : badge FR sur le dashboard pro",
      r45fr.status_code == 200
      and 'class="langue-courante langue-fr"' in html45fr
      and '<span class="langue-courante-code">FR</span>' in html45fr,
      r45fr.status_code)
r45clients = c39p.get("/en/clients/")
html45clients = r45clients.content.decode()
check("i18n pro V5.3 : page Clients EN rendue depuis le gabarit traduit",
      r45clients.status_code == 200 and "My customers" in html45clients
      and "Mes clients — MonPetitProducteurLocal" not in html45clients,
      r45clients.status_code)
r45it = c.get("/it/")
html45it = r45it.content.decode()
check("i18n pro V5.6 : badge et drapeau pour l’italien",
      r45it.status_code == 200
      and 'class="langue-courante langue-it"' in html45it
      and '<img class="drapeau-actif-image" '
      'src="https://upload.wikimedia.org/wikipedia/commons/a/a4/Animated-Flag-Italy.gif"'
      in html45it, r45it.status_code)


# ------------- 46. messages Python pro, jours, unités et exports (V5.4)
from portal import views as views46  # noqa: E402
from portal.models import Commande  # noqa: E402

with override("en"):
    check("i18n pro V5.4 : messages Python EN",
          gettext("Nom du client requis.") == "Customer name required."
          and gettext(
              "Commande #{0} validée → panier n°{1} créé pour {2}."
          ).format(7, 3, "Alice") ==
          "Order #7 validated → basket #3 created for Alice.")
    check("i18n pro V5.4 : jours dynamiques EN",
          views46._jour_nom(1) == "Monday"
          and views46._phrase_jours([1, 2, 3, 4, 5]) ==
          "from Monday to Friday"
          and views46._phrase_jours_pluriel([4]) == "every Thursday")
    produit46 = Produit(nom="Article test",
                        unite_vente=Produit.Unite.PIECE)
    check("i18n pro V5.4 : unités et accords EN",
          produit46.unite_pour(1) == "piece"
          and produit46.unite_pour(2) == "pieces"
          and Produit(nom="Test kg", unite_vente=Produit.Unite.KG)
          .unite_pour(2) == "kg")
    check("i18n pro V5.4 : pluriel de récolte EN",
          gettext(
              "Récolte du {0} enregistrée : {1} article retenu."
          ).format("05/01/2026", 1) ==
          "Harvest for 05/01/2026 saved: 1 item selected."
          and gettext(
              "Récolte du {0} enregistrée : {1} articles retenus."
          ).format("05/01/2026", 2) ==
          "Harvest for 05/01/2026 saved: 2 items selected.")
    check("i18n pro V5.4 : codes techniques et unités perso inchangés",
          Produit.Unite.KG.value == "KG"
          and Commande.Statut.NOUVELLE.value == "NOUVELLE"
          and Produit(nom="Test perso",
                      unite_vente="panier perso").unite_courte ==
          "panier perso")

r46csv = c39p.get("/en/espace-paniers/export.csv")
csv46en = r46csv.content.decode("utf-8-sig")
check("i18n pro V5.4 : en-têtes CSV détaillés EN",
      r46csv.status_code == 200
      and "Basket;Date;Status;Customer;Email;Phone;Delivery point;Product;"
      "Unit;Quantity delivered;Unit price (EUR);Line total (EUR);"
      "Basket total (EUR)" in csv46en, r46csv.status_code)
r46csvprod = c39p.get("/en/espace-paniers/export.csv?mode=production")
csv46prod = r46csvprod.content.decode("utf-8-sig")
check("i18n pro V5.4 : en-têtes CSV production EN",
      r46csvprod.status_code == 200
      and "Product;Unit;Quantity delivered;Total (EUR);Basket count"
      in csv46prod, r46csvprod.status_code)
r46csvfr = c39p.get("/espace-paniers/export.csv")
csv46fr = r46csvfr.content.decode("utf-8-sig")
check("i18n pro V5.4 : en-têtes CSV FR inchangés",
      r46csvfr.status_code == 200
      and "Panier;Date;Statut;Client;E-mail;Telephone;Point de livraison;"
      "Produit;Unite;Quantite livree;Prix unitaire (EUR);"
      "Total ligne (EUR);Total panier (EUR)" in csv46fr,
      r46csvfr.status_code)

# Les TextChoices passent par gettext_lazy : le badge ambassadeur doit
# materialiser les libelles en str, sans être masqué par le except large.
r46badgeen = c39p.get("/en/espace-pro/")
html46badgeen = r46badgeen.content.decode()
check("i18n pro V5.4 : badge pro et activité EN sans erreur lazy",
      r46badgeen.status_code == 200
      and 'class="badge-ambassadeur badge-ambassadeur-grand"' in html46badgeen
      and "Pro n°1 - 🏆 Market gardener !" in html46badgeen,
      r46badgeen.status_code)
r46badgefr = c39p.get("/espace-pro/")
html46badgefr = r46badgefr.content.decode()
check("i18n pro V5.4 : badge pro FR inchangé",
      r46badgefr.status_code == 200
      and 'class="badge-ambassadeur badge-ambassadeur-grand"' in html46badgefr
      and "Pro n°1 - 🏆 Maraîcher·ère !" in html46badgefr,
      r46badgefr.status_code)


# ------------- 47. navigation de l’en-tête pro et contrôles associés (V5.5)
r47en = c39p.get("/en/espace-pro/")
html47en = r47en.content.decode()
check("i18n nav pro V5.5 : menus et titres EN",
      r47en.status_code == 200
      and 'data-libelle="Management"' in html47en
      and 'title="Management: customers, sales, delivery options, favourites"'
      in html47en
      and "👤 My customers" in html47en and "🧾 Sales" in html47en
      and "📍 Delivery options" in html47en
      and "⭐ My favourites" in html47en and "📚 Catalogue" in html47en
      and "✉️ Newsletter" in html47en and "📌 Announcements" in html47en
      and "👤 My profile" in html47en and "👥 My team" in html47en
      and "✉️ Messaging" in html47en
      and 'data-libelle="Publications"' in html47en
      and 'title="Publications: catalogue, harvests, newsletter, announcements"'
      in html47en
      and 'data-libelle="Settings"' in html47en
      and 'title="Settings: profile, space, team, messaging"' in html47en,
      r47en.status_code)
check("i18n nav pro V5.5 : contrôles, accessibilité et JS EN",
      r47en.status_code == 200
      and 'alt="MonPetitProducteurLocal logo"' in html47en
      and 'title="Demo instance"' in html47en and ">DEMO</span>" in html47en
      and 'title="Switch to dark mode"' in html47en
      and 'aria-label="Switch to dark mode"' in html47en
      and 'title="Return to public mode: order under your own name (alias)"'
      in html47en
      and 'aria-label="Return to public mode"' in html47en
      and 'burger.setAttribute("aria-label", "Close the menu");' in html47en
      and 'bouton.title = sombre ? "Switch to light mode"' in html47en,
      r47en.status_code)
r47public = c.get("/en/recherche/")
html47public = r47public.content.decode()
check("i18n nav publique V5.5 : bascule démo et mode sombre EN",
      r47public.status_code == 200
      and 'aria-label="Demo / Real toggle: show or hide demo accounts (temporary, beta v1)"'
      in html47public
      and 'title="Switch to dark mode"' in html47public,
      r47public.status_code)
r47fr = c39p.get("/espace-pro/")
html47fr = r47fr.content.decode()
check("i18n nav pro V5.5 : libellés FR inchangés",
      r47fr.status_code == 200
      and 'title="Gestion : clients, ventes, modalités, favoris"' in html47fr
      and ">👤 Mes clients</a>" in html47fr
      and 'title="Basculer en mode sombre"' in html47fr
      and 'burger.setAttribute("aria-label", "Fermer le menu");' in html47fr
      and 'data-libelle="Management"' not in html47fr,
      r47fr.status_code)


# ------------- 48. drapeaux et catalogues des 11 langues (V5.6)
contexte48 = open(os.path.join(RACINE, "portal", "context.py"),
                  encoding="utf-8").read()
base48 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
css48min = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                encoding="utf-8").read()
images48 = {
    "fr": "https://upload.wikimedia.org/wikipedia/commons/a/a4/Animated-Flag-France.gif",
    "en": "https://upload.wikimedia.org/wikipedia/commons/6/66/Union_Jack.gif",
    "es": "https://upload.wikimedia.org/wikipedia/commons/d/da/Animated-Flag-Spain.gif",
    "oc": "https://upload.wikimedia.org/wikipedia/commons/4/45/Flag_of_Occitania.svg",
    "ca": "https://upload.wikimedia.org/wikipedia/commons/c/ce/Flag_of_Catalonia.svg",
    "it": "https://upload.wikimedia.org/wikipedia/commons/a/a4/Animated-Flag-Italy.gif",
    "gl": "https://upload.wikimedia.org/wikipedia/commons/6/64/Flag_of_Galicia.svg",
    "pt": "https://upload.wikimedia.org/wikipedia/commons/e/e5/Animated-Flag-Portugal.gif",
    "eu": "https://upload.wikimedia.org/wikipedia/commons/2/2d/Flag_of_the_Basque_Country.svg",
    "de": "https://upload.wikimedia.org/wikipedia/commons/f/f6/Animated-Flag-Germany.gif",
    "nl": "https://upload.wikimedia.org/wikipedia/commons/1/10/Animated-Flag-Netherlands.gif",
}
check("i18n V5.6 : les 11 drapeaux sont configurés",
      all(urlle in contexte48 for urlle in images48.values())
      and '"image": DRAPEAUX_LANGUES_IMAGES.get(code, "")' in contexte48)
check("i18n V5.6 : badge et sélecteur affichent les images",
      "background-image: url('{{ drapeau_actif_image }}');" in base48
      and 'class="btn-langue-icone"' in base48
      and 'class="drapeau-actif-image"' in base48)
check("i18n V5.6 : crédits de tous les drapeaux",
      all(nom in base48 for nom in [
          "Dave Johnston", "George Dingwall", "Motoroil", "Nimlar",
          "Pedro A. Gracia Fajardo", "Daniele Schirmo",
      ])
      and "CC BY 3.0" in base48 and "CC BY-SA 2.5" in base48
      and "Drapeaux :" in base48)
check("i18n V5.6 : styles CSS minifiés",
      ".btn-langue-icone" in css48min
      and ".drapeau-actif-image" in css48min)

catalogues48 = {
    "es": "Bienvenido", "oc": "Benlèu", "ca": "Benvingut",
    "it": "Benvenuto", "gl": "Benvido", "pt": "Bem-vindo",
    "eu": "Ongi etorri", "de": "Willkommen", "nl": "Welkom",
}
libelles48 = {
    "es": {"Accueil": "Inicio"},
    "oc": {"🧾 Ventes": "🧾 Vendas"},
    "ca": {"Trouver": "Trobar", "traiteur": "càtering"},
    "it": {"Trouver": "Trova"},
    "gl": {"Accueil": "Inicio",
           "Mentions légales &amp; RGPD": "Menciós legais &amp; RGPD"},
    "pt": {"Accueil": "Início"},
    "de": {"Accueil": "Startseite"},
    "nl": {"Accueil": "Startpagina"},
}
for langue48, bienvenue48 in catalogues48.items():
    po48 = open(os.path.join(RACINE, "locale", langue48, "LC_MESSAGES",
                             "django.po"), encoding="utf-8").read()
    check(f"i18n V5.6 : catalogue {langue48} complet",
          len(re.findall(r"(?m)^msgid ", po48)) == 2291
          and f'msgid "Bienvenue"\nmsgstr "{bienvenue48}"' in po48
          and 'msgid "Drapeaux :"' in po48)
    for msgid48, msgstr48 in libelles48.get(langue48, {}).items():
        check(f"i18n V5.6 : libellé {langue48} — {msgid48}",
              f'msgid "{msgid48}"\nmsgstr "{msgstr48}"' in po48)
    if langue48 in {"eu", "nl"}:
        check(f"i18n V5.6 : placeholder %d {langue48}",
              '#{%d}' not in po48 and '#%d' in po48)
    reponse48 = c.get(f"/{langue48}/")
    html48 = reponse48.content.decode()
    check(f"i18n V5.6 : badge et sélecteur {langue48}",
          reponse48.status_code == 200
          and f'class="langue-courante langue-{langue48}"' in html48
          and f'class="drapeau-actif-image" src="{images48[langue48]}"'
          in html48
          and html48.count('class="btn-langue-icone"') >= 11,
          reponse48.status_code)


# ------------- 49. créoles antillais et réunionnais (V5.7)
settings57 = open(os.path.join(RACINE, "config", "settings.py"),
                  encoding="utf-8").read()
contexte57 = open(os.path.join(RACINE, "portal", "context.py"),
                  encoding="utf-8").read()
base57 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
images57 = {
    "gcf": "https://upload.wikimedia.org/wikipedia/commons/8/8a/Flag_of_Guadeloupe_(Local).svg",
    "rcf": "https://upload.wikimedia.org/wikipedia/commons/8/8e/Proposed_flag_of_R%C3%A9union_(VAR).svg",
}
check("i18n V5.7 : 13 langues dont GCF et RCF",
      '("gcf", "Kreyòl antillais")' in settings57
      and '("rcf", "Kréol réyinyoné")' in settings57
      and settings57.count('    ("') >= 13)
check("i18n V5.7 : drapeaux GCF/RCF et crédits",
      all(urlle in contexte57 for urlle in images57.values())
      and '"gcf": "🇬🇵"' in contexte57 and '"rcf": "🇷🇪"' in contexte57
      and all(nom in base57 for nom in ["Germenfer", "Ch1902", "CC BY-SA 4.0"]))

catalogues57 = {
    "gcf": {
        "Bienvenue": "Byenveni", "Accueil": "Akèy", "Trouver": "Jwenn",
        "horaires d'ouverture": "lè ouvèti",
    },
    "rcf": {
        "Bienvenue": "Byenvini", "Accueil": "Akèy", "Trouver": "Trouv",
        "horaires d'ouverture": "lorèr d'ouvertir",
    },
}
for langue57, libelles57 in catalogues57.items():
    po57 = open(os.path.join(RACINE, "locale", langue57, "LC_MESSAGES",
                             "django.po"), encoding="utf-8").read()
    js57 = open(os.path.join(RACINE, "locale", langue57, "LC_MESSAGES",
                             "djangojs.po"), encoding="utf-8").read()
    check(f"i18n V5.7 : catalogues {langue57} complets",
          len(re.findall(r"(?m)^msgid ", po57)) == 2291
          and len(re.findall(r"(?m)^msgid ", js57)) == 100
          and 'msgid "Drapeaux :"' in po57
          and f'"Language: {langue57}\\n"' in po57
          and "ankor ankor" not in po57)
    for msgid57, msgstr57 in libelles57.items():
        check(f"i18n V5.7 : libellé {langue57} — {msgid57}",
              f'msgid "{msgid57}"\nmsgstr "{msgstr57}"' in po57)
    reponse57 = c.get(f"/{langue57}/")
    html57 = reponse57.content.decode()
    check(f"i18n V5.7 : badge et sélecteur {langue57}",
          reponse57.status_code == 200
          and f'class="langue-courante langue-{langue57}"' in html57
          and f'class="drapeau-actif-image" src="{images57[langue57]}"'
          in html57
          and html57.count('class="btn-langue-icone"') >= 13,
          reponse57.status_code)


# ------------- 50. carte de recherche et zones de langues (V5.8/V5.9)
import json as json58  # noqa: E402

js58 = open(os.path.join(RACINE, "static", "js", "search-map.js"),
            encoding="utf-8").read()
template58 = open(os.path.join(RACINE, "templates", "portal",
                               "search_results.html"), encoding="utf-8").read()
css58 = open(os.path.join(RACINE, "static", "css", "carte-langues.css"),
             encoding="utf-8").read()
with open(os.path.join(RACINE, "static", "data",
                       "langues-zones-detaille-manifest.json"),
          encoding="utf-8") as f58:
    manifest58 = json58.load(f58)
geo58 = {"type": "FeatureCollection", "metadata": manifest58["metadata"],
         "features": []}
for part58 in manifest58["parts"]:
    with open(os.path.join(RACINE, "static", "data", part58),
              encoding="utf-8") as f58:
        geo58["features"].extend(json58.load(f58)["features"])

check("V5.9 : fond mondial OSM sans clé API avec attribution",
      "https://tile.openstreetmap.org/{z}/{x}/{y}.png" in js58
      and "basemaps.cartocdn.com" not in js58
      and "fondMonde.addTo(carte)" in js58
      and "openstreetmap.org/copyright" in js58
      and "openstreetmap.org/fixthemap" in js58)
check("V5.9 : boutons de mode avec un seul symbole",
      'icone: "🚜"' in js58 and 'icone: "🍽️"' in js58
      and 'icone: "🍾"' in js58 and 'icone: "🎪"' in js58
      and 'icone: "🚜🥬"' not in js58 and 'icone: "🍽️🚚"' not in js58
      and 'icone: "🍾🍺"' not in js58 and 'icone: "🎪🏪"' not in js58)
check("V5.9 : légende All-in-1 sur toute la largeur",
      ".legende-sous-carte .map-legend:has(.legend-titre) .legend-symbole" in css58
      and "grid-template-columns: repeat(auto-fit" in css58
      and "max-width: none" in css58 and "width: 100%" in css58)
check("V5.8 : légende déplacée sous la carte",
      'id="legende-recherche"' in template58
      and 'getElementById("legende-recherche")' in js58
      and "legend.onAdd()" in js58
      and ".legende-sous-carte .map-legend" in css58
      and "position: static !important" in css58)
check("V5.8 : mode actif plus grand et contrasté",
      ".mode-carte a.mode-actif" in css58
      and "min-width: 3.1rem" in css58 and "border-color: #ffca28" in css58)
check("V5.8 : couche des langues et seuils de zoom",
      "coucheLangues" in js58 and "SEUIL_LANGUES = 2" in js58
      and "zoom_label" in js58 and "label-langue" in css58
      and 'data-langues-url="{% static \'data/langues-zones-detaille-manifest.json\' %}?v=21"'
      in template58)
check("V5.12 : GeoJSON valide avec groupes officiels et régionaux",
      geo58.get("type") == "FeatureCollection"
      and len(geo58.get("features", [])) == 128
      and sum(f.get("properties", {}).get("type_zone") == "langue_officielle_cldr"
              for f in geo58["features"]) == 122
      and sum(f.get("properties", {}).get("type_zone") == "langue_regionale"
              for f in geo58["features"]) == 6
      and all(f.get("geometry", {}).get("type") in {"Polygon", "MultiPolygon"}
              for f in geo58["features"]))
check("V5.12 : Brésil uniquement portugais et langues non cataloguées marquées",
      any(f.get("properties", {}).get("code") == "off_pt"
          and "BR" in f["properties"].get("territoires", "").split(",")
          for f in geo58["features"])
      and not any(f.get("properties", {}).get("code") == "off_en"
                  and "BR" in f["properties"].get("territoires", "").split(",")
                  for f in geo58["features"])
      and all("(nd)" in f["properties"].get("label", "")
              for f in geo58["features"]
              if f.get("properties", {}).get("type_zone") == "langue_officielle_cldr"
              and any(code not in geo58["metadata"]["langues_prises_en_charge"]
                      for code in f["properties"].get("codes", []))))
check("V5.8 : sources et avertissement d'approximation documentés",
      any("Natural Earth" in s for s in geo58.get("metadata", {}).get("sources", []))
      and "approch" in geo58.get("metadata", {}).get("avertissement", ""))


# ------------- 51. guides utilisateur public et pro (V5.10)
c51 = Client()
r51 = c51.get("/aide/")
html51 = r51.content.decode()
check("V5.10 : guide public accessible sans connexion",
      r51.status_code == 200 and "Le portail en bref" in html51,
      r51.status_code)
r51en = Client().get("/en/aide/")
html51en = r51en.content.decode()
check("V5.10 : guide public traduit en anglais",
      r51en.status_code == 200
      and ("The portal at a glance" in html51en or "Portal help" in html51en),
      r51en.status_code)
r51anon = Client().get("/espace-pro/aide/")
check("V5.10 : guide pro réservé aux comptes connectés",
      r51anon.status_code == 302 and "next=" in r51anon.url,
      r51anon.status_code)
c51pro = Client()
c51pro.login(username="ferme", password="pw12345!")
r51pro = c51pro.get("/espace-pro/aide/")
html51pro = r51pro.content.decode()
check("V5.10 : guide pro avec l'espace et le vocabulaire actifs",
      r51pro.status_code == 200
      and "Ferme des Tests" in html51pro and "Récoltes" in html51pro,
      r51pro.status_code)
r51proen = c51pro.get("/en/espace-pro/aide/")
html51proen = r51proen.content.decode()
check("V5.10 : guide pro traduit en anglais",
      r51proen.status_code == 200
      and ("Your space" in html51proen or "Welcome to your space" in html51proen)
      and "Ferme des Tests" in html51proen,
      r51proen.status_code)


# ------------- 52. rendu progressif et étiquettes calligraphiées (V5.11)
check("V5.11 : polygones filtrés selon le zoom",
      all(x in js58 for x in (
          "function zoomPolygone", "function polygonesAvecMetrics",
          "entite.polygons.forEach", "polygone.minZoom",
          "langueCoucheVisible")))
check("V5.11 : labels orientés et collisions à l'écran",
      all(x in js58 for x in (
          "function angleLabel", "--langue-angle", "getBoundingClientRect",
          "rectanglesSeTouchent", "requestAnimationFrame")))
check("V5.11 : calligraphie sans cadre et lisibilité mobile",
      ".label-langue-secondaire" in css58
      and "transform: rotate(var(--langue-angle" in css58
      and "background: transparent" in css58
      and "border: 0" in css58
      and "transform: none" in css58
      and "box-shadow: 0 1px 4px" not in css58)
check("V5.12 : manifeste détaillé, fusion et version de cache",
      "data/langues-zones-detaille-manifest.json" in template58
      and "function fusionnerManifestLangues" in js58
      and manifest58.get("type") == "MonPetitProducteurLocal.LanguesManifest"
      and len(manifest58.get("parts", [])) == 4
      and len(manifest58.get("order", [])) == 128
      and "search-map.js' %}?v=21" in template58)
check("V5.12 : ancres pays, légende et sources documentées",
      len(geo58.get("features", [])) == 128
      and any("Natural Earth 1:10m" in s
              for s in geo58.get("metadata", {}).get("sources", []))
      and any("osm-boundaries" in s
              for s in geo58.get("metadata", {}).get("sources", []))
      and "function specsLabels" in js58 and "props.pays" in js58
      and "nomLabelLangue" in js58
      and js58.count("var coucheLangues =") == 1
      and js58.count("function majRenduLangues") == 1)

# ------------- 53. ergonomie de la carte et légende V5.13
check("V5.13 : légende des langues visible, catalogue et emprise",
      "function majLegendeLangues" in js58
      and "function langueVisibleDansEmprise" in js58
      and "bounds.intersects" in js58
      and 'libelle.indexOf("(nd)")' in js58
      and "langues_prises_en_charge" in js58
      and "majLegendeLangues();" in js58)
check("V5.13 : couche Zone de langue traduite et outils hors canvas",
      'NOM_LAYER_LANGUES = "Zone de langue"' in js58
      and 'id="libelle-couche-langues"' in template58
      and 'id="recherche-localisation-carte"' in template58
      and 'id="navigation-carte"' in template58
      and 'class="map-outils"' in template58
      and 'L.control.zoom({ position: "bottomright" })' in js58
      and "search-map.js' %}?v=21" in template58)
check("V5.13 : nom de couche present dans tous les catalogues JS",
      all('msgid "Zone de langue"' in open(os.path.join(
          RACINE, "locale", langue, "LC_MESSAGES", "djangojs.po"),
          encoding="utf-8").read()
          for langue in ("ca", "de", "en", "es", "eu", "gcf", "gl",
                         "it", "nl", "oc", "pt", "rcf")))


# ------------- 54. couche bioclimatique et ergonomie V5.14
with open(os.path.join(RACINE, "static", "data",
                       "zones-bioclimatiques.geojson"),
          encoding="utf-8") as f54:
    bioclim54 = json58.load(f54)
check("V5.14 : zones bioclimatiques Köppen-Geiger structurées",
      bioclim54.get("type") == "FeatureCollection"
      and len(bioclim54.get("features", [])) == 31
      and all(f.get("geometry", {}).get("type") == "MultiPolygon"
              for f in bioclim54["features"])
      and bioclim54.get("metadata", {}).get("periode") == "1976-2000"
      and bioclim54.get("metadata", {}).get("licence") == "CC BY 4.0")
check("V5.14 : modes en haut centré, roulette et zoom en bas à droite",
      all(x in js58 for x in (
          "var modeBarre", "id = \"navigation-modes\"",
          "centrerModeActif", "addEventListener(\"wheel\"",
          "L.control.zoom({ position: \"bottomright\" })"))
      and 'L.control({ position: "bottomleft" })' not in js58)
check("V5.14 : couche bioclimatique traduite dans le template",
      all(x in template58 for x in (
          "data-bioclim-url", "toggle-zones-bioclim",
          "libelle-couche-bioclim", "bioclim-legende",
          "Zones bioclimatiques", "search-map.js' %}?v=")))
check("V5.14 : styles responsives de la barre et légende bioclimatique",
      all(x in css58 for x in (
          "#carte-recherche .mode-carte", "overflow-x: auto",
          "scroll-snap-type", ".bioclim-legende",
          ".leaflet-control-zoom")))
check("V5.14 : nom bioclimatique present dans tous les catalogues JS",
      all('msgid "Zones bioclimatiques"' in open(os.path.join(
          RACINE, "locale", langue, "LC_MESSAGES", "djangojs.po"),
          encoding="utf-8").read()
          for langue in ("ca", "de", "en", "es", "eu", "gcf", "gl",
                         "it", "nl", "oc", "pt", "rcf")))


# ------------- 55. ergonomie mobile de la carte et du pied de page (V5.15)
base55 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
css_append55 = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                    encoding="utf-8").read()
check("V5.15 : les deux filtres texte restent côte à côte",
      'class="filtres-texte"' in template58
      and ".filtres-texte" in css_append55
      and ".search-bar .filtres-texte input" in css_append55
      and "min-width:0" in css_append55)
check("V5.15 : outils mobile sur une ligne et couches en haut à gauche",
      "flex-wrap: nowrap" in css58
      and "{ position: \"topleft\" }" in js58
      and "#carte-recherche .leaflet-control-layers" in css58
      and "max-height: calc(100% - 4.3rem)" in css58)
check("V5.15 : mode actif centré au clic et fond limité à la vue active",
      "centrerModeActif(\"smooth\", btn)" in js58
      and "window.setTimeout" in js58
      and "#carte-recherche .mode-carte .mode-btn.mode-actif" in css58
      and "background: transparent" in css58)
check("V5.15 : crédits de drapeaux repliables conservés",
      'class="drapeau-attribution-block"' in base55
      and ".drapeau-attribution-block" in css_append55)
check("V5.15 : liens du bas de page lisibles en clair et en sombre",
      ".site-footer .footer-bottom-bar a" in css_append55
      and "html.dark .site-footer .footer-bottom-bar a" in css_append55
      and "color:#2f4d28!important" in css_append55
      and "color:#c5e1a5!important" in css_append55)


# ------------- 56. drapeaux sur deux lignes et bandeau fixe (V5.16)
base56 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
css_append56 = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                    encoding="utf-8").read()
check("V5.16 : langue officielles et régionales dans deux groupes",
      'class="langue-groupes"' in base56
      and "langue-groupe-officielles" in base56
      and "langue-groupe-regionales" in base56
      and ">OFF<" in base56 and ">REG<" in base56)
check("V5.16 : deux rangées avec retour à la ligne sans scroll horizontal",
      ".form-langue.langues-selecteur{display:flex;flex-wrap:wrap" in css_append56
      and ".langue-groupes{display:flex;flex:1 1 24rem;flex-direction:column" in css_append56
      and ".langue-groupe-liste{display:flex;flex-wrap:wrap" in css_append56
      and "overflow:visible" in css_append56
      and "overflow-x:auto" not in css_append56[css_append56.find(".form-langue.langues-selecteur"):css_append56.find(".form-langue.langues-selecteur") + 500])
check("V5.16 : bandeau de drapeaux fixe et pleine largeur",
      ".footer-bottom-bar{position:fixed;left:0;right:0;bottom:0;width:100%;box-sizing:border-box" in css_append56)
check("V5.16 : marge latérale du footer principal seulement",
      ".footer-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:1.2rem;margin-bottom:1.2rem;padding-right:3.6rem" in css_append56
      and "padding:0.4rem 0.8rem" in css_append56)
check("V5.16 : hauteur du bandeau mesurée et boutons décalés",
      "function adapterBandeau()" in base56
      and "--hauteur-bandeau-langues" in base56
      and "body{padding-bottom:var(--hauteur-bandeau-langues,8rem)" in css_append56
      and ".scroll-nav{bottom:var(--hauteur-bandeau-langues)!important" in css_append56
      and ".btn-aide-flottant{bottom:var(--hauteur-bandeau-langues)" in css_append56
      and "calc(var(--hauteur-bandeau-langues)+" not in css_append56)
check("V5.16 : version de cache CSS présente",
      "append.min.css' %}?v=" in base56)


# ------------- 57. boutons de scroll, modes carte et box admin (V5.17)
base57 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
template57 = open(os.path.join(RACINE, "templates", "portal",
                               "search_results.html"), encoding="utf-8").read()
css_append57 = open(os.path.join(RACINE, "static", "css", "append.min.css"),
                    encoding="utf-8").read()
css_carte57 = open(os.path.join(RACINE, "static", "css", "carte-langues.css"),
                   encoding="utf-8").read()
check("V5.17 : les flèches de scroll passent au-dessus du bouton aide",
      ".scroll-nav{bottom:var(--hauteur-bandeau-langues)!important;transform:translateY(-3.5rem)" in css_append57
      and ".btn-aide-flottant{bottom:var(--hauteur-bandeau-langues);transform:translateY(-0.75rem)" in css_append57)
check("V5.17 : vues inactives translucides et vue active agrandie",
      "#carte-recherche .mode-carte .mode-btn" in css_carte57
      and "background: rgba(255, 255, 255, 0.72)" in css_carte57
      and "background: rgba(20, 26, 16, 0.72)" in css_carte57
      and "#carte-recherche .mode-carte .mode-btn.mode-actif" in css_carte57
      and "transform: scale(1.14)" in css_carte57
      and "z-index: 1" in css_carte57)
check("V5.17 : stats admin sur grille responsive et popovers dans la fenêtre",
      ".bloc-session .bloc-session-stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))" in css_append57
      and ".bloc-session .stats-item{display:block;min-width:0;max-width:100%" in css_append57
      and ".bloc-session .bloc-session-stat{display:inline-block;max-width:100%;white-space:normal;overflow-wrap:anywhere" in css_append57
      and ".bloc-session .stats-pop{position:fixed;left:50%;right:auto;top:50%;bottom:auto;transform:translate(-50%,-50%)" in css_append57
      and "max-height:calc(100vh - 2rem)" in css_append57
      and "grid-template-columns:minmax(0,1fr)" in css_append57)
check("V5.17 : versions de cache CSS incrémentées",
      "append.min.css' %}?v=" in base57
      and "carte-langues.css' %}?v=" in template57)




# ------------- 58. libellés bioclimatiques explicites (V5.18)
with open(os.path.join(RACINE, "static", "data",
                       "zones-bioclimatiques.geojson"),
          encoding="utf-8") as f58b:
    bioclim58b = json58.load(f58b)
check("V5.18 : les 31 classes ont un libellé climatique explicite",
      len(bioclim58b.get("features", [])) == 31
      and all(f.get("properties", {}).get("libelle")
              for f in bioclim58b["features"])
      and all(c.get("libelle")
              for c in bioclim58b.get("metadata", {}).get("classes", [])))
check("V5.18 : légende et info-bulles utilisent les libellés traduits",
      "function libelleBioclim" in js58
      and "return traduire(props.libelle || code)" in js58
      and "document.createTextNode(texte)" in js58
      and "esc(titre)" in js58)
check("V5.18 : libellés présents dans tous les catalogues JS",
      all('msgid "Climat tropical · températures chaudes, pluies ou saison sèche"' in open(
          os.path.join(RACINE, "locale", langue, "LC_MESSAGES", "djangojs.po"),
          encoding="utf-8").read()
          for langue in ("ca", "de", "en", "es", "eu", "gcf", "gl",
                         "it", "nl", "oc", "pt", "rcf")))
check("V5.18 : caches cartographiques et libellés longs sans débordement",
      "carte-langues.css' %}?v=21" in template58
      and "search-map.js' %}?v=21" in template58
      and "zones-bioclimatiques.geojson' %}?v=2" in template58
      and ".bioclim-puce" in css58
      and "white-space: normal" in css58
      and "overflow-wrap: anywhere" in css58)

# ------------- 59. étiquettes linguistiques et navigation i18n (V5.19)
js59 = open(os.path.join(RACINE, "static", "js", "search-map.js"),
            encoding="utf-8").read()
base59 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
template59 = open(os.path.join(RACINE, "templates", "portal",
                               "search_results.html"), encoding="utf-8").read()
css59 = open(os.path.join(RACINE, "static", "css", "carte-langues.css"),
             encoding="utf-8").read()
context59 = open(os.path.join(RACINE, "portal", "context.py"),
                 encoding="utf-8").read()
check("V5.19 : ancrage dans le polygone principal et déduplication contiguë",
      "function pointDansPolygone" in js59
      and "function ancrageDansPolygonePrincipal" in js59
      and "function dedupliquerLabelsLangues" in js59
      and "entitesLanguesContigues" in js59
      and "!spec.doublon" in js59)
check("V5.19 : officiels horizontaux et régionaux en arc SVG plus petit",
      "function svgLabelCourbe" in js59
      and "<textPath" in js59
      and "label-langue-officielle" in js59
      and "label-langue-regionale" in js59
      and ".label-langue-officielle" in css59
      and ".label-langue-regionale" in css59
      and "transform: none" in css59
      and "rotate(var(--langue-angle" in css59
      and "font-size: 11px" in css59)
check("V5.19 : changement de langue conserve filters, carte et position",
      "request.GET.urlencode()" in context59
      and "suffixe" in context59
      and "form.form-langue-item" in base59
      and "mppl_scroll_exact" in base59
      and "mpplSauvegarderCarte" in base59
      and "mppl_carte_langue" in js59
      and "etatCartePourLangue" in js59
      and "restaurerEtatCarteLangue" in js59
      and "overlayadd" in js59)
check("V5.19 : versions de cache cartographiques incrémentées",
      "carte-langues.css' %}?v=21" in template59
      and "search-map.js' %}?v=21" in template59)

# ------------- 60. corrections des étiquettes régionales et du footer (V5.20)
js60 = open(os.path.join(RACINE, "static", "js", "search-map.js"),
            encoding="utf-8").read()
base60 = open(os.path.join(RACINE, "templates", "base.html"),
              encoding="utf-8").read()
template60 = open(os.path.join(RACINE, "templates", "portal",
                               "search_results.html"), encoding="utf-8").read()
css60 = open(os.path.join(RACINE, "static", "css", "carte-langues.css"),
             encoding="utf-8").read()
check("V5.20 : axe régional réel, ancre intérieure et confinement exact",
      "if (angle > 45)" not in js60
      and "if (angle < -45)" not in js60
      and "function segmentIntersectRectangle" in js60
      and "function rectangleDansPolygone" in js60
      and "function ajusterLabelRegionalDansPolygone" in js60
      and "translate(-50%, -50%)" in js60
      and "for (var i = 1; i < polygon.length; i++)" in js60
      and "overflow: hidden" in css60)
check("V5.20 : changement de langue depuis le footer restaure le bas",
      "piedVisible" in base60
      and 'xy[2] === "bas"' in base60
      and "window.scrollTo(x, enPied ? hauteurPage() : y)" in base60
      and "scrollRestoration" in base60
      and "removeItem(\"mppl_scroll_recherche\")" in base60
      and "setTimeout(restaurer, 250)" in base60)
check("V5.20 : versions de cache cartographiques incrémentées",
      "carte-langues.css' %}?v=21" in template60
      and "search-map.js' %}?v=21" in template60)

# ------------- 61. dissolve occitan et labels régionaux visibles (V5.21)
js61 = open(os.path.join(RACINE, "static", "js", "search-map.js"),
            encoding="utf-8").read()
template61 = open(os.path.join(RACINE, "templates", "portal",
                               "search_results.html"), encoding="utf-8").read()
with open(os.path.join(RACINE, "static", "data",
                       "langues-zones-detaille-4.geojson"),
          encoding="utf-8") as f61:
    langues61 = json58.load(f61)
occitan61 = next((f for f in langues61.get("features", [])
                  if f.get("properties", {}).get("code") == "oc"), None)
polygones_oc61 = (occitan61 or {}).get("geometry", {}).get("coordinates", [])
segments_oc61 = []
for polygone61 in polygones_oc61:
    for ring61 in polygone61:
        for a61, b61 in zip(ring61, ring61[1:]):
            a61 = tuple(round(float(v), 8) for v in a61)
            b61 = tuple(round(float(v), 8) for v in b61)
            if a61 != b61:
                segments_oc61.append(tuple(sorted((a61, b61))))
check("V5.21 : occitan est dissous sans frontières départementales internes",
      occitan61 is not None
      and occitan61.get("geometry", {}).get("type") == "MultiPolygon"
      and len(polygones_oc61) == 31
      and max((len(p[0]) for p in polygones_oc61), default=0) > 1000
      and all(ring[0] == ring[-1]
              for polygone61 in polygones_oc61 for ring in polygone61)
      and len(segments_oc61) == len(set(segments_oc61)))
check("V5.21 : les autres features linguistiques sont conservées",
      [f.get("properties", {}).get("code")
       for f in langues61.get("features", [])]
      == ["ca", "gl", "eu", "oc", "gcf", "rcf"])
check("V5.21 : labels régionaux sur chaque partie visible du polygone",
      all(x in js61 for x in (
          "function emprisePolygone", "function rectangleDansCarte",
          "function majCandidatsLangues", "itemsRegionales",
          "bounds.intersects(spec.emprise)", "polygoneEcranPourLabel",
          "polygonProj", "a.entite === b.entite",
          "carte.on(\"move\"")))
check("V5.21 : caches du manifeste et des fragments invalidés ensemble",
      "langues-zones-detaille-manifest.json' %}?v=21" in template61
      and "search-map.js' %}?v=21" in template61
      and "var suffixe = queryIndex >= 0 ? url.substring(queryIndex) : \"\";" in js61)

# ---------------------------------------------------------------- bilan
print("== RÉUSSITES ==")
for x in OK:
    print(" OK", x)
print("== ÉCHECS ==")
for x in KO:
    print(" KO", x)
if os.path.exists(BASE):
    os.remove(BASE)
sys.exit(1 if KO else 0)

# (lot pages légales — i18n 6 langues)

