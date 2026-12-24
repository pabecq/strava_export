#!/usr/bin/env python3
"""Importe l'export officiel de Strava (zip reçu par e-mail, ou son activities.csv) dans
output/raw_strava_data.csv. Strava fait foi : ses valeurs remplacent celles déjà là, et toute activité
venue de Garmin jusqu'à la dernière de l'export est retirée.

  python import_strava_export.py export_123456.zip [--essai]     (--essai : n'écrit rien)

L'en-tête du CSV suit la langue du compte : français et anglais reconnus.
"""
import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

import pandas as pd

DATA_FILE = Path(__file__).resolve().parent / "output" / "raw_strava_data.csv"
# Colonnes voulues -> (nom anglais, nom français, numéro d'apparition). Certains noms sont en double :
# la 2e « Distance » est en mètres et la 2e « Temps écoulé » en secondes décimales.
COLONNES = {
    "id": ("Activity ID", "ID de l'activité", 0),
    "date": ("Activity Date", "Date de l'activité", 0),
    "name": ("Activity Name", "Nom de l'activité", 0),
    "type": ("Activity Type", "Type d'activité", 0),
    "elapsed_time": ("Elapsed Time", "Temps écoulé", 1),
    "moving_time": ("Moving Time", "Durée de déplacement", 0),
    "distance": ("Distance", "Distance", 1),
    "average_speed": ("Average Speed", "Vitesse moyenne", 0),
    "total_elevation_gain": ("Elevation Gain", "Dénivelé positif", 0),
    "max_heartrate": ("Max Heart Rate", "Fréquence cardiaque max.", 1),
    "average_heartrate": ("Average Heart Rate", "Fréquence cardiaque moyenne", 0),
}
NOMBRES = ["elapsed_time", "moving_time", "distance", "average_speed", "total_elevation_gain",
           "max_heartrate", "average_heartrate"]
MOIS = ["janv", "fév", "mars", "avr", "mai", "juin", "juil", "août", "sept", "oct", "nov", "déc"]


def lire_date(texte):
    t = str(texte).strip()
    m = re.fullmatch(r"(\d{1,2})(?:er)? (\S+) (\d{4}),? (?:à )?(\d{1,2}):(\d\d):(\d\d)", t)
    if m:
        mois = next((i for i, x in enumerate(MOIS, 1) if m[2].lower().startswith(x)), None)
        if mois:
            return pd.Timestamp(int(m[3]), mois, int(m[1]), int(m[4]), int(m[5]), int(m[6]), tz="UTC")
    return pd.to_datetime(t.replace("\u202f", " "), utc=True)


def lire_export(chemin):
    if zipfile.is_zipfile(chemin):
        with zipfile.ZipFile(chemin) as z:
            nom = next((n for n in z.namelist() if n.split("/")[-1] == "activities.csv"), None)
            if not nom:
                sys.exit("❌ Pas de activities.csv dans ce zip : est-ce bien l'export complet de Strava ?")
            with z.open(nom) as f:
                brut = pd.read_csv(f, header=None, dtype=str, encoding="utf-8-sig")
    else:
        brut = pd.read_csv(chemin, header=None, dtype=str, encoding="utf-8-sig")
    entete = [str(c).strip().replace("’", "'") for c in brut.iloc[0]]
    x = pd.DataFrame()
    for champ, (en, fr, rang) in COLONNES.items():
        places = [i for i, c in enumerate(entete) if c in (en, fr)]
        if len(places) <= rang:
            sys.exit(f"❌ Colonne « {fr} » / « {en} » introuvable (n° {rang + 1}). En-tête lu : {entete[:35]}")
        x[champ] = brut.iloc[1:, places[rang]].values
    for c in NOMBRES:
        x[c] = pd.to_numeric(x[c], errors="coerce")
    x["date"] = [lire_date(d) for d in x["date"]]
    x = x[x["moving_time"] > 0]
    x["average_speed"] = x["average_speed"].fillna(x["distance"].fillna(0) / x["moving_time"])
    for c in ("distance", "total_elevation_gain"):
        x[c] = x[c].fillna(0)
    return x


def types_connus(x, hist):
    """Libellé de l'export (traduit) -> type de l'API, appris sur les activités déjà connues."""
    vus = pd.Series(x["type"].values, index=x["id"]).to_frame("export")
    vus["api"] = hist.set_index("id")["sport_type"].reindex(vus.index)
    vus = vus.dropna()
    return vus.groupby("export")["api"].agg(lambda s: s.mode()[0]).to_dict()


def fusionner(hist, x):
    hist = hist.copy()
    hist["id"] = hist["id"].astype(str)
    hist["start_date_local"] = pd.to_datetime(hist["start_date_local"], utc=True)  # UTC malgré le nom
    for c in NOMBRES:
        hist[c] = pd.to_numeric(hist[c], errors="coerce").astype("float64") if c in hist else float("nan")

    communs = x.set_index("id")["date"].to_frame("export").join(
        hist.set_index("id")["start_date_local"].rename("connu"), how="inner")
    if len(communs) and (communs["export"] - communs["connu"]).abs().median() > pd.Timedelta("1min"):
        sys.exit("❌ Les heures de l'export ne tombent pas sur celles de l'historique (UTC attendu) : rien n'est écrit.")

    # Les identifiants Strava sont des nombres, ceux d'Intervals.icu (Garmin) commencent par « i ».
    garmin = ~hist["id"].str.fullmatch(r"\d+") & (hist["start_date_local"] <= x["date"].max() + pd.Timedelta("5min"))
    retirees = int(garmin.sum())
    hist = hist[~garmin].set_index("id")

    types = types_connus(x, hist.reset_index())
    x = x.set_index("id")
    connues = x.index.intersection(hist.index)
    hist.update(x.loc[connues, NOMBRES])   # les cases vides de l'export n'effacent rien
    neuves = x.loc[x.index.difference(hist.index)].copy()
    neuves["sport_type"] = [types.get(t) or str(t).replace(" ", "").replace("-", "") for t in neuves["type"]]
    inconnus = sorted({t for t in neuves["type"] if t not in types})
    neuves = neuves.rename(columns={"date": "start_date_local"}).drop(columns="type")
    if len(neuves):
        hist = pd.concat([hist, neuves])
    hist = hist.rename_axis("id").reset_index().sort_values("start_date_local", ascending=False)
    return hist, len(connues), len(neuves), retirees, inconnus


def main():
    p = argparse.ArgumentParser()
    p.add_argument("fichier", type=Path)
    p.add_argument("--essai", action="store_true", help="affiche le résultat sans rien écrire")
    a = p.parse_args()
    x = lire_export(a.fichier)
    if x.empty:
        sys.exit("❌ Aucune activité lue dans l'export : rien n'est écrit.")
    vide = pd.DataFrame({"id": [], "start_date_local": [], "sport_type": []}, dtype=str)
    hist, maj, neuves, retirees, inconnus = fusionner(pd.read_csv(DATA_FILE) if DATA_FILE.exists() else vide, x)
    print(f"✅ Export jusqu'au {x['date'].max():%d/%m/%Y} : {maj} activité(s) mise(s) à jour, {neuves} nouvelle(s), "
          f"{retirees} de Garmin remplacée(s) ; {len(hist)} au total, "
          f"{int(hist['average_heartrate'].notna().sum())} avec fréquence cardiaque.")
    if inconnus:
        print("⚠️ Types de sport jamais vus, à vérifier :", ", ".join(inconnus))
    if a.essai:
        print("Essai : rien n'est écrit.")
        return
    DATA_FILE.parent.mkdir(exist_ok=True)
    if DATA_FILE.exists():
        shutil.copy2(DATA_FILE, DATA_FILE.with_name("raw_avant_export_strava.csv"))
    tmp = DATA_FILE.with_suffix(".tmp")
    hist.to_csv(tmp, index=False)
    tmp.replace(DATA_FILE)


if __name__ == "__main__":
    main()
