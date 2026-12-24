#!/usr/bin/env python3
"""Récupère les activités par l'API officielle d'Intervals.icu (reliée à Garmin Connect) et les
fusionne dans output/raw_strava_data.csv, au format attendu par analyse.py.

Strava reste prioritaire : jusqu'à la dernière activité Strava connue, Garmin n'ajoute rien et ne change
ni distance ni dénivelé (ancienne montre au dénivelé faux) ; il complète seulement une fréquence cardiaque absente.

Pas de session à renouveler : la clé personnelle (Intervals.icu > Settings > Developer) va dans .env,
INTERVALS_API_KEY=... Les activités venues de Strava sont ignorées (l'API ne les donne pas en entier) :
relier Garmin directement à Intervals.icu.

  python fetch_intervals.py [--depuis AAAA-MM-JJ]
"""
import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "output" / "raw_strava_data.csv"
API = os.getenv("INTERVALS_API", "https://intervals.icu/api/v1")
CHAMPS = ["distance", "moving_time", "elapsed_time", "total_elevation_gain", "average_speed",
          "average_heartrate", "max_heartrate"]
MEME_SORTIE = pd.Timedelta("5min")  # même départ à 5 min près = même activité


def telecharger(cle, depuis):
    r = requests.get(f"{API}/athlete/0/activities", auth=("API_KEY", cle), timeout=60,
                     params={"oldest": depuis, "newest": (date.today() + timedelta(days=1)).isoformat()})
    if r.status_code in (401, 403):
        sys.exit("❌ Clé Intervals.icu refusée : vérifier INTERVALS_API_KEY dans .env.")
    r.raise_for_status()
    return r.json()


def fusionner(hist, activites):
    """(historique complété, nouvelles, complétées, ignorées). Une activité déjà connue n'est pas
    dupliquée : on lui ajoute seulement la fréquence cardiaque si elle manquait."""
    hist = hist.copy()
    for c in ("average_heartrate", "max_heartrate"):
        hist[c] = pd.to_numeric(hist[c], errors="coerce").astype("float64") if c in hist else float("nan")
    # L'historique Strava est en UTC malgré le nom de la colonne : on compare et on écrit en UTC.
    debuts = pd.to_datetime(hist["start_date_local"], utc=True)
    ids = set(hist["id"].astype(str))
    # Identifiants Strava : des nombres ; Intervals.icu : « i » puis un nombre.
    fin_strava = debuts[hist["id"].astype(str).str.fullmatch(r"\d+")].max()
    nouvelles, completees, ignorees = [], 0, 0
    for a in activites:
        if a.get("source") == "STRAVA" or not a.get("start_date") or not a.get("type") or not a.get("moving_time"):
            ignorees += 1
            continue
        if a["id"] in ids:
            continue
        debut = pd.to_datetime(a["start_date"], utc=True)
        ecart = (debuts - debut).abs()
        if len(ecart) and ecart.min() <= MEME_SORTIE:
            i = ecart.idxmin()
            if a.get("average_heartrate") and pd.isna(hist.at[i, "average_heartrate"]):
                hist.at[i, "average_heartrate"] = a["average_heartrate"]
                hist.at[i, "max_heartrate"] = a.get("max_heartrate") or float("nan")
                completees += 1
            continue
        if pd.notna(fin_strava) and debut <= fin_strava:
            ignorees += 1
            continue
        ligne = {c: a.get(c) for c in CHAMPS}
        ligne["distance"] = ligne["distance"] or 0
        ligne["total_elevation_gain"] = ligne["total_elevation_gain"] or 0
        ligne["average_speed"] = ligne["average_speed"] or ligne["distance"] / a["moving_time"]
        nouvelles.append({"id": a["id"], "name": a.get("name") or a["type"], "sport_type": a["type"],
                          "start_date_local": debut, **ligne})
    hist["start_date_local"] = debuts
    if nouvelles:
        hist = pd.concat([hist, pd.DataFrame(nouvelles)], ignore_index=True)
    return hist.sort_values("start_date_local", ascending=False), len(nouvelles), completees, ignorees


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--depuis", help="première date à lire (défaut : 14 jours avant la dernière activité connue)")
    depuis = p.parse_args().depuis
    load_dotenv(BASE_DIR / ".env")
    cle = os.getenv("INTERVALS_API_KEY")
    if not cle:
        sys.exit("❌ INTERVALS_API_KEY absente de .env.")
    hist = pd.read_csv(DATA_FILE) if DATA_FILE.exists() else pd.DataFrame(columns=["id", "start_date_local"])
    if not depuis:
        derniere = pd.to_datetime(hist["start_date_local"], utc=True).max()
        depuis = "2010-01-01" if pd.isna(derniere) else (derniere - pd.Timedelta("14D")).date().isoformat()
    hist, n, c, i = fusionner(hist, telecharger(cle, depuis))
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.parent.mkdir(exist_ok=True)
    hist.to_csv(tmp, index=False)
    tmp.replace(DATA_FILE)
    print(f"✅ Depuis le {depuis} : {n} nouvelle(s), {c} complétée(s) en fréquence cardiaque, "
          f"{i} ignorée(s) ; {len(hist)} au total.")


if __name__ == "__main__":
    main()
