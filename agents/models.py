"""Modèles de l'app « agents » : piste d'audit des exécutions
(AgentRun), file d'envoi fiable (OutboxMessage) et suggestions soumises
au pro (SuggestionAgent) — jamais appliquées seules."""
from django.db import models
from django.utils import timezone


class AgentRun(models.Model):
    """Une exécution d'agent (ou de l'outbox), pour audit et alertes."""

    class Statut(models.TextChoices):
        EN_COURS = "EN_COURS", "En cours"
        OK = "OK", "OK"
        PARTIEL = "PARTIEL", "Partiel"
        ERREUR = "ERREUR", "Erreur"
        IGNORE = "IGNORE", "Ignoré"

    agent = models.CharField(max_length=60, db_index=True)
    statut = models.CharField(max_length=10, choices=Statut.choices,
                              default=Statut.EN_COURS)
    dry_run = models.BooleanField(default=False)
    nb_traites = models.PositiveIntegerField(default=0)
    nb_actions = models.PositiveIntegerField(default=0)
    detail = models.JSONField(default=dict, blank=True)
    erreur = models.TextField(blank=True)
    debut = models.DateTimeField(auto_now_add=True)
    fin = models.DateTimeField(null=True, blank=True)
    duree_secondes = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-debut"]

    def __str__(self):
        return "%s — %s (%s)" % (self.agent, self.statut, self.debut)


class OutboxMessage(models.Model):
    """File d'envoi e-mail/SMS avec tentatives et backoff. La clé unique
    rend l'envoi idempotent : deux appels avec la même `cle` ne créent
    qu'un seul message."""

    class Canal(models.TextChoices):
        EMAIL = "EMAIL", "E-mail"
        SMS = "SMS", "SMS"

    class Statut(models.TextChoices):
        EN_ATTENTE = "PENDING", "En attente"
        ENVOYE = "SENT", "Envoyé"
        ECHEC = "FAILED", "Échec définitif"

    cle = models.CharField(max_length=120, unique=True)
    canal = models.CharField(max_length=5, choices=Canal.choices,
                             default=Canal.EMAIL)
    destinataire = models.CharField(max_length=255)
    sujet = models.CharField(max_length=255, blank=True)
    corps = models.TextField()
    exploitant = models.ForeignKey("portal.Exploitant", null=True,
                                   blank=True,
                                   on_delete=models.SET_NULL)
    type_msg = models.CharField(max_length=60, blank=True)
    ref_id = models.PositiveIntegerField(null=True, blank=True)
    statut = models.CharField(max_length=8, choices=Statut.choices,
                              default=Statut.EN_ATTENTE, db_index=True)
    tentatives = models.PositiveSmallIntegerField(default=0)
    prochaine_tentative = models.DateTimeField(default=timezone.now)
    erreur = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    envoye_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["prochaine_tentative"]

    def __str__(self):
        return "%s → %s (%s)" % (self.canal, self.destinataire, self.statut)


class SuggestionAgent(models.Model):
    """Suggestion produite par un agent et soumise au pro : RIEN n'est
    appliqué automatiquement (human-in-the-loop)."""

    class Type(models.TextChoices):
        BROUILLON_FICHE = "BROUILLON_FICHE", "Brouillon de fiche (LLM)"
        HYGIENE_CATALOGUE = "HYGIENE_CATALOGUE", "Hygiène du catalogue"

    class Statut(models.TextChoices):
        PROPOSEE = "PROPOSEE", "Proposée"
        APPLIQUEE = "APPLIQUEE", "Appliquée"
        REFUSEE = "REFUSEE", "Refusée"

    agent = models.CharField(max_length=60, db_index=True)
    exploitant = models.ForeignKey("portal.Exploitant",
                                   on_delete=models.CASCADE)
    type = models.CharField(max_length=30, choices=Type.choices)
    payload = models.JSONField(default=dict, blank=True)
    statut = models.CharField(max_length=10, choices=Statut.choices,
                              default=Statut.PROPOSEE, db_index=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    traite_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        constraints = [
            models.UniqueConstraint(
                fields=["exploitant", "type"],
                condition=models.Q(statut=Statut.PROPOSEE),
                name="une_suggestion_en_attente_par_espace"),
        ]

    def __str__(self):
        return "%s — %s (%s)" % (self.agent, self.exploitant, self.type)
