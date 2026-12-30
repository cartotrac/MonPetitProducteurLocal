#!/usr/bin/env python3
"""Tests à froid de l'app « agents » (agents métiers, outbox, suggestions).

Même esprit que test_parcours.py : base sqlite jetable, e-mails en
mémoire (locmem), aucun accès réseau (l'agent LLM est ignoré sans
MISTRAL_API_KEY). Vérifie : fiche_manquants, runner (dry-run, idempotence,
verrou), outbox (envoi + backoff), agent LLM ignoré sans clé, vue
« appliquer la suggestion », context processor.

Usage : python3 scripts/tests_locaux/test_agents.py
Code de sortie : 0 si tout passe, 1 sinon (chaque échec affiché « KO »).
"""
import importlib
import os
import sys

import django.db.models as dm
from django.core.management import call_command
from django.db import connection

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
CHEMIN_ICI = os.path.dirname(os.path.abspath(__file__))
if RACINE not in sys.path:
    sys.path.insert(0, RACINE)
if CHEMIN_ICI not in sys.path:
    sys.path.insert(0, CHEMIN_ICI)
os.environ.setdefault("DJANGO_DEBUG", "1")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings_test")

django.setup()

# Base jetable PROPRE à cette suite : settings_test pointe sinon sur
# base_test.sqlite3, celle de test_parcours (les deux tournent en CI).
BASE = os.path.join(CHEMIN_ICI, "base_test_agents.sqlite3")
if os.path.exists(BASE):
    os.remove(BASE)
from django.conf import settings  # noqa: E402
settings.DATABASES["default"]["NAME"] = BASE

for appli in ("contenttypes", "auth", "sessions", "sites", "admin"):
    call_command("migrate", appli, interactive=False, verbosity=0)
call_command("migrate", "portal", "--fake", interactive=False, verbosity=0)
call_command("migrate", "agents", "--fake", interactive=False, verbosity=0)

with connection.schema_editor() as se:
    for module_nom in ("portal.models", "agents.models",
                      "allauth.account.models",
                      "allauth.socialaccount.models"):
        module = importlib.import_module(module_nom)
        for nom in dir(module):
            obj = getattr(module, nom)
            if (isinstance(obj, type) and issubclass(obj, dm.Model)
                    and obj.__module__ == module_nom):
                se.create_model(obj)

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.contrib.sites.models import Site  # noqa: E402
from django.core import mail  # noqa: E402
from django.test import Client, RequestFactory  # noqa: E402

from agents import runner  # noqa: E402
from agents.models import AgentRun, OutboxMessage, SuggestionAgent  # noqa: E402
from agents.onboarding import fiche_manquants  # noqa: E402
from portal.context import exploitant_contexte  # noqa: E402
from portal.models import (CreneauLivraison, Exploitant,  # noqa: E402
                           PointLivraison, Produit)

Site.objects.get_or_create(pk=1, defaults=dict(domain="example.com",
                                               name="example"))

ECHECS = []


def check(nom, ok, detail=""):
    print(("OK  " if ok else "KO  ") + nom
          + ((" — " + str(detail)) if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


User = get_user_model()
u_pro = User.objects.create_user("pro", email="pro@example.fr",
                                password="pw12345!")
u_complet = User.objects.create_user("pro2", email="pro2@example.fr",
                                     password="pw12345!")
e_incomplet = Exploitant.objects.create(
    user=u_pro, nom_espace="Ferme Test", slug="ferme-test",
    activite="MARAICHER", mode_production="CONV", visible=True)
e_complet = Exploitant.objects.create(
    user=u_complet, nom_espace="Ferme Complete", slug="ferme-complete",
    activite="MARAICHER", mode_production="AB", visible=True,
    siret="12345678901234", description="x" * 100,
    adresse="1 rue des Champs", ville="Lyon", code_postal="69001",
    telephone="0600000000", latitude=45.75, longitude=4.85)
pt = PointLivraison.objects.create(
    exploitant=e_complet, nom="Marché", adresse="Place", ville="Lyon",
    code_postal="69001", type_point="MARCHE")
CreneauLivraison.objects.create(
    exploitant=e_complet, point_livraison=pt, jour=2,
    heure_debut="08:00", heure_fin="12:00", frequence="H", capacite=10)
Produit.objects.create(exploitant=e_complet, nom="Carottes",
                       unite_vente="kg", prix="2.50", actif=True)

# 1. fiche_manquants
m = fiche_manquants(e_incomplet)
check("onboarding : fiche incomplète détectée",
      set(m) >= {"siret", "logo", "description", "adresse", "geocodage",
                 "telephone", "point_livraison", "produit"}, m)
check("onboarding : fiche complète = rien de manquant",
      fiche_manquants(e_complet) == [], fiche_manquants(e_complet))

# 2. dry-run : rien n'est écrit
runs = runner.lancer_agents(noms=["onboarding"], dry_run=True,
                            inclure_outbox=False)
check("runner : dry-run OK", bool(runs) and runs[0].statut == "OK"
      and runs[0].dry_run, runs[0].statut if runs else "rien")
check("runner : dry-run n'écrit pas dans l'outbox",
      OutboxMessage.objects.count() == 0, OutboxMessage.objects.count())

# 3. run réel : un e-mail pour l'espace incomplet, pas pour le complet
runs = runner.lancer_agents(noms=["onboarding"], dry_run=False,
                            inclure_outbox=False)
run = runs[0]
check("runner : run onboarding OK", run.statut == "OK", run.statut)
check("runner : 2 espaces traités, 1 action",
      run.nb_traites == 2 and run.nb_actions == 1,
      (run.nb_traites, run.nb_actions))
check("runner : 1 message PENDING dans l'outbox",
      OutboxMessage.objects.filter(statut="PENDING").count() == 1)
msg = OutboxMessage.objects.first()
check("outbox : destinataire = e-mail du pro",
      msg.destinataire == "pro@example.fr", msg.destinataire)
check("outbox : clé idempotente onboarding:<pk>:<hash>",
      msg.cle.startswith("onboarding:%d:" % e_incomplet.pk), msg.cle)

# 4. idempotence : relancer ne duplique pas le message
runner.lancer_agents(noms=["onboarding"], dry_run=False,
                     inclure_outbox=False)
check("runner : relancer ne duplique pas l'e-mail",
      OutboxMessage.objects.count() == 1, OutboxMessage.objects.count())

# 5. agent LLM sans clé = IGNORE (pas d'erreur, pas d'appel réseau)
runs = runner.lancer_agents(noms=["brouillon_fiche"], dry_run=False,
                            inclure_outbox=False)
check("llm : sans MISTRAL_API_KEY l'agent est ignoré proprement",
      runs[0].statut == "IGNORE", runs[0].statut)

# 6. outbox : envoi réel (backend locmem) puis statut SENT
res = runner.lancer_agents(noms=[], dry_run=False, inclure_outbox=True)
check("outbox : 1 message traité et envoyé",
      res[0].nb_actions == 1, res[0].detail)
msg.refresh_from_db()
check("outbox : statut SENT + e-mail parti en mémoire",
      msg.statut == "SENT" and len(mail.outbox) == 1,
      (msg.statut, len(mail.outbox)))

# 7. suggestion + vue « appliquer »
s = SuggestionAgent.objects.create(
    agent="brouillon_fiche", exploitant=e_incomplet,
    type="BROUILLON_FICHE", payload={"texte": "Présentation brouillon."})
c = Client()
check("vue : connexion du pro", c.login(username="pro",
                                         password="pw12345!"))
r = c.post("/espace-pro/suggestion/%d/appliquer/" % s.pk)
e_incomplet.refresh_from_db()
s.refresh_from_db()
check("vue : POST applique la suggestion (302)", r.status_code == 302,
      r.status_code)
check("vue : description mise à jour",
      e_incomplet.description == "Présentation brouillon.",
      e_incomplet.description)
check("vue : suggestion passée APPLIQUEE", s.statut == "APPLIQUEE",
      s.statut)

# 8. context processor : fiche_manquants exposé au template
rf = RequestFactory()
req = rf.get("/espace-pro/")
req.session = SessionStore()
req.user = u_pro
ctx = exploitant_contexte(req)
check("context : fiche_manquants exposé",
      "fiche_manquants" in ctx and "siret" in ctx["fiche_manquants"],
      ctx.get("fiche_manquants"))
check("context : brouillon_agent exposé (None ou SuggestionAgent)",
      ctx.get("brouillon_agent") is None
      or isinstance(ctx.get("brouillon_agent"), SuggestionAgent),
      ctx.get("brouillon_agent"))

# 9. verrou : un second lancement simultané est refusé
v = runner.verrouiller()
check("runner : verrou acquis", v is not None)
v2 = runner.verrouiller()
check("runner : second verrou refusé", v2 is None)
if v is not None:
    v.close()

# 10. audit : les AgentRun sont bien journalisés
check("audit : AgentRun journalisés",
      AgentRun.objects.count() >= 4, AgentRun.objects.count())

print()
if ECHECS:
    print("ECHECS: %d" % len(ECHECS))
    sys.exit(1)
print("Tous les tests agents passent.")
