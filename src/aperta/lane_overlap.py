"""Lane-level overlap measurement from exported Aimsun geometry (spec §12.3).

Turns the P0.1 lane / lane-connector centerline exports into 2D **polygons**
(centerline buffered by lane width) and measures where distinct objects overlap
in space. Overlapping lane polygons that belong to *different sections* are the
signature of a residual duplicate/parallel carriageway the importer produced --
exactly the defect class the reverse-pair classifier targets, now measured in
real swept area rather than by centerline heuristics.

Two analyses:

- :func:`measure_lane_overlaps` -- pairwise overlap area + IoU between lane
  polygons of different sections, STRtree-indexed for city scale;
- :func:`summarise_overlaps` -- aggregate report (overlapping pair count, total
  overlap area, worst offenders) to hand back to the importer as evidence.

Pure: shapely + stdlib; consumes the exporter's GeoJSON dicts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from shapely.geometry import LineString, Point, shape

if TYPE_CHECKING:  # pragma: no cover - typing only
    from aperta.run_result import Finding


@dataclass
class OverlapPair:
    section_a: int | None
    section_b: int | None
    lane_a: int | None
    lane_b: int | None
    overlap_area_m2: float
    iou: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EndpointLaneOverlap:
    """A lane-footprint overlap between sections incident on one node."""
    node_id: int | str | None
    section_a: int | None
    section_b: int | None
    lane_a: int | None
    lane_b: int | None
    endpoint_a: str
    endpoint_b: str
    overlap_area_m2: float
    outside_node_area_m2: float
    outside_extent_m: float
    classification: str = "unexplained_endpoint_intrusion"
    classification_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OverlapSummary:
    lane_polygon_count: int
    overlapping_pairs: int
    total_overlap_area_m2: float
    max_overlap_area_m2: float
    high_iou_pairs: int  # IoU >= high_iou_threshold -> likely duplicate lane
    worst: list[OverlapPair] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["worst"] = [p.to_dict() for p in self.worst]
        return data


def _lane_polygons(
    features: list[dict], *, default_width_m: float
) -> list[tuple[dict, Any]]:
    """Build (properties, polygon) for each lane centerline feature.

    The polygon is the centerline buffered by half the lane width (flat caps so
    lane ends do not bulge into neighbours).
    """

    out: list[tuple[dict, Any]] = []
    for feat in features:
        geom = feat.get("geometry")
        if not geom or geom.get("type") != "LineString":
            continue
        coords = geom.get("coordinates") or []
        if len(coords) < 2:
            continue
        line = LineString([(c[0], c[1]) for c in coords])
        props = feat.get("properties", {})
        width = props.get("width") or default_width_m
        try:
            poly = line.buffer(float(width) / 2.0, cap_style=2)  # flat caps
        except Exception:  # pragma: no cover
            continue
        if not poly.is_empty:
            out.append((props, poly))
    return out


def measure_lane_overlaps(
    lane_features: list[dict],
    *,
    default_width_m: float = 3.0,
    min_overlap_area_m2: float = 1.0,
    same_section_ignored: bool = True,
) -> list[OverlapPair]:
    """Measure pairwise lane-polygon overlaps between different sections.

    Args:
        lane_features: the ``lanes.geojson`` feature list.
        default_width_m: fallback width when a feature has none.
        min_overlap_area_m2: ignore overlaps smaller than this (adjacent lanes
            touch along their shared edge with ~0 area; this filters noise).
        same_section_ignored: skip lane pairs on the same section (a section's
            own lanes are meant to sit side by side).

    Returns:
        Overlap pairs sorted by descending overlap area.
    """

    polys = _lane_polygons(lane_features, default_width_m=default_width_m)
    pairs: list[OverlapPair] = []

    try:
        from shapely import STRtree

        tree = STRtree([p for _, p in polys])
        for i, (props_i, poly_i) in enumerate(polys):
            sec_i = props_i.get("section_id")
            for j in tree.query(poly_i):
                j = int(j)
                if j <= i:
                    continue
                props_j, poly_j = polys[j]
                sec_j = props_j.get("section_id")
                if same_section_ignored and sec_i == sec_j:
                    continue
                if not poly_i.intersects(poly_j):
                    continue
                inter = poly_i.intersection(poly_j).area
                if inter < min_overlap_area_m2:
                    continue
                union = poly_i.area + poly_j.area - inter
                pairs.append(
                    OverlapPair(
                        section_a=sec_i, section_b=sec_j,
                        lane_a=props_i.get("lane_index"),
                        lane_b=props_j.get("lane_index"),
                        overlap_area_m2=round(inter, 3),
                        iou=round(inter / union, 4) if union > 0 else 0.0,
                    )
                )
    except Exception:  # pragma: no cover - fallback
        for i in range(len(polys)):
            for j in range(i + 1, len(polys)):
                props_i, poly_i = polys[i]
                props_j, poly_j = polys[j]
                if same_section_ignored and props_i.get("section_id") == props_j.get("section_id"):
                    continue
                if not poly_i.intersects(poly_j):
                    continue
                inter = poly_i.intersection(poly_j).area
                if inter < min_overlap_area_m2:
                    continue
                union = poly_i.area + poly_j.area - inter
                pairs.append(OverlapPair(
                    props_i.get("section_id"), props_j.get("section_id"),
                    props_i.get("lane_index"), props_j.get("lane_index"),
                    round(inter, 3), round(inter / union, 4) if union > 0 else 0.0))

    pairs.sort(key=lambda p: -p.overlap_area_m2)
    return pairs


def summarise_overlaps(
    pairs: list[OverlapPair],
    lane_polygon_count: int,
    *,
    high_iou_threshold: float = 0.5,
    top_n: int = 20,
) -> OverlapSummary:
    """Aggregate overlap pairs into a report (worst offenders first)."""

    total = sum(p.overlap_area_m2 for p in pairs)
    high_iou = sum(1 for p in pairs if p.iou >= high_iou_threshold)
    return OverlapSummary(
        lane_polygon_count=lane_polygon_count,
        overlapping_pairs=len(pairs),
        total_overlap_area_m2=round(total, 2),
        max_overlap_area_m2=round(pairs[0].overlap_area_m2, 3) if pairs else 0.0,
        high_iou_pairs=high_iou,
        worst=pairs[:top_n],
    )


def overlap_qa_findings(
    section_features: list[dict],
    lane_features: list[dict],
    turn_features: list[dict],
    *,
    node_features: list[dict] | None = None,
    default_width_m: float = 3.0,
    duplicate_section_iou: float = 0.3,
    blocking_section_iou: float = 0.6,
    min_body_overlap_m2: float = 10.0,
    duplicate_turn_iou: float = 0.5,
) -> list["Finding"]:
    """Post-import overlap QA -> structured findings (spec §13).

    Runs the topology-keyed detectors and turns each defect into a
    :class:`aperta.run_result.Finding`:

    - a section-body duplicate (shared endpoint nodes, overlap OUTSIDE any node)
      with IoU >= ``blocking_section_iou`` AND body area >= ``min_body_overlap_m2``
      is **blocking** (a real coincident carriageway); a lower-IoU one is
      ``high`` (review);
    - a duplicate turn object (same node+origin+dest) is ``high``.

    This catches the duplicates that are born in the Aimsun importer downstream
    of the pre-import classifier, so they can gate a run.
    """

    from aperta.run_result import Finding, Severity

    findings: list[Finding] = []

    dup_secs = find_shared_endpoint_duplicates(
        section_features, lane_features, node_features=node_features,
        default_width_m=default_width_m, directed=False,
        min_section_iou=duplicate_section_iou,
    )
    for p in dup_secs:
        real = p.section_iou >= blocking_section_iou and p.overlap_area_m2 >= min_body_overlap_m2
        kind = "same-direction" if p.same_direction else "reverse"
        findings.append(Finding(
            finding_id=f"dup-sec-{p.section_a}-{p.section_b}",
            stage="aimsun",
            rule_id="DUPLICATE_SECTION_BODY",
            severity=Severity.BLOCKING if real else Severity.HIGH,
            message=(
                f"sections {p.section_a} & {p.section_b} share endpoint nodes "
                f"{p.from_node}->{p.to_node} ({kind}) and overlap "
                f"{p.overlap_area_m2} m2 outside nodes (IoU {p.section_iou})"
            ),
            entity_ids=[str(p.section_a), str(p.section_b)],
            metrics=p.to_dict(),
            requires_approval=not real,
        ))

    dup_turns = find_duplicate_turns_at_node(
        turn_features, width_m=default_width_m, min_iou=duplicate_turn_iou,
    )
    for p in dup_turns:
        findings.append(Finding(
            finding_id=f"dup-turn-{p.turn_a}-{p.turn_b}",
            stage="aimsun",
            rule_id="DUPLICATE_TURN_OBJECT",
            severity=Severity.HIGH,
            message=(
                f"turns {p.turn_a} & {p.turn_b} at node {p.node_id} are the same "
                f"movement {p.origin_a}->{p.dest_a} (IoU {p.iou})"
            ),
            entity_ids=[str(p.turn_a), str(p.turn_b)],
            metrics=p.to_dict(),
        ))

    return findings


def analyse_lane_overlaps_from_export(
    lanes_geojson: str | Path,
    *,
    default_width_m: float = 3.0,
    min_overlap_area_m2: float = 1.0,
    high_iou_threshold: float = 0.5,
) -> OverlapSummary:
    """Load a ``lanes.geojson`` export and return the overlap summary."""

    data = json.loads(Path(lanes_geojson).read_text(encoding="utf-8"))
    features = data.get("features", [])
    pairs = measure_lane_overlaps(
        features, default_width_m=default_width_m,
        min_overlap_area_m2=min_overlap_area_m2,
    )
    polys = _lane_polygons(features, default_width_m=default_width_m)
    return summarise_overlaps(
        pairs, len(polys), high_iou_threshold=high_iou_threshold
    )


# --- topology-keyed duplicate detection --------------------------------------
#
# A far cleaner defect signal than raw spatial overlap: two sections that share
# the SAME endpoint node pair, or two turns pivoting on the SAME node, are
# topological duplicates -- not incidental junction crowding. This ranks those.


@dataclass
class DuplicateSectionPair:
    section_a: int | None
    section_b: int | None
    from_node: int | None
    to_node: int | None
    same_direction: bool
    overlap_area_m2: float
    section_iou: float
    length_a: float
    length_b: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _endpoint_key(props: dict, *, directed: bool) -> tuple:
    o = props.get("origin_node_id")
    d = props.get("destination_node_id")
    if directed:
        return (o, d)
    return tuple(sorted((str(o), str(d))))


def _section_polygons(
    section_features: list[dict], lane_features: list[dict], *, default_width_m: float
) -> dict[int, Any]:
    """Union of a section's lane polygons, keyed by section id."""

    from shapely.ops import unary_union

    by_section: dict[int, list[Any]] = {}
    for props, poly in _lane_polygons(lane_features, default_width_m=default_width_m):
        sid = props.get("section_id")
        by_section.setdefault(sid, []).append(poly)
    return {sid: unary_union(polys) for sid, polys in by_section.items()}


def _node_union(node_features: list[dict] | None):
    """Union of node polygons, used to exclude junction interiors from overlap."""

    if not node_features:
        return None
    from shapely.ops import unary_union

    polys = []
    for f in node_features:
        geom = f.get("geometry")
        if not geom:
            continue
        try:
            g = shape(geom)
        except Exception:  # pragma: no cover
            continue
        if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_empty:
            # node polygons from the export can be self-intersecting; buffer(0)
            # repairs the ring so unary_union does not raise a TopologyException.
            if not g.is_valid:
                g = g.buffer(0)
            if not g.is_empty:
                polys.append(g)
    if not polys:
        return None
    try:
        return unary_union(polys)
    except Exception:  # pragma: no cover - last-resort repair
        return unary_union([p.buffer(0) for p in polys])


def measure_endpoint_lane_overlaps(
    section_features, lane_features, node_features, *,
    default_width_m=3.0, endpoint_window_m=20.0, min_overlap_area_m2=0.01,
):
    """Measure and classify terminal lane-footprint overlaps at shared nodes.

    Candidates are grouped by node and queried through one STRtree per node.
    Node interiors are excluded from ``outside_node_area_m2``;
    ``outside_extent_m`` is the maximum distance from the node polygon to the
    remaining overlap. Classification is diagnostic only.
    """
    from shapely.geometry import LineString, Point, shape
    from shapely.ops import substring
    from shapely.strtree import STRtree

    nodes = {}
    for f in node_features:
        g = f.get("geometry")
        if not g:
            continue
        n = shape(g)
        if n.geom_type in ("Polygon", "MultiPolygon") and not n.is_empty:
            nodes[f.get("properties", {}).get("node_id")] = n.buffer(0) if not n.is_valid else n
    sections = {f.get("properties", {}).get("section_id"): f.get("properties", {}) for f in section_features}
    groups = {}
    for f in lane_features:
        props = f.get("properties", {}); sec = sections.get(props.get("section_id")); g = f.get("geometry")
        if not sec or not g or g.get("type") != "LineString":
            continue
        line = LineString([(c[0], c[1]) for c in g.get("coordinates", [])])
        if line.length == 0:
            continue
        width = float(props.get("width") or default_width_m)
        for nid, endpoint, start in ((sec.get("origin_node_id"), "origin", True), (sec.get("destination_node_id"), "destination", False)):
            if nid not in nodes:
                continue
            terminal = substring(line, 0, min(endpoint_window_m, line.length)) if start else substring(line, max(0, line.length-endpoint_window_m), line.length)
            entry = ({**props, "_node_id": nid, "_endpoint": endpoint, "_section": sec, "_line": terminal}, terminal.buffer(width / 2, cap_style=2))
            groups.setdefault(nid, []).append(entry)

    results = []
    for nid, entries in groups.items():
        tree = STRtree([poly for _, poly in entries])
        for i, (a, poly_a) in enumerate(entries):
            for j in tree.query(poly_a):
                j = int(j)
                if j <= i:
                    continue
                b, poly_b = entries[j]
                if a.get("section_id") == b.get("section_id"):
                    continue
                inter = poly_a.intersection(poly_b)
                if inter.is_empty or inter.area < min_overlap_area_m2:
                    continue
                node = nodes[nid]; outside = inter.difference(node)
                coords = list(outside.exterior.coords) if outside.geom_type == "Polygon" else []
                extent = max((node.distance(Point(x, y)) for x, y, *rest in coords), default=0.0)
                sa, sb = a["_section"], b["_section"]
                reverse = sa.get("origin_node_id") == sb.get("destination_node_id") and sa.get("destination_node_id") == sb.get("origin_node_id")
                shared_other = ({sa.get("origin_node_id"), sa.get("destination_node_id")} & {sb.get("origin_node_id"), sb.get("destination_node_id")})
                terminal_centerline_overlap = a["_line"].intersection(b["_line"]).length
                if reverse:
                    classification, reason = "expected_reverse", "sections are opposite directions between the same node pair"
                elif terminal_centerline_overlap >= 2.0:
                    classification, reason = "expected_shared_physical_centerline", "terminal centerlines share at least 2 m before diverging"
                elif shared_other:
                    classification, reason = "expected_continuation", "sections share another endpoint and form a continuation through the node"
                else:
                    classification, reason = "unexplained_endpoint_intrusion", "no reverse, continuation, or shared-centerline relationship"
                results.append(EndpointLaneOverlap(nid, a.get("section_id"), b.get("section_id"), a.get("lane_index"), b.get("lane_index"), a["_endpoint"], b["_endpoint"], round(inter.area, 3), round(outside.area, 3), round(float(extent), 3), classification, reason))
    return sorted(results, key=lambda x: (-x.outside_node_area_m2, -x.overlap_area_m2))


def find_shared_endpoint_duplicates(
    section_features: list[dict],
    lane_features: list[dict],
    *,
    node_features: list[dict] | None = None,
    default_width_m: float = 3.0,
    directed: bool = False,
    min_section_iou: float = 0.3,
) -> list[DuplicateSectionPair]:
    """Sections sharing an origin/destination node pair that overlap OUTSIDE nodes.

    This is the precise "duplicate carriageway" signal: two sections between the
    same two nodes whose swept **section bodies** coincide. Turns crossing inside
    a node are a legitimate conflict area, and a section's own sweep into a
    junction is expected -- so when ``node_features`` is supplied, the junction
    polygons are subtracted from each section body before measuring overlap, and
    only overlap on the open road (section edge to section edge) counts.

    ``directed=False`` treats ``A->B`` and ``B->A`` as the same endpoint pair
    (reverse twins); ``directed=True`` keeps orientation (same-direction only).
    Returns pairs with section-body IoU >= ``min_section_iou``, worst first.
    """

    sec_polys = _section_polygons(
        section_features, lane_features, default_width_m=default_width_m
    )
    node_union = _node_union(node_features)
    if node_union is not None:
        sec_polys = {
            sid: (poly.difference(node_union) if poly.intersects(node_union) else poly)
            for sid, poly in sec_polys.items()
        }
    sec_props = {f["properties"].get("section_id"): f["properties"]
                 for f in section_features}

    groups: dict[tuple, list[int]] = {}
    for f in section_features:
        props = f["properties"]
        sid = props.get("section_id")
        if sid not in sec_polys:
            continue
        key = _endpoint_key(props, directed=directed)
        if key[0] in (None, "None") or key[1] in (None, "None"):
            continue
        groups.setdefault(key, []).append(sid)

    pairs: list[DuplicateSectionPair] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                sa, sb = members[i], members[j]
                pa, pb = sec_polys[sa], sec_polys[sb]
                if pa.is_empty or pb.is_empty or not pa.intersects(pb):
                    continue
                inter = pa.intersection(pb).area
                union = pa.area + pb.area - inter
                iou = inter / union if union > 0 else 0.0
                if iou < min_section_iou:
                    continue
                props_a, props_b = sec_props.get(sa, {}), sec_props.get(sb, {})
                same_dir = (
                    props_a.get("origin_node_id") == props_b.get("origin_node_id")
                    and props_a.get("destination_node_id") == props_b.get("destination_node_id")
                )
                pairs.append(DuplicateSectionPair(
                    section_a=sa, section_b=sb,
                    from_node=props_a.get("origin_node_id"),
                    to_node=props_a.get("destination_node_id"),
                    same_direction=same_dir,
                    overlap_area_m2=round(inter, 3),
                    section_iou=round(iou, 4),
                    length_a=round(float(props_a.get("length2d") or 0.0), 2),
                    length_b=round(float(props_b.get("length2d") or 0.0), 2),
                ))
    pairs.sort(key=lambda p: -p.section_iou)
    return pairs


@dataclass
class TurnOverlapPair:
    node_id: int | None
    turn_a: int | None
    turn_b: int | None
    origin_a: int | None
    dest_a: int | None
    origin_b: int | None
    dest_b: int | None
    overlap_area_m2: float
    iou: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def find_duplicate_turns_at_node(
    turn_features: list[dict],
    *,
    width_m: float = 3.0,
    min_iou: float = 0.5,
) -> list[TurnOverlapPair]:
    """DUPLICATE turn objects at a node -- same origin AND dest section, overlapping.

    Turns crossing inside a node are the junction **conflict area** and overlap
    BY DESIGN, so this deliberately compares only turns that connect the *same*
    origin->dest section pair: two such turns overlapping heavily are a genuine
    duplicate movement object, not a legitimate conflict crossing. Crossing
    movements (different origin or dest) are never flagged.
    """

    by_key: dict[tuple, list[tuple[dict, Any]]] = {}
    for f in turn_features:
        geom = f.get("geometry")
        if not geom or geom.get("type") != "LineString":
            continue
        coords = geom.get("coordinates") or []
        if len(coords) < 2:
            continue
        props = f["properties"]
        node = props.get("node_id")
        if node is None:
            continue
        # key on the movement identity: (node, origin section, dest section)
        key = (node, props.get("origin_section_id"), props.get("dest_section_id"))
        poly = LineString([(c[0], c[1]) for c in coords]).buffer(width_m / 2.0, cap_style=2)
        by_key.setdefault(key, []).append((props, poly))

    pairs: list[TurnOverlapPair] = []
    for (node, _o, _d), items in by_key.items():
        if len(items) < 2:
            continue  # only one turn for this movement -> no duplicate possible
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                pa, poly_a = items[i]
                pb, poly_b = items[j]
                if pa.get("turn_id") == pb.get("turn_id"):
                    continue
                if not poly_a.intersects(poly_b):
                    continue
                inter = poly_a.intersection(poly_b).area
                union = poly_a.area + poly_b.area - inter
                iou = inter / union if union > 0 else 0.0
                if iou < min_iou:
                    continue
                pairs.append(TurnOverlapPair(
                    node_id=node,
                    turn_a=pa.get("turn_id"), turn_b=pb.get("turn_id"),
                    origin_a=pa.get("origin_section_id"), dest_a=pa.get("dest_section_id"),
                    origin_b=pb.get("origin_section_id"), dest_b=pb.get("dest_section_id"),
                    overlap_area_m2=round(inter, 3), iou=round(iou, 4),
                ))
    pairs.sort(key=lambda p: -p.iou)
    return pairs
