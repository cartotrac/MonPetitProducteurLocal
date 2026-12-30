"""Outbox d'envoi e-mail/SMS : file fiable avec tentatives et backoff.

Pourquoi : envoyer un SMS (HTTP, timeout 10 s) ou un SMTP dans une
vue peut bloquer la requête. Ici, l'envoi est tenté aussitôt si
possible, et en cas d'échec le message reste en file pour être retenté
par le cron `manage.py lancer_agents` (backoff 15 min, 30, 60, 120,
puis échec définitif + alerte). L'envoi est idempotent (clé unique)."""
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import OutboxMessage

TENTATIVES_MAX = 5
RETARD_BASE_MINUTES = 15


def enqueue(canal, destinataire, sujet, corps, cle, exploitant=None,
            type_msg="", ref_id=None, dry_run=False):
    """Ajoute un message à l'outbox. Idempotent : la `cle` est unique,
    un second appel avec la même clé ne crée rien. En dry-run, n'écrit
    rien et retourne None."""
    if dry_run or not destinataire:
        return None
    msg, _cree = OutboxMessage.objects.get_or_create(
        cle=cle,
        defaults={"canal": canal, "destinataire": destinataire,
                  "sujet": sujet, "corps": corps, "exploitant": exploitant,
                  "type_msg": type_msg, "ref_id": ref_id,
                  "prochaine_tentative": timezone.now()})
    return msg


def _envoyer(msg):
    if msg.canal == OutboxMessage.Canal.SMS:
        from portal.notifications import envoyer_sms
        ok, info = envoyer_sms(msg.exploitant, msg.corps)
        if not ok:
            raise RuntimeError(info)
    else:
        send_mail(msg.sujet or "(sans objet)", msg.corps,
                  settings.DEFAULT_FROM_EMAIL, [msg.destinataire],
                  fail_silently=False)


def traiter_outbox(limite=50, dry_run=False):
    """Envoie les messages en attente dont la prochaine tentative est
    due. Jamais bloquant : chaque message est traité isolément."""
    maintenant = timezone.now()
    qs = (OutboxMessage.objects
          .filter(statut=OutboxMessage.Statut.EN_ATTENTE,
                  prochaine_tentative__lte=maintenant)
          .order_by("prochaine_tentative")[:limite])
    traites = envoyes = 0
    for msg in qs:
        traites += 1
        if dry_run:
            continue
        try:
            _envoyer(msg)
            msg.statut = OutboxMessage.Statut.ENVOYE
            msg.envoye_le = maintenant
            msg.erreur = ""
            msg.save(update_fields=["statut", "envoye_le", "erreur"])
            envoyes += 1
        except Exception as err:
            msg.tentatives += 1
            msg.erreur = str(err)[:500]
            if msg.tentatives >= TENTATIVES_MAX:
                msg.statut = OutboxMessage.Statut.ECHEC
            else:
                msg.prochaine_tentative = maintenant + timedelta(
                    minutes=RETARD_BASE_MINUTES * (2 ** (msg.tentatives - 1)))
            msg.save(update_fields=["tentatives", "erreur", "statut",
                                    "prochaine_tentative"])
    return {"traites": traites, "envoyes": envoyes}
