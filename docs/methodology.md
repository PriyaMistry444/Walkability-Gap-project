# Methodology — Walkability Gap Scoring System

## Overview

The Walkability Gap score measures the **quality of a specific walking route**, not a neighbourhood amenity index. A route between two addresses receives a composite score from 0 (unpleasant) to 100 (excellent pedestrian experience).

---

## Data Sources

| Layer | Source | URL | File to place in data/raw/ |
|---|---|---|---|
| Street network | OpenStreetMap via OSMnx | Automatic download | — |
| Street trees (LA) | LA Open Data Portal | https://data.lacity.org/Parks-Recreation/Street-Tree-Inventory/rnbq-rkff | `street_trees.geojson` |
| Street trees (LB) | Long Beach Open Data | https://data.longbeach.gov/explore/dataset/city-trees/ | `street_trees.geojson` |
| Streetlights (LA) | LA Bureau of Street Lighting | https://data.lacity.org/Infrastructure/Street-Lights/ftbr-dtad | `streetlights.csv` |
| Crime (LAPD) | LAPD Open Data | https://data.lacity.org/Public-Safety/Crime-Data-from-2020-to-Present/2nrs-mtv8 | `crime_incidents.csv` |
| Crime (LBPD) | Long Beach PD | https://data.longbeach.gov/explore/dataset/police-calls-for-service/ | `crime_incidents.csv` |
| 311 complaints | MyLA311 | https://data.lacity.org/City-Infrastructure/MyLA311-Service-Request-Data-2023/4a4x-mna2 | `noise_complaints.csv` |
| Elevation | SRTM via OSMnx | `ox.elevation.add_node_elevations_raster()` | — |

---

## Sub-Score Methodology

### 1. Sidewalk Quality (weight: 25%)

**Source:** OSM `highway` tag on route edges.

**Method:** Length-weighted average of highway comfort scores.

| highway tag | comfort score | rationale |
|---|---|---|
| footway / pedestrian | 92–95 | Dedicated pedestrian infrastructure |
| path | 80 | Semi-formal pedestrian route |
| living_street | 76 | Very low traffic, shared space |
| residential | 65 | Residential road with sidewalks typical |
| service | 55 | Access roads, variable quality |
| tertiary | 44 | Moderate traffic volume |
| secondary | 34 | High traffic, less pleasant |
| primary | 22 | Very high traffic |
| trunk / motorway | 5–12 | Hostile to pedestrians |

Bonus: +10 pts (max) if OSM `lit=yes` marks segments as lit.

**Proxy when data missing:** N/A — always calculated from OSM.

---

### 2. Shade & Tree Coverage (weight: 20%)

**Source:** Street tree inventory point layer.

**Method:**
1. Buffer route by 30 m (projected to UTM).
2. Count trees falling inside the buffer.
3. Compute trees/km.
4. Normalise: 0 trees/km → 0 pts; 100 trees/km → 100 pts.

**Formula:** `score = min(100, trees_per_km / 100 * 100)`

**Proxy when data missing:** Neutral score (50) applied.

**Future improvement:** Replace with NDVI (satellite canopy coverage) for per-pixel shade accuracy.

---

### 3. Streetlight Density (weight: 15%)

**Source:** Streetlight location data (point layer).

**Method:**
1. Buffer route by 40 m.
2. Count lights inside buffer.
3. Compute lights/km.
4. Normalise: 0 → 0 pts; 50 lights/km → 100 pts.

**Proxy when data missing:** OSM `lit` tag used if present (fraction of lit segments × 100). Otherwise neutral (50).

---

### 4. Safety — Crime (weight: 20%)

**Source:** Crime incident point data (past 12 months recommended).

**Method:**
1. Buffer route by 100 m.
2. Count incidents inside buffer.
3. Compute incidents per km per month.
4. **Invert and normalise:** 0 incidents/km/month → 100 pts; ≥10/km/month → 0 pts.

**Formula:** `score = clamp(100 - (incidents_per_km_month / 10) * 100, 0, 100)`

**Proxy when data missing:** Slightly-above-neutral (60) applied.

**Limitation:** Reflects reported incidents only. Actual safety perception may differ.

---

### 5. Noise & Complaints (weight: 10%)

**Source:** 311 service-request data (filter: Noise, Graffiti, Illegal Dumping).

**Method:**
1. Buffer route by 75 m.
2. Count complaint records inside buffer.
3. Compute complaints/km.
4. Invert: 0/km → 100 pts; ≥20/km → 0 pts.

**Proxy when data missing:** Slightly-above-neutral (60) applied.

---

### 6. Elevation Difficulty (weight: 10%)

**Source:** SRTM elevation data via `osmnx.elevation`.

**Method:**
1. Sum all positive elevation gains along route nodes.
2. Compute total gain per km.
3. Normalise (inverted): 0 m/km → 100 pts; ≥30 m/km → 0 pts.

**Proxy when elevation not loaded:** 70 (LA is mostly flat).

---

## Composite Formula

```
Composite = w_sidewalk × S_sidewalk
          + w_trees    × S_trees
          + w_lights   × S_lights
          + w_crime    × S_crime
          + w_noise    × S_noise
          + w_elev     × S_elevation
```

Default weights: `[0.25, 0.20, 0.15, 0.20, 0.10, 0.10]` (sum = 1.0).

Users can adjust weights via the Streamlit sidebar. Weights are normalised automatically if they don't sum to 1.

---

## Grade Thresholds

| Score | Grade | Interpretation |
|---|---|---|
| 85–100 | A | Excellent walk |
| 70–84  | B | Good walk |
| 55–69  | C | Average |
| 40–54  | D | Below average |
| 0–39   | F | Poor |

---

## Projection

All distance-based operations project to **EPSG:32611** (UTM Zone 11N), which provides metre-accurate distances across Los Angeles County.

---

## Limitations & Known Issues

1. **OSM tag completeness** — not all sidewalks, lighting, or surface tags are mapped. Urban cores are better-tagged than suburbs.
2. **Crime data recency** — if you load a multi-year crime file, divide by months covered for a fair per-month rate.
3. **Tree proxy for shade** — a tree in the inventory does not guarantee canopy. NDVI imagery is a stronger signal.
4. **Route algorithm** — we use Dijkstra shortest path by length. A future "most pleasant path" mode would weight edge scores directly.
5. **Geographic scope** — score benchmarks (trees/km, lights/km) are calibrated for LA / Long Beach. Apply with caution elsewhere.
