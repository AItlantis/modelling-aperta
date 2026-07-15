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

from shapely.geometry import LineString, Point


@dataclass
class SetbackResult:
    """Outcome of setting back one approach endpoint."""

    geometry: LineString
    setback_applied_m: float
    is_short_stub: bool
    reversed_guard_tripped: bool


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
