#!/usr/bin/env bash
# Déploiement de MonPetitProducteurLocal sur AlwaysData (mppl.cartotrac.fr).
#
# Usage, depuis la racine du projet sur le serveur :
#   bash scripts/deploy_prod.sh           # mise à jour standard
#   bash scripts/deploy_prod.sh --demo    # + recharge des espaces de DÉMO
#
# Le script :
#   1. récupère le code (git fetch + reset --hard origin/main) :
#      l'arbre de travail devient IDENTIQUE à origin/main, quel que
#      soit son état antérieur (fichiers générés modifiés, dossier
#      migrations supprimé, commits locaux) ;
#   2. met à jour les dépendances (requirements.txt) ;
#   3. sauvegarde la base AVANT toute migration — pg_dump (PostgreSQL)
#      ou copie du fichier SQLite — dans backups/ ;
#   4. lance check, migrate (RENAME COLUMN etc.), compile les catalogues
#      i18n (.po -> .mo, REGÉNÉRÉS à chaque déploiement : le .mo en ligne
#      serait sinon périmé et l'interface retomberait en français),
#      puis collectstatic ;
#      recharge éventuellement les espaces de démonstration (--demo) ;
#   5. redémarre le site WSGI (API AlwaysData si AD_API_KEY/AD_SITE_ID
#      sont définies, sinon rappel pour le faire depuis le panneau) ;
#   6. rappelle le rechargement dur du navigateur (Ctrl+Shift+R).
set -euo pipefail

cd "$(dirname "$0")/.."

if ! venv/bin/python -V >/dev/null 2>&1; then
  echo "ERREUR : le virtualenv venv/ est absent ou cassé — son" >&2
  echo "interpréteur Python n'existe plus. Recréez-le puis relancez :" >&2
  echo "  python3 -m venv venv" >&2
  echo "  venv/bin/pip install -r requirements.txt" >&2
  echo "  venv/bin/pip install \"psycopg[binary]\"" >&2
  exit 1
fi

DEMO=0
for arg in "$@"; do
  case "$arg" in
    --demo) DEMO=1 ;;
    *) echo "Option inconnue : $arg (usage : --demo)" >&2; exit 1 ;;
  esac
done

echo "==> 1/6 Récupération du code (fetch + reset dur sur origin/main)"
# Fetch + reset --hard : garantit un arbre de travail IDENTIQUE à
# origin/main, quoi qu'il se soit passé avant (fichiers générés
# modifiés, dossier migrations supprimé, commits locaux). Un simple
# git pull n'avance pas la branche dans ces états et partait alors
# en production avec du code périmé.
git fetch origin
git reset --hard origin/main
echo "   => $(git log --oneline -1)"
if [ ! -f portal/migrations/__init__.py ]; then
  echo "   ERREUR : portal/migrations est absent après le reset." >&2
  echo "   Vérifiez la branche (git status) puis relancez." >&2
  exit 1
fi

echo "==> 2/6 Dépendances"
venv/bin/pip install -q -r requirements.txt

echo "==> 3/6 Sauvegarde de la base"
mkdir -p backups
HORODAGE=$(date +%Y%m%d_%H%M%S)
if [ -f .env ] && grep -q "^DB_ENGINE=django.db.backends.postgresql" .env; then
  if ! command -v pg_dump >/dev/null 2>&1; then
    echo "   ERREUR : pg_dump introuvable — sauvegardez la base à la main avant de relancer." >&2
    exit 1
  fi
  # Lecture du .env clé par clé : jamais de "source" direct, les
  # mots de passe contiennent souvent des caractères spéciaux.
  lire_env() { grep -m1 "^$1=" .env | cut -d= -f2-; }
  DB_NAME=$(lire_env DB_NAME)
  DB_USER=$(lire_env DB_USER)
  DB_HOST=$(lire_env DB_HOST)
  DB_PORT=$(lire_env DB_PORT)
  DB_PASSWORD=$(lire_env DB_PASSWORD)
  PGPASSWORD="$DB_PASSWORD" pg_dump -h "$DB_HOST" -p "${DB_PORT:-5432}" -U "$DB_USER" "$DB_NAME" \
    | gzip > "backups/db_$HORODAGE.sql.gz"
  echo "   sauvegarde PostgreSQL : backups/db_$HORODAGE.sql.gz"
elif [ -f db.sqlite3 ]; then
  cp db.sqlite3 "backups/db_$HORODAGE.sqlite3"
  echo "   copie SQLite : backups/db_$HORODAGE.sqlite3"
else
  echo "   AVERTISSEMENT : base introuvable, aucune sauvegarde faite."
fi

echo "==> 4/6 Contrôle Django + migrations + catalogues i18n + statiques"
venv/bin/python manage.py check
venv/bin/python manage.py migrate
venv/bin/python scripts/compacter_catalogues.py locale
venv/bin/python scripts/optimiser_css.py
venv/bin/python manage.py collectstatic --noinput

if [ "$DEMO" = "1" ]; then
  echo "==> Recharge des espaces de DÉMONSTRATION"
  venv/bin/python manage.py peupler_demo --purge
  venv/bin/python manage.py peupler_demo
  venv/bin/python manage.py simuler_stats_demo
  echo "   identifiants : demo.<metier> / demo1234!"
fi

echo "==> 5/6 Redémarrage WSGI"
# Toujours redémarrer : le code Python est chargé en mémoire.
if [ -n "${AD_API_KEY:-}" ] && [ -n "${AD_SITE_ID:-}" ]; then
  curl -s -u "$AD_API_KEY:" -X POST "https://api.alwaysdata.com/v1/site/$AD_SITE_ID/restart/"
  echo "   site AlwaysData redémarré via l'API"
else
  echo "   PENSER À REDÉMARRER LE SITE WSGI depuis le panneau AlwaysData :"
  echo "   Web > Sites > mppl.cartotrac.fr > Redémarrer."
fi

echo "==> 6/6 Terminé — rechargement dur du navigateur : Ctrl+Shift+R"
