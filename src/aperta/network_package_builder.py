"""Build a NetworkEvidencePackage from the pipeline's links/nodes view.

Bridges the OSM importer's plain ``links`` / ``nodes`` GeoDataFrames (+ the
reverse-pair classifier decisions) into the canonical
:class:`~aperta.network_package.NetworkEvidencePackage` (P3.1). Each link becomes
a :class:`DirectedSegment` with source lineage and a deterministic segment id;
each node a :class:`JunctionCluster`; each classifier decision a
:class:`DecisionRecord` in the ledger.

This is the minimal-but-real canonical builder the dual exporters consume: it
gives every exported entity a stable canonical id and source ref (invariant
§3.3) without yet modelling the full Lane/Movement/LaneConnector graph (that is
Phase 4). The package's canonical digest is therefore deterministic over the
accepted segment/junction/group set.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from aperta.network_entities import (
    CarriagewayGroup,
    CarriagewayClass,
    DirectedSegment,
    JunctionCluster,
    JunctionType,
)
from aperta.network_identity import (
    carriageway_group_id,
    directed_segment_id,
    junction_cluster_id,
    source_way_id,
)
from aperta.network_package import NetworkEvidencePackage, SourceSnapshot

if TYPE_CHECKING:  # pragma: no cover
    import geopandas as gpd

    from aperta.reverse_pair_classifier import Classification


def _wkt(geom: Any) -> str | None:
    try:
        return geom.wkt
    except Exception:  # pragma: no cover
        return None


def _direction_word(value: Any) -> str:
    text = str(value)
    return {"1": "forward", "-1": "backward", "2": "both"}.get(text, "forward")


def build_package(
    links: "gpd.GeoDataFrame",
    nodes: "gpd.GeoDataFrame",
    *,
    profile_id: str,
    classifications: "list[Classification] | None" = None,
    crs_working: str | None = None,
    source_snapshot: SourceSnapshot | None = None,
    id_col: str = "link_id",
    from_col: str = "from_node",
    to_col: str = "to_node",
    node_id_col: str = "node_id",
    road_type_col: str = "road_type",
    lanes_col: str = "lanes",
    direction_col: str = "direction",
) -> NetworkEvidencePackage:
    """Assemble a canonical package from links/nodes (+ optional classifications).

    Args:
        links/nodes: the pipeline's link/node GeoDataFrames (post-dedup).
        profile_id: canonical configuration profile (e.g. ``riyadh-road-v1``).
        classifications: reverse-pair classifier results whose decisions become
            the ledger and whose carriageway classes populate CarriagewayGroups.
        crs_working: working projected CRS recorded in the source snapshot.

    Returns:
        A :class:`NetworkEvidencePackage` with segments, junctions, carriageway
        groups and the decision ledger.
    """

    snapshot = source_snapshot or SourceSnapshot(crs_working=crs_working)

    # --- junctions: one per node ---------------------------------------------
    junctions: list[JunctionCluster] = []
    node_to_junction: dict[str, str] = {}
    for _, row in nodes.iterrows():
        node_id = str(row[node_id_col])
        jid = junction_cluster_id([node_id])
        node_to_junction[node_id] = jid
        geom = row.geometry
        junctions.append(
            JunctionCluster(
                junction_id=jid,
                member_source_nodes=[node_id],
                anchor_wkt=_wkt(geom),
                junction_type=JunctionType.INTERSECTION,
                confidence=1.0,
            )
        )

    # --- segments: one per link ----------------------------------------------
    segments: list[DirectedSegment] = []
    link_to_segment: dict[str, str] = {}
    for _, row in links.iterrows():
        link_id = str(row[id_col])
        frm = str(row[from_col])
        to = str(row[to_col])
        seg_id = directed_segment_id(frm, to, key=link_id)
        link_to_segment[link_id] = seg_id
        try:
            lane_count = int(float(row[lanes_col])) if lanes_col in links.columns else None
        except (TypeError, ValueError):
            lane_count = None
        # OSMnx link ids look like "u_v_k"; the u/v are OSM node refs -> lineage
        source_refs = [source_way_id(link_id)]
        segments.append(
            DirectedSegment(
                segment_id=seg_id,
                source_refs=source_refs,
                from_junction_id=node_to_junction.get(frm),
                to_junction_id=node_to_junction.get(to),
                centerline_wkt=_wkt(row.geometry),
                travel_direction=_direction_word(row[direction_col])
                if direction_col in links.columns else "forward",
                road_class=str(row[road_type_col]) if road_type_col in links.columns else "unknown",
                lane_count=lane_count,
            )
        )

    # --- carriageway groups + decisions from the classifier ------------------
    groups: list[CarriagewayGroup] = []
    decisions = []
    if classifications:
        for result in classifications:
            seg_a = link_to_segment.get(result.segment_a, result.segment_a)
            seg_b = link_to_segment.get(result.segment_b, result.segment_b)
            gid = carriageway_group_id([seg_a, seg_b])
            groups.append(
                CarriagewayGroup(
                    group_id=gid,
                    member_segment_ids=sorted([seg_a, seg_b]),
                    classification=result.carriageway_class,
                    pairing_confidence=result.confidence,
                    decision_ref=result.decision.decision_id,
                )
            )
            decisions.append(result.decision)

    return NetworkEvidencePackage(
        profile_id=profile_id,
        source=snapshot,
        segments=segments,
        junctions=junctions,
        carriageway_groups=groups,
        decisions=decisions,
    )
