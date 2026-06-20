"""
Spatial helpers: projection, buffering, and proximity counting.
All distance-based ops project to UTM Zone 11N (covers LA / Long Beach).
"""

import geopandas as gpd
import numpy as np

LA_UTM = 32611  # UTM Zone 11N — accurate for all of LA County


def project_to_utm(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    return gdf.to_crs(epsg=LA_UTM)


def route_length_km(route_gdf: gpd.GeoDataFrame) -> float:
    return project_to_utm(route_gdf).geometry.length.sum() / 1000


def buffer_route(route_gdf: gpd.GeoDataFrame, buffer_meters: float) -> gpd.GeoDataFrame:
    """Return a single-polygon GeoDataFrame buffering the entire route."""
    proj = project_to_utm(route_gdf)
    poly = proj.geometry.unary_union.buffer(buffer_meters)
    return gpd.GeoDataFrame({"geometry": [poly]}, crs=f"EPSG:{LA_UTM}").to_crs("EPSG:4326")


def count_features_near_route(
    route_gdf: gpd.GeoDataFrame,
    features_gdf: gpd.GeoDataFrame,
    buffer_meters: float,
) -> int:
    """Count point features whose centroid falls within buffer_meters of the route."""
    buf = buffer_route(route_gdf, buffer_meters)
    pts = features_gdf.to_crs("EPSG:4326")
    joined = gpd.sjoin(pts, buf, how="inner", predicate="within")
    return len(joined)


def clip_to_route_buffer(
    points_gdf: gpd.GeoDataFrame,
    route_gdf: gpd.GeoDataFrame,
    buffer_meters: float = 200,
) -> gpd.GeoDataFrame:
    """Clip a point layer to a buffer around the route (for map display)."""
    buf = buffer_route(route_gdf, buffer_meters)
    pts = points_gdf.to_crs("EPSG:4326")
    try:
        return gpd.clip(pts, buf)
    except Exception:
        return pts.head(300)


def normalize(value: float, lo: float, hi: float) -> float:
    """Scale value linearly to 0–100, clamped. hi is the 'good' end."""
    if hi == lo:
        return 50.0
    raw = (value - lo) / (hi - lo) * 100
    return float(np.clip(raw, 0, 100))
