# Agents métiers

L'app `agents` fait tourner des **agents métiers** au-dessus du portail,
lancés par **cron** (pas de worker dédié sur l'hébergement mutualisé) :

```
*/15 * * * *  cd /home/<compte>/<projet> && venv/bin/python manage.py lancer_agents >> logs/agents.log 2>&1
```

À mettre dans le panneau AlwaysData (**Avancé > Cron**), ou en crontab SSH.

## Agents livrés

| Agent | Type | Rôle |
| --- | --- | --- |
| `outbox` | infra | envoie la file e-mail/SMS (retry + backoff) |
| `onboarding` | déterministe | signale par e-mail les fiches pro incomplètes (SIRET, logo, description, adresse, géocodage, téléphone, point de livraison, article actif) |
| `brouillon_fiche` | LLM (Mistral) | rédige un **brouillon** de présentation pour les fiches vides ; proposé au pro, jamais appliqué seul |

## Règles de fiabilité (à respecter pour tout nouvel agent)

1. **Idempotence** : `get_or_create` + clé unique (outbox) ; rejouer un
   run ne doit rien faire de plus. L'e-mail onboarding n'est renvoyé
   que si la liste des manquants change (hash dans la clé).
2. **Verrou** : `manage.py lancer_agents` prend un verrou fichier
   (`AGENTS_LOCK_FILE`) ; deux cron qui se croisent ne se gênent pas.
3. **Isolation** : chaque agent tourne dans son propre `try/except` et
   son propre `AgentRun` (visible dans l'admin Django) ; un agent en
   panne n'empêche pas les autres et alerte `AGENTS_ALERT_EMAIL`.
4. **Outbox** : plus aucun envoi e-mail/SMS bloquant dans les vues —
   `portal/notifications.py` empile dans l'outbox en cas d'échec, le
   cron retente avec backoff (15 min, 30, 60, 120, puis échec définitif).
5. **Dry-run** : `manage.py lancer_agents --dry-run` n'écrit rien ;
   `--list` affiche les agents ; on peut ne lancer qu'un agent :
   `manage.py lancer_agents onboarding`.
6. **Human-in-the-loop** : les suggestions (`SuggestionAgent`) ne
   s'appliquent que via le bouton du pro (`/espace-pro/suggestion/<pk>/appliquer/`).
   Aucun agent n'écrit dans les commandes, prix ou paniers.

## Ajouter un agent

```python
# agents/mon_agent.py
from .registry import register

@register("mon_agent")
class MonAgent:
    def run(self, ctx):          # ctx.dry_run, ctx.log(...), ctx.run
        ...                      # retourner {"traites": n, "actions": m}
        return {"traites": n, "actions": m}
```

Puis l'importer dans `agents/runner.py` (`from . import mon_agent`).
Test : `scripts/tests_locaux/test_agents.py` (CI, avec le parcours).

## Agent LLM et RGPD

`brouillon_fiche` appelle l'API Mistral (`MISTRAL_API_KEY`,
`MISTRAL_MODEL`, `MISTRAL_API_BASE` dans le `.env`) **uniquement avec des
données publiques de l'espace** (nom, activité, spécialité, mode de
production, ville, noms d'articles) : jamais de SIRET, adresse,
téléphone ou e-mail. Sans clé API, l'agent est ignoré proprement
(`IGNORE`). Mistral héberge en UE. Le brouillon est relu et validé par
le pro avant publication.

## Variables d'environnement (voir `.env.example`)

- `AGENTS_LOCK_FILE` (défaut `./agents.lock`)
- `AGENTS_ALERT_EMAIL` (alerte en cas d'échec d'un agent ; vide = aucune)
- `SITE_URL_PUBLIC` (liens absolus dans les e-mails des agents)
- `MISTRAL_API_KEY`, `MISTRAL_API_BASE`, `MISTRAL_MODEL`

