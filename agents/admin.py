from django.contrib import admin

from .models import AgentRun, OutboxMessage, SuggestionAgent


@admin.register(AgentRun)
class AgentRunAdmin(admin.ModelAdmin):
    list_display = ("agent", "statut", "dry_run", "nb_traites", "nb_actions",
                    "debut", "fin", "duree_secondes")
    list_filter = ("agent", "statut", "dry_run")
    readonly_fields = ("debut", "fin")
    ordering = ("-debut",)


@admin.register(OutboxMessage)
class OutboxMessageAdmin(admin.ModelAdmin):
    list_display = ("cle", "canal", "destinataire", "statut", "tentatives",
                    "prochaine_tentative", "cree_le")
    list_filter = ("canal", "statut")
    search_fields = ("cle", "destinataire", "sujet")


@admin.register(SuggestionAgent)
class SuggestionAgentAdmin(admin.ModelAdmin):
    list_display = ("agent", "exploitant", "type", "statut", "cree_le",
                    "traite_le")
    list_filter = ("agent", "type", "statut")
