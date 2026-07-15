"""Dual-export parity: one canonical package -> Aimsun + SUMO (spec §17.5, §3.4).

Verifies that the Aimsun and SUMO exports are derived from the **same accepted
canonical package** and that both cover 100% of the canonical segments with
explicit canonical->target mappings. Neither exporter consumes the other's
output (invariant §3.4); they only share the package and its digest.

- :func:`export_sumo_from_package` renders the package's segments/junctions into
  the link/node view :func:`aperta.sumo_export.export_sumo_plain` expects, so the
  SUMO exporter is driven from the canonical package like the Aimsun one.
- :func:`check_export_parity` runs both exporters and produces a
  :class:`ParityReport`: same canonical digest on both configs, mapping coverage
  on each side, and the set of canonical segment ids missing from either.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from shapely import wkt as _wkt

from aperta.aimsun_export import AimsunExportResult, export_aimsun_gpkg
from aperta.network_package import NetworkEvidencePackage
from aperta.sumo_export import SumoExportResult, export_sumo_plain

_DIRECTION_CODE = {"forward": "1", "backward": "-1", "both": "2"}


def export_sumo_from_package(
    package: NetworkEvidencePackage,
    output_dir: str | Path,
    *,
    epsg: int,
    run_netconvert: bool = True,
) -> SumoExportResult:
    """Drive the SUMO Plain XML exporter from a canonical package."""

    import geopandas as gpd

    link_rows: list[dict[str, Any]] = []
    for seg in package.segments:
        try:
            geom = _wkt.loads(seg.centerline_wkt) if seg.centerline_wkt else None
        except Exception:  # pragma: no cover
            geom = None
        if geom is None:
            continue
        link_rows.append(
            {
                "link_id": seg.segment_id,
                "from_node": seg.from_junction_id or "",
                "to_node": seg.to_junction_id or "",
                "lanes": seg.lane_count if seg.lane_count is not None else 1,
                "direction": _DIRECTION_CODE.get(seg.travel_direction, "1"),
                "road_type": seg.road_class,
                "geometry": geom,
            }
        )
    node_rows: list[dict[str, Any]] = []
    for jct in package.junctions:
        try:
            geom = _wkt.loads(jct.anchor_wkt) if jct.anchor_wkt else None
        except Exception:  # pragma: no cover
            geom = None
        if geom is None:
            continue
        node_rows.append({"node_id": jct.junction_id, "geometry": geom})

    links_gdf = gpd.GeoDataFrame(link_rows, geometry="geometry", crs=f"EPSG:{epsg}")
    nodes_gdf = gpd.GeoDataFrame(node_rows, geometry="geometry", crs=f"EPSG:{epsg}")
    return export_sumo_plain(links_gdf, nodes_gdf, output_dir, epsg=epsg,
                             run_netconvert=run_netconvert)


@dataclass
class ParityReport:
    canonical_digest: str
    aimsun_config_digest: str
    sumo_edge_count: int
    aimsun_section_count: int
    canonical_segment_count: int
    aimsun_coverage: float
    sumo_coverage: float
    digests_match: bool
    sumo_net_built: bool = False
    missing_from_aimsun: list[str] = field(default_factory=list)
    missing_from_sumo: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def ok(self) -> bool:
        return (
            self.digests_match
            and self.aimsun_coverage >= 1.0
            and self.sumo_coverage >= 1.0
        )


def check_export_parity(
    package: NetworkEvidencePackage,
    output_dir: str | Path,
    *,
    epsg: int,
    run_netconvert: bool = True,
) -> ParityReport:
    """Run both exporters from ``package`` and check §17.5 parity.

    Asserts (via the returned report) that the Aimsun import config carries the
    same canonical digest as the package, and that every canonical segment id is
    mapped in the Aimsun export and appears as an edge id in the SUMO export.
    """

    output_dir = Path(output_dir)
    seg_ids = {s.segment_id for s in package.segments if s.centerline_wkt}

    aimsun: AimsunExportResult = export_aimsun_gpkg(
        package, output_dir / "aimsun", epsg=epsg, export_run_id="parity",
        write_gpkg=False,
    )
    aimsun_mapping = json.loads(Path(aimsun.mapping_path).read_text(encoding="utf-8"))
    aimsun_ids = {m["canonical_id"] for m in aimsun_mapping if m["target_type"] == "section"}
    aimsun_config = json.loads(Path(aimsun.import_config_path).read_text(encoding="utf-8"))

    sumo: SumoExportResult = export_sumo_from_package(
        package, output_dir / "sumo", epsg=epsg, run_netconvert=run_netconvert,
    )
    sumo_mapping = json.loads(Path(sumo.mapping_path).read_text(encoding="utf-8"))
    sumo_ids = {m["canonical_id"] for m in sumo_mapping}

    n = max(len(seg_ids), 1)
    return ParityReport(
        canonical_digest=package.canonical_digest(),
        aimsun_config_digest=aimsun_config.get("canonical_digest", ""),
        sumo_edge_count=sumo.edge_count,
        aimsun_section_count=aimsun.mapped_segments,
        canonical_segment_count=len(seg_ids),
        aimsun_coverage=len(seg_ids & aimsun_ids) / n,
        sumo_coverage=len(seg_ids & sumo_ids) / n,
        digests_match=aimsun_config.get("canonical_digest") == package.canonical_digest(),
        sumo_net_built=sumo.net_path is not None,
        missing_from_aimsun=sorted(seg_ids - aimsun_ids),
        missing_from_sumo=sorted(seg_ids - sumo_ids),
    )
