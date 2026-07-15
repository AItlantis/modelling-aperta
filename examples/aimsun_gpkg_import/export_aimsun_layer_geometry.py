"""Export geometry for one GKLayer from an Aimsun ``.ang`` model.

Run with Aimsun's console Python environment, for example:

    "F:\\Program Files\\Aimsun\\Aimsun Next 26.0.1\\aconsole.exe" -v -log \
      -script examples\\aimsun_gpkg_import\\export_aimsun_layer_geometry.py \
      C:\\tmp\\riyadh_city_e2e\\extract_hq_riyadh.ang 883128 \
      C:\\tmp\\riyadh_city_e2e\\extract_hq_riyadh_layer883128

The script writes ``<out_prefix>.sections.geojson``, ``<out_prefix>.nodes.geojson``,
``<out_prefix>.objects.geojson``, and ``<out_prefix>.summary.json``.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(
            "usage: export_aimsun_layer_geometry.py MODEL.ang LAYER_ID OUT_PREFIX",
            file=sys.stderr,
        )
        return 2

    model_path = Path(argv[1])
    layer_id = int(argv[2])
    out_prefix = Path(argv[3])
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "model": str(model_path),
        "layer_id": layer_id,
        "out_prefix": str(out_prefix),
    }

    try:
        import PyANGConsole  # type: ignore

        console = PyANGConsole.ANGConsole()
        opened = bool(console.open(str(model_path)))
        report["opened"] = opened
        if not opened:
            raise RuntimeError(f"Could not open model: {model_path}")

        model = console.getModel()
        layer = _find_layer(model, layer_id)
        if layer is None:
            raise RuntimeError(f"GKLayer id {layer_id} not found")
        report["layer_name"] = _safe_name(layer)

        sections, nodes, objects, skipped = _export_layer_objects(model, layer)
        _write_feature_collection(out_prefix.with_suffix(".sections.geojson"), sections)
        _write_feature_collection(out_prefix.with_suffix(".nodes.geojson"), nodes)
        _write_feature_collection(out_prefix.with_suffix(".objects.geojson"), objects)

        report.update(
            {
                "sections_exported": len(sections),
                "nodes_exported": len(nodes),
                "objects_exported": len(objects),
                "skipped": skipped,
                "ok": True,
            }
        )
        try:
            console.close()
        except Exception as exc:  # pylint: disable=broad-except
            report["close_error"] = repr(exc)
    except Exception as exc:  # pylint: disable=broad-except
        report["ok"] = False
        report["exception"] = repr(exc)
        report["traceback"] = traceback.format_exc()

    out_prefix.with_suffix(".summary.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    return 0 if report.get("ok") else 1


def _find_layer(model: Any, layer_id: int) -> Any | None:
    catalog = model.getCatalog()
    layer_type = model.getType("GKLayer")
    layers = catalog.getObjectsByType(layer_type)
    iterable = layers.values() if hasattr(layers, "values") else layers
    for layer in iterable or []:
        try:
            if int(layer.getId()) == layer_id:
                return layer
        except Exception:  # pylint: disable=broad-except
            continue
    return None


def _export_layer_objects(model: Any, layer: Any) -> tuple[list[dict], list[dict], list[dict], dict]:
    section_type = model.getType("GKSection")
    node_type = model.getType("GKNode")
    sections: list[dict] = []
    nodes: list[dict] = []
    objects: list[dict] = []
    skipped = {"no_geometry": 0, "errors": 0}

    for obj in list(layer.getObjects() if hasattr(layer, "getObjects") else []):
        try:
            if _is_a(obj, section_type):
                feature = _section_feature(obj)
                if feature is None:
                    skipped["no_geometry"] += 1
                else:
                    sections.append(feature)
            elif _is_a(obj, node_type):
                feature = _node_feature(obj)
                if feature is None:
                    skipped["no_geometry"] += 1
                else:
                    nodes.append(feature)
            else:
                feature = _generic_feature(obj)
                if feature is None:
                    skipped["no_geometry"] += 1
                else:
                    objects.append(feature)
        except Exception:  # pylint: disable=broad-except
            skipped["errors"] += 1
    return sections, nodes, objects, skipped


def _section_feature(section: Any) -> dict | None:
    coords = _points_to_coords(section.calculatePolyline() if hasattr(section, "calculatePolyline") else [])
    if len(coords) < 2:
        return None
    origin = _safe_call(section, "getOrigin")
    destination = _safe_call(section, "getDestination")
    road_type = _safe_call(section, "getRoadType")
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": {
            "object_type": "GKSection",
            "section_id": _safe_id(section),
            "external_id": _safe_call(section, "getExternalId"),
            "name": _safe_name(section),
            "origin_node_id": _safe_id(origin),
            "destination_node_id": _safe_id(destination),
            "road_type": _safe_name(road_type) if road_type is not None else None,
            "num_lanes": _safe_int(_safe_call(section, "getNbFullLanes")),
            "speed": _safe_float(_safe_call(section, "getSpeed")),
            "capacity": _safe_float(_safe_call(section, "getCapacity")),
            "length2d": _safe_float(_safe_call(section, "length2D")),
        },
    }


def _node_feature(node: Any) -> dict | None:
    polygon = _points_to_coords(_safe_call(node, "getPolygon") or [])
    geometry: dict[str, Any] | None = None
    if len(polygon) >= 3:
        if polygon[0] != polygon[-1]:
            polygon.append(polygon[0])
        geometry = {"type": "Polygon", "coordinates": [polygon]}
    else:
        point = _object_point(node)
        if point is not None:
            geometry = {"type": "Point", "coordinates": point}
    if geometry is None:
        return None
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "object_type": "GKNode",
            "node_id": _safe_id(node),
            "external_id": _safe_call(node, "getExternalId"),
            "name": _safe_name(node),
        },
    }


def _generic_feature(obj: Any) -> dict | None:
    coords = _points_to_coords(_safe_call(obj, "getPoints") or [])
    if len(coords) >= 2:
        geometry = {"type": "LineString", "coordinates": coords}
    else:
        point = _object_point(obj)
        if point is None:
            return None
        geometry = {"type": "Point", "coordinates": point}
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "object_type": _safe_type_name(obj),
            "object_id": _safe_id(obj),
            "external_id": _safe_call(obj, "getExternalId"),
            "name": _safe_name(obj),
        },
    }


def _points_to_coords(points: Any) -> list[list[float]]:
    coords: list[list[float]] = []
    for point in points or []:
        if not hasattr(point, "x") or not hasattr(point, "y"):
            continue
        coords.append(
            [
                float(point.x),
                float(point.y),
                float(point.z) if hasattr(point, "z") else 0.0,
            ]
        )
    return coords


def _object_point(obj: Any) -> list[float] | None:
    for x_name, y_name in (("getX", "getY"), ("getPositionX", "getPositionY")):
        x = _safe_call(obj, x_name)
        y = _safe_call(obj, y_name)
        if x is not None and y is not None:
            return [float(x), float(y), 0.0]
    return None


def _write_feature_collection(path: Path, features: list[dict]) -> None:
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
        encoding="utf-8",
    )


def _is_a(obj: Any, type_obj: Any) -> bool:
    try:
        return bool(obj.isA(type_obj))
    except Exception:  # pylint: disable=broad-except
        return False


def _safe_call(obj: Any, method_name: str) -> Any:
    if obj is None or not hasattr(obj, method_name):
        return None
    try:
        return getattr(obj, method_name)()
    except Exception:  # pylint: disable=broad-except
        return None


def _safe_id(obj: Any) -> int | None:
    value = _safe_call(obj, "getId")
    return _safe_int(value)


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_name(obj: Any) -> str | None:
    value = _safe_call(obj, "getName")
    return None if value is None else str(value)


def _safe_type_name(obj: Any) -> str:
    type_obj = _safe_call(obj, "getType")
    name = _safe_name(type_obj)
    return name or type(obj).__name__


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
