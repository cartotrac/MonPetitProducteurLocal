"""Orchestrateur des agents métiers : verrou anti-chevauchement,
isolation de chaque agent, journal AgentRun, alerte e-mail en cas
d'échec. `lancer_agents` ne lève JAMAIS d'exception."""
import fcntl
import time

from django.conf import settings
from django.utils import timezone

# Importe les modules d'agents pour qu'ils s'enregistrent (@register).
from . import brouillon, onboarding  # noqa: F401


class ContexteAgent:
    """Contexte passé à chaque agent : dry_run, run en cours, journal."""

    def __init__(self, dry_run, run):
        self.dry_run = dry_run
        self.run = run
        self.journal = []

    def log(self, message):
        self.journal.append(message)


def verrouiller():
    """Verrou fichier non bloquant : deux cron qui se croisent ne se
    gênent pas. Retourne le descripteur ouvert (à fermer), ou None si
    un autre lancement tient déjà le verrou."""
    chemin = (getattr(settings, "AGENTS_LOCK_FILE", "")
              or "/tmp/mppl_agents.lock")
    f = open(chemin, "a+")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _alerte(sujet, corps):
    """Alerte l'administrateur (AGENTS_ALERT_EMAIL) via l'outbox."""
    email = getattr(settings, "AGENTS_ALERT_EMAIL", "")
    if not email:
        return
    try:
        from .models import OutboxMessage
        from .outbox import enqueue
        enqueue(canal=OutboxMessage.Canal.EMAIL, destinataire=email,
                sujet=sujet, corps=corps,
                cle="alerte:%s" % timezone.now().timestamp())
    except Exception:
        pass  # une alerte ne doit jamais faire échouer le run


def _run_isole(nom, dry_run, stdout, fonction):
    """Exécute `fonction(ctx)` dans un AgentRun, sans jamais propager."""
    from .models import AgentRun
    run = AgentRun.objects.create(agent=nom, dry_run=dry_run,
                                  statut=AgentRun.Statut.EN_COURS)
    ctx = ContexteAgent(dry_run, run)
    debut = time.monotonic()
    try:
        res = fonction(ctx) or {}
        run.nb_traites = int(res.get("traites", 0))
        run.nb_actions = int(res.get("actions", 0) or res.get("envoyes", 0))
        run.detail = {"journal": ctx.journal, **res}
        if res.get("statut") == AgentRun.Statut.IGNORE:
            run.statut = AgentRun.Statut.IGNORE
        elif res.get("partiel"):
            run.statut = AgentRun.Statut.PARTIEL
        else:
            run.statut = AgentRun.Statut.OK
    except Exception as err:
        run.statut = AgentRun.Statut.ERREUR
        run.erreur = "%s: %s" % (type(err).__name__, err)
        run.detail = {"journal": ctx.journal}
        _alerte("[MPPL] Agent « %s » en échec" % nom,
                "Agent : %s\nErreur : %s\n(dry_run=%s)"
                % (nom, run.erreur, dry_run))
    finally:
        run.fin = timezone.now()
        run.duree_secondes = round(time.monotonic() - debut, 3)
        run.save()
    if stdout is not None:
        stdout.write("[%s] %s — %s traité(s), %s action(s)%s"
                     % (run.statut, nom, run.nb_traites, run.nb_actions,
                        (" — " + run.erreur) if run.erreur else ""))
    return run


def lancer_agents(noms=None, dry_run=False, inclure_outbox=True,
                  stdout=None):
    """Lance l'outbox puis les agents demandés (tous par défaut).
    Retourne la liste des AgentRun. Ne lève jamais d'exception."""
    from .registry import REGISTRE, agents_disponibles
    if noms is None:
        noms = agents_disponibles()
    resultats = []
    if inclure_outbox:
        from . import outbox as outbox_mod
        resultats.append(_run_isole(
            "outbox", dry_run, stdout,
            lambda ctx: outbox_mod.traiter_outbox(dry_run=ctx.dry_run)))
    for nom in noms:
        agent = REGISTRE.get(nom)
        if agent is None:
            if stdout is not None:
                stdout.write("Agent inconnu : %s" % nom)
            continue
        resultats.append(_run_isole(nom, dry_run, stdout, agent.run))
    return resultats
