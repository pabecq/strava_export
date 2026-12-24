#!/usr/bin/env bash
# Synchro Strava (si une session est en cache), analyse, puis page sombre output/dashboard.html (iframe de Homepage).
# Session absente ou expirée : la page est quand même refaite avec les données connues, et le script sort en erreur.
# Installer : python3 -m venv .venv && .venv/bin/pip install pandas==2.3.2 plotly requests python-dotenv
set -euo pipefail
cd "$(dirname "$0")/.."
py=.venv/bin/python
code=0
$py fetch_scraper.py || code=$?
$py analyse.py
DASHBOARD_THEME=dark DASHBOARD_OUTPUT_PATH=output/dashboard.html $py generate_site.py
exit $code
