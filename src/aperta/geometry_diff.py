"""Geometry comparison between two exported Aimsun networks (spec §12, P0.3).

Consumes two sets of P0.1 geometry exports (the ``.sections.geojson`` /
``.nodes.geojson`` / ``.lanes.geojson`` / ``.turns.geojson`` /
``.lane_connectors.geojson`` FeatureCollections the aconsole exporter writes) and
produces a deterministic differential report: the same structural metrics the
2026-07-14 audit computed by hand, promoted into a reusable, tested function.

Metric groups (spec §12.3):

- **counts** — sections/nodes/lanes/turns/connectors on each side;
- **bidirectional nearest** — for each side, the distance from every section
  centerline to its nearest counterpart on the other side (Hausdorff-lite:
  midpoint + endpoint sampling), summarised as mean / p95 / max;
- **endpoint near-overlap** — section endpoints closer than a threshold to
  another section's endpoint (the "6 raw" over-noding signal);
- **short sections** — sections below a length threshold (the "4 raw" signal);
- **duplicate multiplicity** — sections whose centerline is (near-)duplicated by
  another on the same side (the logical-duplicate signal);
- **lane-count delta** — total lane count difference;
- **connector match** — lane-connector count and shared (origin,dest) section
  movement signatures.

Pure: shapely + stdlib only. Reads GeoJSON dicts, so it is unit-testable with
in-memory feature collections and needs no Aimsun runtime.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, shape


# --- loading -----------------------------------------------------------------


@dataclass
class ExportedNetwork:
    """One side of the comparison: the five P0.1 FeatureCollections."""

    label: str
    sections: list[dict] = field(default_factory=list)
    nodes: list[dict] = field(default_factory=list)
    lanes: list[dict] = field(default_factory=list)
    turns: list[dict] = field(default_factory=list)
    lane_connectors: list[dict] = field(default_factory=list)

    @classmethod
    def from_prefix(cls, prefix: str | Path, label: str | None = None) -> "ExportedNetwork":
        """Load the five ``<prefix>.<kind>.geojson`` files written by P0.1."""

        prefix = Path(prefix)
        label = label or prefix.name

        def load(kind: str) -> list[dict]:
            path = prefix.with_suffix(f".{kind}.geojson")
            if not path.exists():
                return []
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("features", [])

        return cls(
            label=label,
            sections=load("sections"),
            nodes=load("nodes"),
            lanes=load("lanes"),
            turns=load("turns"),
            lane_connectors=load("lane_connectors"),
        )


# --- geometry helpers --------------------------------------------------------


def _line(feature: dict) -> LineString | None:
    geom = feature.get("geometry")
    if not geom or geom.get("type") != "LineString":
        return None
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    # drop Z for planar distance work
    return LineString([(c[0], c[1]) for c in coords])


def _endpoints(line: LineString) -> tuple[tuple[float, float], tuple[float, float]]:
    return line.coords[0], line.coords[-1]


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return ordered[int(k)]
    return ordered[lo] * (hi - k) + ordered[hi] * (k - lo)


# --- metrics -----------------------------------------------------------------


@dataclass
class GeometryDiffReport:
    left_label: str
    right_label: str
    counts: dict[str, dict[str, int]]
    bidirectional_nearest: dict[str, dict[str, float]]
    endpoint_near_overlaps: dict[str, int]
    short_sections: dict[str, int]
    duplicate_multiplicity: dict[str, int]
    lane_count_delta: int
    connector_match: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _counts(net: ExportedNetwork) -> dict[str, int]:
    return {
        "sections": len(net.sections),
        "nodes": len(net.nodes),
        "lanes": len(net.lanes),
        "turns": len(net.turns),
        "lane_connectors": len(net.lane_connectors),
    }


def _section_lines(net: ExportedNetwork) -> list[LineString]:
    return [ln for f in net.sections if (ln := _line(f)) is not None]


def _nearest_section_distances(
    lines_a: list[LineString], lines_b: list[LineString]
) -> list[float]:
    """For each line in A, distance to the nearest line in B.

    Uses an STRtree over B for near-linear scaling on city-size networks
    (spec §18.3 bounded/indexed processing); falls back to a scan if shapely's
    tree API is unavailable.
    """

    if not lines_b:
        return []
    try:
        from shapely import STRtree

        tree = STRtree(lines_b)
        dists: list[float] = []
        for la in lines_a:
            idx = tree.nearest(la)
            dists.append(la.distance(lines_b[int(idx)]))
        return dists
    except Exception:  # pragma: no cover - fallback path
        return [min(la.distance(lb) for lb in lines_b) for la in lines_a]


def _pt(coord: tuple[float, float]):
    from shapely.geometry import Point

    return Point(coord[0], coord[1])


def _summary(dists: list[float]) -> dict[str, float]:
    if not dists:
        return {"mean": 0.0, "p95": 0.0, "max": 0.0, "count": 0}
    return {
        "mean": sum(dists) / len(dists),
        "p95": _percentile(dists, 0.95),
        "max": max(dists),
        "count": len(dists),
    }


def _endpoint_near_overlaps(lines: list[LineString], tol: float) -> int:
    """Count section-endpoint pairs closer than ``tol`` but not identical.

    A near (not exact) overlap flags two nodes that should be one (over-noding);
    an exact shared endpoint is proper junction connectivity and is excluded.
    STRtree-indexed over the endpoint points for city-size scaling.
    """

    endpoints: list[tuple[float, float]] = []
    for ln in lines:
        a, b = _endpoints(ln)
        endpoints.append(a)
        endpoints.append(b)
    if not endpoints:
        return 0
    try:
        from shapely import STRtree
        from shapely.geometry import Point

        pts = [Point(x, y) for x, y in endpoints]
        tree = STRtree(pts)
        count = 0
        for i, pt in enumerate(pts):
            for j in tree.query(pt.buffer(tol)):
                j = int(j)
                if j <= i:
                    continue
                d = _dist(endpoints[i], endpoints[j])
                if 0 < d <= tol:
                    count += 1
        return count
    except Exception:  # pragma: no cover - fallback path
        count = 0
        n = len(endpoints)
        for i in range(n):
            for j in range(i + 1, n):
                if 0 < _dist(endpoints[i], endpoints[j]) <= tol:
                    count += 1
        return count


def _short_sections(lines: list[LineString], min_len: float) -> int:
    return sum(1 for ln in lines if ln.length < min_len)


def _duplicate_multiplicity(lines: list[LineString], tol: float) -> int:
    """Count sections whose centerline near-duplicates another on the same side.

    A cheap proxy: two lines of similar length whose midpoints and endpoints are
    all within ``tol`` (either orientation). Counts each duplicated line once.
    """

    flagged: set[int] = set()
    mids = [ln.interpolate(0.5, normalized=True).coords[0] for ln in lines]

    def is_dup(i: int, j: int) -> bool:
        li, lj = lines[i], lines[j]
        if abs(li.length - lj.length) > tol:
            return False
        if _dist(mids[i], mids[j]) > tol:
            return False
        ai, bi = _endpoints(li)
        aj, bj = _endpoints(lj)
        same = _dist(ai, aj) <= tol and _dist(bi, bj) <= tol
        rev = _dist(ai, bj) <= tol and _dist(bi, aj) <= tol
        return same or rev

    try:
        from shapely import STRtree
        from shapely.geometry import Point

        mid_pts = [Point(x, y) for x, y in mids]
        tree = STRtree(mid_pts)
        for i in range(len(lines)):
            if i in flagged:
                continue
            for j in tree.query(mid_pts[i].buffer(tol)):
                j = int(j)
                if j <= i or j in flagged:
                    continue
                if is_dup(i, j):
                    flagged.add(j)
    except Exception:  # pragma: no cover - fallback path
        for i in range(len(lines)):
            if i in flagged:
                continue
            for j in range(i + 1, len(lines)):
                if j not in flagged and is_dup(i, j):
                    flagged.add(j)
    return len(flagged)


def _connector_signatures(net: ExportedNetwork) -> set[tuple[Any, Any, Any, Any]]:
    """(origin_section, dest_section, origin_lane, dest_lane) movement signatures."""

    sigs: set[tuple[Any, Any, Any, Any]] = set()
    for f in net.lane_connectors:
        p = f.get("properties", {})
        sigs.add(
            (
                p.get("origin_section_id"),
                p.get("dest_section_id"),
                p.get("origin_lane"),
                p.get("dest_lane"),
            )
        )
    return sigs


def compare_networks(
    left: ExportedNetwork,
    right: ExportedNetwork,
    *,
    endpoint_tol_m: float = 0.5,
    short_section_m: float = 10.0,
    duplicate_tol_m: float = 1.0,
) -> GeometryDiffReport:
    """Compare two exported networks and produce the audit metric set (§12)."""

    la = _section_lines(left)
    lb = _section_lines(right)

    return GeometryDiffReport(
        left_label=left.label,
        right_label=right.label,
        counts={"left": _counts(left), "right": _counts(right)},
        bidirectional_nearest={
            "left_to_right": _summary(_nearest_section_distances(la, lb)),
            "right_to_left": _summary(_nearest_section_distances(lb, la)),
        },
        endpoint_near_overlaps={
            "left": _endpoint_near_overlaps(la, endpoint_tol_m),
            "right": _endpoint_near_overlaps(lb, endpoint_tol_m),
        },
        short_sections={
            "left": _short_sections(la, short_section_m),
            "right": _short_sections(lb, short_section_m),
        },
        duplicate_multiplicity={
            "left": _duplicate_multiplicity(la, duplicate_tol_m),
            "right": _duplicate_multiplicity(lb, duplicate_tol_m),
        },
        lane_count_delta=len(right.lanes) - len(left.lanes),
        connector_match={
            "left": len(left.lane_connectors),
            "right": len(right.lane_connectors),
            "shared_signatures": len(
                _connector_signatures(left) & _connector_signatures(right)
            ),
            "left_only_signatures": len(
                _connector_signatures(left) - _connector_signatures(right)
            ),
            "right_only_signatures": len(
                _connector_signatures(right) - _connector_signatures(left)
            ),
        },
    )


def write_report(report: GeometryDiffReport, path: str | Path) -> Path:
    """Persist a diff report as pretty JSON."""

    path = Path(path)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path
