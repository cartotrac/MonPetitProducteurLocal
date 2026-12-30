"""Agent « onboarding » (déterministe) : contrôle la fiche publique de
chaque espace pro et e-mail au gérant la liste des éléments manquants.

Anti-spam / idempotence : l'e-mail n'est renvoyé que si la liste des
éléments manquants a CHANGÉ (la clé de l'outbox contient un hash de la
liste)."""
import hashlib

from django.conf import settings

from .models import OutboxMessage
from .outbox import enqueue
from .registry import register

LIBELLES_FICHE = {
    "siret": "votre numéro SIRET",
    "logo": "un logo pour votre espace",
    "description": ("une présentation de votre exploitation "
                    "(80 caractères minimum)"),
    "adresse": "une adresse complète (adresse, ville, code postal)",
    "geocodage": ("la géolocalisation de votre adresse (pour apparaître "
                 "sur la carte publique)"),
    "telephone": "un numéro de téléphone de contact",
    "point_livraison": "au moins un point de livraison avec un créneau",
    "produit": "au moins un article actif dans votre catalogue",
}


def fiche_manquants(exploitant):
    """Liste des clés des éléments manquants de la fiche publique."""
    manquants = []
    if not (exploitant.siret or "").strip():
        manquants.append("siret")
    if not exploitant.logo:
        manquants.append("logo")
    if len((exploitant.description or "").strip()) < 80:
        manquants.append("description")
    if not ((exploitant.adresse or "").strip()
            and (exploitant.ville or "").strip()
            and (exploitant.code_postal or "").strip()):
        manquants.append("adresse")
    if exploitant.latitude is None or exploitant.longitude is None:
        manquants.append("geocodage")
    if not (exploitant.telephone or "").strip():
        manquants.append("telephone")
    from portal.models import CreneauLivraison, Produit
    if not CreneauLivraison.objects.filter(exploitant=exploitant).exists():
        manquants.append("point_livraison")
    if not Produit.objects.filter(exploitant=exploitant,
                                  actif=True).exists():
        manquants.append("produit")
    return manquants


def _corps_email(exploitant, manquants):
    site = getattr(settings, "SITE_URL_PUBLIC", "").rstrip("/")
    lignes = "\n".join("- " + LIBELLES_FICHE[c] for c in manquants
                        if c in LIBELLES_FICHE)
    return (
        "Bonjour,\n\n"
        "L'agent « onboarding » du portail vient de contrôler votre fiche "
        "publique « %s » : %d élément(s) manquent pour qu'elle rassure vos "
        "futurs clients :\n\n%s\n\n"
        "Complétez-les ici : %s/parametres/\n"
        "Points de livraison : %s/points-livraison/\n"
        "Catalogue : %s/espace-pro-catalogues/\n\n"
        "Ce message ne vous sera renvoyé que si cette liste change.\n\n"
        "— MonPetitProducteurLocal (agent automatique, merci de ne pas "
        "répondre)"
        % (exploitant.nom_espace, len(manquants), lignes, site, site, site))


@register("onboarding")
class AgentOnboarding:
    """Parcourt les espaces pro réels et signale les fiches incomplètes."""

    def run(self, ctx):
        from portal.models import Exploitant
        traites = actions = 0
        for e in (Exploitant.objects.exclude(est_demo=True)
                  .select_related("user").order_by("pk")):
            traites += 1
            manquants = fiche_manquants(e)
            if not manquants:
                continue
            empreinte = hashlib.sha1(
                ",".join(manquants).encode("utf-8")).hexdigest()[:12]
            cle = "onboarding:%d:%s" % (e.pk, empreinte)
            if OutboxMessage.objects.filter(cle=cle).exists():
                continue  # même état déjà signalé : on ne spamme pas
            if not e.user.email:
                continue
            sujet = ("Votre fiche « %s » est à compléter (%d élément%s)"
                     % (e.nom_espace, len(manquants),
                        "s" if len(manquants) > 1 else ""))
            enqueue(canal=OutboxMessage.Canal.EMAIL,
                    destinataire=e.user.email, sujet=sujet,
                    corps=_corps_email(e, manquants), cle=cle,
                    exploitant=e, type_msg="ONBOARDING", ref_id=e.pk,
                    dry_run=ctx.dry_run)
            actions += 1
            ctx.log("fiche incomplète signalée à %s (%d manquants)"
                    % (e.nom_espace, len(manquants)))
        return {"traites": traites, "actions": actions}
