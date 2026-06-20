"""
Route planning using OSMnx + OpenStreetMap.
Handles geocoding, walk-network download, and shortest-path routing.
"""

import warnings
import pandas as pd
import geopandas as gpd
import networkx as nx
import osmnx as ox
import pyproj
from geopy.distance import geodesic
from geopy.geocoders import Nominatim
from shapely.geometry import LineString

warnings.filterwarnings("ignore")
ox.settings.log_console = False

# Comfort multiplier per highway type (applied to edge length for pedestrian routing).
# Lower = preferred. Footways are 5x more attractive than primary roads.
_COMFORT_MULT: dict[str, float] = {
    "footway": 0.2, "pedestrian": 0.2, "path": 0.35,
    "cycleway": 0.45, "living_street": 0.55, "residential": 0.65,
    "service": 0.9, "unclassified": 1.0,
    "tertiary": 1.3, "tertiary_link": 1.35,
    "secondary": 1.8, "secondary_link": 1.85,
    "primary": 2.5, "primary_link": 2.6,
    "trunk": 4.0, "motorway": 8.0,
}


def geocode_address(address: str) -> tuple[float, float]:
    """Return (lat, lon) for a plain-text address via Nominatim."""
    geolocator = Nominatim(user_agent="walkability_gap_v1", timeout=15)
    location = geolocator.geocode(address)
    if location is None:
        raise ValueError(
            f"Could not geocode '{address}'. "
            "Add city and state — e.g. '123 Main St, Long Beach, CA'."
        )
    return location.latitude, location.longitude


def _route_to_gdf(G: nx.MultiDiGraph, route_nodes: list) -> gpd.GeoDataFrame:
    """Convert an ordered node list from nx.shortest_path into a GeoDataFrame of edges."""
    node_attrs = dict(G.nodes(data=True))
    rows = []
    for u, v in zip(route_nodes[:-1], route_nodes[1:]):
        edge_dict = G.get_edge_data(u, v)
        if edge_dict is None:
            continue
        edge = list(edge_dict.values())[0].copy()
        edge["u"] = u
        edge["v"] = v
        if "geometry" not in edge or edge["geometry"] is None:
            edge["geometry"] = LineString([
                (node_attrs[u]["x"], node_attrs[u]["y"]),
                (node_attrs[v]["x"], node_attrs[v]["y"]),
            ])
        rows.append(edge)
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326").reset_index(drop=True)


def _add_comfort_weights(G: nx.MultiDiGraph) -> None:
    """
    Pre-compute comfort_weight on every edge of G in-place.
    Using a stored attribute is much faster than a callable in Dijkstra
    because NetworkX accesses it directly without a Python call per edge.
    """
    for u, v, key, data in G.edges(keys=True, data=True):
        hw = data.get("highway", "unclassified")
        hw = hw[0] if isinstance(hw, list) else str(hw)
        mult = _COMFORT_MULT.get(hw, 1.0)
        length = data.get("length", 50.0)
        G[u][v][key]["comfort_weight"] = length * mult


def _nodes_to_route(G: nx.MultiDiGraph, nodes: list) -> gpd.GeoDataFrame:
    """Alias of _route_to_gdf for external use."""
    return _route_to_gdf(G, nodes)


def get_walking_route(origin_address: str, destination_address: str) -> tuple:
    """
    Geocode two addresses and return the shortest walking route.

    Returns
    -------
    route_gdf : GeoDataFrame of OSM edge segments along the route
    metadata  : dict with coords, total length, graph, and node list
    """
    orig_lat, orig_lon = geocode_address(origin_address)
    dest_lat, dest_lon = geocode_address(destination_address)

    straight_km = geodesic((orig_lat, orig_lon), (dest_lat, dest_lon)).km
    if straight_km > 8:
        raise ValueError(
            f"Addresses resolved {straight_km:.1f} km apart "
            f"(origin {orig_lat:.4f},{orig_lon:.4f} / dest {dest_lat:.4f},{dest_lon:.4f}) "
            "— too far for a walking route, or one address geocoded ambiguously. "
            "Try adding a ZIP code or neighborhood name to disambiguate."
        )
    # Download a circle centered on the midpoint with generous radius
    network_dist = max(1500, int(straight_km * 1000 * 2.2))

    mid_lat = (orig_lat + dest_lat) / 2
    mid_lon = (orig_lon + dest_lon) / 2

    G = ox.graph_from_point(
        (mid_lat, mid_lon),
        dist=network_dist,
        network_type="walk",
        simplify=True,
    )

    # Project to UTM so nearest_nodes uses scipy (not scikit-learn)
    G_proj = ox.project_graph(G, to_crs="EPSG:32611")
    transformer = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32611", always_xy=True)
    orig_x, orig_y = transformer.transform(orig_lon, orig_lat)
    dest_x, dest_y = transformer.transform(dest_lon, dest_lat)
    orig_node = ox.nearest_nodes(G_proj, orig_x, orig_y)
    dest_node = ox.nearest_nodes(G_proj, dest_x, dest_y)

    try:
        route_nodes = nx.shortest_path(G, orig_node, dest_node, weight="length")
    except nx.NetworkXNoPath:
        raise ValueError(
            "No walkable path found. Addresses may be too far apart "
            "or not connected by walkable streets in OSM."
        )

    route_gdf = _route_to_gdf(G, route_nodes)

    # Prefer OSM 'length' attribute; fall back to projected geometry length
    if "length" in route_gdf.columns:
        total_m = route_gdf["length"].sum()
    else:
        total_m = route_gdf.to_crs(epsg=32611).geometry.length.sum()

    metadata = {
        "origin_coords": (orig_lat, orig_lon),
        "destination_coords": (dest_lat, dest_lon),
        "total_length_m": round(total_m, 1),
        "num_segments": len(route_gdf),
        "graph": G,
        "route_nodes": route_nodes,
        # convenience copies for get_route_pair
        "_orig_node": orig_node,
        "_dest_node": dest_node,
    }
    return route_gdf, metadata


def get_route_pair(origin_address: str, destination_address: str) -> tuple:
    """
    Return two scored routes between the same endpoints:

      route_a  — shortest by distance  (what Google Maps gives you)
      route_b  — most pedestrian-friendly (prefers footways / residential streets)

    Returns
    -------
    route_a_gdf, route_b_gdf, meta
        meta includes 'same_route': True if both paths are identical.
    """
    route_a, meta = get_walking_route(origin_address, destination_address)
    G = meta["graph"]
    orig_node = meta["_orig_node"]
    dest_node = meta["_dest_node"]

    _add_comfort_weights(G)

    try:
        comfort_nodes = nx.shortest_path(
            G, orig_node, dest_node, weight="comfort_weight"
        )
    except nx.NetworkXNoPath:
        comfort_nodes = meta["route_nodes"]

    route_b = _route_to_gdf(G, comfort_nodes)

    # Detect identical routes (same ordered node sequence)
    same = meta["route_nodes"] == comfort_nodes

    if "length" in route_b.columns:
        len_b_m = route_b["length"].sum()
    else:
        len_b_m = route_b.to_crs(epsg=32611).geometry.length.sum()

    meta["same_route"] = same
    meta["route_b_nodes"] = comfort_nodes
    meta["route_b_length_m"] = round(len_b_m, 1)
    meta["num_segments_b"] = len(route_b)

    return route_a, route_b, meta
