"""Quick Pézenas private-teaching location analysis.

This example combines:

* INSEE Melodi census population by exact age for Pézenas (`COM-34199`);
* OpenStreetMap education, access, parking, and competitor-proxy features;
* a simple candidate-cell score written to an interactive Leaflet HTML map.

The map is a first-pass business-location screen, not a formal market study.
The INSEE age data is commune-level, so the within-town suitability surface is
an accessibility proxy rather than a sub-commune youth-population estimate.

Run from the repository root:

    py -3.13 examples/france_insee_osm/pezenas_private_teaching_map.py

Outputs:

    examples/france_insee_osm/output/pezenas_private_teaching_map.html
    examples/france_insee_osm/output/pezenas_private_teaching_report.pdf
    examples/france_insee_osm/output/pezenas_private_teaching_candidates.csv
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from string import Template

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

from aperta.insee_helpers import fetch_melodi_dataset, melodi_observations_to_frame

COMMUNE_NAME = "Pézenas, Hérault, France"
COMMUNE_GEO = "COM-34199"
COMMUNE_CENTER_LATLON = (43.4606, 3.4236)
INSEE_DATASET = "DS_RP_TD_POPULATION_AGESEX_PRINC"
TARGET_CRS = "EPSG:2154"  # Lambert-93, metres, good for metropolitan France.

AGE_BANDS = {
    "primary_6_10": range(6, 11),
    "college_11_14": range(11, 15),
    "lycee_15_18": range(15, 19),
}

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
MAP_PATH = OUTPUT_DIR / "pezenas_private_teaching_map.html"
PDF_PATH = OUTPUT_DIR / "pezenas_private_teaching_report.pdf"
CSV_PATH = OUTPUT_DIR / "pezenas_private_teaching_candidates.csv"


@dataclass(frozen=True)
class FeatureLayer:
    name: str
    color: str
    tags: dict[str, bool | str | list[str]]


LAYERS = [
    FeatureLayer(
        name="education",
        color="#2563eb",
        tags={
            "amenity": ["school", "college", "university", "kindergarten"],
            "school": True,
        },
    ),
    FeatureLayer(
        name="transit",
        color="#059669",
        tags={
            "highway": "bus_stop",
            "public_transport": ["platform", "stop_position", "station"],
            "railway": ["station", "halt"],
        },
    ),
    FeatureLayer(
        name="parking",
        color="#6b7280",
        tags={"amenity": "parking"},
    ),
    FeatureLayer(
        name="competitor_proxy",
        color="#dc2626",
        tags={
            "amenity": ["prep_school", "language_school", "music_school"],
            "office": ["educational_institution"],
        },
    ),
]


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    youth = fetch_young_population()
    print("INSEE Pézenas young population, 2023")
    for key, value in youth.items():
        print(f"  {key}: {value:,.0f}")

    boundary = fetch_commune_boundary()
    layers = {layer.name: fetch_osm_layer(boundary, layer) for layer in LAYERS}
    candidates = build_candidate_grid(boundary)
    scored = score_candidates(candidates, layers)
    ranked = scored.sort_values("score", ascending=False).reset_index(drop=True)
    ranked["rank"] = np.arange(1, len(ranked) + 1)

    write_candidates_csv(ranked)
    write_leaflet_map(boundary, ranked, layers, youth)
    write_pdf_report(boundary, ranked, layers, youth)

    print(f"\nWrote candidate ranking: {CSV_PATH}")
    print(f"Wrote map: {MAP_PATH}")
    print(f"Wrote PDF report: {PDF_PATH}")
    print("\nTop 5 candidate cells")
    print(
        ranked[
            [
                "rank",
                "score",
                "school_attractiveness",
                "education_distance_m",
                "center_distance_m",
                "transit_distance_m",
                "parking_distance_m",
                "competitor_distance_m",
            ]
        ]
        .head(5)
        .to_string(index=False, float_format=lambda x: f"{x:,.1f}")
    )


def fetch_young_population() -> dict[str, float]:
    ages = [f"Y{age}" for band in AGE_BANDS.values() for age in band]
    response = fetch_melodi_dataset(
        INSEE_DATASET,
        {
            "GEO": COMMUNE_GEO,
            "SEX": "_T",
            "FREQ": "A",
            "TIME_PERIOD": "2023",
            "RP_MEASURE": "POP",
            "AGE": ages,
        },
        max_result=100,
        total_count=True,
    )
    frame = melodi_observations_to_frame(response)
    if frame.empty:
        raise RuntimeError("INSEE returned no age observations for Pézenas.")

    frame["age_int"] = frame["AGE"].str.removeprefix("Y").astype(int)
    frame["population"] = frame["OBS_VALUE_NIVEAU"].astype(float)

    out: dict[str, float] = {}
    for band_name, ages_in_band in AGE_BANDS.items():
        mask = frame["age_int"].isin(list(ages_in_band))
        out[band_name] = float(frame.loc[mask, "population"].sum())
    out["school_age_6_18"] = float(frame["population"].sum())
    return out


def fetch_commune_boundary() -> gpd.GeoDataFrame:
    import osmnx as ox

    boundary = ox.geocode_to_gdf(COMMUNE_NAME)
    if boundary.empty:
        raise RuntimeError(f"Could not geocode boundary for {COMMUNE_NAME!r}.")
    return boundary[["geometry"]].to_crs("EPSG:4326")


def fetch_osm_layer(boundary: gpd.GeoDataFrame, layer: FeatureLayer) -> gpd.GeoDataFrame:
    import osmnx as ox

    polygon = boundary.geometry.iloc[0]
    try:
        raw = ox.features_from_polygon(polygon, tags=layer.tags)
    except Exception as exc:
        print(f"Warning: OSM fetch failed for {layer.name}: {exc}")
        return _empty_feature_frame()

    if raw.empty or "geometry" not in raw:
        return _empty_feature_frame()

    keep_cols = [
        col
        for col in ["name", "amenity", "school", "office", "education", "highway", "railway", "geometry"]
        if col in raw.columns
    ]
    features = raw[keep_cols].copy()
    features = features[~features.geometry.is_empty & features.geometry.notna()]
    if features.empty:
        return _empty_feature_frame()

    features = features.to_crs(TARGET_CRS)
    features["geometry"] = features.geometry.representative_point()
    features = features.to_crs("EPSG:4326")
    return features.reset_index(drop=True)


def _empty_feature_frame() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4326")


def build_candidate_grid(boundary: gpd.GeoDataFrame, spacing_m: float = 150.0) -> gpd.GeoDataFrame:
    boundary_m = boundary.to_crs(TARGET_CRS)
    polygon = boundary_m.geometry.iloc[0]
    minx, miny, maxx, maxy = polygon.bounds

    points = []
    x_values = np.arange(minx, maxx + spacing_m, spacing_m)
    y_values = np.arange(miny, maxy + spacing_m, spacing_m)
    for x in x_values:
        for y in y_values:
            point = Point(float(x), float(y))
            if polygon.contains(point):
                points.append(point)

    if not points:
        raise RuntimeError("No candidate points were generated inside the commune boundary.")

    return gpd.GeoDataFrame(geometry=points, crs=TARGET_CRS)


def score_candidates(
    candidates: gpd.GeoDataFrame,
    layers: dict[str, gpd.GeoDataFrame],
) -> gpd.GeoDataFrame:
    scored = candidates.copy()
    center = gpd.GeoSeries(
        [Point(COMMUNE_CENTER_LATLON[1], COMMUNE_CENTER_LATLON[0])],
        crs="EPSG:4326",
    ).to_crs(TARGET_CRS).iloc[0]

    scored["education_distance_m"] = nearest_distance(scored, layers["education"])
    scored["transit_distance_m"] = nearest_distance(scored, layers["transit"])
    scored["parking_distance_m"] = nearest_distance(scored, layers["parking"])
    scored["competitor_distance_m"] = nearest_distance(scored, layers["competitor_proxy"])
    scored["center_distance_m"] = scored.geometry.distance(center)
    scored["school_attractiveness"] = weighted_school_attractiveness(scored, layers["education"])

    education = normalize_positive(scored["school_attractiveness"])
    center_access = closeness(scored["center_distance_m"], scale=1_200)
    transit = closeness(scored["transit_distance_m"], scale=650)
    parking = closeness(scored["parking_distance_m"], scale=650)
    competitor_penalty = closeness(scored["competitor_distance_m"], scale=500)

    # Weights are deliberately simple for a quick business-screening map.
    scored["score"] = (
        0.44 * education
        + 0.22 * center_access
        + 0.16 * transit
        + 0.14 * parking
        - 0.06 * competitor_penalty
    )
    scored["score"] = scored["score"].clip(lower=0)
    return scored


def nearest_distance(candidates_m: gpd.GeoDataFrame, features_4326: gpd.GeoDataFrame) -> pd.Series:
    if features_4326.empty:
        return pd.Series(np.inf, index=candidates_m.index, dtype=float)

    features_m = features_4326.to_crs(TARGET_CRS)
    distances = []
    feature_geoms = list(features_m.geometry)
    for point in candidates_m.geometry:
        distances.append(min(point.distance(feature) for feature in feature_geoms))
    return pd.Series(distances, index=candidates_m.index, dtype=float)


def closeness(distance_m: pd.Series, scale: float) -> pd.Series:
    finite = distance_m.replace([np.inf, -np.inf], np.nan)
    values = np.exp(-finite / scale)
    return values.fillna(0.0)


def weighted_school_attractiveness(
    candidates_m: gpd.GeoDataFrame,
    education_4326: gpd.GeoDataFrame,
    scale: float = 750.0,
) -> pd.Series:
    if education_4326.empty:
        return pd.Series(0.0, index=candidates_m.index, dtype=float)

    education_m = education_4326.to_crs(TARGET_CRS).copy()
    education_m["weight"] = education_m.apply(school_weight, axis=1)

    scores = []
    for point in candidates_m.geometry:
        total = 0.0
        for _, school in education_m.iterrows():
            distance = point.distance(school.geometry)
            total += float(school["weight"]) * float(np.exp(-distance / scale))
        scores.append(total)
    return pd.Series(scores, index=candidates_m.index, dtype=float)


def normalize_positive(values: pd.Series) -> pd.Series:
    max_value = values.max()
    if not np.isfinite(max_value) or max_value <= 0:
        return pd.Series(0.0, index=values.index, dtype=float)
    return values / max_value


def school_weight(row: pd.Series) -> float:
    text = " ".join(str(row.get(col, "")) for col in ["name", "amenity", "school"]).lower()
    weight = 2.0
    if "lyc" in text or "high" in text:
        weight = 5.0
    elif "coll" in text or "middle" in text:
        weight = 3.5
    elif "primaire" in text or "élémentaire" in text or "elementaire" in text:
        weight = 1.8
    elif "maternelle" in text or "kindergarten" in text:
        weight = 1.2

    # Local catchment/enrolment proxies from public descriptions and OSM names.
    if "jean" in text and "moulin" in text:
        weight = max(weight, 8.0)
    if "jean" in text and ("bène" in text or "bene" in text):
        weight = max(weight, 4.8)
    if "charles" in text and ("alli" in text or "condamine" in text):
        weight = max(weight, 4.0)
    if "bonne terre" in text:
        weight = max(weight, 3.8)
    if "sainte" in text or "priv" in text:
        weight += 0.5
    return weight


def write_candidates_csv(ranked_m: gpd.GeoDataFrame) -> None:
    out = ranked_m.to_crs("EPSG:4326").copy()
    out["lat"] = out.geometry.y
    out["lon"] = out.geometry.x
    columns = [
        "rank",
        "score",
        "lat",
        "lon",
        "school_attractiveness",
        "education_distance_m",
        "center_distance_m",
        "transit_distance_m",
        "parking_distance_m",
        "competitor_distance_m",
    ]
    out[columns].to_csv(CSV_PATH, index=False)


def write_leaflet_map(
    boundary: gpd.GeoDataFrame,
    ranked_m: gpd.GeoDataFrame,
    layers: dict[str, gpd.GeoDataFrame],
    youth: dict[str, float],
) -> None:
    ranked_4326 = ranked_m.to_crs("EPSG:4326")
    score_min = float(ranked_4326["score"].min())
    score_max = float(ranked_4326["score"].max())

    candidates = []
    for _, row in ranked_4326.iterrows():
        candidates.append(
            {
                "rank": int(row["rank"]),
                "score": float(row["score"]),
                "lat": float(row.geometry.y),
                "lon": float(row.geometry.x),
                "education_m": finite_or_none(row["education_distance_m"]),
                "center_m": finite_or_none(row["center_distance_m"]),
                "transit_m": finite_or_none(row["transit_distance_m"]),
                "parking_m": finite_or_none(row["parking_distance_m"]),
                "competitor_m": finite_or_none(row["competitor_distance_m"]),
                "school_attractiveness": finite_or_none(row["school_attractiveness"]),
            }
        )

    feature_payload = {}
    for layer in LAYERS:
        gdf = layers[layer.name]
        feature_payload[layer.name] = [
            {
                "lat": float(geom.y),
                "lon": float(geom.x),
                "name": feature_name(row),
            }
            for _, row in gdf.iterrows()
            for geom in [row.geometry]
        ]

    boundary_geojson = json.loads(boundary.to_json())
    html = HTML_TEMPLATE.substitute(
        center_lat=COMMUNE_CENTER_LATLON[0],
        center_lon=COMMUNE_CENTER_LATLON[1],
        candidates_json=json.dumps(candidates),
        features_json=json.dumps(feature_payload),
        boundary_json=json.dumps(boundary_geojson),
        score_min=score_min,
        score_max=score_max,
        youth_total=f"{youth['school_age_6_18']:,.0f}",
        youth_primary=f"{youth['primary_6_10']:,.0f}",
        youth_college=f"{youth['college_11_14']:,.0f}",
        youth_lycee=f"{youth['lycee_15_18']:,.0f}",
    )
    MAP_PATH.write_text(html, encoding="utf-8")


def write_pdf_report(
    boundary: gpd.GeoDataFrame,
    ranked_m: gpd.GeoDataFrame,
    layers: dict[str, gpd.GeoDataFrame],
    youth: dict[str, float],
) -> None:
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    ranked_4326 = ranked_m.to_crs("EPSG:4326")
    boundary_4326 = boundary.to_crs("EPSG:4326")
    top10 = ranked_4326.head(10).copy()

    with PdfPages(PDF_PATH) as pdf:
        fig, ax = plt.subplots(figsize=(11.69, 8.27))
        boundary_4326.plot(ax=ax, facecolor="none", edgecolor="#111827", linewidth=1.4)
        ranked_4326.plot(
            ax=ax,
            column="score",
            cmap="YlOrRd",
            markersize=14,
            alpha=0.72,
            legend=True,
            legend_kwds={"label": "Candidate suitability score"},
        )
        for layer in LAYERS:
            gdf = layers[layer.name]
            if not gdf.empty:
                gdf.plot(ax=ax, color=layer.color, markersize=28, marker="o", label=layer.name)
        top10.plot(ax=ax, color="#111827", markersize=26, marker="*", label="top 10")
        ax.set_title("Pézenas private-teaching suitability map", fontsize=15, pad=12)
        ax.set_xlabel("Longitude")
        ax.set_ylabel("Latitude")
        ax.legend(loc="lower left", fontsize=8)
        ax.text(
            0.01,
            0.99,
            (
                f"INSEE 2023 residents aged 6-18: {youth['school_age_6_18']:,.0f}\n"
                f"6-10: {youth['primary_6_10']:,.0f} | "
                f"11-14: {youth['college_11_14']:,.0f} | "
                f"15-18: {youth['lycee_15_18']:,.0f}\n"
                "Score uses weighted school attractiveness, centre access, transit, parking, "
                "and competitor proxies."
            ),
            transform=ax.transAxes,
            va="top",
            ha="left",
            fontsize=9,
            bbox={"facecolor": "white", "edgecolor": "#d1d5db", "alpha": 0.9, "pad": 6},
        )
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(11.69, 8.27))
        ax.axis("off")
        ax.set_title("Top candidate cells", fontsize=16, pad=18)
        table = top10[
            [
                "rank",
                "score",
                "school_attractiveness",
                "education_distance_m",
                "center_distance_m",
                "transit_distance_m",
                "parking_distance_m",
            ]
        ].copy()
        for col in table.columns:
            if col != "rank":
                table[col] = table[col].map(lambda value: f"{float(value):.1f}")
        table_artist = ax.table(
            cellText=table.values,
            colLabels=[
                "Rank",
                "Score",
                "School\nattract.",
                "School m",
                "Centre m",
                "Transit m",
                "Parking m",
            ],
            loc="center",
            cellLoc="center",
        )
        table_artist.auto_set_font_size(False)
        table_artist.set_fontsize(9)
        table_artist.scale(1, 1.6)
        ax.text(
            0.02,
            0.08,
            (
                "Interpretation: school attractiveness weights secondary and catchment schools "
                "more strongly than primary schools. This is a first-pass screen; validate "
                "candidate premises, rents, visibility, and competitors manually."
            ),
            transform=ax.transAxes,
            fontsize=10,
            va="bottom",
        )
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)


def finite_or_none(value: float) -> float | None:
    return None if not np.isfinite(value) else round(float(value), 1)


def feature_name(row: pd.Series) -> str:
    for col in ["name", "amenity", "school", "office", "education", "highway", "railway"]:
        value = row.get(col)
        if isinstance(value, str) and value:
            return value
    return "OSM feature"


HTML_TEMPLATE = Template(
    r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pézenas private-teaching suitability</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; }
    #map { height: 100vh; width: 100vw; }
    .panel {
      position: absolute; z-index: 1000; top: 14px; left: 14px; max-width: 390px;
      background: #fff; border: 1px solid #d1d5db; box-shadow: 0 8px 22px #0002;
      padding: 12px 14px; border-radius: 6px; font-size: 13px; line-height: 1.35;
    }
    .panel h1 { margin: 0 0 8px; font-size: 17px; }
    .panel p { margin: 6px 0; }
    .legend {
      position: absolute; z-index: 1000; bottom: 20px; left: 14px;
      background: #fff; border: 1px solid #d1d5db; padding: 10px 12px;
      border-radius: 6px; font-size: 13px;
    }
    .swatch { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }
  </style>
</head>
<body>
  <div id="map"></div>
  <div class="panel">
    <h1>Pézenas tutoring location screen</h1>
    <p><b>INSEE 2023 school-age population:</b> $youth_total residents aged 6-18.</p>
    <p>Primary 6-10: $youth_primary · Collège 11-14: $youth_college · Lycée 15-18: $youth_lycee</p>
    <p>The score favours proximity to education clusters, town-centre access, transit, and parking, with a small penalty for nearby competitor proxies.</p>
    <p><b>Limit:</b> INSEE age counts are commune-level; this map uses OSM accessibility proxies within the commune.</p>
  </div>
  <div class="legend">
    <div><span class="swatch" style="background:#7f1d1d"></span>high candidate score</div>
    <div><span class="swatch" style="background:#fde68a"></span>lower candidate score</div>
    <div><span class="swatch" style="background:#2563eb"></span>education</div>
    <div><span class="swatch" style="background:#059669"></span>transit</div>
    <div><span class="swatch" style="background:#6b7280"></span>parking</div>
    <div><span class="swatch" style="background:#dc2626"></span>competitor proxy</div>
  </div>
  <script>
    const candidates = $candidates_json;
    const featureLayers = $features_json;
    const boundary = $boundary_json;
    const scoreMin = $score_min;
    const scoreMax = $score_max;

    const map = L.map("map").setView([$center_lat, $center_lon], 14);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);

    L.geoJSON(boundary, {
      style: { color: "#111827", weight: 2, fill: false }
    }).addTo(map);

    function colour(score) {
      const t = Math.max(0, Math.min(1, (score - scoreMin) / Math.max(0.00001, scoreMax - scoreMin)));
      const r = Math.round(253 - 126 * t);
      const g = Math.round(230 - 201 * t);
      const b = Math.round(138 - 111 * t);
      return `rgb($${r}, $${g}, $${b})`;
    }

    candidates.forEach(c => {
      const marker = L.circleMarker([c.lat, c.lon], {
        radius: c.rank <= 10 ? 6 : 4,
        color: c.rank <= 10 ? "#111827" : "#6b7280",
        weight: c.rank <= 10 ? 1.2 : 0.4,
        fillColor: colour(c.score),
        fillOpacity: c.rank <= 50 ? 0.85 : 0.45
      }).addTo(map);
      marker.bindPopup(
        `<b>Candidate rank $${c.rank}</b><br>` +
        `Score: $${c.score.toFixed(3)}<br>` +
        `School attractiveness: $${c.school_attractiveness ?? "n/a"}<br>` +
        `Nearest school: $${c.education_m ?? "n/a"} m<br>` +
        `Centre: $${c.center_m ?? "n/a"} m<br>` +
        `Transit: $${c.transit_m ?? "n/a"} m<br>` +
        `Parking: $${c.parking_m ?? "n/a"} m<br>` +
        `Competitor proxy: $${c.competitor_m ?? "n/a"} m`
      );
    });

    const layerStyles = {
      education: "#2563eb",
      transit: "#059669",
      parking: "#6b7280",
      competitor_proxy: "#dc2626"
    };
    Object.entries(featureLayers).forEach(([name, features]) => {
      features.forEach(f => {
        L.circleMarker([f.lat, f.lon], {
          radius: 5,
          color: layerStyles[name] || "#111827",
          weight: 1.5,
          fillOpacity: 0.9
        }).addTo(map).bindPopup(`<b>$${name}</b><br>$${f.name}`);
      });
    });
  </script>
</body>
</html>
"""
)


if __name__ == "__main__":
    main()
