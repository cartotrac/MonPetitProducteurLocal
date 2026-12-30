import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("portal", "0020_activite_viticulteur"),
    ]

    operations = [
        migrations.CreateModel(
            name="AgentRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("agent", models.CharField(db_index=True, max_length=60)),
                ("statut", models.CharField(choices=[("EN_COURS", "En cours"), ("OK", "OK"), ("PARTIEL", "Partiel"), ("ERREUR", "Erreur"), ("IGNORE", "Ignoré")], default="EN_COURS", max_length=10)),
                ("dry_run", models.BooleanField(default=False)),
                ("nb_traites", models.PositiveIntegerField(default=0)),
                ("nb_actions", models.PositiveIntegerField(default=0)),
                ("detail", models.JSONField(blank=True, default=dict)),
                ("erreur", models.TextField(blank=True)),
                ("debut", models.DateTimeField(auto_now_add=True)),
                ("fin", models.DateTimeField(blank=True, null=True)),
                ("duree_secondes", models.FloatField(blank=True, null=True)),
            ],
            options={"ordering": ["-debut"]},
        ),
        migrations.CreateModel(
            name="OutboxMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("cle", models.CharField(max_length=120, unique=True)),
                ("canal", models.CharField(choices=[("EMAIL", "E-mail"), ("SMS", "SMS")], default="EMAIL", max_length=5)),
                ("destinataire", models.CharField(max_length=255)),
                ("sujet", models.CharField(blank=True, max_length=255)),
                ("corps", models.TextField()),
                ("type_msg", models.CharField(blank=True, max_length=60)),
                ("ref_id", models.PositiveIntegerField(blank=True, null=True)),
                ("statut", models.CharField(choices=[("PENDING", "En attente"), ("SENT", "Envoyé"), ("FAILED", "Échec définitif")], db_index=True, default="PENDING", max_length=8)),
                ("tentatives", models.PositiveSmallIntegerField(default=0)),
                ("prochaine_tentative", models.DateTimeField(default=django.utils.timezone.now)),
                ("erreur", models.TextField(blank=True)),
                ("cree_le", models.DateTimeField(auto_now_add=True)),
                ("envoye_le", models.DateTimeField(blank=True, null=True)),
                ("exploitant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="portal.exploitant")),
            ],
            options={"ordering": ["prochaine_tentative"]},
        ),
        migrations.CreateModel(
            name="SuggestionAgent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("agent", models.CharField(db_index=True, max_length=60)),
                ("type", models.CharField(choices=[("BROUILLON_FICHE", "Brouillon de fiche (LLM)"), ("HYGIENE_CATALOGUE", "Hygiène du catalogue")], max_length=30)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("statut", models.CharField(choices=[("PROPOSEE", "Proposée"), ("APPLIQUEE", "Appliquée"), ("REFUSEE", "Refusée")], db_index=True, default="PROPOSEE", max_length=10)),
                ("cree_le", models.DateTimeField(auto_now_add=True)),
                ("traite_le", models.DateTimeField(blank=True, null=True)),
                ("exploitant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="portal.exploitant")),
            ],
            options={"ordering": ["-cree_le"]},
        ),
        migrations.AddConstraint(
            model_name="suggestionagent",
            constraint=models.UniqueConstraint(condition=models.Q(("statut", "PROPOSEE")), fields=("exploitant", "type"), name="une_suggestion_en_attente_par_espace"),
        ),
    ]
