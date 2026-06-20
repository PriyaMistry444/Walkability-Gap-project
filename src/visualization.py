"""
Folium map builder for Walkability Gap.

Layers
------
- Walking route coloured by composite score
- Origin / destination markers
- Optional: street trees, streetlights, crime clusters
- Score badge (fixed top-right overlay)
"""

from __future__ import annotations

import folium
from folium import plugins
import geopandas as gpd

from .spatial_utils import clip_to_route_buffer


def _score_color(score: float) -> str:
    if score >= 85: return "#27ae60"
    if score >= 70: return "#2ecc71"
    if score >= 55: return "#f39c12"
    if score >= 40: return "#e67e22"
    return "#e74c3c"


def create_route_map(
    route_gdf: gpd.GeoDataFrame,
    results: dict,
    origin_coords: tuple | None = None,
    dest_coords: tuple | None = None,
    trees_gdf: gpd.GeoDataFrame | None = None,
    lights_gdf: gpd.GeoDataFrame | None = None,
    crime_gdf: gpd.GeoDataFrame | None = None,
    route_b_gdf: gpd.GeoDataFrame | None = None,
    results_b: dict | None = None,
) -> folium.Map:
    """
    Build and return a Folium map.  Save with:  m.save("output.html")

    Parameters
    ----------
    route_gdf      : GeoDataFrame of route A edges
    results        : dict returned by calculate_composite_score() for route A
    origin_coords  : (lat, lon) of start point
    dest_coords    : (lat, lon) of end point
    trees_gdf etc. : optional point layers (shown as toggleable overlays)
    route_b_gdf    : optional second route GeoDataFrame (comparison mode)
    results_b      : scoring results for route B
    """
    # Compute map bounds across all routes
    all_bounds = route_gdf.total_bounds.copy()
    if route_b_gdf is not None and not route_b_gdf.empty:
        b2 = route_b_gdf.total_bounds
        all_bounds[0] = min(all_bounds[0], b2[0])
        all_bounds[1] = min(all_bounds[1], b2[1])
        all_bounds[2] = max(all_bounds[2], b2[2])
        all_bounds[3] = max(all_bounds[3], b2[3])
    bounds = all_bounds
    center = [(bounds[1] + bounds[3]) / 2, (bounds[0] + bounds[2]) / 2]

    m = folium.Map(location=center, zoom_start=15, tiles="CartoDB positron")

    composite = results["composite_score"]
    color = _score_color(composite)

    # ── Route A ───────────────────────────────────────────────────────────────
    label_a = "Route A: Shortest" if route_b_gdf is not None else "Walking Route"
    route_layer = folium.FeatureGroup(name=label_a, show=True)
    for _, row in route_gdf.iterrows():
        if row.geometry is None:
            continue
        coords = [(pt[1], pt[0]) for pt in row.geometry.coords]  # (lat, lon)
        popup = (
            f"<b>{row.get('name', 'Unnamed street')}</b><br>"
            f"Type: {row.get('highway', '—')}<br>"
            f"Length: {row.get('length', 0):.0f} m"
        )
        folium.PolyLine(
            coords, color=color, weight=6, opacity=0.88,
            popup=folium.Popup(popup, max_width=220),
        ).add_to(route_layer)
    route_layer.add_to(m)

    # ── Route B (comparison mode) ─────────────────────────────────────────────
    if route_b_gdf is not None and results_b is not None:
        score_b = results_b["composite_score"]
        color_b = _score_color(score_b)
        route_layer_b = folium.FeatureGroup(name="Route B: Most Walkable", show=True)
        for _, row in route_b_gdf.iterrows():
            if row.geometry is None:
                continue
            coords = [(pt[1], pt[0]) for pt in row.geometry.coords]
            popup = (
                f"<b>[Route B] {row.get('name', 'Unnamed street')}</b><br>"
                f"Type: {row.get('highway', '—')}<br>"
                f"Length: {row.get('length', 0):.0f} m"
            )
            folium.PolyLine(
                coords, color=color_b, weight=6, opacity=0.75,
                dash_array="8 4",
                popup=folium.Popup(popup, max_width=220),
            ).add_to(route_layer_b)
        route_layer_b.add_to(m)

    # ── Origin / destination markers ─────────────────────────────────────────
    if origin_coords:
        folium.Marker(
            location=list(origin_coords),
            popup="Start",
            icon=folium.Icon(color="green", icon="play", prefix="fa"),
        ).add_to(m)
    if dest_coords:
        folium.Marker(
            location=list(dest_coords),
            popup="End",
            icon=folium.Icon(color="red", icon="flag", prefix="fa"),
        ).add_to(m)

    # ── Optional data overlays ────────────────────────────────────────────────
    if trees_gdf is not None and len(trees_gdf) > 0:
        tl = folium.FeatureGroup(name="Street Trees", show=False)
        near = clip_to_route_buffer(trees_gdf, route_gdf, 100)
        for _, r in near.iterrows():
            if r.geometry:
                folium.CircleMarker(
                    [r.geometry.y, r.geometry.x],
                    radius=3, color="#27ae60", fill=True, fill_opacity=0.6,
                    popup="Tree",
                ).add_to(tl)
        tl.add_to(m)

    if lights_gdf is not None and len(lights_gdf) > 0:
        ll = folium.FeatureGroup(name="Streetlights", show=False)
        near = clip_to_route_buffer(lights_gdf, route_gdf, 80)
        for _, r in near.iterrows():
            if r.geometry:
                folium.CircleMarker(
                    [r.geometry.y, r.geometry.x],
                    radius=3, color="#f1c40f", fill=True, fill_opacity=0.7,
                    popup="Streetlight",
                ).add_to(ll)
        ll.add_to(m)

    if crime_gdf is not None and len(crime_gdf) > 0:
        cl = folium.FeatureGroup(name="Crime Incidents (clustered)", show=False)
        cluster = plugins.MarkerCluster()
        near = clip_to_route_buffer(crime_gdf, route_gdf, 200).head(600)
        for _, r in near.iterrows():
            if r.geometry:
                folium.CircleMarker(
                    [r.geometry.y, r.geometry.x],
                    radius=3, color="#e74c3c", fill=True, fill_opacity=0.4,
                ).add_to(cluster)
        cluster.add_to(cl)
        cl.add_to(m)

    # ── Score badge (fixed overlay) ──────────────────────────────────────────
    if route_b_gdf is not None and results_b is not None:
        score_b = results_b["composite_score"]
        color_b = _score_color(score_b)
        badge = f"""
        <div style="
            position:fixed; top:12px; right:12px; z-index:9999;
            background:white; border-radius:10px;
            box-shadow:0 2px 10px rgba(0,0,0,.25);
            padding:12px 18px; font-family:Arial,sans-serif;
            min-width:220px;
        ">
            <div style="display:flex; gap:18px; text-align:center;">
                <div>
                    <div style="font-size:10px;color:#888;margin-bottom:2px">ROUTE A (shortest)</div>
                    <div style="font-size:28px;font-weight:bold;color:{color};line-height:1">{composite}</div>
                    <div style="font-size:12px;color:#555">/ 100 &nbsp;|&nbsp; <b>{results['grade']}</b></div>
                    <div style="font-size:10px;color:#888;margin-top:2px">{results.get('route_length_km',0):.2f} km</div>
                </div>
                <div style="border-left:1px solid #eee;"></div>
                <div>
                    <div style="font-size:10px;color:#888;margin-bottom:2px">ROUTE B (walkable)</div>
                    <div style="font-size:28px;font-weight:bold;color:{color_b};line-height:1">{score_b}</div>
                    <div style="font-size:12px;color:#555">/ 100 &nbsp;|&nbsp; <b>{results_b['grade']}</b></div>
                    <div style="font-size:10px;color:#888;margin-top:2px">{results_b.get('route_length_km',0):.2f} km</div>
                </div>
            </div>
        </div>
        """
    else:
        badge = f"""
        <div style="
            position:fixed; top:12px; right:12px; z-index:9999;
            background:white; border-radius:10px;
            box-shadow:0 2px 10px rgba(0,0,0,.25);
            padding:12px 18px; font-family:Arial,sans-serif;
            min-width:150px; text-align:center;
        ">
            <div style="font-size:11px; color:#888; margin-bottom:2px">WALKABILITY SCORE</div>
            <div style="font-size:36px; font-weight:bold; color:{color}; line-height:1">
                {composite}
            </div>
            <div style="font-size:13px; color:#555">/ 100 &nbsp;|&nbsp; <b>{results['grade']}</b></div>
            <div style="font-size:11px; color:#888; margin-top:4px">
                {results.get('route_length_km', 0):.2f} km walk
            </div>
        </div>
        """
    m.get_root().html.add_child(folium.Element(badge))

    m.fit_bounds([[bounds[1], bounds[0]], [bounds[3], bounds[2]]])
    folium.LayerControl(collapsed=False).add_to(m)
    return m
