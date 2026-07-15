"""Create, validate, and optionally import a tiny Aimsun GeoPackage spike."""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import sys
from pathlib import Path
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
DEFAULT_MAPPING = SCRIPT_DIR / "mapping.sample.json"

from aperta.aimsun_gpkg_import import load_json_mapping, validate_gpkg  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create/validate a 2-node/1-link GeoPackage and optionally run an Aimsun adapter."
    )
    parser.add_argument(
        "--mapping",
        type=Path,
        default=DEFAULT_MAPPING,
        help="Path to the JSON mapping file.",
    )
    parser.add_argument(
        "--gpkg",
        type=Path,
        default=None,
        help="Override the GeoPackage path from the mapping.",
    )
    parser.add_argument(
        "--create",
        action="store_true",
        help="Create or replace the tiny GeoPackage.",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Validate the GeoPackage schema and link references.",
    )
    parser.add_argument(
        "--run-aimsun",
        action="store_true",
        help="Import and run the configured Aimsun adapter.",
    )
    parser.add_argument(
        "--adapter",
        default=None,
        help="Override lazy adapter callable in 'module:function' form.",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=None,
        help="Optional Aimsun model path. If omitted, the adapter may use the current Aimsun session.",
    )
    return parser.parse_args()


def load_mapping(path: Path) -> dict[str, Any]:
    return load_json_mapping(path)


def resolve_gpkg_path(mapping: dict[str, Any], mapping_path: Path, override: Path | None) -> Path:
    if override is not None:
        return override.resolve()

    raw_path = Path(mapping["gpkg_path"])
    if raw_path.is_absolute():
        return raw_path
    return (mapping_path.resolve().parent / raw_path).resolve()


def require_geopandas() -> Any:
    try:
        import geopandas as gpd
    except ImportError as exc:
        raise SystemExit(
            "geopandas is required to create/validate the sample GeoPackage. "
            "Install the project example dependencies or install geopandas directly."
        ) from exc
    return gpd


def require_shapely() -> tuple[Any, Any]:
    try:
        from shapely.geometry import LineString, Point
    except ImportError as exc:
        raise SystemExit(
            "shapely is required to create the sample GeoPackage. "
            "Install the project example dependencies or install shapely directly."
        ) from exc
    return Point, LineString


def create_tiny_geopackage(mapping: dict[str, Any], gpkg_path: Path) -> None:
    gpd = require_geopandas()
    Point, LineString = require_shapely()

    fields = mapping["fields"]
    layers = mapping["layers"]
    crs = mapping.get("crs", "EPSG:4326")

    node_id = fields["nodes"]["id"]
    node_name = fields["nodes"]["name"]
    link_id = fields["links"]["id"]
    from_node = fields["links"]["from_node"]
    to_node = fields["links"]["to_node"]
    link_name = fields["links"]["name"]
    road_type = fields["links"]["road_type"]
    lanes = fields["links"]["lanes"]
    speed = fields["links"]["speed"]
    capacity = fields["links"]["capacity"]
    direction = fields["links"]["direction"]
    dual_direction = mapping["direction_values"]["dual"]

    gpkg_path.parent.mkdir(parents=True, exist_ok=True)
    if gpkg_path.exists():
        gpkg_path.unlink()

    nodes = gpd.GeoDataFrame(
        [
            {node_id: 1, node_name: "A", "geometry": Point(0.0, 0.0)},
            {node_id: 2, node_name: "B", "geometry": Point(0.001, 0.0)},
        ],
        crs=crs,
    )
    links = gpd.GeoDataFrame(
        [
            {
                link_id: 100,
                from_node: 1,
                to_node: 2,
                link_name: "A-B",
                road_type: "residential",
                lanes: 1,
                speed: 30.0,
                capacity: 900.0,
                direction: dual_direction,
                "geometry": LineString([(0.0, 0.0), (0.001, 0.0)]),
            }
        ],
        crs=crs,
    )

    nodes.to_file(gpkg_path, layer=layers["nodes"], driver="GPKG")
    links.to_file(gpkg_path, layer=layers["links"], driver="GPKG")
    print(f"Created {gpkg_path}")


def validate_tiny_geopackage(mapping: dict[str, Any], gpkg_path: Path) -> None:
    report = validate_gpkg(gpkg_path, mapping=mapping)
    if not report.is_valid:
        raise SystemExit("GeoPackage validation failed:\n- " + "\n- ".join(report.errors))
    print(f"Validated {gpkg_path}")


def adapter_callable_from_string(value: str) -> Callable[..., Any]:
    if ":" not in value:
        raise SystemExit("Adapter must be in 'module:function' form")
    module_name, function_name = value.split(":", 1)
    module = importlib.import_module(module_name)
    adapter = getattr(module, function_name)
    if not callable(adapter):
        raise SystemExit(f"Adapter is not callable: {value}")
    return adapter


def is_inside_aimsun() -> bool:
    return any(name in sys.modules for name in ("AAPI", "PyANGBasic", "PyANGKernel"))


def call_adapter(adapter: Callable[..., Any], kwargs: dict[str, Any]) -> Any:
    signature = inspect.signature(adapter)
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()):
        return adapter(**kwargs)

    accepted = {
        name
        for name, param in signature.parameters.items()
        if param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return adapter(**{name: value for name, value in kwargs.items() if name in accepted})


def run_aimsun_adapter(
    mapping: dict[str, Any],
    gpkg_path: Path,
    model_path: Path | None,
    adapter_ref: str | None,
) -> None:
    aimsun_config = mapping.get("aimsun", {})
    adapter_value = adapter_ref or aimsun_config.get("adapter", {}).get("callable")
    if not adapter_value:
        raise SystemExit(
            "No Aimsun adapter configured. Set aimsun.adapter.callable in the mapping "
            "or pass --adapter module:function."
        )

    adapter = adapter_callable_from_string(adapter_value)
    configured_model = aimsun_config.get("model_path")
    effective_model = str(model_path or configured_model) if (model_path or configured_model) else None
    result = call_adapter(
        adapter,
        {
            "mapping": mapping,
            "gpkg_path": gpkg_path,
            "model_path": effective_model,
            "importer_type": aimsun_config.get("importer_type"),
            "inside_aimsun": is_inside_aimsun(),
        },
    )
    print(f"Ran Aimsun adapter {adapter_value}; result={result!r}")


def main() -> None:
    args = parse_args()
    mapping_path = args.mapping.resolve()
    mapping = load_mapping(mapping_path)
    gpkg_path = resolve_gpkg_path(mapping, mapping_path, args.gpkg)

    if not any((args.create, args.validate, args.run_aimsun)):
        args.create = True
        args.validate = True

    if args.create:
        create_tiny_geopackage(mapping, gpkg_path)
    if args.validate:
        validate_tiny_geopackage(mapping, gpkg_path)
    if args.run_aimsun:
        run_aimsun_adapter(mapping, gpkg_path, args.model, args.adapter)


if __name__ == "__main__":
    main()
