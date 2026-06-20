# 🚶 Walkability Gap: What Google Maps Doesn't Tell You About Walking

**🔗 Live demo: [walkability-gap-project.streamlit.app](https://walkability-gap-project-oaobftnoejh4xtv9ludjka.streamlit.app/)**

> Walk Score gives you a number. Google Maps gives you a route. Neither tells you whether the walk is **actually pleasant**.

Walkability Gap computes a **route-specific pedestrian quality score** for any two addresses, measuring shade, sidewalk continuity, street lighting, safety, noise, and terrain, not just distance.

---

## The Problem

Current tools measure the wrong things:

| Tool | What it measures | What it misses |
|---|---|---|
| Walk Score | Nearby amenities (shops, transit) | Quality of the walk itself |
| Google Maps | Shortest/fastest route | Shade, comfort, safety, continuity |
| Strava | Athletic performance | Pedestrian experience |

**Walkability Gap fills this gap.**

---

## Features

- Route-specific walkability score (0–100) for any two addresses
- 6 scored dimensions with explanations and per-dimension detail
- **Route comparison mode** — scores the shortest path *and* a footway-preferring path between the same two addresses side by side, so you can see the comfort/distance tradeoff directly
- Interactive Folium map with toggleable data layers (trees, lights, crime)
- Adjustable scoring weights via sidebar sliders
- Works with zero external data (uses OSM tags as proxies)
- Improves automatically when you add open-data CSV/GeoJSON files

---

## How It Works

1. **Geocode** both addresses with Nominatim, then download the OSM walking network (`network_type="walk"`) in a radius around the midpoint via OSMnx.
2. **Route** — shortest path by edge length (`Route A`). In compare mode, a second path (`Route B`) is computed over the same graph with edge weights multiplied by a per-`highway`-tag comfort factor (footways and pedestrian paths cost ~5x less than primary roads), so Dijkstra naturally prefers calmer streets.
3. **Score** each route by buffering its geometry and spatially joining it against the open-data layers (trees, streetlights, crime, 311 noise complaints) plus OSM tags (sidewalk presence, lit status) and SRTM elevation — six sub-scores, each normalised 0–100.
4. **Combine** sub-scores into a weighted composite (weights adjustable live in the sidebar) and render both the numeric breakdown and a Folium map (Route B drawn as a dashed line when comparing).

---

## Scoring Model

```
Composite = 0.25 × Sidewalk  +  0.20 × Shade/Trees  +  0.15 × Streetlights
          + 0.20 × Safety     +  0.10 × Noise        +  0.10 × Elevation
```

All sub-scores are normalised to 0–100. Higher = better pedestrian experience.

| Dimension | Default Weight | Primary Data Source |
|---|---|---|
| Sidewalk quality | 25% | OpenStreetMap `highway` tag |
| Shade & tree coverage | 20% | LA / LB Street Tree Inventory |
| Streetlight density | 15% | LA Bureau of Street Lighting / OSM `lit` |
| Safety (crime) | 20% | LAPD / LBPD Open Data |
| Noise & complaints | 10% | MyLA311 / Long Beach 311 |
| Terrain difficulty | 10% | SRTM elevation via OSMnx |

Weights are user-adjustable in the app sidebar.

---

## Project Structure

```
walkability-gap/
├── src/
│   ├── routing.py          # Geocoding + OSMnx walk-network routing
│   ├── data_loader.py      # Loaders for open datasets (trees, crime, etc.)
│   ├── scorer.py           # Sub-score calculators + composite engine
│   ├── spatial_utils.py    # Buffer, project, spatial join, normalise
│   └── visualization.py   # Folium interactive map builder
├── app/
│   └── streamlit_app.py   # Streamlit web interface
├── notebooks/
│   ├── 01_data_exploration.ipynb   # Explore raw datasets
│   └── 02_scoring_prototype.ipynb  # End-to-end scoring sandbox
├── data/
│   ├── raw/                # Place downloaded open datasets here (git-ignored)
│   └── processed/          # Cleaned/joined outputs
├── outputs/maps/           # Saved HTML maps (git-ignored)
├── docs/
│   └── methodology.md      # Full technical scoring documentation
├── requirements.txt
└── .gitignore
```

---

## How to Run Locally

**1. Clone and set up a virtual environment**

```bash
git clone https://github.com/yourusername/walkability-gap.git
cd walkability-gap

python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows:
.venv\Scripts\activate

pip install -r requirements.txt
```

**2. (Optional) Download open datasets** into `data/raw/`

The app works without any external files — it uses OSM tags as proxies. Adding data improves accuracy significantly.

| Dataset | Download | Save as |
|---|---|---|
| Street Trees (LA) | [data.lacity.org](https://data.lacity.org/Parks-Recreation/Street-Tree-Inventory/rnbq-rkff) | `data/raw/street_trees.geojson` |
| Street Trees (LB) | [data.longbeach.gov](https://data.longbeach.gov/explore/dataset/city-trees/) | `data/raw/street_trees.geojson` |
| Streetlights (LA) | [data.lacity.org](https://data.lacity.org/Infrastructure/Street-Lights/ftbr-dtad) | `data/raw/streetlights.csv` |
| Crime (LAPD) | [data.lacity.org](https://data.lacity.org/Public-Safety/Crime-Data-from-2020-to-Present/2nrs-mtv8) | `data/raw/crime_incidents.csv` |
| 311 Complaints | [data.lacity.org](https://data.lacity.org/City-Infrastructure/MyLA311-Service-Request-Data-2023/4a4x-mna2) | `data/raw/noise_complaints.csv` |

**3. Launch the app**

```bash
streamlit run app/streamlit_app.py
```

**4. Enter two addresses** (Long Beach or LA works best) and click **Calculate Walkability Score**

The first run downloads ~2–5 MB of OSM street data. Subsequent runs for nearby routes reuse cached data.

---

## Screenshots

**Route comparison mode** — shortest path vs. most walkable path, scored side by side:

![Route comparison mode](docs/images/compare_mode.png)

---

## Methodology

See [`docs/methodology.md`](docs/methodology.md) for full technical details including benchmark calibration, score normalisation, and known limitations.

---

## Tech Stack

| Tool | Purpose |
|---|---|
| Python 3.10+ | Core language |
| OSMnx | Street network download and routing |
| GeoPandas + Shapely | Spatial operations, buffering, joins |
| Folium | Interactive HTML maps |
| Streamlit | Web application |
| Geopy | Address geocoding (Nominatim) |
| NetworkX | Graph-based shortest path |

---

## Limitations

- **OSM completeness** — pedestrian tags vary by neighbourhood. Downtown cores are well-tagged; outer suburbs less so.
- **Crime data** — reflects reported incidents, not safety perception, and may lag real conditions.
- **Tree proxy** — a tree in the inventory ≠ mature shade canopy. NDVI satellite data would be more accurate.
- **Route algorithm** — the "most walkable" path uses a static comfort multiplier per OSM `highway` tag, not a learned or crowd-sourced preference model, so it can still route through an unpleasant but nominally "residential" street.
- **Geographic scope** — benchmarks calibrated for LA / Long Beach. May not transfer to other cities without recalibration.
- **Geocoding rate limits** — Nominatim is free but limited to ~1 request/second. Add a delay for batch usage.

---

## Future Improvements

- [ ] NDVI canopy coverage from satellite imagery (replace tree point counts)
- [ ] Time-of-day safety scoring (daytime vs. nighttime lighting)
- [ ] ADA accessibility layer (curb cuts, ramps, tactile paving)
- [x] "Most walkable path" routing (penalise hostile edges directly)
- [x] Route comparison view (compare two routes between same points)
- [ ] Exportable PDF/PNG walkability report
- [ ] City expansion beyond LA County

---

## License

MIT License.
Street network and tag data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL).
