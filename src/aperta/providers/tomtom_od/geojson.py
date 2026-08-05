"""Validation for polygonal GeoJSON regions accepted by Flow Matrix."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


class GeoJSONValidationError(ValueError):
    """Raised when a region is not valid polygonal GeoJSON."""


def validate_region(region: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(region, Mapping):
        raise GeoJSONValidationError("region must be a GeoJSON object")
    if "crs" in region and region["crs"] not in (None, {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}):
        raise GeoJSONValidationError("regions must use WGS84/CRS84 coordinates")
    if region.get("type") == "Feature" and not isinstance(region.get("properties"), Mapping):
        raise GeoJSONValidationError("Feature properties must be an object")
    geometry = region.get("geometry") if region.get("type") == "Feature" else region
    if not isinstance(geometry, Mapping) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise GeoJSONValidationError("region must be a Polygon or MultiPolygon Feature")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, Sequence) or isinstance(coordinates, (str, bytes)):
        raise GeoJSONValidationError("region coordinates must be an array")
    polygons = coordinates if geometry["type"] == "MultiPolygon" else [coordinates]
    for polygon in polygons:
        if not isinstance(polygon, Sequence) or not polygon:
            raise GeoJSONValidationError("polygon must contain linear rings")
        for ring in polygon:
            if not isinstance(ring, Sequence) or len(ring) < 4:
                raise GeoJSONValidationError("linear rings need at least four positions")
            points = [_position(point) for point in ring]
            if points[0] != points[-1]:
                raise GeoJSONValidationError("linear rings must be closed")
    return dict(region)


def validate_regions(regions: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> None:
    """Validate a FeatureCollection or the list of polygon Features it contains."""
    if isinstance(regions, Mapping):
        if regions.get("type") != "FeatureCollection":
            raise GeoJSONValidationError("regions must be a FeatureCollection or feature list")
        features = regions.get("features")
    else:
        features = regions
    if not isinstance(features, Sequence) or isinstance(features, (str, bytes)) or not features:
        raise GeoJSONValidationError("regions must contain at least one Feature")
    for feature in features:
        if not isinstance(feature, Mapping) or feature.get("type") != "Feature":
            raise GeoJSONValidationError("regions must contain GeoJSON Features")
        validate_region(feature)


def build_region_crosswalk(regions: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> tuple[tuple[str, str], ...]:
    """Return a stable, reversible ``(region_id, name)`` crosswalk."""
    features = regions.get("features") if isinstance(regions, Mapping) else regions
    assert isinstance(features, Sequence)
    result = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for index, feature in enumerate(features):
        properties = feature.get("properties", {})
        name = properties.get("name") if isinstance(properties, Mapping) else None
        region_id = properties.get("id") if isinstance(properties, Mapping) else None
        if name is None or region_id is None:
            raise GeoJSONValidationError("each region needs explicit stable id and name properties")
        name = str(name)
        region_id = str(region_id)
        if not name.strip() or region_id in seen_ids or name in seen_names:
            raise GeoJSONValidationError("region IDs and names must be unique and non-empty")
        seen_ids.add(region_id)
        seen_names.add(name)
        result.append((region_id, name))
    return tuple(result)


def _position(point: Any) -> tuple[float, ...]:
    if not isinstance(point, Sequence) or isinstance(point, (str, bytes)) or len(point) < 2:
        raise GeoJSONValidationError("positions need longitude and latitude")
    values = tuple(point)
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in values):
        raise GeoJSONValidationError("positions must contain finite numbers")
    if not -180 <= values[0] <= 180 or not -90 <= values[1] <= 90:
        raise GeoJSONValidationError("position is outside longitude/latitude bounds")
    return tuple(float(v) for v in values)
