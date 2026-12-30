"""Lance les agents métiers — prévu pour un cron (AlwaysData) :

    */15 * * * *  cd /home/<compte>/<projet> && venv/bin/python manage.py lancer_agents >> logs/agents.log 2>&1

Options : --dry-run (n'écrit rien), --list, --sans-outbox, ou des noms
d'agents en argument (défaut : tous)."""
from django.core.management.base import BaseCommand

from agents import runner
from agents.registry import agents_disponibles


class Command(BaseCommand):
    help = "Lance les agents métiers (outbox comprise) — conçu pour un cron."

    def add_arguments(self, parser):
        parser.add_argument("agents", nargs="*",
                            help="Noms d'agents à lancer (défaut : tous)")
        parser.add_argument("--dry-run", action="store_true",
                            help="N'écrit rien (outbox comprise)")
        parser.add_argument("--list", action="store_true",
                            help="Liste les agents enregistrés et quitte")
        parser.add_argument("--sans-outbox", action="store_true",
                            help="Ne traite pas la file d'envoi")

    def handle(self, *args, **options):
        if options["list"]:
            for nom in agents_disponibles():
                self.stdout.write(nom)
            return
        verrou = runner.verrouiller()
        if verrou is None:
            self.stdout.write("Verrou actif : un autre lancement tourne "
                             "déjà, abandon.")
            return
        try:
            runs = runner.lancer_agents(
                noms=options["agents"] or None,
                dry_run=options["dry_run"],
                inclure_outbox=not options["sans_outbox"],
                stdout=self.stdout)
        finally:
            verrou.close()
        nb_erreurs = sum(1 for r in runs if r.statut == "ERREUR")
        if nb_erreurs:
            raise SystemExit(1)  # visible dans les logs cron
