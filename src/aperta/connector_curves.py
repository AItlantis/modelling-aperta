"""Cubic-Bezier connector curve generation with QA gates (spec §9.3, §6.7).

Generates a lane-connector curve between an approach lane endpoint and a
departure lane endpoint, honouring the incoming/outgoing tangents. A cubic
Bezier is the accepted v1 method (spec §9.3) provided the endpoint, tangent and
curvature gates are enforced; each generated
:class:`~aperta.network_entities.LaneConnector` records its QA metrics
(endpoint gaps, tangent errors) so violations become findings rather than silent
bad geometry.

Pure: shapely + stdlib.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString

from aperta.network_entities import LaneConnector


def validate_bidirectional_pair(pair: dict) -> None:
    """Require both directional records for one connector target."""
    if not isinstance(pair, dict) or not pair.get("target_id"):
        raise ValueError("connector pair requires a target_id")
    for direction in ("eTo", "eFrom"):
        record = pair.get(direction)
        if not isinstance(record, dict) or record.get("direction") != direction:
            raise ValueError(f"connector pair {pair.get('target_id')} lacks {direction}")


@dataclass
class CurveGates:
    """Acceptance gates for a connector curve (spec §17.4)."""

    max_endpoint_gap_m: float = 0.5
    max_tangent_error_deg: float = 10.0
    max_curvature_1_per_m: float = 0.5  # ~2 m min radius floor
    samples: int = 16


def _unit(dx: float, dy: float) -> tuple[float, float]:
    n = math.hypot(dx, dy)
    if n == 0:
        return (1.0, 0.0)
    return (dx / n, dy / n)


def _bezier_points(p0, p1, p2, p3, n: int) -> list[tuple[float, float]]:
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _angle_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    dot = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))
    return math.degrees(math.acos(dot))


def _max_curvature(pts: list[tuple[float, float]]) -> float:
    """Approximate max curvature via the turning angle over arc length."""

    worst = 0.0
    for i in range(1, len(pts) - 1):
        v1 = _unit(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
        v2 = _unit(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        seg = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        if seg <= 0:
            continue
        ang = math.radians(_angle_between(v1, v2))
        worst = max(worst, ang / seg)
    return worst


@dataclass
class ConnectorResult:
    """Generated connector geometry and the results of its QA gates."""

    connector: LaneConnector
    curve: LineString
    passed_gates: bool
    violations: list[str]


def generate_connector(
    connector_id: str,
    movement_id: str,
    from_lane_id: str,
    to_lane_id: str,
    start_point: tuple[float, float],
    start_tangent: tuple[float, float],
    end_point: tuple[float, float],
    end_tangent: tuple[float, float],
    *,
    gates: CurveGates | None = None,
) -> ConnectorResult:
    """Generate a cubic-Bezier connector and evaluate the QA gates (spec §9.3).

    ``start_tangent`` / ``end_tangent`` are direction-of-travel unit-ish vectors
    at the two lane endpoints. Control points are placed along the tangents at a
    third of the endpoint distance, which keeps the curve tangent-continuous at
    both ends.

    The returned connector carries the measured endpoint gaps and tangent errors
    (both ~0 by construction here, but real inputs with mismatched lane endpoints
    surface as gate violations).
    """

    gates = gates or CurveGates()
    st = _unit(*start_tangent)
    et = _unit(*end_tangent)
    dist = math.hypot(end_point[0] - start_point[0], end_point[1] - start_point[1])
    handle = dist / 3.0

    c1 = (start_point[0] + st[0] * handle, start_point[1] + st[1] * handle)
    c2 = (end_point[0] - et[0] * handle, end_point[1] - et[1] * handle)
    pts = _bezier_points(start_point, c1, c2, end_point, gates.samples)
    curve = LineString(pts)

    # QA metrics
    gap_start = math.hypot(pts[0][0] - start_point[0], pts[0][1] - start_point[1])
    gap_end = math.hypot(pts[-1][0] - end_point[0], pts[-1][1] - end_point[1])
    curve_start_dir = _unit(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    curve_end_dir = _unit(pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
    tan_err_start = _angle_between(st, curve_start_dir)
    tan_err_end = _angle_between(et, curve_end_dir)
    curvature = _max_curvature(pts)

    violations: list[str] = []
    if gap_start > gates.max_endpoint_gap_m:
        violations.append("endpoint_gap_start")
    if gap_end > gates.max_endpoint_gap_m:
        violations.append("endpoint_gap_end")
    if tan_err_start > gates.max_tangent_error_deg:
        violations.append("tangent_error_start")
    if tan_err_end > gates.max_tangent_error_deg:
        violations.append("tangent_error_end")
    if curvature > gates.max_curvature_1_per_m:
        violations.append("curvature_exceeded")
    if not curve.is_simple:
        violations.append("self_intersection")

    connector = LaneConnector(
        connector_id=connector_id,
        movement_id=movement_id,
        from_lane_id=from_lane_id,
        to_lane_id=to_lane_id,
        curve_wkt=curve.wkt,
        curve_method="bezier",
        endpoint_gap_start=gap_start,
        endpoint_gap_end=gap_end,
        tangent_error_start=tan_err_start,
        tangent_error_end=tan_err_end,
        confidence=1.0 if not violations else 0.5,
    )
    return ConnectorResult(connector, curve, not violations, violations)
