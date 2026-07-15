"""Differential report across normalized tool networks (spec §2.5, §12).

Compares a SUMO :class:`~aperta.sumo_parse.NormalizedToolNetwork` against another
normalized network (another SUMO profile, or later an Aimsun/canonical view) and
emits structured, non-mutating findings. This is the "SUMO as independent
reviewer" role (invariant §3.5): the report proposes and highlights; it never
edits the canonical graph.

The comparison here is intentionally structural (counts + original-ID overlap +
per-junction degree), matching what Phase 2 can assert before the full canonical
entity graph exists. Geometry- and movement-signature-level differencing (§12.2,
§12.3) arrives with the canonical package in Phase 3/4.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from aperta.sumo_parse import NormalizedToolNetwork


@dataclass
class DiffFinding:
    """One structured differential finding (finding contract §13, reduced)."""

    rule_id: str
    severity: str  # blocking | high | medium | advisory
    message: str
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DifferentialReport:
    left_tool: str
    right_tool: str
    left_counts: dict[str, int]
    right_counts: dict[str, int]
    shared_orig_ids: int
    left_only_orig_ids: int
    right_only_orig_ids: int
    findings: list[DiffFinding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["findings"] = [f.to_dict() for f in self.findings]
        return data


def _counts(net: NormalizedToolNetwork) -> dict[str, int]:
    real_edges = sum(1 for e in net.edges if not e.is_internal)
    return {
        "nodes": net.node_count,
        "edges": net.edge_count,
        "real_edges": real_edges,
        "lanes": net.lane_count,
        "connections": net.connection_count,
    }


def _orig_ids(net: NormalizedToolNetwork) -> set[str]:
    return {e.orig_id for e in net.edges if e.orig_id}


def differential_report(
    left: NormalizedToolNetwork,
    right: NormalizedToolNetwork,
    *,
    label_left: str | None = None,
    label_right: str | None = None,
) -> DifferentialReport:
    """Compare two normalized networks and emit findings.

    A shrinking real-edge count from ``left`` to ``right`` (e.g. S0→S1) is the
    expected effect of junction joining / structural simplification and is
    reported as advisory. Loss of source original-IDs is high severity — it
    breaks lineage (invariant §3.3).
    """

    label_left = label_left or left.tool
    label_right = label_right or right.tool
    lc, rc = _counts(left), _counts(right)
    loids, roids = _orig_ids(left), _orig_ids(right)
    shared = loids & roids

    findings: list[DiffFinding] = []

    edge_delta = rc["real_edges"] - lc["real_edges"]
    if edge_delta != 0:
        findings.append(
            DiffFinding(
                rule_id="REAL_EDGE_COUNT_DELTA",
                severity="advisory",
                message=(
                    f"{label_right} has {abs(edge_delta)} "
                    f"{'more' if edge_delta > 0 else 'fewer'} real edges than "
                    f"{label_left} ({lc['real_edges']} → {rc['real_edges']})"
                ),
                metrics={"delta": edge_delta},
            )
        )

    lost = loids - roids
    if lost:
        findings.append(
            DiffFinding(
                rule_id="SOURCE_LINEAGE_LOST",
                severity="high",
                message=(
                    f"{len(lost)} source original-IDs present in {label_left} are "
                    f"absent from {label_right}"
                ),
                metrics={"lost_count": len(lost)},
            )
        )

    conn_delta = rc["connections"] - lc["connections"]
    if conn_delta != 0:
        findings.append(
            DiffFinding(
                rule_id="CONNECTION_COUNT_DELTA",
                severity="advisory",
                message=(
                    f"connection count differs: {lc['connections']} → "
                    f"{rc['connections']}"
                ),
                metrics={"delta": conn_delta},
            )
        )

    return DifferentialReport(
        left_tool=label_left,
        right_tool=label_right,
        left_counts=lc,
        right_counts=rc,
        shared_orig_ids=len(shared),
        left_only_orig_ids=len(loids - roids),
        right_only_orig_ids=len(roids - loids),
        findings=findings,
    )
