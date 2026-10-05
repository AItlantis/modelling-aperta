"""Compute tender-bid-report metrics from an Aimsun-bound OSM GeoPackage.

Written 2026-09-24.

Purpose: summarise a prepared network GeoPackage (links/nodes layers produced
by the ``osm_to_aimsun_gpkg`` pipeline) into the handful of headline metrics a
transport-modelling tender bid report needs: network length by road type,
spatial extent/coverage, lane-km, bridge/tunnel structures, intersection
complexity, and attribute completeness.

Boundary: this module is Aimsun-free and GIS-only. It only reads GeoPackage
layers with geopandas/pandas/networkx-shaped inputs and returns plain,
JSON-safe dicts. It has no Qt, aconsole, or Aimsun kernel dependency and can
run in any plain Python environment. It is consumed by ``aimsun-psp``'s
``osmimporter`` pipeline (step 13) as a reporting step, not an import step —
it must never mutate the GeoPackage or any Aimsun model.
"""

from __future__ import annotations

import os
from typing import Any

import geopandas as gpd
import pandas as pd

# Vectorized default lane count by road_type when neither `lanes` nor
# `lanes_forward`/`lanes_backward` are available. This is a deliberately
# simplified 2-bucket table (residential=1, everything else=2), NOT the full
# per-highway-class `DEFAULT_LANES_BY_HIGHWAY` table in
# `aperta.osm_link_attrs`. Porting that table's exact precedence into a
# vectorized (non-per-row) form is a larger refactor than this reporting
# feature needs; this hardcoded default is a documented simplification.
_DEFAULT_LANES_RESIDENTIAL = 1
_DEFAULT_LANES_OTHER = 2

# Node-degree intersection-complexity thresholds. These mirror (but do not
# call) `aperta.network_processing.flag_node_intersection_topology`'s
# `n_streets` thresholds: degree==1 -> dead_end, degree==2 -> passthrough,
# degree==3 -> t_junction (that function's `is_t_junction`), degree>=4 ->
# four_way (that function's `is_4way`). Kept as a separate, GPKG-topology
# (pandas value_counts on from_node/to_node) implementation because that
# function operates on a live networkx graph, not GeoDataFrame columns.

_DATA_QUALITY_CAVEATS: tuple[str, ...] = (
    "Completeness reflects populated vs. null attribute values; it does not "
    "distinguish OSM-sourced values from pipeline-applied defaults.",
    "Turn-count is a topology-derived proxy (nodes with degree >= 3), not "
    "equivalent to Aimsun GKTurning counts.",
    "Carriageway deduplication correctness has not been independently "
    "verified at city/country scale; length and lane-km figures may not "
    "reflect true unique carriageway-km if direction=2 split sections "
    "remain double-counted in some inputs.",
)


def _road_type_series(links_gdf: gpd.GeoDataFrame) -> pd.Series:
    """Return the `road_type` column, falling back to `osm_highway`."""

    if "road_type" in links_gdf.columns and links_gdf["road_type"].notna().any():
        return links_gdf["road_type"].fillna(
            links_gdf["osm_highway"] if "osm_highway" in links_gdf.columns else "unknown"
        )
    if "osm_highway" in links_gdf.columns:
        return links_gdf["osm_highway"].fillna("unknown")
    return pd.Series(["unknown"] * len(links_gdf), index=links_gdf.index)


def length_by_road_type(links_gdf: gpd.GeoDataFrame) -> dict[str, float]:
    """Total length in km per road type (falls back to `osm_highway`).

    The GPKG's CRS is already a projected metric CRS (e.g. EPSG:32639 /
    EPSG:32638), so `geometry.length` is already in meters -- no
    reprojection is performed here.
    """

    if links_gdf.empty:
        return {}

    road_type = _road_type_series(links_gdf)
    length_km = links_gdf.geometry.length / 1000.0
    grouped = length_km.groupby(road_type).sum()
    return {str(key): round(float(value), 2) for key, value in grouped.items()}


def extent_and_coverage(
    links_gdf: gpd.GeoDataFrame, nodes_gdf: gpd.GeoDataFrame, gpkg_path: str
) -> dict[str, Any]:
    """Bounding box, coverage area, feature counts, and file size."""

    link_count = int(len(links_gdf))
    node_count = int(len(nodes_gdf))

    bounds_list = [gdf.total_bounds for gdf in (links_gdf, nodes_gdf) if not gdf.empty]
    if bounds_list:
        bounds = pd.DataFrame(bounds_list, columns=["minx", "miny", "maxx", "maxy"])
        west = float(bounds["minx"].min())
        south = float(bounds["miny"].min())
        east = float(bounds["maxx"].max())
        north = float(bounds["maxy"].max())
        area_km2 = round((east - west) * (north - south) / 1e6, 4)
    else:
        west = south = east = north = 0.0
        area_km2 = 0.0

    try:
        model_file_size_bytes = os.path.getsize(gpkg_path)
    except OSError:
        model_file_size_bytes = 0

    return {
        "bbox": [west, south, east, north],
        "area_km2": area_km2,
        "area_method": "bbox",
        "link_count": link_count,
        "node_count": node_count,
        "model_file_size_bytes": int(model_file_size_bytes),
    }


def lane_km_by_road_type(links_gdf: gpd.GeoDataFrame) -> dict[str, float]:
    """Length x resolved lane count, summed in km, grouped by road type.

    Vectorized lane resolution precedence (mirrors, but does not call,
    `aperta.aimsun_road_types.resolve_lanes_for_direction`'s ordering):

    1. `lanes` column, if non-null.
    2. `lanes_forward + lanes_backward`, if both non-null.
    3. A per-road-type default: residential -> 1, everything else -> 2
       (a simplified 2-bucket table; see module-level comment).
    """

    if links_gdf.empty:
        return {}

    road_type = _road_type_series(links_gdf)
    n_rows = len(links_gdf)

    if "lanes" in links_gdf.columns:
        lanes_col = links_gdf["lanes"]
    else:
        lanes_col = pd.Series([None] * n_rows, index=links_gdf.index)
    lanes_col = pd.to_numeric(lanes_col, errors="coerce")

    fwd = (
        links_gdf["lanes_forward"]
        if "lanes_forward" in links_gdf.columns
        else pd.Series([None] * n_rows, index=links_gdf.index)
    )
    bwd = (
        links_gdf["lanes_backward"]
        if "lanes_backward" in links_gdf.columns
        else pd.Series([None] * n_rows, index=links_gdf.index)
    )
    fwd = pd.to_numeric(fwd, errors="coerce")
    bwd = pd.to_numeric(bwd, errors="coerce")
    directional_sum = fwd + bwd  # NaN unless both present

    def _default_for(road_type_value: Any) -> int:
        if str(road_type_value).strip().lower() == "residential":
            return _DEFAULT_LANES_RESIDENTIAL
        return _DEFAULT_LANES_OTHER

    default_lanes = road_type.apply(_default_for)

    resolved = lanes_col.fillna(directional_sum).fillna(default_lanes)

    length_km = links_gdf.geometry.length / 1000.0
    lane_km = length_km * resolved
    grouped = lane_km.groupby(road_type).sum()
    return {str(key): round(float(value), 2) for key, value in grouped.items()}


def structures_bridge_tunnel(links_gdf: gpd.GeoDataFrame) -> dict[str, dict[str, Any]]:
    """Bridge and tunnel counts and total length in km."""

    if links_gdf.empty:
        return {
            "bridge": {"count": 0, "length_km": 0.0},
            "tunnel": {"count": 0, "length_km": 0.0},
        }

    length_km = links_gdf.geometry.length / 1000.0
    result: dict[str, dict[str, Any]] = {}
    for column in ("bridge", "tunnel"):
        if column in links_gdf.columns:
            flags = pd.to_numeric(links_gdf[column], errors="coerce").fillna(0).astype(int)
        else:
            flags = pd.Series([0] * len(links_gdf), index=links_gdf.index)
        mask = flags == 1
        result[column] = {
            "count": int(mask.sum()),
            "length_km": round(float(length_km[mask].sum()), 2),
        }
    return result


def _roundabout_count(links_gdf: gpd.GeoDataFrame) -> int:
    if "is_roundabout" not in links_gdf.columns:
        return 0
    return int(pd.to_numeric(links_gdf["is_roundabout"], errors="coerce").fillna(0).sum())


def intersections_and_complexity(
    links_gdf: gpd.GeoDataFrame, nodes_gdf: gpd.GeoDataFrame
) -> dict[str, Any]:
    """Node-degree-based intersection classification and complexity proxy.

    ``nodes_gdf`` is accepted for API symmetry with the other two-frame
    sub-functions but is not currently used: degree is derived purely from
    the links layer's `from_node`/`to_node` topology.

    Degree thresholds mirror
    `aperta.network_processing.flag_node_intersection_topology`'s `n_streets`
    classification: degree==1 -> dead_end, degree==2 -> passthrough,
    degree==3 -> t_junction, degree>=4 -> four_way.
    """

    del nodes_gdf

    has_topology_cols = "from_node" in links_gdf.columns and "to_node" in links_gdf.columns
    if links_gdf.empty or not has_topology_cols:
        roundabout_count = _roundabout_count(links_gdf)
        return {
            "dead_end": 0,
            "passthrough": 0,
            "t_junction": 0,
            "four_way": 0,
            "roundabout_count": roundabout_count,
            "nodes_with_degree_gte_3": 0,
            "turn_count_proxy_note": (
                "Topology-derived proxy only; not equivalent to Aimsun GKTurning "
                "counts, which are kernel-generated and unavailable from GPKG "
                "topology alone."
            ),
        }

    degree = pd.concat([links_gdf["from_node"], links_gdf["to_node"]]).value_counts()

    dead_end = int((degree == 1).sum())
    passthrough = int((degree == 2).sum())
    t_junction = int((degree == 3).sum())
    four_way = int((degree >= 4).sum())
    nodes_with_degree_gte_3 = int((degree >= 3).sum())

    roundabout_count = _roundabout_count(links_gdf)

    return {
        "dead_end": dead_end,
        "passthrough": passthrough,
        "t_junction": t_junction,
        "four_way": four_way,
        "roundabout_count": roundabout_count,
        "nodes_with_degree_gte_3": nodes_with_degree_gte_3,
        "turn_count_proxy_note": (
            "Topology-derived proxy only; not equivalent to Aimsun GKTurning "
            "counts, which are kernel-generated and unavailable from GPKG "
            "topology alone."
        ),
    }


def surface_and_completeness(links_gdf: gpd.GeoDataFrame) -> dict[str, Any]:
    """Length-by-surface breakdown and attribute completeness percentages."""

    n_rows = len(links_gdf)

    surface_length_km: dict[str, float] = {}
    if n_rows and "surface" in links_gdf.columns:
        length_km = links_gdf.geometry.length / 1000.0
        surface = links_gdf["surface"].fillna("unknown").astype(str).str.strip()
        surface = surface.mask(surface.eq(""), "unknown")
        grouped = length_km.groupby(surface).sum()
        surface_length_km = {str(key): round(float(value), 2) for key, value in grouped.items()}

    completeness_pct: dict[str, float] = {}
    for column in ("lanes", "speed_kmh", "surface"):
        if n_rows and column in links_gdf.columns:
            col = links_gdf[column]
            non_null = col.notna()
            if col.dtype == object or pd.api.types.is_string_dtype(col):
                # Empty/whitespace-only strings are not NaN but are still
                # "missing" for completeness purposes (e.g. surface="").
                non_null &= col.astype(str).str.strip().ne("")
            pct = non_null.sum() / n_rows * 100
            completeness_pct[column] = round(float(pct), 1)
        else:
            completeness_pct[column] = 0.0

    return {
        "surface_length_km": surface_length_km,
        "completeness_pct": completeness_pct,
        "completeness_definition": "non_null",
    }


def build_tender_report(
    gpkg_path: str, *, links_layer: str = "links", nodes_layer: str = "nodes"
) -> dict[str, Any]:
    """Build the full tender-bid-report metrics dict from a GeoPackage.

    Loads the ``links_layer``/``nodes_layer`` layers from ``gpkg_path`` once,
    normalizes link geometries (exploding any MultiLineString rows), then fans
    out to the per-metric sub-functions. Returns one JSON-safe dict with
    exactly the keys: ``length_by_road_type``, ``extent``,
    ``lane_km_by_road_type``, ``structures``, ``intersections``,
    ``surface_and_completeness``, ``data_quality_caveats``.
    """

    links_gdf = gpd.read_file(gpkg_path, layer=links_layer)
    nodes_gdf = gpd.read_file(gpkg_path, layer=nodes_layer)

    try:
        from aperta.aimsun_geometry_quality import normalize_line_geometries

        links_gdf = normalize_line_geometries(links_gdf)
    except ImportError:
        pass

    return {
        "length_by_road_type": length_by_road_type(links_gdf),
        "extent": extent_and_coverage(links_gdf, nodes_gdf, gpkg_path),
        "lane_km_by_road_type": lane_km_by_road_type(links_gdf),
        "structures": structures_bridge_tunnel(links_gdf),
        "intersections": intersections_and_complexity(links_gdf, nodes_gdf),
        "surface_and_completeness": surface_and_completeness(links_gdf),
        "data_quality_caveats": list(_DATA_QUALITY_CAVEATS),
    }
