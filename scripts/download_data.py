"""
Download open data layers for the Long Beach / Los Angeles area.

Sources (all free, no API key required)
----------------------------------------
- LA City open data via Socrata API  (data.lacity.org)

Outputs saved to data/raw/
---------------------------
  street_trees.csv      — LA tree inventory (lat/lon)
  streetlights.csv      — LA Bureau of Street Lighting locations (lat/lon)
  crime_incidents.csv   — LAPD crime reports, last N months (lat, lon)
  noise_complaints.csv  — MyLA311 noise/nuisance requests, last N months

Usage
-----
    python scripts/download_data.py
    python scripts/download_data.py --months 6 --skip noise

Dataset IDs (verified 2026-06)
--------------------------------
  twzm-wihy  → Street Lights (STLIGHT), GeoJSON, standard [lon, lat]
  vt5t-mscf  → Street Tree Inventory, GeoJSON, coords are [lat, lon] (swapped!)
  2nrs-mtv8  → LAPD Crime Data 2020–present, CSV, cols: lat / lon
  b7dx-7gc3  → MyLA311 Service Request Data 2024, CSV, cols: latitude / longitude
"""

from __future__ import annotations
import argparse
import io
import time
from pathlib import Path

import pandas as pd
import requests

DATA_RAW = Path(__file__).parent.parent / "data" / "raw"
DATA_RAW.mkdir(parents=True, exist_ok=True)

# Long Beach + south LA bounding box
LAT_MIN, LAT_MAX = 33.68, 33.92
LON_MIN, LON_MAX = -118.32, -118.05

TIMEOUT = 90
PAGE_SIZE = 50_000
BASE = "https://data.lacity.org/resource"

BBOX_GEOM = f"within_box(the_geom, {LAT_MAX}, {LON_MIN}, {LAT_MIN}, {LON_MAX})"
BBOX_CSV  = (
    f"latitude > {LAT_MIN} AND latitude < {LAT_MAX} "
    f"AND longitude > {LON_MIN} AND longitude < {LON_MAX}"
)
BBOX_CRIME = (
    f"lat > {LAT_MIN} AND lat < {LAT_MAX} "
    f"AND lon > {LON_MIN} AND lon < {LON_MAX}"
)


# ── Socrata helpers ───────────────────────────────────────────────────────────

def _get(url: str, params: dict) -> requests.Response:
    r = requests.get(url, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def _geojson_pages(dataset_id: str, where: str, swap_coords: bool = False, max_rows: int = 150_000) -> pd.DataFrame:
    """
    Paginate through a Socrata GeoJSON endpoint and return a DataFrame
    with 'latitude' and 'longitude' columns extracted from Point geometries.

    swap_coords: set True when the dataset stores coords as [lat, lon]
                 instead of standard GeoJSON [lon, lat].
    """
    url = f"{BASE}/{dataset_id}.geojson"
    frames: list[pd.DataFrame] = []
    offset = 0

    while offset < max_rows:
        params = {
            "$limit": min(PAGE_SIZE, max_rows - offset),
            "$offset": offset,
            "$where": where,
        }
        r = _get(url, params)
        features = r.json().get("features", [])
        if not features:
            break

        rows = []
        for feat in features:
            coords = (feat.get("geometry") or {}).get("coordinates", [])
            if len(coords) < 2:
                continue
            if swap_coords:
                rows.append({"latitude": float(coords[0]), "longitude": float(coords[1])})
            else:
                rows.append({"longitude": float(coords[0]), "latitude": float(coords[1])})

        if rows:
            frames.append(pd.DataFrame(rows))
        offset += len(features)
        print(f"    fetched {offset:,} records…")
        if len(features) < PAGE_SIZE:
            break
        time.sleep(0.3)

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _csv_pages(dataset_id: str, where: str, select: str, max_rows: int = 200_000) -> pd.DataFrame:
    url = f"{BASE}/{dataset_id}.csv"
    frames: list[pd.DataFrame] = []
    offset = 0

    while offset < max_rows:
        params = {
            "$limit": min(PAGE_SIZE, max_rows - offset),
            "$offset": offset,
            "$where": where,
            "$select": select,
        }
        r = _get(url, params)
        chunk = pd.read_csv(io.StringIO(r.text))
        if chunk.empty:
            break
        frames.append(chunk)
        offset += len(chunk)
        print(f"    fetched {offset:,} rows…")
        if len(chunk) < PAGE_SIZE:
            break
        time.sleep(0.3)

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ── Per-dataset downloaders ───────────────────────────────────────────────────

def download_streetlights() -> None:
    print("Streetlights (LA Bureau of Street Lighting — STLIGHT)…")
    # twzm-wihy: GeoJSON, standard [lon, lat] coordinates
    df = _geojson_pages("twzm-wihy", where=BBOX_GEOM, swap_coords=False)
    df = df.dropna()
    out = DATA_RAW / "streetlights.csv"
    df.to_csv(out, index=False)
    print(f"  saved {len(df):,} rows -> {out}\n")


def download_trees() -> None:
    print("Street Trees (LA City Tree Inventory)…")
    # vt5t-mscf: 810k rows for all of LA City.
    # x = longitude, y = latitude; filter by bbox then rename.
    # GeoJSON endpoint doesn't support within_box for this dataset.
    where = (
        f"y > {LAT_MIN} AND y < {LAT_MAX} "
        f"AND x > {LON_MIN} AND x < {LON_MAX}"
    )
    df = _csv_pages("vt5t-mscf", where=where, select="x,y", max_rows=150_000)
    df = df.rename(columns={"x": "longitude", "y": "latitude"}).dropna()
    out = DATA_RAW / "street_trees.csv"
    df.to_csv(out, index=False)
    print(f"  saved {len(df):,} rows -> {out}\n")


def download_crime(months: int = 0) -> None:
    """
    Download LAPD crime data for the bounding box.
    months=0 (default) downloads all available data regardless of date.
    The dataset currently covers 2020–2024; a time-limited filter is ignored
    if it would return zero rows (e.g., if today > dataset end date).
    """
    print("Crime incidents (LAPD 2020-2024)…")
    where = BBOX_CRIME
    if months > 0:
        where += f" AND date_occ >= '{_months_ago(months)}'"
    df = _csv_pages(
        "2nrs-mtv8",
        where=where,
        select="lat,lon,date_occ,crm_cd_desc",
        max_rows=300_000,
    )
    df = df.dropna(subset=["lat", "lon"])
    if df.empty:
        print("  WARNING: no crime data returned — check date range vs dataset coverage.\n")
        return
    # Report actual date span so scorer can compute accurate per-month rates
    if "date_occ" in df.columns:
        df["date_occ"] = pd.to_datetime(df["date_occ"], errors="coerce")
        d_min = df["date_occ"].min()
        d_max = df["date_occ"].max()
        span_months = max(1, round((d_max - d_min).days / 30.44))
        print(f"  date range: {d_min.date()} to {d_max.date()} ({span_months} months)")
    out = DATA_RAW / "crime_incidents.csv"
    df.to_csv(out, index=False)
    print(f"  saved {len(df):,} rows -> {out}\n")


def download_noise(months: int = 0) -> None:
    """
    Download MyLA311 noise/nuisance requests for the bounding box.
    months=0 downloads all available data (entire 2024 dataset).
    """
    print("311 Noise complaints (MyLA311 2024)…")
    noise_types = (
        "'Noise Complaint','Illegal Dumping Pickup',"
        "'Graffiti Removal','Homeless Encampment'"
    )
    where = f"{BBOX_CSV} AND requesttype in({noise_types})"
    if months > 0:
        where += f" AND createddate >= '{_months_ago(months)}'"
    df = _csv_pages(
        "b7dx-7gc3",
        where=where,
        select="latitude,longitude,requesttype,createddate",
        max_rows=100_000,
    )
    df = df.dropna(subset=["latitude", "longitude"])
    if df.empty:
        print("  WARNING: no 311 data returned.\n")
        return
    out = DATA_RAW / "noise_complaints.csv"
    df.to_csv(out, index=False)
    print(f"  saved {len(df):,} rows -> {out}\n")


# ── Utilities ─────────────────────────────────────────────────────────────────

def _months_ago(n: int) -> str:
    from datetime import datetime, timezone
    from dateutil.relativedelta import relativedelta
    cutoff = datetime.now(timezone.utc) - relativedelta(months=n)
    return cutoff.strftime("%Y-%m-%dT00:00:00.000")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Download open data layers for Walkability Gap.")
    parser.add_argument("--months", type=int, default=12,
                        help="Months of crime/311 data to pull (default: 12)")
    parser.add_argument("--skip", nargs="*", default=[],
                        choices=["trees", "lights", "crime", "noise"],
                        help="Layers to skip")
    args = parser.parse_args()

    print(f"Output directory : {DATA_RAW}")
    print(f"Bounding box     : lat [{LAT_MIN}, {LAT_MAX}]  lon [{LON_MIN}, {LON_MAX}]")
    print(f"Crime / 311 window: last {args.months} months\n")

    if "trees"  not in args.skip: download_trees()
    if "lights" not in args.skip: download_streetlights()
    if "crime"  not in args.skip: download_crime()
    if "noise"  not in args.skip: download_noise()

    print("All done. Run:  streamlit run app/streamlit_app.py")


if __name__ == "__main__":
    main()
