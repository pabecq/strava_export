#!/usr/bin/env bash
# Synchro des activités, analyse, puis page sombre output/dashboard.html (iframe de Homepage).
# Source : Intervals.icu si INTERVALS_API_KEY est dans .env, sinon la session Strava en cache.
# Synchro en échec : la page est quand même refaite avec les données connues, et le script sort en erreur.
# Installer : deploy/installer-larbin.sh
set -euo pipefail
cd "$(dirname "$0")/.."
py=.venv/bin/python
code=0
if grep -qs '^INTERVALS_API_KEY=.' .env; then $py fetch_intervals.py || code=$?
else $py fetch_scraper.py || code=$?; fi
$py analyse.py
DASHBOARD_THEME=dark DASHBOARD_OUTPUT_PATH=output/dashboard.html $py generate_site.py
exit $code
