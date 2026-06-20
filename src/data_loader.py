"""
Loaders for open-data layers.

Each loader accepts an explicit filepath OR looks for a conventional filename
in data/raw/.  Returns None (gracefully) if no file is present — the scorer
will substitute a neutral proxy score in that case.

Download links for Long Beach / LA are in docs/methodology.md.
"""

import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

DATA_RAW = Path(__file__).parent.parent / "data" / "raw"


# ── Generic helpers ──────────────────────────────────────────────────────────

def _load_geojson(path: Path) -> gpd.GeoDataFrame:
    return gpd.read_file(path)


def _load_csv_points(
    path: Path,
    lat_col: str = "latitude",
    lon_col: str = "longitude",
) -> gpd.GeoDataFrame:
    df = pd.read_csv(path, low_memory=False)
    df = df.dropna(subset=[lat_col, lon_col])
    geom = [Point(lon, lat) for lat, lon in zip(df[lat_col], df[lon_col])]
    return gpd.GeoDataFrame(df, geometry=geom, crs="EPSG:4326")


def _auto_load(candidates: list[str], lat_col="latitude", lon_col="longitude"):
    """Try each candidate filename in data/raw/ and return the first that loads."""
    for name in candidates:
        p = DATA_RAW / name
        if not p.exists():
            continue
        try:
            if p.suffix in {".geojson", ".json"}:
                return _load_geojson(p)
            return _load_csv_points(p, lat_col=lat_col, lon_col=lon_col)
        except Exception as e:
            warnings.warn(f"Could not load {p}: {e}")
    return None


# ── Public loaders ───────────────────────────────────────────────────────────

def load_street_trees(filepath=None) -> gpd.GeoDataFrame | None:
    """
    Street tree inventory (point layer).

    LA:           https://data.lacity.org/Parks-Recreation/Street-Tree-Inventory/rnbq-rkff
    Long Beach:   https://data.longbeach.gov/explore/dataset/city-trees/

    Save as data/raw/street_trees.geojson  OR  data/raw/street_trees.csv
    CSV must have 'latitude' and 'longitude' columns.
    """
    if filepath:
        p = Path(filepath)
        return _load_geojson(p) if p.suffix in {".geojson", ".json"} else _load_csv_points(p)
    return _auto_load(["street_trees.geojson", "street_trees.csv"])


def load_streetlights(filepath=None) -> gpd.GeoDataFrame | None:
    """
    Streetlight locations (point layer).

    LA Bureau of Street Lighting:
      https://data.lacity.org/Infrastructure/Street-Lights/ftbr-dtad
    Long Beach: search data.longbeach.gov for "street light"

    Save as data/raw/streetlights.geojson  OR  data/raw/streetlights.csv
    """
    if filepath:
        p = Path(filepath)
        return _load_geojson(p) if p.suffix in {".geojson", ".json"} else _load_csv_points(p)
    return _auto_load(["streetlights.geojson", "streetlights.csv"])


def load_crime_incidents(filepath=None) -> gpd.GeoDataFrame | None:
    """
    Crime incident data (point layer).

    LAPD (2020–present):
      https://data.lacity.org/Public-Safety/Crime-Data-from-2020-to-Present/2nrs-mtv8
      Columns from Socrata API: lat, lon  (lowercase)

    Long Beach PD:
      https://data.longbeach.gov/explore/dataset/police-calls-for-service/
      Columns used: latitude, longitude

    Save as data/raw/crime_incidents.csv
    """
    _LAT_CANDIDATES = ["lat", "LAT", "latitude"]
    _LON_CANDIDATES = ["lon", "LON", "longitude"]

    def _detect_and_load(p: Path) -> gpd.GeoDataFrame | None:
        df_peek = pd.read_csv(p, nrows=3)
        lat = next((c for c in _LAT_CANDIDATES if c in df_peek.columns), None)
        lon = next((c for c in _LON_CANDIDATES if c in df_peek.columns), None)
        if lat and lon:
            return _load_csv_points(p, lat_col=lat, lon_col=lon)
        return None

    if filepath:
        return _detect_and_load(Path(filepath))

    p = DATA_RAW / "crime_incidents.csv"
    if p.exists():
        return _detect_and_load(p)
    return None


def load_noise_complaints(filepath=None) -> gpd.GeoDataFrame | None:
    """
    311 service-request / noise complaint data (point layer).

    MyLA311 (filter for 'Noise', 'Graffiti', 'Illegal Dumping'):
      https://data.lacity.org/City-Infrastructure/MyLA311-Service-Request-Data-2023/4a4x-mna2

    Save as data/raw/noise_complaints.csv
    """
    if filepath:
        return _load_csv_points(Path(filepath))
    return _auto_load(["noise_complaints.csv", "311_complaints.csv"])


def load_all_layers(
    trees_path=None,
    lights_path=None,
    crime_path=None,
    noise_path=None,
) -> dict:
    """Convenience wrapper — returns all four layers as a dict. Values may be None."""
    return {
        "trees": load_street_trees(trees_path),
        "lights": load_streetlights(lights_path),
        "crime": load_crime_incidents(crime_path),
        "noise": load_noise_complaints(noise_path),
    }
