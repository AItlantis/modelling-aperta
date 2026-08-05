"""Longitudinal endpoint setback (spec §8.4) — Phase 1 stub.

When approach segments are trimmed back from a consolidated junction, each
incident segment's junction-side endpoint is pulled back along the approach so
it stops at the junction envelope rather than piling into the anchor. Per the
delivery backlog this is the *anchor + project-onto-approach* stub; the full
lane-bundle-width / taper treatment lands in the Phase 4 connector work.

Guards kept even in the stub (spec §8.4):
- never reverse the geometry;
- preserve a minimum usable section length;
- flag exceptional short stubs instead of silently deleting them.

Pure / shapely-only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import geopandas as gpd

from shapely.geometry import LineString, Point


@dataclass
class SetbackResult:
    """Outcome of setting back one approach endpoint."""

    geometry: LineString
    setback_applied_m: float
    is_short_stub: bool
    reversed_guard_tripped: bool

@dataclass
class EndpointSetbackSummary:
    """Audit counts for an opt-in GeoDataFrame endpoint setback."""
    applied: int = 0
    skipped_invalid: int = 0
    skipped_missing_node: int = 0
    skipped_grade_separated: int = 0
    skipped_short: int = 0

    def to_dict(self) -> dict[str, int]:
        return {"applied": self.applied, "skipped_invalid": self.skipped_invalid, "skipped_missing_node": self.skipped_missing_node, "skipped_grade_separated": self.skipped_grade_separated, "skipped_short": self.skipped_short}


def setback_incident_endpoints(links: gpd.GeoDataFrame, nodes: gpd.GeoDataFrame, setback_m: float, *, min_usable_m: float = 5.0) -> tuple[gpd.GeoDataFrame, EndpointSetbackSummary]:
    """Return a copy with eligible link endpoints set back from node anchors."""
    result = links.copy()
    summary = EndpointSetbackSummary()
    if setback_m <= 0 or min_usable_m <= 0:
        summary.skipped_invalid = len(result)
        return result, summary
    geometry_column = result.geometry.name
    if not {"from_node", "to_node", geometry_column}.issubset(result.columns) or "node_id" not in nodes.columns:
        summary.skipped_invalid = len(result)
        return result, summary
    node_points = {str(row.node_id): row.geometry for row in nodes.itertuples() if isinstance(row.geometry, Point) and row.geometry.is_valid}
    for index, row in result.iterrows():
        geom = row[geometry_column]
        if not isinstance(geom, LineString) or geom.is_empty or not geom.is_valid:
            summary.skipped_invalid += 1
            continue
        if _is_grade_separated(row):
            summary.skipped_grade_separated += 1
            continue
        from_point = node_points.get(str(row["from_node"]))
        to_point = node_points.get(str(row["to_node"]))
        if from_point is None or to_point is None:
            summary.skipped_missing_node += 1
            continue
        current = geom
        changed = False
        for anchor, end in ((from_point, "start"), (to_point, "end")):
            endpoint = Point(current.coords[0 if end == "start" else -1])
            if anchor.distance(endpoint) > max(setback_m, 1.0):
                continue
            trimmed = setback_approach(current, anchor, setback_m, min_usable_m=min_usable_m, junction_end=end)
            if trimmed.is_short_stub:
                summary.skipped_short += 1
                continue
            current = trimmed.geometry
            changed = changed or trimmed.setback_applied_m > 0
        if changed:
            result.at[index, geometry_column] = current
            summary.applied += 1
    return result, summary


def _is_grade_separated(row: Any) -> bool:
    for column in ("bridge", "tunnel"):
        if _truthy(row.get(column)):
            return True
    try:
        return float(row.get("level", 0) or 0) != 0.0
    except (TypeError, ValueError):
        return True


def _truthy(value: Any) -> bool:
    return value is not None and str(value).strip().lower() in {"1", "true", "yes", "y", "t"}

def setback_approach(
    approach: LineString,
    anchor: Point,
    setback_m: float,
    *,
    min_usable_m: float = 5.0,
    junction_end: str = "auto",
) -> SetbackResult:
    """Trim ``approach`` back from ``anchor`` by ``setback_m`` along its own line.

    Args:
        approach: the incident segment centerline.
        anchor: the junction anchor the approach runs into.
        setback_m: distance to pull the junction-side endpoint back.
        min_usable_m: never trim below this remaining length; flag as short stub.
        junction_end: which end meets the junction — ``"start"``, ``"end"``, or
            ``"auto"`` (the endpoint nearest the anchor).

    Returns:
        A :class:`SetbackResult`. When trimming would leave less than
        ``min_usable_m`` (or would reverse the line), the geometry is returned
        unchanged with the corresponding guard flag set.
    """

    coords = list(approach.coords)
    if len(coords) < 2:
        return SetbackResult(approach, 0.0, True, False)

    start_pt, end_pt = Point(coords[0]), Point(coords[-1])
    if junction_end == "auto":
        junction_at_end = end_pt.distance(anchor) <= start_pt.distance(anchor)
    else:
        junction_at_end = junction_end == "end"

    length = approach.length
    remaining = length - setback_m
    if remaining < min_usable_m:
        # Preserve a minimum usable length; flag rather than delete (§8.4).
        return SetbackResult(approach, 0.0, True, False)

    if junction_at_end:
        # keep [0, remaining] measured from the start
        trimmed = _substring(approach, 0.0, remaining)
    else:
        # junction at start: keep [setback_m, length]
        trimmed = _substring(approach, setback_m, length)

    if trimmed is None or trimmed.length < min_usable_m:
        return SetbackResult(approach, 0.0, True, False)

    # Guard: never reverse geometry — the retained direction must match source.
    if _is_reversed(approach, trimmed, junction_at_end):
        return SetbackResult(approach, 0.0, False, True)

    return SetbackResult(trimmed, setback_m, False, False)


def _substring(line: LineString, start: float, end: float) -> LineString | None:
    """Return the sub-linestring between distances ``start`` and ``end``.

    A local implementation so the module has no hard shapely-version dependency
    on ``shapely.ops.substring``.
    """

    if end <= start:
        return None
    coords = []
    start_pt = line.interpolate(start)
    coords.append((start_pt.x, start_pt.y))
    covered = 0.0
    pts = list(line.coords)
    for i in range(1, len(pts)):
        seg = LineString([pts[i - 1], pts[i]])
        seg_start = covered
        seg_end = covered + seg.length
        if seg_end <= start:
            covered = seg_end
            continue
        if seg_start >= end:
            break
        if start < seg_end and seg_start > start:
            coords.append(pts[i - 1])
        covered = seg_end
    end_pt = line.interpolate(end)
    coords.append((end_pt.x, end_pt.y))
    # de-dup consecutive identical points
    deduped = [coords[0]]
    for pt in coords[1:]:
        if pt != deduped[-1]:
            deduped.append(pt)
    if len(deduped) < 2:
        return None
    return LineString(deduped)


def _is_reversed(original: LineString, trimmed: LineString, junction_at_end: bool) -> bool:
    """Detect an accidental orientation flip after trimming."""

    o0 = Point(original.coords[0])
    t0 = Point(trimmed.coords[0])
    # When the junction is at the end, the start point should be preserved.
    if junction_at_end:
        return o0.distance(t0) > 1e-6
    # When the junction is at the start, the end point should be preserved.
    return Point(original.coords[-1]).distance(Point(trimmed.coords[-1])) > 1e-6
