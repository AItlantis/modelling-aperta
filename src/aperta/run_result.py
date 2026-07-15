"""Run result + finding contract for the network-prep pipeline (spec §13, §19).

Defines the structured result a completed run returns (spec §19) and the finding
contract (spec §13) that carries blocking/advisory issues. A run is:

- ``success`` when it produced all expected outputs with no blocking findings;
- ``partial`` when some declared outputs succeeded and others were unavailable
  for a *recoverable* reason (e.g. SUMO/Aimsun runtime absent) — the run still
  emits its QA artifacts and a clear recovery action (spec §18.4, §19);
- ``failed`` when a blocking finding prevents a usable result.

The status is DERIVED from the findings + produced outputs, so it can never
disagree with them. Everything here is pure/serializable — no runtime deps.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class Severity(str, Enum):
    BLOCKING = "blocking"
    HIGH = "high"
    MEDIUM = "medium"
    ADVISORY = "advisory"


class RunStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass
class Finding:
    """Structured finding (spec §13)."""

    finding_id: str
    stage: str  # canonical | aimsun | sumo | differential | imagery
    rule_id: str
    severity: Severity
    message: str
    entity_ids: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    evidence_refs: list[str] = field(default_factory=list)
    suggested_operations: list[str] = field(default_factory=list)
    requires_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        return data


@dataclass
class RunResult:
    """The structured result of a network-prep run (spec §19)."""

    canonical_digest: str | None = None
    source_digest: str | None = None
    outputs: dict[str, str | None] = field(default_factory=dict)
    expected_outputs: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tool_versions: dict[str, str] = field(default_factory=dict)

    # --- derived status ------------------------------------------------------

    @property
    def blocking_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == Severity.BLOCKING]

    @property
    def missing_outputs(self) -> list[str]:
        return [
            name
            for name in self.expected_outputs
            if not self.outputs.get(name)
        ]

    @property
    def status(self) -> RunStatus:
        """Derive status from findings + produced outputs (never set directly).

        - any blocking finding -> failed;
        - all expected outputs present -> success;
        - some (but not all) expected outputs present -> partial;
        - no expected outputs present -> failed.
        """

        if self.blocking_findings:
            return RunStatus.FAILED
        missing = self.missing_outputs
        if not missing:
            return RunStatus.SUCCESS
        produced = [n for n in self.expected_outputs if self.outputs.get(n)]
        return RunStatus.PARTIAL if produced else RunStatus.FAILED

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "canonical_digest": self.canonical_digest,
            "source_digest": self.source_digest,
            "outputs": self.outputs,
            "expected_outputs": self.expected_outputs,
            "missing_outputs": self.missing_outputs,
            "metrics": {
                "blocking_findings": len(self.blocking_findings),
                "total_findings": len(self.findings),
                **self.metrics,
            },
            "findings": [f.to_dict() for f in self.findings],
            "warnings": self.warnings,
            "tool_versions": self.tool_versions,
        }

    # --- convenience builders ------------------------------------------------

    def add_finding(self, finding: Finding) -> "RunResult":
        self.findings.append(finding)
        return self

    def set_output(self, name: str, path: str | None) -> "RunResult":
        self.outputs[name] = path
        return self


def blocking(finding_id: str, stage: str, rule_id: str, message: str, **kw: Any) -> Finding:
    """Shorthand for a blocking finding (spec §13 examples)."""

    return Finding(finding_id, stage, rule_id, Severity.BLOCKING, message, **kw)


def advisory(finding_id: str, stage: str, rule_id: str, message: str, **kw: Any) -> Finding:
    """Shorthand for an advisory finding."""

    return Finding(finding_id, stage, rule_id, Severity.ADVISORY, message, **kw)
