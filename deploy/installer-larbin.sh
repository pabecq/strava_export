#!/usr/bin/env bash
# À lancer une fois à la main : demande la clé Intervals.icu, la vérifie, fait la première synchro, active la tâche.
# Se relance sans risque (nouvelle clé).
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q pandas==2.3.2 plotly requests python-dotenv

read -rsp "Clé API Intervals.icu (Settings > Developer, rien ne s'affiche) : " cle; echo
code=$(curl -s -m 30 -o /dev/null -w '%{http_code}' -K - "https://intervals.icu/api/v1/athlete/0/activities?oldest=$(date +%F)" <<<"user = \"API_KEY:$cle\"") || true
[ "$code" = 200 ] || { echo "Clé refusée ou service injoignable (code $code) : rien n'est changé."; exit 1; }
touch .env
{ grep -v '^INTERVALS_API_KEY=' .env || true; echo "INTERVALS_API_KEY=$cle"; } > .env.tmp && mv .env.tmp .env

.venv/bin/python fetch_intervals.py --depuis 2010-01-01   # tout l'historique, pour compléter la fréquence cardiaque
deploy/larbin.sh
mkdir -p ~/.config/systemd/user
for u in sport.service sport.timer; do ln -sfn "$PWD/deploy/$u" ~/.config/systemd/user/$u; done
systemctl --user daemon-reload
systemctl --user enable --now sport.timer
echo "En place : synchro toutes les 3 heures (journalctl --user -u sport)."
