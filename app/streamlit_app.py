"""
Walkability Gap — Streamlit web app.
Run:  streamlit run app/streamlit_app.py
"""

import sys
import os
import tempfile
from pathlib import Path

# Allow imports from repo root
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
from streamlit_folium import st_folium

from src.routing import get_walking_route, get_route_pair
from src.scorer import calculate_composite_score, DEFAULT_WEIGHTS
from src.data_loader import (
    load_street_trees,
    load_streetlights,
    load_crime_incidents,
    load_noise_complaints,
)
from src.visualization import create_route_map

# ── Page setup ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Walkability Gap",
    page_icon="🚶",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .metric-card { background:#f8f9fa; border-radius:8px; padding:12px; text-align:center; }
    .score-big { font-size:2.4rem; font-weight:700; }
</style>
""", unsafe_allow_html=True)

st.title("🚶 Walkability Gap")
st.markdown(
    "_What Google Maps doesn't tell you about walking. "
    "Enter two addresses to score the **quality** of the walk — not just distance._"
)

# ── Sidebar: data upload + weights ──────────────────────────────────────────
with st.sidebar:
    st.header("📂 Open Data Layers")
    st.caption(
        "Real datasets are pre-loaded from data/raw/ (trees, streetlights, "
        "crime, 311 complaints). Upload a file here to override any layer."
    )
    trees_file  = st.file_uploader("Street Trees (GeoJSON or CSV)", type=["geojson", "csv"])
    lights_file = st.file_uploader("Streetlights (GeoJSON or CSV)", type=["geojson", "csv"])
    crime_file  = st.file_uploader("Crime Incidents (CSV)",          type=["csv"])
    noise_file  = st.file_uploader("311 Complaints (CSV)",           type=["csv"])

    st.markdown("---")
    st.header("⚖️ Score Weights")
    st.caption("Adjust what matters most. Values are normalised automatically.")

    w = {
        "sidewalk":         st.slider("🚶 Sidewalk quality",   0, 50, 25),
        "shade_trees":      st.slider("🌳 Shade / trees",       0, 40, 20),
        "streetlights":     st.slider("💡 Streetlights",        0, 30, 15),
        "safety_crime":     st.slider("🛡️  Safety (crime)",     0, 40, 20),
        "noise_complaints": st.slider("🔇 Noise / complaints",  0, 20, 10),
        "elevation":        st.slider("⛰️  Elevation",           0, 20, 10),
    }
    total = sum(w.values())
    if total == 0:
        st.error("Weights cannot all be zero.")
        st.stop()
    weights = {k: v / total for k, v in w.items()}
    st.caption(f"Normalised sum: {sum(weights.values()):.2f}")

    st.markdown("---")
    st.caption(
        "Data: © OpenStreetMap contributors (ODbL) · LAPD/LBPD Open Data · "
        "LA/Long Beach Open Data Portals"
    )

# ── Address inputs ───────────────────────────────────────────────────────────
col_a, col_b = st.columns(2)
with col_a:
    origin = st.text_input(
        "Start address",
        placeholder="100 E Ocean Blvd, Long Beach, CA",
    )
with col_b:
    dest = st.text_input(
        "End address",
        placeholder="101 W Broadway, Long Beach, CA",
    )

compare_mode = st.checkbox(
    "Compare routes: shortest vs. most walkable",
    help="Scores two paths between the same points — the shortest and the one that favours footways and quiet streets.",
)
go = st.button("🔍 Calculate Walkability Score", type="primary", use_container_width=True)

if not go:
    st.info(
        "Enter two addresses above and click **Calculate**.  \n"
        "Works best for Long Beach or Los Angeles addresses.  \n"
        "First run downloads ~2–5 MB of street data from OpenStreetMap."
    )
    st.stop()

# ── Validate ─────────────────────────────────────────────────────────────────
if not origin.strip() or not dest.strip():
    st.error("Please enter both a start and end address.")
    st.stop()

# ── Route(s) ─────────────────────────────────────────────────────────────────
with st.spinner("Downloading walking network from OpenStreetMap…"):
    try:
        if compare_mode:
            route_gdf, route_b_gdf, meta = get_route_pair(origin, dest)
        else:
            route_gdf, meta = get_walking_route(origin, dest)
            route_b_gdf = None
    except ValueError as exc:
        st.error(str(exc))
        st.stop()

# ── Load data layers (uploaded files or data/raw/ defaults) ──────────────────
def _tmp_write(uploaded) -> str:
    suffix = Path(uploaded.name).suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
        f.write(uploaded.read())
        return f.name

def _load(uploader, loader_fn):
    if uploader:
        path = _tmp_write(uploader)
        try:
            return loader_fn(path)
        finally:
            os.unlink(path)
    return loader_fn()

with st.spinner("Loading data layers…"):
    trees_gdf  = _load(trees_file,  load_street_trees)
    lights_gdf = _load(lights_file, load_streetlights)
    crime_gdf  = _load(crime_file,  load_crime_incidents)
    noise_gdf  = _load(noise_file,  load_noise_complaints)

# ── Score ────────────────────────────────────────────────────────────────────
with st.spinner("Calculating walkability scores…"):
    results = calculate_composite_score(
        route_gdf, meta["graph"],
        trees_gdf=trees_gdf, lights_gdf=lights_gdf,
        crime_gdf=crime_gdf, noise_gdf=noise_gdf,
        weights=weights,
    )
    if compare_mode and route_b_gdf is not None:
        results_b = calculate_composite_score(
            route_b_gdf, meta["graph"],
            trees_gdf=trees_gdf, lights_gdf=lights_gdf,
            crime_gdf=crime_gdf, noise_gdf=noise_gdf,
            weights=weights,
        )
    else:
        results_b = None

# ── Display ──────────────────────────────────────────────────────────────────
SUB_LABELS = {
    "sidewalk":         "🚶 Sidewalk Quality",
    "shade_trees":      "🌳 Shade & Trees",
    "streetlights":     "💡 Streetlights",
    "safety_crime":     "🛡️ Safety",
    "noise_complaints": "🔇 Noise Level",
    "elevation":        "⛰️ Terrain",
}

def _render_scores(res, n_segs, length_m_key="route_length_km"):
    composite = res["composite_score"]
    grade     = res["grade"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Walkability Score", f"{composite} / 100")
    m2.metric("Grade", grade)
    m3.metric("Walk Distance", f"{res[length_m_key]:.2f} km")
    m4.metric("Street Segments", n_segs)
    st.markdown(f"**{res['summary']}**")
    for key, label in SUB_LABELS.items():
        sub = res["sub_scores"].get(key, {})
        s   = sub.get("score", 50)
        det = sub.get("detail", "")
        wt  = int(weights.get(key, 0) * 100)
        st.markdown(f"**{label}** — `{s:.0f}/100` *(weight: {wt}%)*")
        st.progress(int(s))
        if det:
            st.caption(det)

if compare_mode and results_b is not None:
    same = meta.get("same_route", False)
    if same:
        st.info("Both routing strategies found the same path for this origin/destination. Try a longer route with more street variety.")

    st.markdown("---")
    col_a, col_b = st.columns(2)
    with col_a:
        len_a_km = results["route_length_km"]
        len_b_km = results_b["route_length_km"]
        delta_pct = ((len_b_km - len_a_km) / max(len_a_km, 0.001)) * 100
        st.subheader("Route A — Shortest")
        st.caption(f"{len_a_km:.2f} km")
        _render_scores(results, meta["num_segments"])
    with col_b:
        st.subheader("Route B — Most Walkable")
        st.caption(f"{len_b_km:.2f} km  (+{delta_pct:.0f}% vs Route A)" if delta_pct >= 0
                   else f"{len_b_km:.2f} km  ({delta_pct:.0f}% vs Route A)")
        _render_scores(results_b, meta["num_segments_b"])

    st.markdown("---")
    st.subheader("Route Map")
    fmap = create_route_map(
        route_gdf, results,
        origin_coords=meta["origin_coords"],
        dest_coords=meta["destination_coords"],
        trees_gdf=trees_gdf, lights_gdf=lights_gdf, crime_gdf=crime_gdf,
        route_b_gdf=route_b_gdf, results_b=results_b,
    )
    st_folium(fmap, width="100%", height=520, returned_objects=[])

else:
    composite = results["composite_score"]
    grade     = results["grade"]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Walkability Score", f"{composite} / 100")
    m2.metric("Grade", grade)
    m3.metric("Walk Distance", f"{results['route_length_km']:.2f} km")
    m4.metric("Street Segments", meta["num_segments"])
    st.markdown(f"**{results['summary']}**")
    st.markdown("---")

    left, right = st.columns([1, 2])
    with left:
        st.subheader("Score Breakdown")
        for key, label in SUB_LABELS.items():
            sub = results["sub_scores"].get(key, {})
            s   = sub.get("score", 50)
            det = sub.get("detail", "")
            wt  = int(weights.get(key, 0) * 100)
            st.markdown(f"**{label}** — `{s:.0f}/100` *(weight: {wt}%)*")
            st.progress(int(s))
            if det:
                st.caption(det)

    with right:
        st.subheader("Route Map")
        fmap = create_route_map(
            route_gdf, results,
            origin_coords=meta["origin_coords"],
            dest_coords=meta["destination_coords"],
            trees_gdf=trees_gdf, lights_gdf=lights_gdf, crime_gdf=crime_gdf,
        )
        st_folium(fmap, width=720, height=520, returned_objects=[])

# Save map
map_path = Path("outputs/maps/last_route.html")
map_path.parent.mkdir(parents=True, exist_ok=True)
fmap.save(str(map_path))
st.caption(f"Map saved to `{map_path}`")

st.markdown("---")
st.caption(
    "OpenStreetMap data © OpenStreetMap contributors (ODbL).  "
    "Crime data: LAPD / LBPD Open Data.  "
    "Trees: LA / Long Beach Open Data Portals.  "
    "Streetlights: LA Bureau of Street Lighting."
)
