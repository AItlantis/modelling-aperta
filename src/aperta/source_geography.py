"""Provider-neutral normalization of source geography FeatureCollections.

The module deliberately uses GeoJSON dictionaries rather than provider SDKs or
network calls.  This keeps INSEE/IRIS and HCP commune/douar/operational
polygons on the same contract while allowing each provider's property names to
be configured by the caller.
"""

from __future__ import annotations

import hashlib
import json
import copy
from pathlib import Path
from typing import Any

_AREA_TYPES = {"Polygon", "MultiPolygon"}


def normalize_source_geography(
    source: str | Path | dict[str, Any],
    *,
    provider: str,
    geography_type: str,
    id_field: str,
    vintage: str | int | None = None,
    crs: str = "EPSG:4326",
    source_name: str | None = None,
    source_url: str | None = None,
    activity_fields: tuple[str, ...] = (),
    metadata_fields: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Normalize a GeoJSON FeatureCollection into the four source artifacts.

    ``id_field`` and the activity/metadata fields are properties in the input
    features.  IDs are retained as strings, must be non-empty and unique, and
    are never inferred from feature order.  The returned mapping has keys named
    after the compatible artifact filenames (without ``.json``).
    """
    if not provider.strip() or not geography_type.strip() or not id_field.strip():
        raise ValueError("provider, geography_type, and id_field must be non-empty.")
    collection = _load_collection(source)
    features = collection.get("features")
    if not isinstance(features, list):
        raise ValueError("source must be a GeoJSON FeatureCollection with a features list.")

    normalized: list[dict[str, Any]] = []
    ids: set[str] = set()
    facts: list[dict[str, Any]] = []
    crosswalk: list[dict[str, Any]] = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError(f"feature {index} must be a GeoJSON Feature.")
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise ValueError(f"feature {index} must have an object-valued properties field.")
        source_id = properties.get(id_field, feature.get("id"))
        if source_id is None or not str(source_id).strip():
            raise ValueError(f"feature {index} is missing stable source ID field {id_field!r}.")
        source_id = str(source_id).strip()
        if source_id in ids:
            raise ValueError(f"duplicate stable source ID {source_id!r}.")
        ids.add(source_id)
        geometry = feature.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") not in _AREA_TYPES:
            raise ValueError(f"feature {index} must contain Polygon or MultiPolygon geometry.")
        if not geometry.get("coordinates"):
            raise ValueError(f"feature {index} has empty polygon coordinates.")
        source_geography_id = f"{provider}:{geography_type}:{source_id}"
        # Atomic source units are the default model zones.  A later reviewed
        # crosswalk may aggregate them, but it must not invent a new source
        # identity or discard zero-activity units.
        base = {
            "source_id": source_id,
            "source_geography_id": source_geography_id,
            "zone_id": source_id,
            "model_zone_id": source_id,
            "provider": provider,
            "geography_type": geography_type,
        }
        if vintage is not None:
            base["vintage"] = str(vintage)
        normalized.append({"type": "Feature", "properties": base, "geometry": geometry})
        facts.append({
            "source_id": source_id,
            "source_geography_id": source_geography_id,
            "model_zone_id": source_id,
            "zone_id": source_id,
            "indicators": {field: properties.get(field) for field in activity_fields},
            **{field: properties.get(field) for field in activity_fields},
        })
        crosswalk.append({
            "model_zone_id": source_id,
            "source_geography_id": source_geography_id,
            "source_geography_type": geography_type,
            "source_geography_vintage": str(vintage or ""),
            "source_crs": crs,
            "method": "atomic_source_unit",
            "weight": 1.0,
            "source_weight": 1.0,
            "coverage_status": "covered",
            "coverage_evidence": {"source_id": source_id},
        })

    source_meta = {"provider": provider, "geography_type": geography_type, "crs": crs}
    if vintage is not None:
        source_meta["vintage"] = str(vintage)
    if source_name is not None:
        source_meta["name"] = source_name
    if source_url is not None:
        source_meta["url"] = source_url
    for field in metadata_fields:
        source_meta[field] = collection.get(field)
    source_geography = {
        "type": "FeatureCollection",
        "features": normalized,
        "crs": {"type": "name", "properties": {"name": crs}},
    }
    geometry_text = json.dumps(source_geography, sort_keys=True, separators=(",", ":"))
    geometry_digest = hashlib.sha256(geometry_text.encode("utf-8")).hexdigest()
    source_version = str(vintage or "unspecified")
    manifest_entry = {
        "source_id": f"{provider}:{geography_type}",
        "source_version": source_version,
        "relative_path": "source_geography.geojson",
        "sha256": geometry_digest,
        "byte_length": len(geometry_text.encode("utf-8")),
        "reference_date": source_version,
        "horizontal_crs": crs,
        "units": "geography",
        "vertical_reference": "not_applicable",
        "config_digest": "",
        "mapping_digest": "",
    }
    manifest = {
        "schema_version": "1.0",
        "source": source_meta,
        "feature_count": len(normalized),
        "source_ids": sorted(ids),
        "geometry_sha256": geometry_digest,
        "entries": [manifest_entry],
        "digest": hashlib.sha256(json.dumps([manifest_entry], sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "complete": True,
    }
    return {
        "source_snapshot_manifest": manifest,
        "activity_facts": facts,
        "source_geography": source_geography,
        "geography_crosswalk": {"rows": crosswalk, "model_zone_ids": sorted(ids)},
    }


def write_source_geography_artifacts(artifacts: dict[str, Any], output_dir: str | Path) -> dict[str, Path]:
    """Write normalized artifact structures using their canonical filenames."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for key, suffix in (("source_snapshot_manifest", ".json"), ("activity_facts", ".json"), ("source_geography", ".geojson"), ("geography_crosswalk", ".json")):
        path = output / f"{key}{suffix}"
        path.write_text(json.dumps(artifacts[key], indent=2, ensure_ascii=False), encoding="utf-8")
        paths[key] = path
    return paths


def merge_activity_facts(
    artifacts: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    source_id_field: str = "source_id",
    indicator_fields: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Join tabular activity facts to normalized source units.

    Rows are aggregated by stable source ID, including explicit zero values,
    and every geometry source unit must receive a fact row. No model zoning or
    synthetic activity is inferred here.
    """
    if not isinstance(artifacts, dict) or not isinstance(rows, list):
        raise TypeError("artifacts must be a mapping and rows must be a list")
    source_ids = set(artifacts.get("source_snapshot_manifest", {}).get("source_ids", []))
    if not source_ids:
        raise ValueError("artifacts have no source IDs")
    fields = tuple(indicator_fields)
    totals: dict[str, dict[str, float]] = {source_id: {field: 0.0 for field in fields} for source_id in source_ids}
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"activity row {index} must be an object")
        source_id = str(row.get(source_id_field, "")).strip()
        if source_id not in source_ids:
            raise ValueError(f"activity row {index} references unknown source ID: {source_id}")
        seen.add(source_id)
        for field in fields:
            try:
                value = float(row.get(field, 0.0) or 0.0)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"activity row {index} field {field!r} must be numeric") from exc
            if value < 0:
                raise ValueError(f"activity row {index} field {field!r} cannot be negative")
            totals[source_id][field] += value
    missing = sorted(source_ids - seen)
    if missing:
        raise ValueError("activity facts are missing source IDs: " + ", ".join(missing))
    source = artifacts["source_snapshot_manifest"]["source"]
    output = copy.deepcopy(artifacts)
    output["activity_facts"] = [
        {
            "source_id": source_id,
            "source_geography_id": f"{source['provider']}:{source['geography_type']}:{source_id}",
            "model_zone_id": source_id,
            "zone_id": source_id,
            "indicators": dict(totals[source_id]),
            **totals[source_id],
        }
        for source_id in sorted(source_ids)
    ]
    return output


def _load_collection(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(source, (str, Path)):
        return json.loads(Path(source).read_text(encoding="utf-8"))
    if isinstance(source, dict):
        return source
    raise TypeError("source must be a GeoJSON path or mapping.")
