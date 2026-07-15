"""Imagery hotspot scoring + evidence-only integration (spec §14, Phase 5).

Imagery is the LAST resort (guiding principle §2.7): it resolves only cases that
remain ambiguous after source, canonical and differential QA. This module
provides the governance scaffold around that — WITHOUT any actual imagery or CV
(licensing + data are out of scope here, spec P5.2/DG3):

- :func:`score_hotspots` ranks locations for imagery review from non-imagery QA
  signals (duplicate ambiguity, tool disagreement, missing lane tags, failed
  Aimsun/SUMO gates) — a hotspot is never selected by imagery itself (§14.1);
- :class:`EvidenceObservation` / :func:`make_observation` record an imagery
  claim with its mandatory provenance (date, source, licence, accuracy,
  confidence, §6.8, §14.1) — and remain ``proposed`` until reviewed;
- :func:`review_observation` is the approval gate: a low-confidence observation
  can never be auto-applied (§14, DG3), and applying one emits a
  :class:`DecisionRecord` rather than mutating geometry directly (invariant §3.9).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any

from aperta.network_entities import (
    ApprovalStatus,
    DecisionRecord,
    DecisionType,
)
from aperta.network_identity import decision_id


class ClaimType(str, Enum):
    """Imagery claim types supported in v1 (spec §14.2)."""

    ROAD_ENVELOPE = "road_envelope"
    MEDIAN = "median"
    TRAFFIC_ISLAND = "traffic_island"
    LANE_BOUNDARY = "lane_boundary"
    STOP_LINE = "stop_line"
    TURN_ARROW = "turn_arrow"
    SLIP_ROAD = "slip_road"


# Claims imagery may NEVER assert as sole source (spec §14.3).
_FORBIDDEN_SOLE_SOURCE = {
    "legal_turn_restriction",
    "signal_phase",
    "reversible_lane_schedule",
    "vehicle_class_restriction",
    "actual_traffic_trajectory",
}


@dataclass
class HotspotSignal:
    """One non-imagery QA signal contributing to a hotspot score (spec §5.1)."""

    location_id: str
    duplicate_ambiguity: float = 0.0     # 0..1
    tool_disagreement: float = 0.0       # 0..1
    missing_lane_tags: float = 0.0       # 0..1
    junction_complexity: float = 0.0     # 0..1
    grade_uncertainty: float = 0.0       # 0..1
    failed_aimsun_gate: bool = False
    failed_sumo_gate: bool = False


@dataclass
class Hotspot:
    location_id: str
    score: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_WEIGHTS = {
    "duplicate_ambiguity": 1.0,
    "tool_disagreement": 1.0,
    "missing_lane_tags": 0.6,
    "junction_complexity": 0.5,
    "grade_uncertainty": 0.8,
}
_GATE_WEIGHT = 1.0


def score_hotspots(
    signals: list[HotspotSignal], *, min_score: float = 0.0
) -> list[Hotspot]:
    """Rank locations for imagery review from non-imagery QA signals (§14.1).

    A hotspot's score is a weighted sum of its QA signals; failed Aimsun/SUMO
    gates add a fixed weight and a reason. Returns hotspots sorted by descending
    score (ties broken by location id for determinism), filtered to ``min_score``.
    """

    hotspots: list[Hotspot] = []
    for sig in signals:
        score = 0.0
        reasons: list[str] = []
        for field_name, weight in _WEIGHTS.items():
            value = float(getattr(sig, field_name))
            if value > 0:
                score += value * weight
                reasons.append(field_name)
        if sig.failed_aimsun_gate:
            score += _GATE_WEIGHT
            reasons.append("failed_aimsun_gate")
        if sig.failed_sumo_gate:
            score += _GATE_WEIGHT
            reasons.append("failed_sumo_gate")
        if score >= min_score:
            hotspots.append(Hotspot(sig.location_id, round(score, 4), reasons))
    hotspots.sort(key=lambda h: (-h.score, h.location_id))
    return hotspots


@dataclass
class EvidenceObservation:
    """An imagery-derived observation (spec §6.8). Proposed until reviewed."""

    observation_id: str
    hotspot_id: str
    claim_type: ClaimType
    value: dict[str, Any]
    observed_at: str            # acquisition/dataset date -- REQUIRED (§14.1)
    source: str                 # provider -- REQUIRED
    licence: str                # licence id -- REQUIRED
    positional_accuracy_m: float
    confidence: float
    approval_status: ApprovalStatus = ApprovalStatus.PROPOSED
    geometry_wkt: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["claim_type"] = self.claim_type.value
        data["approval_status"] = self.approval_status.value
        return data


class ImageryProvenanceError(ValueError):
    """Raised when an imagery observation is missing mandatory provenance."""


def make_observation(
    observation_id: str,
    hotspot_id: str,
    claim_type: ClaimType,
    value: dict[str, Any],
    *,
    observed_at: str,
    source: str,
    licence: str,
    positional_accuracy_m: float,
    confidence: float,
    geometry_wkt: str | None = None,
) -> EvidenceObservation:
    """Create a proposed observation, enforcing mandatory provenance (§14.1).

    Every imagery observation MUST carry an acquisition date, source, licence and
    positional accuracy; missing any raises. The observation is always created
    ``proposed`` — imagery output never enters accepted geometry directly (§3.9).
    """

    if not observed_at or not source or not licence:
        raise ImageryProvenanceError(
            "imagery observation requires observed_at, source and licence"
        )
    if positional_accuracy_m <= 0:
        raise ImageryProvenanceError("positional_accuracy_m must be > 0")
    # §14.3: imagery may never be the sole source for a legal/operational claim.
    if str(claim_type) in _FORBIDDEN_SOLE_SOURCE or (
        isinstance(claim_type, str) and claim_type in _FORBIDDEN_SOLE_SOURCE
    ):
        raise ImageryProvenanceError(
            f"imagery cannot be the sole source for claim {claim_type!r} (§14.3)"
        )
    return EvidenceObservation(
        observation_id=observation_id,
        hotspot_id=hotspot_id,
        claim_type=claim_type,
        value=value,
        observed_at=observed_at,
        source=source,
        licence=licence,
        positional_accuracy_m=positional_accuracy_m,
        confidence=confidence,
        geometry_wkt=geometry_wkt,
    )


def review_observation(
    observation: EvidenceObservation,
    *,
    approve: bool,
    reviewer: str,
    min_confidence: float = 0.6,
) -> DecisionRecord:
    """Apply the human review gate to an imagery observation (spec §14, DG3).

    A low-confidence observation (< ``min_confidence``) can NEVER be
    auto-approved: approving one raises. Approval/rejection is recorded as a
    :class:`DecisionRecord` (evidence -> decision), never as a direct geometry
    mutation (invariant §3.9).
    """

    if approve and observation.confidence < min_confidence:
        raise ImageryProvenanceError(
            f"cannot approve low-confidence observation "
            f"({observation.confidence} < {min_confidence})"
        )
    observation.approval_status = (
        ApprovalStatus.ACCEPTED if approve else ApprovalStatus.REJECTED
    )
    rule_id = "IMAGERY_REVIEW_V1"
    return DecisionRecord(
        decision_id=decision_id(DecisionType.OVERRIDE.value, [observation.observation_id], rule_id),
        decision_type=DecisionType.OVERRIDE,
        inputs=[observation.observation_id],
        outputs=[],
        rule_id=rule_id,
        evidence_refs=[f"imagery:{observation.source}", f"licence:{observation.licence}"],
        confidence=observation.confidence,
        approval_status=observation.approval_status,
        approved_by=reviewer,
        reason=f"imagery {observation.claim_type.value} {observation.approval_status.value}",
    )
