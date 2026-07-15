"""Export a NetworkEvidencePackage to an Aimsun import GeoPackage (spec §11.1).

``export_aimsun_gpkg`` renders the canonical segments/junctions into the plain
``links`` / ``nodes`` GeoPackage layers the OSM importer already knows how to
import (the :func:`aperta.aimsun_gpkg_import.default_json_mapping` contract),
plus an ``import_config.json`` and a ``mapping.json`` recording every
canonical->Aimsun object mapping (spec §6.10, §17.5). The ``link_id`` /
``node_id`` written into the GPKG are the **canonical ids**, so after Aimsun
import the section external ids trace straight back to the canonical entities.

Independent of the SUMO exporter (invariant §3.4): both read the same package;
neither consumes the other. The Aimsun runtime import itself is driven
separately under aconsole (the importer already exists); this module produces the
governed input + config + mapping for it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from shapely import wkt as _wkt

from aperta.aimsun_gpkg_import import default_json_mapping
from aperta.network_entities import ExportMapping
from aperta.network_package import NetworkEvidencePackage

_DIRECTION_CODE = {"forward": "1", "backward": "-1", "both": "2"}


@dataclass
class AimsunExportResult:
    gpkg_path: str | None
    import_config_path: str
    mapping_path: str
    link_count: int
    node_count: int
    mapped_segments: int
    mapped_junctions: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_wkt(value: str | None):
    if not value:
        return None
    try:
        return _wkt.loads(value)
    except Exception:  # pragma: no cover
        return None


def export_aimsun_gpkg(
    package: NetworkEvidencePackage,
    output_dir: str | Path,
    *,
    epsg: int,
    export_run_id: str | None = None,
    base_name: str = "canonical_aimsun",
    write_gpkg: bool = True,
) -> AimsunExportResult:
    """Render ``package`` to an Aimsun import GeoPackage + config + mapping.

    Args:
        package: the canonical network package.
        output_dir: destination directory.
        epsg: EPSG of the canonical geometry (written into the layers' CRS).
        export_run_id: recorded on each ExportMapping.
        write_gpkg: when False, only the config + mapping JSON are written (lets
            the shape be unit-tested without geopandas/GDAL).

    Returns:
        An :class:`AimsunExportResult` with paths and mapping counts.
    """

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gpkg_path = output_dir / f"{base_name}.gpkg"
    config_path = output_dir / "import_config.json"
    mapping_path = output_dir / "mapping.json"

    # --- rows + mappings -----------------------------------------------------
    link_rows: list[dict[str, Any]] = []
    mappings: list[ExportMapping] = []
    for seg in package.segments:
        geom = _load_wkt(seg.centerline_wkt)
        if geom is None:
            continue
        link_rows.append(
            {
                "link_id": seg.segment_id,
                "from_node": seg.from_junction_id or "",
                "to_node": seg.to_junction_id or "",
                "name": (seg.source_refs[0] if seg.source_refs else ""),
                "road_type": seg.road_class,
                "lanes": seg.lane_count if seg.lane_count is not None else 1,
                "speed_kmh": seg.speed if seg.speed is not None else 50.0,
                "capacity": 0.0,
                "direction": _DIRECTION_CODE.get(seg.travel_direction, "1"),
                "geometry": geom,
            }
        )
        mappings.append(
            ExportMapping(seg.segment_id, "aimsun", "section", seg.segment_id,
                          export_run_id=export_run_id, derived=False)
        )

    node_rows: list[dict[str, Any]] = []
    for jct in package.junctions:
        geom = _load_wkt(jct.anchor_wkt)
        if geom is None:
            continue
        node_rows.append({"node_id": jct.junction_id, "name": "", "geometry": geom})
        mappings.append(
            ExportMapping(jct.junction_id, "aimsun", "node", jct.junction_id,
                          export_run_id=export_run_id, derived=False)
        )

    # --- write config + mapping (always) -------------------------------------
    import_config = {
        "mapping": default_json_mapping(),
        "gpkg": f"{base_name}.gpkg",
        "crs": f"EPSG:{epsg}",
        "canonical_digest": package.canonical_digest(),
        "profile_id": package.profile_id,
    }
    config_path.write_text(json.dumps(import_config, indent=2), encoding="utf-8")
    mapping_path.write_text(
        json.dumps([m.to_dict() for m in mappings], indent=2), encoding="utf-8"
    )

    # --- write gpkg ----------------------------------------------------------
    wrote_gpkg = False
    if write_gpkg and link_rows and node_rows:
        import geopandas as gpd

        links_gdf = gpd.GeoDataFrame(link_rows, geometry="geometry", crs=f"EPSG:{epsg}")
        nodes_gdf = gpd.GeoDataFrame(node_rows, geometry="geometry", crs=f"EPSG:{epsg}")
        # GPKG allows multiple layers in one file.
        links_gdf.to_file(gpkg_path, layer="links", driver="GPKG")
        nodes_gdf.to_file(gpkg_path, layer="nodes", driver="GPKG")
        wrote_gpkg = True

    return AimsunExportResult(
        gpkg_path=str(gpkg_path) if wrote_gpkg else None,
        import_config_path=str(config_path),
        mapping_path=str(mapping_path),
        link_count=len(link_rows),
        node_count=len(node_rows),
        mapped_segments=sum(1 for m in mappings if m.target_type == "section"),
        mapped_junctions=sum(1 for m in mappings if m.target_type == "node"),
    )
