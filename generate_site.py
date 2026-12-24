import os
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots
from pathlib import Path
import datetime
import numpy as np

# --- CONFIGURATION ---
BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / 'output/analytics_strava.csv'
DAILY_FILE = BASE_DIR / 'output/daily_metrics.csv' # <-- AJOUT
# Configurable pour permettre les tests locaux (Windows) en plus du déploiement Linux réel.
OUTPUT_HTML = Path(os.getenv('DASHBOARD_OUTPUT_PATH', '/var/www/html/strava_dashboard.html'))

# Base URL du dashboard tel qu'accessible depuis TON navigateur (pas depuis le board),
# ex: http://192.168.1.42 ou https://xxx.ts.net. Nécessaire pour construire le lien du
# bookmarklet de reconnexion, qui doit pointer vers ce serveur depuis n'importe où.
DASHBOARD_BASE_URL = os.getenv('DASHBOARD_BASE_URL', '')
SESSION_SECRET_FILE = BASE_DIR / 'output/.session_secret'


def read_session_secret():
    if SESSION_SECRET_FILE.exists():
        return SESSION_SECRET_FILE.read_text(encoding='utf-8').strip()
    return None


# refresh.php exige le même secret que save_session.php (surtout si ce serveur est
# exposé sur internet via port forwarding) : sans token dans l'URL, le bouton échouerait.
_secret = read_session_secret()
SYNC_ENDPOINT = f"/refresh.php?token={_secret}" if _secret else "/refresh.php"


def build_reconnect_bookmarklet():
    """Génère le lien 'bookmarklet' : glissé dans les favoris, cliqué depuis strava.com
    (une fois connecté normalement), il envoie cookies + csrf-token à save_session.php
    sur ce serveur. Aucune automatisation du login Strava lui-même : uniquement un humain
    qui clique, donc aucun risque de détection anti-bot."""
    if not DASHBOARD_BASE_URL or not _secret:
        return None
    save_endpoint = f"{DASHBOARD_BASE_URL.rstrip('/')}/save_session.php?token={_secret}"
    js = (
        "(function(){"
        "if(!location.hostname.includes('strava.com')){alert('Ouvre cette page depuis strava.com (connecte) puis reclique.');return;}"
        "var m=document.querySelector('meta[name=\\'csrf-token\\']');"
        "if(!m){alert('Token CSRF introuvable. Es-tu connecte ?');return;}"
        "var c={};document.cookie.split(';').forEach(function(p){var i=p.indexOf('=');if(i===-1)return;c[p.slice(0,i).trim()]=decodeURIComponent(p.slice(i+1).trim());});"
        f"fetch('{save_endpoint}',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{cookies:c,csrf_token:m.content}})}})"
        ".then(function(r){return r.json();})"
        ".then(function(d){alert(d.success?'Session Strava mise a jour !':'Erreur : '+(d.message||'inconnue'));})"
        ".catch(function(e){alert('Impossible de contacter le dashboard : '+e);});"
        "})();"
    )
    return "javascript:" + js

# PALETTE PROFESSIONNELLE (Light Mode)
C_BG = "#f1f5f9"
C_CARD = "#ffffff"
C_TEXT = "#0f172a"
C_SUBTEXT = "#64748b"
C_CTL = "#2563eb"      # Fitness
C_ATL = "#e11d48"      # Fatigue
C_TSB_POS = "#10b981"  # Forme +
C_TSB_NEG = "#f59e0b"  # Forme -
C_ACCENT = "#fc4c02"
C_BORDER = "#e2e8f0"
C_BADGE = "#f8fafc"

# DASHBOARD_THEME=dark : version sombre, sans titre ni bouton de synchro (qui a besoin de
# PHP), pour un affichage en iframe dans un tableau de bord (Homepage).
DARK = os.getenv('DASHBOARD_THEME') == 'dark'
if DARK:
    C_BG, C_CARD, C_BORDER, C_BADGE = "#161617", "#161617", "#2e2e30", "#242425"
    C_TEXT, C_SUBTEXT, C_CTL, C_ATL = "#d6d6d2", "#8e8e8b", "#6fb3dd", "#e08a9b"
PLOT_TEMPLATE = "plotly_dark" if DARK else "simple_white"

# --- CHARGEMENT & NORMALISATION ---
if not DATA_FILE.exists():
    print("❌ Données introuvables. Lancez d'abord analyse.py")
    exit()

df = pd.read_csv(DATA_FILE)
df_daily = pd.read_csv(DAILY_FILE)

# Correction du bug de Timezone
df['date'] = pd.to_datetime(df['date']).dt.tz_localize(None)
df['start_date_local'] = pd.to_datetime(df['start_date_local']).dt.tz_localize(None)
df_daily['date'] = pd.to_datetime(df_daily['date']).dt.tz_localize(None)


# --- FILTRAGE (90 JOURS) ---
now = datetime.datetime.now()
# Plus rien depuis 2 semaines (session Strava expirée, le plus souvent) : on montre les 90 jours
# avant la dernière activité, en le disant, plutôt qu'une page vide.
last_activity = df['start_date_local'].max()
stale = (now - last_activity).days > 14
cutoff_date = (last_activity if stale else now) - datetime.timedelta(days=90)
period_str = "90 jours jusqu'au " + last_activity.strftime('%d/%m/%Y') if stale else "90 derniers jours"
df_chart = df[df['date'] >= cutoff_date].sort_values('date').copy()
df_daily_chart = df_daily[df_daily['date'] >= cutoff_date].sort_values('date').copy()

# --- MÉTRIQUES DE PERFORMANCE GLOBALES ---
if not df_daily.empty:
    last_row = df_daily.sort_values('date').iloc[-1] # On prend la chronologie !
    current_ctl = last_row.get('ctl', 0)
    current_atl = last_row.get('atl', 0)
    current_tsb = last_row.get('tsb', 0)
    
    date_7d_ago = last_row['date'] - datetime.timedelta(days=7)
    df_prev = df_daily[df_daily['date'] <= date_7d_ago]
    ramp_rate = current_ctl - df_prev.iloc[-1]['ctl'] if not df_prev.empty else 0

# LOGIQUE DE STATUT
if current_tsb < -30:
    status_text, status_class = "SURCHARGE (Risque)", "text-danger"
elif -30 <= current_tsb < -10:
    status_text, status_class = "OPTIMAL (Progression)", "text-success"
elif -10 <= current_tsb < 5:
    status_text, status_class = "MAINTIEN (Neutre)", "text-primary"
else:
    status_text, status_class = "TRANSITION (Récup)", "text-warning"

last_sync_str = now.strftime('%d/%m à %H:%M')

# --- GRAPHIQUE PRINCIPAL (PMC) ---
fig_pmc = make_subplots(specs=[[{"secondary_y": True}]])

# On utilise df_daily_chart pour avoir une courbe continue fluide
fig_pmc.add_trace(go.Bar(
    x=df_daily_chart['date'], y=df_daily_chart['tsb'], name="Forme (TSB)",
    marker=dict(color=df_daily_chart['tsb'].apply(lambda x: C_TSB_POS if x >= -10 else C_TSB_NEG)), opacity=0.5
), secondary_y=True)

fig_pmc.add_trace(go.Scatter(
    x=df_daily_chart['date'], y=df_daily_chart['ctl'], name="Fitness (CTL)", mode='lines',
    line=dict(color=C_CTL, width=4), fill='tozeroy', fillcolor='rgba(37, 99, 235, 0.05)'
), secondary_y=False)

fig_pmc.add_trace(go.Scatter(
    x=df_daily_chart['date'], y=df_daily_chart['atl'], name="Fatigue (ATL)", mode='lines',
    line=dict(color=C_ATL, width=1, dash='dot'),
), secondary_y=False)

fig_pmc.update_layout(template=PLOT_TEMPLATE, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
    margin=dict(l=10, r=10, t=30, b=10), height=400, legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1), hovermode="x unified")
fig_pmc.update_yaxes(showgrid=False, secondary_y=True, range=[-70, 40])
fig_pmc.update_yaxes(showgrid=True, gridcolor=C_BORDER, secondary_y=False)

# --- EFFICIENCE ---
df_run = df_chart[df_chart['sport_category'] == 'Run'].dropna(subset=['efficiency_factor']).copy()
if not df_run.empty:
    fig_eff = px.scatter(df_run, x='start_date_local', y='efficiency_factor', 
                         size='distance_km', color='efficiency_factor', color_continuous_scale='RdYlGn')
    fig_eff.update_layout(template=PLOT_TEMPLATE, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', height=300, margin=dict(l=0,r=0,t=0,b=0))
    fig_eff.update_coloraxes(showscale=False)
else:
    fig_eff = go.Figure()

# Sans fréquence cardiaque (le scraper ne la reçoit pas), pas d'efficience : on le dit plutôt qu'un graphe vide.
eff_html = (fig_eff.to_html(full_html=False, include_plotlyjs=False) if not df_run.empty
            else '<div class="small text-muted">Pas de fréquence cardiaque dans les données de cette période.</div>')

# --- BLOC STATS PAR SPORT (NOUVEAU) ---
sport_stats_html = ""
sports_config = [
    {'key': 'Run', 'label': 'Course', 'icon': '🏃', 'color': '#ea580c'},
    {'key': 'Ride', 'label': 'Cyclisme', 'icon': '🚴', 'color': '#0ea5e9'},
    {'key': 'Swim', 'label': 'Natation', 'icon': '🏊', 'color': '#0284c7'},
    {'key': 'Strength', 'label': 'Musculation', 'icon': '🏋️', 'color': '#475569'},
]

html_cards = []

for s in sports_config:
    # Filtrer les données pour ce sport (90 derniers jours)
    df_s = df_chart[df_chart['sport_category'] == s['key']]
    
    count = len(df_s)
    dist = df_s['distance_km'].sum()
    dur_h = df_s['duration_h'].sum()
    elev = df_s['total_elevation_gain'].sum()
    
    # Logique d'affichage spécifique demandée
    if s['key'] == 'Strength':
        # Pour la muscu : Focus sur le nombre de séances
        main_metric = f"{count}"
        main_unit = "SÉANCES"
        sub_metric = f"{int(dur_h)}h totales"
    elif s['key'] == 'Swim':
        # Pour la natation : conversion en mètres si < 5km pour lisibilité
        main_metric = f"{dist:.1f}"
        main_unit = "KM"
        sub_metric = f"{int(dur_h)}h • {count} s."
    else:
        # Run / Ride
        main_metric = f"{int(dist)}"
        main_unit = "KM"
        sub_metric = f"{int(elev)}m D+ • {count} s."

    # Opacité si inactif
    opacity = "1" if count > 0 else "0.4"
    
    card = f"""
    <div class="col-6 col-md-3" style="opacity: {opacity}">
        <div class="card p-3 h-100 border-start border-4" style="border-left-color: {s['color']} !important;">
            <div class="d-flex justify-content-between align-items-center mb-2">
                <span class="fw-bold text-uppercase small text-muted">{s['label']}</span>
                <span style="font-size: 1.2rem;">{s['icon']}</span>
            </div>
            <div class="stat-value">{main_metric} <span style="font-size: 0.9rem; color: #94a3b8; font-weight: 600;">{main_unit}</span></div>
            <div class="small text-muted mt-1">{sub_metric}</div>
        </div>
    </div>
    """
    html_cards.append(card)

sport_stats_html = "".join(html_cards)

# --- TABLEAU ACTIVITÉS ---
last_activities = df.sort_values('start_date_local', ascending=False).head(10)
table_rows = ""
for _, row in last_activities.iterrows():
    # Icône
    icon = "🏃" if row['sport_category'] == 'Run' else "🚴" if row['sport_category'] == 'Ride' else "🏊" if row['sport_category'] == 'Swim' else "🏋️"
    
    # Distance & D+
    dist_str = f"{row['distance_km']:.1f} km" if row['distance_km'] > 0 else "-"
    elev = row.get('total_elevation_gain', 0)
    if elev > 0:
        dist_str += f' <span class="text-muted small">| D+ {int(elev)}m</span>'
        
    # Durée
    dur_h = row.get('duration_h', 0)
    dur_m = dur_h *60
    if dur_m >= 60:
        temps_str = f"{int(dur_m // 60)}h{int(dur_m % 60):02d}"
    else:
        temps_str = f"{int(dur_m)}min{int(dur_m*60%60):02d}s"

    # Allure / Vitesse
    speed = row.get('speed_kmh', 0)
    if speed > 0:
        if row['sport_category'] == 'Run':
            pace_min_dec = 60 / speed
            mins = int(pace_min_dec)
            secs = int((pace_min_dec - mins) * 60)
            allure_str = f"{mins}:{secs:02d}/km"
        else:
            allure_str = f"{speed:.1f} km/h"
    else:
        allure_str = "-"

    # Fréquence Cardiaque Moyenne (remplace les Zones)
    hr = row.get('average_heartrate', 0)
    if pd.notna(hr) and hr > 0:
        hr_str = f'<span style="color: #ef4444; font-size: 0.9em;">❤️</span> {int(hr)}'
    else:
        hr_str = "-"

    # Efficience (EF)
    ef = row.get('efficiency_factor', np.nan)
    ef_html = f'<br><span class="text-muted small" style="font-size:0.75rem">EF: {ef:.2f}</span>' if pd.notna(ef) else ""

    table_rows += f"""
    <tr>
        <td class="py-2 text-nowrap">{icon} {row['start_date_local'].strftime('%d/%m')}</td>
        <td class="fw-bold">{str(row['name'])[:25]}...</td>
        <td>{dist_str}</td>
        <td>{temps_str}</td>
        <td>{allure_str}</td>
        <td class="fw-medium">{hr_str}</td>
        <td>
            <span class="badge border font-monospace">{int(row['trimp'])}</span>
            {ef_html}
        </td>
    </tr>
    """

# --- GENERATION HTML ---
stale_html = (
    f'<div class="small mb-3" style="color: {C_TSB_NEG}">Données arrêtées au {last_activity.strftime("%d/%m/%Y")} : '
    'aucune activité reçue depuis, les chiffres sont ceux de cette date.</div>' if stale else ""
)
bookmarklet_href = build_reconnect_bookmarklet()
if bookmarklet_href:
    reconnect_html = (
        f'<a href="{bookmarklet_href}" class="small text-muted d-block mt-1" '
        'onclick="alert(\'Ce lien doit etre glisse dans tes favoris, pas clique ici.\'); return false;" '
        'title="Glisse ce lien dans ta barre de favoris. Une fois sur strava.com (connecte), clique dessus pour rafraichir la session.">'
        '🔗 Glisser pour reconnecter Strava</a>'
    )
else:
    reconnect_html = (
        '<span class="small text-muted d-block mt-1">'
        'Reconnexion en un clic non configurée (DASHBOARD_BASE_URL / secret manquant)</span>'
    )

html_content = f"""
<!DOCTYPE html>
<html lang="fr" data-bs-theme="{'dark' if DARK else 'light'}">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PERFORMANCE HUB</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body {{ background-color: {C_BG}; color: {C_TEXT}; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
        .card {{ background-color: {C_CARD}; border: 1px solid {C_BORDER}; border-radius: 12px; box-shadow: 0 1px 2px rgba(0,0,0,0.05); transition: transform 0.2s; }}
        .card:hover {{ transform: translateY(-2px); box-shadow: 0 4px 6px rgba(0,0,0,0.05); }}
        .stat-value {{ font-size: 1.8rem; font-weight: 800; line-height: 1.2; }}
        .stat-label {{ color: {C_SUBTEXT}; text-transform: uppercase; font-size: 0.65rem; font-weight: 700; letter-spacing: 0.8px; }}
        .btn-strava {{ background-color: {C_ACCENT}; color: white; font-weight: 700; border-radius: 8px; border: none; }}
        .badge {{ background-color: {C_BADGE}; color: {C_SUBTEXT}; }}
    </style>
</head>
<body>
    <div class="{'container-fluid p-0' if DARK else 'container py-4'}">
        {stale_html}
        <div class="{'d-none' if DARK else 'd-flex'} justify-content-between align-items-center mb-4">
            <div>
                <h2 class="fw-bold m-0" style="letter-spacing: -1px;">Performance Lab</h2>
                <p class="text-muted small m-0">{period_str} | Mis à jour : {last_sync_str}</p>
            </div>
            <div class="text-end">
                <button id="syncBtn" class="btn btn-strava px-4 py-2" onclick="triggerSync()">SYNCHRONISER</button>
                {reconnect_html}
            </div>
        </div>

        <div class="row g-3 mb-4">
            <div class="col-6 col-md-3">
                <div class="card p-3 text-center">
                    <div class="stat-label">Fitness (CTL)</div>
                    <div class="stat-value" style="color: {C_CTL}">{current_ctl:.1f}</div>
                </div>
            </div>
            <div class="col-6 col-md-3">
                <div class="card p-3 text-center">
                    <div class="stat-label">Fatigue (ATL)</div>
                    <div class="stat-value" style="color: {C_ATL}">{current_atl:.1f}</div>
                </div>
            </div>
            <div class="col-6 col-md-3">
                <div class="card p-3 text-center">
                    <div class="stat-label">Forme (TSB)</div>
                    <div class="stat-value" style="color: {C_TEXT}">{current_tsb:.1f}</div>
                </div>
            </div>
            <div class="col-6 col-md-3">
                <div class="card p-3 text-center">
                    <div class="stat-label">Ramp Rate</div>
                    <div class="stat-value text-muted">{ramp_rate:+.1f}</div>
                </div>
            </div>
        </div>

        <div class="row g-3 mb-4">
            <div class="col-lg-8">
                <div class="card p-3 h-100">
                    <h6 class="fw-bold mb-3 border-bottom pb-2">Charge d'Entraînement</h6>
                    {fig_pmc.to_html(full_html=False, include_plotlyjs='cdn')}
                </div>
            </div>
            <div class="col-lg-4">
                 <div class="card p-3 h-100">
                    <h6 class="fw-bold mb-3 border-bottom pb-2">Efficience (Run)</h6>
                    {eff_html}
                    <div class="mt-auto pt-3 text-center">
                         <h5 class="fw-bold {status_class} mb-0">{status_text}</h5>
                    </div>
                </div>
            </div>
        </div>

        <h6 class="text-muted fw-bold text-uppercase small mb-3">Répartition du Volume ({period_str})</h6>
        <div class="row g-3 mb-4">
            {sport_stats_html}
        </div>

        <div class="card p-3">
            <h6 class="fw-bold mb-3 border-bottom pb-2">Dernières Activités</h6>
            <div class="table-responsive">
                <table class="table table-hover align-middle mb-0">
                    <thead class="text-muted small text-uppercase">
                        <tr>
                            <th>Date</th>
                            <th>Activité</th>
                            <th>Dist. & D+</th>
                            <th>Temps</th>
                            <th>Allure/Vit.</th>
                            <th>BPM Moy.</th>
                            <th>Charge</th>
                        </tr>
                    </thead>
                    <tbody>{table_rows}</tbody>
                </table>
            </div>
        </div>
    </div>
    
    <script>
        function triggerSync() {{
            const btn = document.getElementById('syncBtn');
            btn.disabled = true; btn.innerText = "⏳ ...";
            fetch('{SYNC_ENDPOINT}')
                .then(r => r.json())
                .then(data => {{
                    if (data.success) {{
                        alert("Sync OK.");
                        setTimeout(() => location.reload(), 2000);
                        return;
                    }}
                    if (data.session_expired) {{
                        alert("Session Strava expirée. Utilise le lien 'Reconnecter Strava' ci-dessous.");
                    }} else {{
                        alert("Erreur : " + (data.message || "inconnue"));
                    }}
                    btn.disabled = false; btn.innerText = "SYNCHRONISER";
                }})
                .catch(() => {{ alert("Erreur de connexion au serveur."); btn.disabled = false; btn.innerText = "SYNCHRONISER"; }});
        }}
    </script>
</body>
</html>
"""

with open(OUTPUT_HTML, 'w', encoding='utf-8') as f:
    f.write(html_content)
try:
    # Deux utilisateurs différents écrivent ce fichier (dietpi via cron, www-data via le
    # bouton "Synchroniser"). Sans ça, l'umask par défaut (644) empêche l'un des deux de
    # réécrire le fichier créé par l'autre.
    os.chmod(OUTPUT_HTML, 0o664)
except OSError:
    pass
print(f"✅ Dashboard généré avec succès : {OUTPUT_HTML}")