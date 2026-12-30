"""Appel minimal à l'API Mistral (chat completions) pour l'agent LLM
« brouillon de fiche ». Zéro dépendance externe (urllib, comme
portal/notifications.py).

RGPD : seules des informations PUBLIQUES de l'espace pro sont envoyées
(nom, activité, spécialité, mode de production, ville, quelques
noms d'articles) — jamais de SIRET, adresse, téléphone ou e-mail.
Mistral héberge en UE."""
import json
import urllib.request

from django.conf import settings


def _display(obj, champ):
    """Libellé d'un champ à choices, sans jamais lever d'exception."""
    try:
        getter = getattr(obj, "get_%s_display" % champ, None)
        return getter() if getter else ""
    except Exception:
        return ""


def rediger_presentation(exploitant, produits):
    """Rédige un brouillon de présentation de l'espace pro.
    Retourne le texte, ou None si l'API est indisponible."""
    if not getattr(settings, "MISTRAL_API_KEY", ""):
        return None
    donnees = {
        "nom_espace": exploitant.nom_espace,
        "activite": _display(exploitant, "activite"),
        "specialite": _display(exploitant, "specialite"),
        "mode_production": _display(exploitant, "mode_production"),
        "ville": exploitant.ville or "",
        "articles": list(produits),
    }
    systeme = (
        "Tu es l'assistant éditorial du portail MonPetitProducteurLocal, "
        "qui met en relation des producteurs locaux et des clients. "
        "Rédige en français une présentation courte (120 à 180 mots) de "
        "l'espace pro, chaleureuse et factuelle, à la troisième "
        "personne. N'invente aucun fait, aucun prix, aucune certification "
        "qui ne serait pas dans les données fournies. Ne mentionne jamais "
        "de donnée personnelle (SIRET, adresse, téléphone, e-mail). "
        "Réponds UNIQUEMENT par le texte de la présentation, sans titre "
        "ni explication.")
    user = ("Données publiques de l'espace :\n"
            + json.dumps(donnees, ensure_ascii=False, indent=2)
            + "\n\nRédige la présentation.")
    payload = {
        "model": getattr(settings, "MISTRAL_MODEL", "mistral-small-latest"),
        "messages": [
            {"role": "system", "content": systeme},
            {"role": "user", "content": user},
        ],
        "temperature": 0.4,
        "max_tokens": 400,
    }
    req = urllib.request.Request(
        settings.MISTRAL_API_BASE.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + settings.MISTRAL_API_KEY,
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError):
        return None
