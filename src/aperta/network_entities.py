"""Canonical network entities and decision records (Aimsun-free).

A minimal, serializable subset of the canonical entity model from the
OSM→Aimsun/SUMO technical specification (``04-technical-specification.md`` §6).
Only the entities the Phase 0/1 structural code actually produces are modelled
here — ``CarriagewayGroup``, ``JunctionCluster``, and the ``DecisionRecord``
correction ledger. The heavier ``DirectedSegment`` / ``Lane`` / ``Movement`` /
``LaneConnector`` model is deferred until the canonical-package phase.

These are pure dataclasses with ``to_dict`` for JSON/ledger output; they carry
no geometry objects (only entity IDs and scalar evidence) so a ledger stays
diff-friendly and Aimsun-free.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


# --- controlled vocabularies -------------------------------------------------


class CarriagewayClass(str, Enum):
    """Reverse-pair / carriageway classification (spec §7.3)."""

    EXACT_DUPLICATE = "exact_duplicate"
    LOGICAL_DUPLICATE = "logical_duplicate"
    DIVIDED_PAIR = "divided_pair"
    PARALLEL_DISTINCT = "parallel_distinct"
    AMBIGUOUS = "ambiguous"


class MedianEvidence(str, Enum):
    NONE = "none"
    SOURCE = "source"
    IMAGERY = "imagery"
    EXTERNAL = "external"
    UNRESOLVED = "unresolved"


class DecisionType(str, Enum):
    """Correction ledger decision types (spec §6.9)."""

    COLLAPSE = "collapse"
    RETAIN = "retain"
    MERGE = "merge"
    SPLIT = "split"
    SETBACK = "setback"
    MOVEMENT = "movement"
    CONNECTOR = "connector"
    OVERRIDE = "override"


class ApprovalStatus(str, Enum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class JunctionType(str, Enum):
    INTERSECTION = "intersection"
    MERGE = "merge"
    DIVERGE = "diverge"
    ROUNDABOUT = "roundabout"
    GRADE_SEPARATED_COMPONENT = "grade_separated_component"


# --- entities ----------------------------------------------------------------


@dataclass
class CarriagewayGroup:
    """Physical/logical relationship among directed segments (spec §6.3)."""

    group_id: str
    member_segment_ids: list[str]
    classification: CarriagewayClass
    median_evidence: MedianEvidence = MedianEvidence.UNRESOLVED
    pairing_confidence: float = 0.0
    decision_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["classification"] = self.classification.value
        data["median_evidence"] = self.median_evidence.value
        return data


@dataclass
class JunctionCluster:
    """A consolidated junction (spec §6.4). Geometry kept as WKT strings so the
    record stays serializable and Aimsun-free."""

    junction_id: str
    member_source_nodes: list[str]
    anchor_wkt: str | None = None
    envelope_wkt: str | None = None
    junction_type: JunctionType = JunctionType.INTERSECTION
    level: int | None = None
    incoming_segments: list[str] = field(default_factory=list)
    outgoing_segments: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["junction_type"] = self.junction_type.value
        return data


@dataclass
class DecisionRecord:
    """One explainable correction (spec §6.9 / §2.4).

    Every automated correction must record inputs, rule, evidence, confidence,
    approval status and resulting mappings. This is the ledger row.
    """

    decision_id: str
    decision_type: DecisionType
    inputs: list[str]
    outputs: list[str]
    rule_id: str
    evidence_refs: list[str]
    confidence: float
    approval_status: ApprovalStatus = ApprovalStatus.PROPOSED
    approved_by: str | None = None
    reason: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["decision_type"] = self.decision_type.value
        data["approval_status"] = self.approval_status.value
        return data


def ledger_to_dicts(records: list[DecisionRecord]) -> list[dict[str, Any]]:
    """Serialize a list of decision records for JSON output."""

    return [record.to_dict() for record in records]


# --- remaining canonical entities (spec §6.1, §6.2, §6.5-§6.7, §6.10) --------
#
# These complete the entity model for the Network Evidence Package (P3.1). They
# keep geometry as WKT strings so a package stays JSON/Parquet-serializable and
# free of live shapely/Aimsun objects.


class LaneOrdinalConvention(str, Enum):
    """How lane ordinals are counted (spec §6.5). Both are stored to avoid
    Aimsun/SUMO index-direction ambiguity."""

    FROM_LEFT = "from_left"
    FROM_RIGHT = "from_right"


class MovementClass(str, Enum):
    """Movement turn class (spec §6.6)."""

    LEFT = "left"
    THROUGH = "through"
    RIGHT = "right"
    MERGE = "merge"
    DIVERGE = "diverge"
    UTURN = "uturn"
    OTHER = "other"


class EntityStatus(str, Enum):
    CANDIDATE = "candidate"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass
class SourceFeature:
    """Immutable source (OSM) object (spec §6.1)."""

    source_feature_id: str  # e.g. "osm:way:123"
    source_type: str  # node / way / relation
    tags: dict[str, Any] = field(default_factory=dict)
    version: int | None = None
    geometry_wkt: str | None = None
    source_digest: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DirectedSegment:
    """One directed travel segment (spec §6.2)."""

    segment_id: str
    source_refs: list[str]
    from_junction_id: str | None
    to_junction_id: str | None
    centerline_wkt: str | None
    travel_direction: str
    road_class: str
    carriageway_group_id: str | None = None
    lane_count: int | None = None
    speed: float | None = None
    permissions: list[str] = field(default_factory=list)
    status: EntityStatus = EntityStatus.ACCEPTED
    confidence: float = 1.0
    decision_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass
class Lane:
    """A lane on a directed segment (spec §6.5). Both ordinal conventions kept."""

    lane_id: str
    segment_id: str
    ordinal_from_left: int
    ordinal_from_right: int
    width: float | None = None
    centerline_wkt: str | None = None
    turn_indications: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    source_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Movement:
    """An allowed/forbidden movement through a junction (spec §6.6)."""

    movement_id: str  # signature-based
    junction_id: str
    from_segment_id: str
    to_segment_id: str
    movement_class: MovementClass
    allowed: bool = True
    restriction_refs: list[str] = field(default_factory=list)
    geometry_corridor_wkt: str | None = None
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["movement_class"] = self.movement_class.value
        return data


@dataclass
class LaneConnector:
    """A lane-to-lane connector within a movement (spec §6.7)."""

    connector_id: str
    movement_id: str
    from_lane_id: str
    to_lane_id: str
    curve_wkt: str | None = None
    curve_method: str = "bezier"
    endpoint_gap_start: float | None = None
    endpoint_gap_end: float | None = None
    tangent_error_start: float | None = None
    tangent_error_end: float | None = None
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExportMapping:
    """Canonical→target (aimsun/sumo) object mapping (spec §6.10)."""

    canonical_id: str
    target: str  # aimsun / sumo
    target_type: str  # section/edge/lane/turn/...
    target_id: str
    export_run_id: str | None = None
    derived: bool = False
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
