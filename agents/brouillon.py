"""Agent LLM « brouillon_fiche » : pour les espaces dont la présentation
est vide ou trop courte, génère un brouillon via l'API Mistral et le
propose au gérant (SuggestionAgent + e-mail). Le brouillon n'est JAMAIS
appliqué automatiquement : le pro le relit et clique « Appliquer ».

Sans MISTRAL_API_KEY, l'agent est ignoré proprement (statut IGNORE)."""
from django.conf import settings

from .llm import rediger_presentation
from .models import OutboxMessage, SuggestionAgent
from .outbox import enqueue
from .registry import register

SEUIL_DESCRIPTION = 80


@register("brouillon_fiche")
class AgentBrouillonFiche:
    nom = "brouillon_fiche"

    def run(self, ctx):
        from portal.models import Exploitant, Produit
        if not getattr(settings, "MISTRAL_API_KEY", ""):
            return {"statut": "IGNORE", "traites": 0, "actions": 0,
                    "raison": "MISTRAL_API_KEY non configurée"}
        site = getattr(settings, "SITE_URL_PUBLIC", "").rstrip("/")
        traites = actions = 0
        for e in (Exploitant.objects.exclude(est_demo=True)
                  .select_related("user").order_by("pk")):
            if len((e.description or "").strip()) >= SEUIL_DESCRIPTION:
                continue  # fiche déjà rédigée
            if not e.user.email:
                continue
            if SuggestionAgent.objects.filter(
                    exploitant=e, type=SuggestionAgent.Type.BROUILLON_FICHE,
                    statut=SuggestionAgent.Statut.PROPOSEE).exists():
                continue  # un brouillon est déjà en attente de relecture
            traites += 1
            produits = list(Produit.objects
                            .filter(exploitant=e, actif=True)
                            .values_list("nom", flat=True)[:5])
            texte = rediger_presentation(e, produits)
            if not texte:
                ctx.log("appel LLM sans résultat pour %s" % e.nom_espace)
                continue
            if not ctx.dry_run:
                SuggestionAgent.objects.create(
                    agent=self.nom, exploitant=e,
                    type=SuggestionAgent.Type.BROUILLON_FICHE,
                    payload={"texte": texte})
                enqueue(
                    canal=OutboxMessage.Canal.EMAIL,
                    destinataire=e.user.email,
                    sujet="🤖 Un brouillon de présentation pour « %s »"
                          % e.nom_espace,
                    corps=("Bonjour,\n\n"
                           "Un brouillon de présentation de votre espace a "
                           "été rédigé à partir de votre fiche :\n\n%s\n\n"
                           "Relisez-le dans votre tableau de bord et appliquez-"
                           "le en un clic si vous le validez : %s/espace-pro/\n\n"
                           "— MonPetitProducteurLocal (agent automatique)"
                           % (texte, site)),
                    cle="brouillon:%d" % e.pk, exploitant=e,
                    type_msg="BROUILLON_FICHE", ref_id=e.pk)
            actions += 1
            ctx.log("brouillon proposé pour %s" % e.nom_espace)
        return {"traites": traites, "actions": actions}
