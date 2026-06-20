"""
Walkability sub-score calculators and composite scoring engine.

Philosophy
----------
- Each sub-score is 0 (unpleasant) → 100 (excellent pedestrian experience).
- Scores derived from OSM tags are always available (zero-data fallback).
- External datasets improve accuracy but are never required.
- Composite = weighted average; weights are caller-configurable.
"""

from __future__ import annotations

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd

from .spatial_utils import (
    buffer_route,
    clip_to_route_buffer,
    count_features_near_route,
    normalize,
    route_length_km,
)

DEFAULT_WEIGHTS: dict[str, float] = {
    "sidewalk":         0.25,
    "shade_trees":      0.20,
    "streetlights":     0.15,
    "safety_crime":     0.20,
    "noise_complaints": 0.10,
    "elevation":        0.10,
}

# OSM highway type → base pedestrian comfort score
_HIGHWAY_SCORES: dict[str, int] = {
    "footway": 95, "pedestrian": 92, "path": 80, "cycleway": 72,
    "living_street": 76, "residential": 65, "service": 55,
    "unclassified": 50, "tertiary": 44, "tertiary_link": 42,
    "secondary": 34, "secondary_link": 32,
    "primary": 22, "primary_link": 20,
    "trunk": 12, "motorway": 5,
}


# ── OSM-derived (zero external data required) ────────────────────────────────

def score_sidewalk_osm(route_gdf: gpd.GeoDataFrame) -> dict:
    """
    Infer sidewalk / pedestrian infrastructure quality from OSM highway tags.
    Length-weighted average across all route segments, with a small bonus
    for segments where OSM marks 'lit=yes'.
    """
    if "highway" not in route_gdf.columns:
        return {"score": 50.0, "detail": "No OSM highway tag found — defaulting to 50."}

    route_proj = route_gdf.to_crs(epsg=32611)
    lengths = route_proj.geometry.length
    total = lengths.sum()
    if total == 0:
        return {"score": 50.0, "detail": "Zero-length route."}

    weighted = 0.0
    for idx, row in route_gdf.iterrows():
        hw = row.get("highway", "unclassified")
        hw = hw[0] if isinstance(hw, list) else str(hw)
        seg_score = _HIGHWAY_SCORES.get(hw, 50)
        weighted += seg_score * (lengths[idx] / total)

    # OSM 'lit' tag bonus (up to +10 pts)
    if "lit" in route_gdf.columns:
        lit_frac = (route_gdf["lit"] == "yes").mean()
        weighted = min(100.0, weighted + lit_frac * 10)

    return {
        "score": round(weighted, 1),
        "detail": (
            f"Length-weighted OSM highway scores across {len(route_gdf)} segments. "
            "footway/pedestrian roads score highest; primary/trunk score lowest."
        ),
    }


def score_elevation(route_gdf: gpd.GeoDataFrame, G: nx.MultiDiGraph) -> dict:
    """
    Penalise steep routes. Uses node elevation when available on G.
    Falls back to 70 (LA is mostly flat) if elevation data is absent.
    """
    try:
        sample = next(iter(G.nodes()))
        if "elevation" not in G.nodes[sample]:
            raise KeyError
    except (StopIteration, KeyError):
        return {"score": 70.0, "detail": "Elevation data not loaded — assuming mostly flat."}

    route_nodes = (
        route_gdf.get("u", pd.Series(dtype=int)).tolist()
        + route_gdf.get("v", pd.Series(dtype=int)).tolist()
    )
    elevs = [G.nodes[n]["elevation"] for n in route_nodes if n in G.nodes and "elevation" in G.nodes[n]]
    if len(elevs) < 2:
        return {"score": 70.0, "detail": "Insufficient elevation nodes."}

    arr = np.array(elevs, dtype=float)
    total_gain_m = float(np.sum(np.maximum(0, np.diff(arr))))
    length_km = route_length_km(route_gdf)
    gain_per_km = total_gain_m / max(length_km, 0.001)

    # 0 m/km = 100 pts; ≥30 m/km = 0 pts (comfortable walking threshold ~15 m/km)
    score = normalize(gain_per_km, lo=30, hi=0)

    return {
        "score": round(score, 1),
        "total_gain_m": round(total_gain_m, 1),
        "gain_per_km": round(gain_per_km, 1),
        "detail": f"Total elevation gain: {total_gain_m:.0f} m over {length_km:.2f} km.",
    }


# ── External-data scores (degrade gracefully to neutral proxy) ───────────────

def score_tree_coverage(
    route_gdf: gpd.GeoDataFrame,
    trees_gdf: gpd.GeoDataFrame | None,
    buffer_m: float = 30,
) -> dict:
    """
    Count street trees within 30 m of the route.
    Benchmark: 100 trees/km = excellent (score 100).
    """
    if trees_gdf is None or len(trees_gdf) == 0:
        return {"score": 50.0, "detail": "No tree data loaded — neutral score applied."}

    n = count_features_near_route(route_gdf, trees_gdf, buffer_m)
    km = route_length_km(route_gdf)
    per_km = n / max(km, 0.001)
    score = normalize(per_km, lo=0, hi=100)

    return {
        "score": round(score, 1),
        "count": n,
        "per_km": round(per_km, 1),
        "detail": f"{n} trees within {buffer_m} m ({per_km:.0f}/km). Benchmark: 100/km = 100 pts.",
    }


def score_streetlights(
    route_gdf: gpd.GeoDataFrame,
    lights_gdf: gpd.GeoDataFrame | None,
    buffer_m: float = 40,
) -> dict:
    """
    Count streetlights within 40 m of the route.
    Falls back to OSM 'lit' tag if external data is absent.
    Benchmark: 50 lights/km = excellent.
    """
    if lights_gdf is None or len(lights_gdf) == 0:
        if "lit" in route_gdf.columns:
            lit = (route_gdf["lit"] == "yes").mean()
            return {
                "score": round(lit * 100, 1),
                "detail": f"OSM 'lit' tag proxy: {lit:.0%} of segments marked as lit.",
            }
        return {"score": 50.0, "detail": "No streetlight data — neutral score applied."}

    n = count_features_near_route(route_gdf, lights_gdf, buffer_m)
    km = route_length_km(route_gdf)
    per_km = n / max(km, 0.001)
    score = normalize(per_km, lo=0, hi=50)

    return {
        "score": round(score, 1),
        "count": n,
        "per_km": round(per_km, 1),
        "detail": f"{n} lights within {buffer_m} m ({per_km:.0f}/km). Benchmark: 50/km = 100 pts.",
    }


def score_safety_crime(
    route_gdf: gpd.GeoDataFrame,
    crime_gdf: gpd.GeoDataFrame | None,
    buffer_m: float = 100,
    dataset_months: int = 12,
) -> dict:
    """
    Lower crime density = higher score.
    Benchmark: 10+ incidents/km/month = score 0; 0 = score 100.

    dataset_months is auto-detected from a 'date_occ' column when present;
    the parameter is used only as a fallback.
    """
    if crime_gdf is None or len(crime_gdf) == 0:
        return {"score": 60.0, "detail": "No crime data loaded — slightly-above-neutral score applied."}

    # Auto-detect span from date column if available
    months_used = dataset_months
    if "date_occ" in crime_gdf.columns:
        try:
            dates = pd.to_datetime(crime_gdf["date_occ"], errors="coerce").dropna()
            if len(dates) > 1:
                span_days = (dates.max() - dates.min()).days
                months_used = max(1, round(span_days / 30.44))
        except Exception:
            pass

    n = count_features_near_route(route_gdf, crime_gdf, buffer_m)
    km = route_length_km(route_gdf)
    per_km_month = n / max(km, 0.001) / max(months_used, 1)

    # Inverted: more crime → lower score
    score = normalize(per_km_month, lo=10, hi=0)

    return {
        "score": round(score, 1),
        "count": n,
        "per_km_month": round(per_km_month, 2),
        "detail": (
            f"{n} incidents within {buffer_m} m over ~{months_used}-month dataset period. "
            f"Rate: {per_km_month:.2f}/km/month."
        ),
    }


def score_noise_complaints(
    route_gdf: gpd.GeoDataFrame,
    noise_gdf: gpd.GeoDataFrame | None,
    buffer_m: float = 75,
) -> dict:
    """
    Fewer 311 noise/nuisance complaints near the route = more pleasant walk.
    Benchmark: 20+ complaints/km = score 0; 0 = score 100.
    """
    if noise_gdf is None or len(noise_gdf) == 0:
        return {"score": 60.0, "detail": "No complaint data loaded — slightly-above-neutral score applied."}

    n = count_features_near_route(route_gdf, noise_gdf, buffer_m)
    km = route_length_km(route_gdf)
    per_km = n / max(km, 0.001)
    score = normalize(per_km, lo=20, hi=0)

    return {
        "score": round(score, 1),
        "count": n,
        "per_km": round(per_km, 1),
        "detail": f"{n} complaints within {buffer_m} m ({per_km:.0f}/km).",
    }


# ── Composite scorer ─────────────────────────────────────────────────────────

def calculate_composite_score(
    route_gdf: gpd.GeoDataFrame,
    G: nx.MultiDiGraph,
    trees_gdf=None,
    lights_gdf=None,
    crime_gdf=None,
    noise_gdf=None,
    weights: dict | None = None,
) -> dict:
    """
    Run all sub-scorers and return a composite walkability result.

    Returns
    -------
    dict with keys:
      composite_score : float  0–100
      grade           : str    A/B/C/D/F
      sub_scores      : dict   per-dimension results
      weights         : dict   weights used
      route_length_km : float
      summary         : str    human-readable callout
    """
    if weights is None:
        weights = DEFAULT_WEIGHTS

    # Normalise weights in case caller passed un-normalised sliders
    total_w = sum(weights.values())
    if abs(total_w - 1.0) > 0.01:
        weights = {k: v / total_w for k, v in weights.items()}

    sub = {
        "sidewalk":         score_sidewalk_osm(route_gdf),
        "shade_trees":      score_tree_coverage(route_gdf, trees_gdf),
        "streetlights":     score_streetlights(route_gdf, lights_gdf),
        "safety_crime":     score_safety_crime(route_gdf, crime_gdf),
        "noise_complaints": score_noise_complaints(route_gdf, noise_gdf),
        "elevation":        score_elevation(route_gdf, G),
    }

    composite = sum(weights.get(k, 0) * sub[k]["score"] for k in sub)

    return {
        "composite_score": round(composite, 1),
        "grade": _grade(composite),
        "sub_scores": sub,
        "weights": weights,
        "route_length_km": round(route_length_km(route_gdf), 2),
        "summary": _summary(composite, sub),
    }


def _grade(score: float) -> str:
    if score >= 85: return "A"
    if score >= 70: return "B"
    if score >= 55: return "C"
    if score >= 40: return "D"
    return "F"


_LABELS = {
    "sidewalk": "sidewalk quality",
    "shade_trees": "tree coverage",
    "streetlights": "street lighting",
    "safety_crime": "safety",
    "noise_complaints": "noise environment",
    "elevation": "terrain flatness",
}


def _summary(composite: float, sub: dict) -> str:
    strong = [_LABELS[k] for k, v in sub.items() if v["score"] >= 70]
    weak   = [_LABELS[k] for k, v in sub.items() if v["score"] < 45]
    parts = []
    if strong:
        parts.append(f"Strong: {', '.join(strong[:2])}")
    if weak:
        parts.append(f"Needs improvement: {', '.join(weak[:2])}")
    return ". ".join(parts) or "Mixed walkability across dimensions."
