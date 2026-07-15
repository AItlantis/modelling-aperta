"""Quality metrics for comparing Aimsun road geometry exports.

The functions in this module operate on GeoDataFrames exported from Aimsun
layers. They deliberately stay Aimsun-free so the comparison logic can be
tested in a normal Python environment; the Aimsun-specific layer export lives
in ``examples/aimsun_gpkg_import/export_aimsun_layer_geometry.py``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiLineString, Point
from shapely.strtree import STRtree


DEFAULT_SHORT_LINE_THRESHOLDS_M = (5.0, 10.0, 20.0)
DEFAULT_NEAREST_THRESHOLDS_M = (0.5, 1.0, 2.0, 5.0, 10.0)


def line_quality_summary(
    lines: gpd.GeoDataFrame,
    *,
    short_thresholds_m: Iterable[float] = DEFAULT_SHORT_LINE_THRESHOLDS_M,
    endpoint_thresholds_m: Iterable[float] = DEFAULT_NEAREST_THRESHOLDS_M,
) -> dict[str, Any]:
    """Return compact geometry-quality metrics for a line layer.

    Args:
        lines: A GeoDataFrame whose geometry column contains LineString or
            MultiLineString features in a projected CRS measured in metres.
        short_thresholds_m: Length thresholds used to count stubs.
        endpoint_thresholds_m: Nearest-endpoint thresholds used to count
            endpoint overlaps or near-overlaps.

    Returns:
        JSON-serialisable summary with line counts, length statistics, endpoint
        nearest-neighbour statistics, and z-coordinate presence.
    """

    normalized = normalize_line_geometries(lines)
    lengths = normalized.geometry.length.to_numpy(dtype=float) if len(normalized) else np.array([])
    endpoint_distances = nearest_endpoint_distances(normalized)
    short_thresholds = tuple(float(value) for value in short_thresholds_m)
    endpoint_thresholds = tuple(float(value) for value in endpoint_thresholds_m)

    return {
        "line_count": int(len(normalized)),
        "total_length_m": float(lengths.sum()) if len(lengths) else 0.0,
        "length_m": numeric_distribution(lengths),
        "short_line_counts": {
            f"lt_{threshold:g}m": int(np.sum(lengths < threshold))
            for threshold in short_thresholds
        },
        "endpoint_count": int(len(endpoint_distances)),
        "nearest_endpoint_distance_m": numeric_distribution(endpoint_distances),
        "near_endpoint_counts": {
            f"lt_{threshold:g}m": int(np.sum(endpoint_distances < threshold))
            for threshold in endpoint_thresholds
        },
        "has_z_count": int(sum(_geometry_has_z(geom) for geom in normalized.geometry)),
    }


def endpoint_near_overlap_details(
    lines: gpd.GeoDataFrame,
    *,
    threshold_m: float = 0.5,
    id_column: str | None = None,
    max_pairs: int | None = None,
) -> list[dict[str, Any]]:
    """List endpoint pairs closer than ``threshold_m``.

    Aggregate nearest-endpoint counts are useful for trend checks, but they do
    not tell a reviewer which junctions to inspect. This returns concrete
    endpoint pairs with source row ids, endpoint side, coordinates, and
    distance.
    """

    endpoints: list[dict[str, Any]] = []
    for row_index, row in normalize_line_geometries(lines).iterrows():
        geom = row.geometry
        coords = list(geom.coords)
        if len(coords) < 2:
            continue
        feature_id = str(row[id_column]) if id_column and id_column in row else str(row_index)
        endpoints.append(_endpoint_record(feature_id, "start", coords[0]))
        endpoints.append(_endpoint_record(feature_id, "end", coords[-1]))

    details: list[dict[str, Any]] = []
    threshold = float(threshold_m)
    for left_index, left in enumerate(endpoints):
        for right in endpoints[left_index + 1 :]:
            if left["feature_id"] == right["feature_id"]:
                continue
            distance = (
                (left["x"] - right["x"]) ** 2 + (left["y"] - right["y"]) ** 2
            ) ** 0.5
            if distance <= threshold:
                details.append(
                    {
                        "distance_m": float(distance),
                        "left_feature_id": left["feature_id"],
                        "left_endpoint": left["endpoint"],
                        "left_x": left["x"],
                        "left_y": left["y"],
                        "right_feature_id": right["feature_id"],
                        "right_endpoint": right["endpoint"],
                        "right_x": right["x"],
                        "right_y": right["y"],
                    }
                )

    details.sort(
        key=lambda item: (
            item["distance_m"],
            item["left_feature_id"],
            item["right_feature_id"],
            item["left_endpoint"],
            item["right_endpoint"],
        )
    )
    return details[:max_pairs] if max_pairs is not None else details


def compare_line_sets(
    reference: gpd.GeoDataFrame,
    candidate: gpd.GeoDataFrame,
    *,
    distance_thresholds_m: Iterable[float] = DEFAULT_NEAREST_THRESHOLDS_M,
) -> dict[str, Any]:
    """Compare candidate line geometry against reference line geometry.

    Distances are bidirectional:

    - candidate-to-reference: how far imported lines are from the final Aimsun
      geometry.
    - reference-to-candidate: how much final Aimsun geometry has no close import
      counterpart.

    The two directions catch different defects. A candidate can look close to
    the reference while missing a branch, so coverage must be checked both ways.
    """

    ref_lines = normalize_line_geometries(reference)
    cand_lines = normalize_line_geometries(candidate)
    cand_to_ref = nearest_geometry_distances(cand_lines.geometry, ref_lines.geometry)
    ref_to_cand = nearest_geometry_distances(ref_lines.geometry, cand_lines.geometry)
    thresholds = tuple(float(value) for value in distance_thresholds_m)

    return {
        "reference": line_quality_summary(ref_lines),
        "candidate": line_quality_summary(cand_lines),
        "candidate_to_reference_distance_m": numeric_distribution(cand_to_ref),
        "reference_to_candidate_distance_m": numeric_distribution(ref_to_cand),
        "candidate_to_reference_counts": {
            f"gt_{threshold:g}m": int(np.sum(cand_to_ref > threshold))
            for threshold in thresholds
        },
        "reference_to_candidate_counts": {
            f"gt_{threshold:g}m": int(np.sum(ref_to_cand > threshold))
            for threshold in thresholds
        },
        "length_ratio_candidate_over_reference": _safe_ratio(
            cand_lines.geometry.length.sum(), ref_lines.geometry.length.sum()
        ),
    }


def normalize_line_geometries(frame: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Return a copy containing only non-empty LineString geometries.

    MultiLineString rows are exploded to one row per part. Other geometry types
    are ignored because the comparison targets road centerline/section geometry.
    """

    if frame.empty:
        return frame.iloc[0:0].copy()

    rows: list[Mapping[str, Any]] = []
    crs = frame.crs
    non_geometry_cols = [col for col in frame.columns if col != frame.geometry.name]
    for _, row in frame.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        parts: Iterable[LineString]
        if isinstance(geom, LineString):
            parts = (geom,)
        elif isinstance(geom, MultiLineString):
            parts = geom.geoms
        else:
            continue
        attrs = {col: row[col] for col in non_geometry_cols}
        for part in parts:
            if part is not None and not part.is_empty and len(part.coords) >= 2:
                rows.append({**attrs, "geometry": part})

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=crs)


def nearest_geometry_distances(
    source: Iterable[Any] | gpd.GeoSeries,
    target: Iterable[Any] | gpd.GeoSeries,
) -> np.ndarray:
    """Return nearest target distance for every source geometry."""

    source_geoms = [geom for geom in source if geom is not None and not geom.is_empty]
    target_geoms = [geom for geom in target if geom is not None and not geom.is_empty]
    if not source_geoms:
        return np.array([], dtype=float)
    if not target_geoms:
        return np.full(len(source_geoms), np.inf, dtype=float)

    tree = STRtree(target_geoms)
    distances: list[float] = []
    for geom in source_geoms:
        nearest = tree.nearest(geom)
        target_geom = target_geoms[int(nearest)] if isinstance(nearest, (int, np.integer)) else nearest
        distances.append(float(geom.distance(target_geom)))
    return np.asarray(distances, dtype=float)


def nearest_endpoint_distances(lines: gpd.GeoDataFrame) -> np.ndarray:
    """Return nearest other endpoint distance for each line endpoint."""

    coords: list[tuple[float, float]] = []
    for geom in normalize_line_geometries(lines).geometry:
        geom_coords = list(geom.coords)
        if len(geom_coords) >= 2:
            coords.append((float(geom_coords[0][0]), float(geom_coords[0][1])))
            coords.append((float(geom_coords[-1][0]), float(geom_coords[-1][1])))

    if len(coords) < 2:
        return np.array([], dtype=float)
    tree = cKDTree(np.asarray(coords, dtype=float))
    distances, _ = tree.query(np.asarray(coords, dtype=float), k=2)
    return distances[:, 1].astype(float)


def _endpoint_record(feature_id: str, endpoint: str, coord: tuple[float, ...]) -> dict[str, Any]:
    return {
        "feature_id": feature_id,
        "endpoint": endpoint,
        "x": float(coord[0]),
        "y": float(coord[1]),
    }


def numeric_distribution(values: Iterable[float] | np.ndarray) -> dict[str, float | int | None]:
    """Return JSON-safe count/min/quantile/mean/max statistics."""

    arr = np.asarray(list(values) if not isinstance(values, np.ndarray) else values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return {
            "count": 0,
            "min": None,
            "p05": None,
            "p50": None,
            "p95": None,
            "mean": None,
            "max": None,
        }
    return {
        "count": int(len(arr)),
        "min": float(np.min(arr)),
        "p05": float(np.quantile(arr, 0.05)),
        "p50": float(np.quantile(arr, 0.50)),
        "p95": float(np.quantile(arr, 0.95)),
        "mean": float(np.mean(arr)),
        "max": float(np.max(arr)),
    }


def write_comparison_markdown(report: Mapping[str, Any]) -> str:
    """Render a short human-readable comparison report."""

    ref = report["reference"]
    cand = report["candidate"]
    cand_dist = report["candidate_to_reference_distance_m"]
    ref_dist = report["reference_to_candidate_distance_m"]
    lines = [
        "# Aimsun Geometry Comparison",
        "",
        "## Counts",
        "",
        f"- Reference lines: {ref['line_count']:,}",
        f"- Candidate lines: {cand['line_count']:,}",
        f"- Reference length: {ref['total_length_m']:.1f} m",
        f"- Candidate length: {cand['total_length_m']:.1f} m",
        f"- Candidate/reference length ratio: {report['length_ratio_candidate_over_reference']}",
        "",
        "## Distance Fit",
        "",
        f"- Candidate -> reference median: {_fmt(cand_dist['p50'])} m",
        f"- Candidate -> reference p95: {_fmt(cand_dist['p95'])} m",
        f"- Reference -> candidate median: {_fmt(ref_dist['p50'])} m",
        f"- Reference -> candidate p95: {_fmt(ref_dist['p95'])} m",
        "",
        "## Geometry Health",
        "",
        f"- Candidate short lines: {cand['short_line_counts']}",
        f"- Candidate near endpoints: {cand['near_endpoint_counts']}",
        f"- Reference short lines: {ref['short_line_counts']}",
        f"- Reference near endpoints: {ref['near_endpoint_counts']}",
    ]
    return "\n".join(lines) + "\n"


def _safe_ratio(numerator: Any, denominator: Any) -> float | None:
    try:
        denom = float(denominator)
        if denom == 0.0:
            return None
        return float(numerator) / denom
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _geometry_has_z(geom: Any) -> bool:
    if geom is None or geom.is_empty:
        return False
    if isinstance(geom, LineString):
        return bool(getattr(geom, "has_z", False))
    if isinstance(geom, MultiLineString):
        return any(_geometry_has_z(part) for part in geom.geoms)
    return False


def _fmt(value: Any) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{float(value):.3f}"
