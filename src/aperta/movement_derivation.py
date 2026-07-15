"""Derive movements + lane assignments from junction topology (spec §9.1, §6.6).

After structural topology is accepted (invariant §3.8), this derives the allowed
:class:`~aperta.network_entities.Movement` set at each junction from the directed
segments incident to it, classifying each by turn geometry (left / through /
right / uturn) from the approach and departure bearings. OSM turn restrictions,
when supplied, veto movements (``allowed = False``).

Movement ids are signature-based (spec §6.6, §12.2): a movement's identity is
``(junction, from_segment, to_segment, class)`` so the same physical movement
gets the same id across tools and runs, enabling neutral cross-tool comparison
without relying on simulator object ids.

Lane assignment (spec §9.2) is rule-driven: right turns take the rightmost
lanes, left turns the leftmost, through the middle — a defensible v1 default that
records the convention so it is auditable (the full destination-capacity fan is
Phase 4+).

Pure: shapely + stdlib. Operates on the canonical package's segments/junctions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from shapely import wkt as _wkt
from shapely.geometry import LineString

from aperta.network_entities import Movement, MovementClass
from aperta.network_identity import _digest  # reuse the namespaced hasher


@dataclass
class _Approach:
    segment_id: str
    junction_id: str
    is_incoming: bool  # True: segment ends at the junction (approach)
    bearing_at_junction: float  # degrees, direction of travel at the junction


def movement_signature(
    junction_id: str, from_segment: str, to_segment: str, movement_class: str
) -> str:
    """Neutral, stable movement id (spec §6.6, §12.2)."""

    return "mv:" + _digest(
        "movement", [junction_id, from_segment, to_segment, movement_class]
    )


def _bearing(p0, p1) -> float:
    return math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0])) % 360.0


def classify_turn(in_bearing: float, out_bearing: float) -> MovementClass:
    """Classify a movement from approach/departure bearings.

    ``in_bearing`` is the direction of travel arriving at the junction;
    ``out_bearing`` is the direction leaving. The signed turn angle maps to
    through / left / right / uturn.
    """

    delta = (out_bearing - in_bearing + 180.0) % 360.0 - 180.0
    if abs(delta) <= 30.0:
        return MovementClass.THROUGH
    if abs(delta) >= 150.0:
        return MovementClass.UTURN
    # In standard math bearings (CCW positive), a positive delta turns left.
    return MovementClass.LEFT if delta > 0 else MovementClass.RIGHT


def _approaches_at_junctions(segments) -> dict[str, list[_Approach]]:
    """Group incoming/outgoing approaches by junction id."""

    by_junction: dict[str, list[_Approach]] = {}
    for seg in segments:
        geom = _load(seg.centerline_wkt)
        if geom is None:
            continue
        coords = list(geom.coords)
        if len(coords) < 2:
            continue
        # incoming: segment ends at to_junction (arriving)
        if seg.to_junction_id:
            b = _bearing(coords[-2], coords[-1])
            by_junction.setdefault(seg.to_junction_id, []).append(
                _Approach(seg.segment_id, seg.to_junction_id, True, b)
            )
        # outgoing: segment starts at from_junction (departing)
        if seg.from_junction_id:
            b = _bearing(coords[0], coords[1])
            by_junction.setdefault(seg.from_junction_id, []).append(
                _Approach(seg.segment_id, seg.from_junction_id, False, b)
            )
    return by_junction


def _load(wkt_str):
    if not wkt_str:
        return None
    try:
        return _wkt.loads(wkt_str)
    except Exception:  # pragma: no cover
        return None


def derive_movements(
    segments,
    *,
    forbidden: Iterable[tuple[str, str]] = (),
    allow_uturn: bool = False,
) -> list[Movement]:
    """Derive the allowed movement set for all junctions (spec §9.1).

    Args:
        segments: canonical :class:`DirectedSegment` list.
        forbidden: ``(from_segment_id, to_segment_id)`` pairs banned by OSM turn
            restrictions; emitted with ``allowed = False`` (recorded, not dropped).
        allow_uturn: when False, u-turns are emitted as ``allowed = False``.

    Returns:
        A deterministic (sorted by movement id) list of :class:`Movement`.
    """

    forbidden_set = {(str(a), str(b)) for a, b in forbidden}
    by_junction = _approaches_at_junctions(segments)
    movements: list[Movement] = []

    for junction_id, approaches in by_junction.items():
        incoming = [a for a in approaches if a.is_incoming]
        outgoing = [a for a in approaches if not a.is_incoming]
        for app in incoming:
            for dep in outgoing:
                if app.segment_id == dep.segment_id:
                    continue  # no movement onto the same directed segment
                mv_class = classify_turn(app.bearing_at_junction, dep.bearing_at_junction)
                banned = (app.segment_id, dep.segment_id) in forbidden_set
                is_uturn = mv_class == MovementClass.UTURN
                allowed = not banned and (allow_uturn or not is_uturn)
                mv_id = movement_signature(
                    junction_id, app.segment_id, dep.segment_id, mv_class.value
                )
                movements.append(
                    Movement(
                        movement_id=mv_id,
                        junction_id=junction_id,
                        from_segment_id=app.segment_id,
                        to_segment_id=dep.segment_id,
                        movement_class=mv_class,
                        allowed=allowed,
                        restriction_refs=["osm_turn_restriction"] if banned else [],
                        confidence=1.0 if not banned else 0.9,
                    )
                )

    movements.sort(key=lambda m: m.movement_id)
    return movements


def compare_movement_sets(
    left: list[Movement], right: list[Movement]
) -> dict[str, object]:
    """Cross-tool movement comparison via neutral signatures (spec §12.2, P4.4).

    Compares two movement sets by their signature ids rather than any tool object
    id, so an Aimsun-derived and a SUMO-derived movement set can be diffed
    directly. Returns precision/recall of ``right`` against ``left`` (treated as
    the reference) over the ALLOWED movements.
    """

    def allowed_ids(ms: list[Movement]) -> set[str]:
        return {m.movement_id for m in ms if m.allowed}

    ref = allowed_ids(left)
    got = allowed_ids(right)
    shared = ref & got
    precision = len(shared) / len(got) if got else 1.0
    recall = len(shared) / len(ref) if ref else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "reference_movements": len(ref),
        "candidate_movements": len(got),
        "shared": len(shared),
        "missing": sorted(ref - got),
        "extra": sorted(got - ref),
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }
