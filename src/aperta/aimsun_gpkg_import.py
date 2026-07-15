"""Prepare GeoPackage layers for Aimsun GIS import.

This module is intentionally self-contained: mapping files can be loaded and
GeoPackages can be validated in a normal Python environment, while Aimsun
objects are imported only inside the helpers that build and run an import.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import geopandas as gpd
import pandas as pd

from aperta.errors import DataError, ProcessingError


JSON = Mapping[str, Any]


@dataclass(frozen=True)
class FieldMapping:
    """Column-to-Aimsun-attribute mapping for one layer."""

    source: str
    target: str
    required: bool = True

    @classmethod
    def from_dict(cls, data: JSON) -> FieldMapping:
        return cls(
            source=_required_str(data, "source"),
            target=_required_str(data, "target"),
            required=bool(data.get("required", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source, "target": self.target, "required": self.required}


@dataclass(frozen=True)
class LayerMapping:
    """Import preparation settings for one GeoPackage layer."""

    layer: str
    aimsun_object_type: str | None = None
    importer_type: str | None = None
    external_id_column: str | None = None
    name_column: str | None = None
    geometry_types: tuple[str, ...] = ()
    required_columns: tuple[str, ...] = ()
    field_mappings: tuple[FieldMapping, ...] = ()
    copy_gis_attributes: bool = True
    use_for_decoration: bool = False
    units: str | int | None = "metric"
    codec: str | None = "UTF-8"

    @classmethod
    def from_dict(cls, data: JSON) -> LayerMapping:
        fields = tuple(FieldMapping.from_dict(item) for item in data.get("field_mappings", ()))
        required_columns = tuple(str(value) for value in data.get("required_columns", ()))
        geometry_types = tuple(str(value) for value in data.get("geometry_types", ()))
        return cls(
            layer=_required_str(data, "layer"),
            aimsun_object_type=_optional_str(data, "aimsun_object_type"),
            importer_type=_optional_str(data, "importer_type"),
            external_id_column=_optional_str(data, "external_id_column"),
            name_column=_optional_str(data, "name_column"),
            geometry_types=geometry_types,
            required_columns=required_columns,
            field_mappings=fields,
            copy_gis_attributes=bool(data.get("copy_gis_attributes", True)),
            use_for_decoration=bool(data.get("use_for_decoration", False)),
            units=data.get("units", "metric"),
            codec=_optional_str(data, "codec", default="UTF-8"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "aimsun_object_type": self.aimsun_object_type,
            "importer_type": self.importer_type,
            "external_id_column": self.external_id_column,
            "name_column": self.name_column,
            "geometry_types": list(self.geometry_types),
            "required_columns": list(self.required_columns),
            "field_mappings": [field_mapping.to_dict() for field_mapping in self.field_mappings],
            "copy_gis_attributes": self.copy_gis_attributes,
            "use_for_decoration": self.use_for_decoration,
            "units": self.units,
            "codec": self.codec,
        }

    @property
    def all_required_columns(self) -> tuple[str, ...]:
        columns = list(self.required_columns)
        for column in (self.external_id_column, self.name_column):
            if column is not None:
                columns.append(column)
        columns.extend(mapping.source for mapping in self.field_mappings if mapping.required)
        return tuple(dict.fromkeys(columns))


@dataclass(frozen=True)
class GpkgImportMapping:
    """Full JSON mapping for a v1 Aimsun GeoPackage import preparation run."""

    gpkg_path: Path
    layers: tuple[LayerMapping, ...]
    version: int = 1

    @classmethod
    def from_dict(cls, data: JSON, *, base_dir: str | Path | None = None) -> GpkgImportMapping:
        version = int(data.get("version", 1))
        if version != 1:
            raise ValueError(f"Unsupported Aimsun GPKG import mapping version: {version!r}.")

        gpkg_path = Path(_required_str(data, "gpkg_path"))
        if base_dir is not None and not gpkg_path.is_absolute():
            gpkg_path = Path(base_dir) / gpkg_path
        layers = tuple(LayerMapping.from_dict(item) for item in data.get("layers", ()))
        if not layers:
            raise ValueError("Aimsun GPKG import mapping must define at least one layer.")
        return cls(gpkg_path=gpkg_path, layers=layers, version=version)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "gpkg_path": str(self.gpkg_path),
            "layers": [layer.to_dict() for layer in self.layers],
        }


@dataclass(frozen=True)
class LayerValidation:
    """Validation summary for one requested GeoPackage layer."""

    layer: str
    row_count: int
    geometry_types: tuple[str, ...]
    crs: str | None
    columns: tuple[str, ...]


@dataclass(frozen=True)
class GpkgValidation:
    """Validation summary for an import-ready GeoPackage."""

    gpkg_path: Path
    layers: tuple[LayerValidation, ...]


@dataclass(frozen=True)
class ValidationReport:
    """Non-raising validation report used by lightweight examples/tests."""

    is_valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    layer_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class AimsunImportConfig:
    """Plain import configuration passed to the Aimsun builder/runner helpers."""

    gpkg_path: Path
    layer: LayerMapping
    xml_config_path: Path | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AimsunImportResult:
    """Result returned by :func:`run_import`."""

    importer: Any
    ok: bool
    error_message: str | None = None


def load_mapping_json(path: str | Path) -> GpkgImportMapping:
    """Load a v1 mapping JSON file into dataclasses.

    Relative ``gpkg_path`` values are resolved against the mapping file's
    directory.
    """

    mapping_path = Path(path)
    with mapping_path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, Mapping):
        raise ValueError("Aimsun GPKG import mapping JSON must contain an object.")
    return GpkgImportMapping.from_dict(data, base_dir=mapping_path.parent)


def default_json_mapping() -> dict[str, Any]:
    """Return the v1 nodes/links GeoPackage mapping as a plain JSON object."""

    return {
        "version": 1,
        "layers": {"nodes": "nodes", "links": "links"},
        "fields": {
            "nodes": {"id": "node_id", "name": "name"},
            "links": {
                "id": "link_id",
                "name": "name",
                "from_node": "from_node",
                "to_node": "to_node",
                "road_type": "road_type",
                "lanes": "lanes",
                "speed": "speed_kmh",
                "capacity": "capacity",
                "direction": "direction",
            },
        },
        "direction_values": {"single": "1", "single_inverse": "-1", "dual": "2"},
        "defaults": {
            "lane_width": 3.5,
            "capacity_per_lane": False,
            "avoid_section_overlap": True,
            "make_node_space": True,
        },
        # UTF-8 so Arabic (and other non-Latin) names import intact. A "System"
        # codec decodes the UTF-8 GeoPackage bytes with the Windows code page and
        # mangles them (see docs/FEEDBACK.md I4).
        "codec": "UTF-8",
        "aimsun": {"importer_type": None},
    }


def load_json_mapping(path: str | Path) -> dict[str, Any]:
    """Load a simple v1 mapping JSON and merge it over :func:`default_json_mapping`."""

    with Path(path).open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, Mapping):
        raise ValueError("Aimsun GPKG import mapping JSON must contain an object.")
    return _deep_merge(default_json_mapping(), data)


def validate_gpkg(
    gpkg_or_mapping: str | Path | GpkgImportMapping,
    *,
    mapping: Mapping[str, Any] | None = None,
) -> GpkgValidation | ValidationReport:
    """Validate an import-ready GeoPackage.

    Passing a :class:`GpkgImportMapping` keeps the strict, exception-raising
    dataclass API. Passing a path returns a non-raising report against the
    plain default/JSON mapping contract used by examples.
    """

    if isinstance(gpkg_or_mapping, GpkgImportMapping):
        return _validate_gpkg_mapping(gpkg_or_mapping)
    return _validate_simple_gpkg(Path(gpkg_or_mapping), mapping or default_json_mapping())


def _validate_gpkg_mapping(mapping: GpkgImportMapping) -> GpkgValidation:
    """Validate that a GeoPackage has the layers and columns needed for import.

    The checks stay deliberately minimal and import-preparation oriented:
    readable file, requested layers present, non-empty geometries, valid
    geometries, allowed geometry families, and required attribute columns.
    """

    gpkg_path = mapping.gpkg_path
    if not gpkg_path.exists():
        raise DataError(f"GeoPackage does not exist: {gpkg_path}")
    if gpkg_path.suffix.lower() != ".gpkg":
        raise DataError(f"Expected a .gpkg file, got: {gpkg_path}")

    available_layers = _list_gpkg_layers(gpkg_path)
    missing_layers = [layer.layer for layer in mapping.layers if layer.layer not in available_layers]
    if missing_layers:
        raise DataError(
            "GeoPackage is missing required layer(s): "
            + ", ".join(missing_layers)
            + f". Available layers: {', '.join(available_layers)}"
        )

    reports: list[LayerValidation] = []
    for layer_mapping in mapping.layers:
        gdf = gpd.read_file(gpkg_path, layer=layer_mapping.layer)
        _validate_layer_frame(gdf, layer_mapping)
        reports.append(
            LayerValidation(
                layer=layer_mapping.layer,
                row_count=len(gdf),
                geometry_types=tuple(sorted(str(value) for value in gdf.geom_type.dropna().unique())),
                crs=str(gdf.crs) if gdf.crs is not None else None,
                columns=tuple(str(column) for column in gdf.columns),
            )
        )
    return GpkgValidation(gpkg_path=gpkg_path, layers=tuple(reports))


def build_import_configs(
    mapping: GpkgImportMapping,
    *,
    xml_config_dir: str | Path | None = None,
) -> tuple[AimsunImportConfig, ...]:
    """Build plain per-layer configs for later Aimsun import execution."""

    xml_dir = Path(xml_config_dir) if xml_config_dir is not None else None
    configs: list[AimsunImportConfig] = []
    for layer in mapping.layers:
        xml_path = None
        if xml_dir is not None:
            xml_path = xml_dir / f"{mapping.gpkg_path.stem}_{layer.layer}_aimsun.xml"
        configs.append(
            AimsunImportConfig(
                gpkg_path=mapping.gpkg_path,
                layer=layer,
                xml_config_path=xml_path,
                metadata={"mapping_version": mapping.version},
            )
        )
    return tuple(configs)


def write_xml_config(config: AimsunImportConfig) -> Path:
    """Write the small Aimsun GIS importer XML file for one layer.

    Aimsun importer type is written only when ``LayerMapping.importer_type`` is
    explicit. There is no default because choosing the wrong importer changes
    model semantics.
    """

    if config.xml_config_path is None:
        raise ValueError("AimsunImportConfig.xml_config_path is required to write XML.")

    layer = config.layer
    config.xml_config_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["<GIS_IMPORTER>"]
    _append_xml_value(lines, "SourceLayer", layer.layer)
    if layer.importer_type is not None:
        _append_xml_value(lines, "importer", layer.importer_type)
    if layer.units is not None:
        _append_xml_value(lines, "Units", layer.units)
    if layer.codec is not None:
        _append_xml_value(lines, "Codec", layer.codec)
    if layer.external_id_column is not None:
        _append_xml_value(lines, "ColumnEID", layer.external_id_column)
    if layer.name_column is not None:
        _append_xml_value(lines, "ColumnName", layer.name_column)
    for field_mapping in layer.field_mappings:
        lines.append(
            "    <Attribute source="
            f"{_xml_attr(field_mapping.source)} target={_xml_attr(field_mapping.target)} />"
        )
    lines.append("</GIS_IMPORTER>")
    config.xml_config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config.xml_config_path


def build_aimsun_basic_importer_configuration(config: AimsunImportConfig) -> Any:
    """Create an Aimsun basic importer configuration object.

    Imports are lazy so normal Python users can import this module without an
    Aimsun runtime. ``setImporterType`` is called only when the JSON mapping
    explicitly provides ``importer_type``.
    """

    importer_module = _load_gshape_importer_module()
    config_class = _first_existing_attr(
        importer_module,
        ("GShapeBasicImporterConfiguration", "BasicImporterConfiguration"),
    )
    aimsun_config = config_class()
    _call_if_present(aimsun_config, "setBaseShapeFilePath", str(config.gpkg_path))
    _call_if_present(aimsun_config, "setUseForDecoration", config.layer.use_for_decoration)
    _call_if_present(aimsun_config, "setCopyGISAttributesToObjects", config.layer.copy_gis_attributes)
    if config.layer.units is not None:
        units_value = _resolve_aimsun_units(config.layer.units)
        _call_if_present(aimsun_config, "setUnits", units_value)
    if config.layer.importer_type is not None:
        importer_type = _resolve_importer_type(aimsun_config, config.layer.importer_type)
        _call_if_present(aimsun_config, "setImporterType", importer_type)
    return aimsun_config


def build_import_config(
    gpkg_path: str | Path,
    *,
    mapping: Mapping[str, Any] | None = None,
    importer: Any | None = None,
    target_crs: str | None = None,
    overwrite: bool = False,
) -> Any:
    """Build an import config through an injected importer or the dataclass path.

    This helper is intentionally simple for tests and host applications. If an
    injected ``importer`` exposes ``create_config``, that method receives the
    normalized keyword arguments. Otherwise an :class:`AimsunImportConfig` is
    returned for the first links layer.
    """

    gpkg = Path(gpkg_path)
    plain_mapping = mapping or default_json_mapping()
    if importer is not None and hasattr(importer, "create_config"):
        return importer.create_config(
            gpkg_path=gpkg,
            mapping=plain_mapping,
            target_crs=target_crs,
            overwrite=overwrite,
        )

    dataclass_mapping = _simple_mapping_to_dataclass(gpkg, plain_mapping)
    return build_import_configs(dataclass_mapping)[0]


def run_import(
    model: Any,
    config: AimsunImportConfig | str | Path,
    *,
    mapping: Mapping[str, Any] | None = None,
    save_model: bool = False,
    target_crs: str | None = None,
    overwrite: bool = False,
    write_xml: bool = True,
    importer: Any | None = None,
    aimsun_config: Any | None = None,
) -> AimsunImportResult | Any:
    """Run one GeoPackage import through Aimsun's ``ImporterInterface``.

    ``model`` is the active Aimsun model object. ``importer`` and
    ``aimsun_config`` are injectable for tests or host applications; otherwise
    they are created lazily from the Aimsun runtime.
    """

    if not isinstance(config, AimsunImportConfig):
        gpkg_path = Path(config)
        report = validate_gpkg(gpkg_path, mapping=mapping)
        if isinstance(report, ValidationReport) and not report.is_valid:
            raise ValueError("GeoPackage validation failed: " + "; ".join(report.errors))
        built_config = build_import_config(
            gpkg_path,
            mapping=mapping,
            importer=importer,
            target_crs=target_crs,
            overwrite=overwrite,
        )
        if importer is not None and hasattr(importer, "run"):
            result = importer.run(model, built_config)
            if save_model and hasattr(model, "save"):
                model.save()
            return result
        config = built_config

    xml_path = config.xml_config_path
    if write_xml and xml_path is not None:
        xml_path = write_xml_config(config)

    importer_obj = importer if importer is not None else _new_importer_interface()
    aimsun_config_obj = (
        aimsun_config
        if aimsun_config is not None
        else build_aimsun_basic_importer_configuration(config)
    )

    _require_call(importer_obj, "setImporterConfiguration", aimsun_config_obj)
    _require_call(importer_obj, "setGkModel", model)
    if xml_path is not None:
        _require_call(importer_obj, "setImporterConfigurationFromXMLFile", str(xml_path))
    _require_call(importer_obj, "doImport")

    has_error = bool(importer_obj.error()) if hasattr(importer_obj, "error") else False
    message = importer_obj.getErrorMessage() if has_error and hasattr(importer_obj, "getErrorMessage") else None
    result = AimsunImportResult(importer=importer_obj, ok=not has_error, error_message=message)
    if save_model and hasattr(model, "save"):
        model.save()
    return result


def run_imports(
    model: Any,
    configs: Sequence[AimsunImportConfig],
    *,
    write_xml: bool = True,
) -> tuple[AimsunImportResult, ...]:
    """Run several per-layer imports and stop at the first Aimsun error."""

    results: list[AimsunImportResult] = []
    for config in configs:
        result = run_import(model, config, write_xml=write_xml)
        results.append(result)
        if not result.ok:
            raise ProcessingError(result.error_message or "Aimsun GeoPackage import failed.")
    return tuple(results)


def _validate_simple_gpkg(path: Path, mapping: Mapping[str, Any]) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []
    layer_counts: dict[str, int] = {}

    if not path.exists():
        return ValidationReport(False, (f"GeoPackage does not exist: {path}",), (), {})

    layers = mapping.get("layers", {})
    fields = mapping.get("fields", {})
    directions = {str(value) for value in mapping.get("direction_values", {}).values()}
    nodes_layer = str(layers.get("nodes", "nodes"))
    links_layer = str(layers.get("links", "links"))
    node_fields = fields.get("nodes", {})
    link_fields = fields.get("links", {})

    try:
        nodes = gpd.read_file(path, layer=nodes_layer)
        links = gpd.read_file(path, layer=links_layer)
    except Exception as exc:  # pragma: no cover - driver-specific detail
        return ValidationReport(False, (f"Could not read GeoPackage layer(s): {exc}",), (), {})

    layer_counts[nodes_layer] = len(nodes)
    layer_counts[links_layer] = len(links)
    _check_required_columns(errors, nodes, nodes_layer, [node_fields.get("id")])
    _check_required_columns(
        errors,
        links,
        links_layer,
        [
            link_fields.get("id"),
            link_fields.get("from_node"),
            link_fields.get("to_node"),
            link_fields.get("direction"),
        ],
    )
    if errors:
        return ValidationReport(False, tuple(errors), tuple(warnings), layer_counts)

    node_id = str(node_fields["id"])
    link_id = str(link_fields["id"])
    from_node = str(link_fields["from_node"])
    to_node = str(link_fields["to_node"])
    direction = str(link_fields["direction"])

    _check_ids(errors, nodes, nodes_layer, node_id)
    _check_ids(errors, links, links_layer, link_id)
    if not all(nodes.geometry.geom_type.isin(["Point", "MultiPoint"])):
        errors.append(f"Layer {nodes_layer!r} geometry must be Point/MultiPoint.")
    if not all(links.geometry.geom_type.isin(["LineString", "MultiLineString"])):
        errors.append(f"Layer {links_layer!r} geometry must be LineString/MultiLineString.")

    node_ids = set(nodes[node_id].astype(str))
    missing_refs = sorted(
        {
            str(value)
            for value in pd.concat([links[from_node], links[to_node]], ignore_index=True)
            if str(value) not in node_ids
        }
    )
    if missing_refs:
        errors.append("Link topology references missing node id(s): " + ", ".join(missing_refs))

    invalid_directions = sorted(
        {str(value) for value in links[direction].dropna().unique() if str(value) not in directions}
    )
    if invalid_directions:
        errors.append("Invalid direction value(s): " + ", ".join(invalid_directions))

    if nodes.crs is None or links.crs is None:
        errors.append("Nodes and links layers must both have a CRS.")
    elif nodes.crs != links.crs:
        errors.append(f"Nodes CRS {nodes.crs} does not match links CRS {links.crs}.")

    return ValidationReport(not errors, tuple(errors), tuple(warnings), layer_counts)


def _simple_mapping_to_dataclass(path: Path, mapping: Mapping[str, Any]) -> GpkgImportMapping:
    layers = mapping.get("layers", {})
    fields = mapping.get("fields", {})
    nodes_layer = str(layers.get("nodes", "nodes"))
    links_layer = str(layers.get("links", "links"))
    node_fields = fields.get("nodes", {})
    link_fields = fields.get("links", {})
    # Carry the mapping-level codec onto every layer so a plain JSON mapping can
    # drive the importer's <Codec> (UTF-8 by default — see default_json_mapping).
    codec = mapping.get("codec", "UTF-8")

    return GpkgImportMapping(
        gpkg_path=path,
        layers=(
            LayerMapping(
                layer=links_layer,
                external_id_column=link_fields.get("id"),
                name_column=link_fields.get("name"),
                geometry_types=("LineString", "MultiLineString"),
                required_columns=tuple(
                    value
                    for value in (
                        link_fields.get("from_node"),
                        link_fields.get("to_node"),
                        link_fields.get("road_type"),
                        link_fields.get("lanes"),
                        link_fields.get("speed"),
                        link_fields.get("capacity"),
                        link_fields.get("direction"),
                    )
                    if value
                ),
                importer_type=mapping.get("aimsun", {}).get("importer_type"),
                codec=codec,
            ),
            LayerMapping(
                layer=nodes_layer,
                external_id_column=node_fields.get("id"),
                name_column=node_fields.get("name"),
                geometry_types=("Point", "MultiPoint"),
                codec=codec,
            ),
        ),
    )


def _check_required_columns(
    errors: list[str],
    frame: gpd.GeoDataFrame,
    layer: str,
    columns: Sequence[Any],
) -> None:
    missing = [str(column) for column in columns if column and str(column) not in frame.columns]
    if missing:
        errors.append(f"Layer {layer!r} is missing required column(s): {', '.join(missing)}")


def _check_ids(errors: list[str], frame: gpd.GeoDataFrame, layer: str, column: str) -> None:
    values = frame[column].astype(str)
    blank_count = int(values.str.strip().eq("").sum())
    duplicate_count = int(values.duplicated().sum())
    if blank_count:
        errors.append(f"Layer {layer!r} column {column!r} has {blank_count} blank/empty id value(s).")
    if duplicate_count:
        errors.append(f"Layer {layer!r} column {column!r} has {duplicate_count} duplicate id value(s).")


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        key: _deep_merge(value, {}) if isinstance(value, Mapping) else value
        for key, value in base.items()
    }
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _validate_layer_frame(gdf: gpd.GeoDataFrame, mapping: LayerMapping) -> None:
    if gdf.empty:
        raise DataError(f"GeoPackage layer {mapping.layer!r} is empty.")
    missing_columns = [column for column in mapping.all_required_columns if column not in gdf.columns]
    if missing_columns:
        raise DataError(
            f"GeoPackage layer {mapping.layer!r} is missing required column(s): "
            + ", ".join(missing_columns)
        )
    if "geometry" not in gdf.columns:
        raise DataError(f"GeoPackage layer {mapping.layer!r} has no geometry column.")
    if gdf.geometry.isna().any():
        raise DataError(f"GeoPackage layer {mapping.layer!r} contains null geometries.")
    invalid = ~gdf.geometry.is_valid
    if bool(invalid.any()):
        raise DataError(
            f"GeoPackage layer {mapping.layer!r} contains {int(invalid.sum())} invalid geometries."
        )
    if mapping.geometry_types:
        expected = {_normalize_geometry_type(value) for value in mapping.geometry_types}
        actual = {_normalize_geometry_type(value) for value in gdf.geom_type.dropna().unique()}
        unexpected = sorted(actual - expected)
        if unexpected:
            raise DataError(
                f"GeoPackage layer {mapping.layer!r} has unexpected geometry type(s): "
                + ", ".join(unexpected)
                + f". Expected: {', '.join(sorted(expected))}"
            )


def _list_gpkg_layers(path: Path) -> tuple[str, ...]:
    layers = gpd.list_layers(path)
    if isinstance(layers, pd.DataFrame):
        return tuple(str(value) for value in layers["name"])
    return tuple(str(layer["name"] if isinstance(layer, Mapping) else layer) for layer in layers)


def _load_gshape_importer_module() -> Any:
    try:
        import Aimsun  # type: ignore[import-not-found]

        if hasattr(Aimsun, "GShape"):
            return Aimsun.GShape
    except ImportError:
        pass

    try:
        import PyGShapeImporter  # type: ignore[import-not-found]

        return PyGShapeImporter
    except ImportError as exc:
        raise ImportError(
            "Aimsun GShape importer is unavailable. Run this helper inside Aimsun "
            "or provide injected importer/config objects."
        ) from exc


def _new_importer_interface() -> Any:
    importer_module = _load_gshape_importer_module()
    importer_class = _first_existing_attr(importer_module, ("ImporterInterface", "GShapeImporterInterface"))
    return importer_class()


def _resolve_aimsun_units(value: str | int) -> Any:
    if isinstance(value, int):
        return value
    normalized = value.strip().lower()
    if normalized in {"metric", "meters", "metres"}:
        try:
            import GK  # type: ignore[import-not-found]

            return GK.eMetric
        except ImportError:
            return 1
    if normalized in {"imperial", "feet", "foot"}:
        try:
            import GK  # type: ignore[import-not-found]

            return GK.eImperial
        except (AttributeError, ImportError):
            return 2
    return value


def _resolve_importer_type(aimsun_config: Any, importer_type: str) -> Any:
    current: Any = aimsun_config
    for part in ("ImporterType", importer_type):
        if hasattr(current, part):
            current = getattr(current, part)
        else:
            return importer_type
    return current


def _first_existing_attr(obj: Any, names: Sequence[str]) -> Any:
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    raise AttributeError(f"None of these attributes exist on {obj!r}: {', '.join(names)}")


def _call_if_present(obj: Any, method_name: str, *args: Any) -> bool:
    method = getattr(obj, method_name, None)
    if method is None:
        return False
    method(*args)
    return True


def _require_call(obj: Any, method_name: str, *args: Any) -> None:
    method = getattr(obj, method_name, None)
    if method is None:
        raise AttributeError(f"Object {obj!r} has no required method {method_name!r}.")
    method(*args)


def _required_str(data: JSON, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"Mapping field {key!r} must be a non-empty string.")
    return value


def _optional_str(data: JSON, key: str, *, default: str | None = None) -> str | None:
    value = data.get(key, default)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"Mapping field {key!r} must be a non-empty string when provided.")
    return value


def _normalize_geometry_type(value: Any) -> str:
    text = str(value).strip().lower()
    if text.startswith("multi"):
        text = text[5:]
    return text


def _append_xml_value(lines: list[str], tag: str, value: Any) -> None:
    lines.append(f"    <{tag}>{_xml_text(str(value))}</{tag}>")


def _xml_text(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _xml_attr(value: str) -> str:
    return f'"{_xml_text(value)}"'
