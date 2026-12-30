"""Vues liées aux agents métiers (app « agents ») : le pro applique (ou
non) une suggestion proposée par un agent, ex. le brouillon de fiche
généré par l'agent LLM. La décision reste TOUJOURS humaine : aucun agent
n'écrit directement dans la fiche publique."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from agents.models import SuggestionAgent

from .models import exploitant_actif
from .views import exploitant_requis, proprietaire_requis


@login_required
@exploitant_requis
@proprietaire_requis
@require_POST
def appliquer_suggestion(request, pk):
    """Applique une suggestion en attente de l'espace courant (ex.
    brouillon de présentation LLM) — après relecture par le pro."""
    exploitant = exploitant_actif(request)
    suggestion = get_object_or_404(
        SuggestionAgent, pk=pk, exploitant=exploitant,
        statut=SuggestionAgent.Statut.PROPOSEE)
    if suggestion.type == SuggestionAgent.Type.BROUILLON_FICHE:
        texte = (suggestion.payload or {}).get("texte", "").strip()
        if texte:
            exploitant.description = texte
            exploitant.save(update_fields=["description"])
            messages.success(
                request, "✅ Brouillon appliqué à votre fiche publique. "
                "Relisez-le dans ⚙️ Paramètres et ajustez si besoin.")
    suggestion.statut = SuggestionAgent.Statut.APPLIQUEE
    suggestion.traite_le = timezone.now()
    suggestion.save(update_fields=["statut", "traite_le"])
    return redirect("portal:dashboard")
