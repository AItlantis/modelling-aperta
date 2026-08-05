"""Local observed O/D artifact boundary and restart-safe lifecycle state."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Literal, Mapping

Status = Literal["WAITING", "RUNNING", "ENDED", "ACCEPTED", "FAILED", "CANCELLED", "REJECTED"]
_TRANSITIONS: dict[str, set[str]] = {
    "WAITING": {"RUNNING", "FAILED", "CANCELLED"},
    "RUNNING": {"ENDED", "FAILED", "CANCELLED"},
    "ENDED": {"ACCEPTED", "REJECTED", "FAILED"},
    "ACCEPTED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
    "REJECTED": set(),
}


class LifecycleError(ValueError):
    """Raised for an invalid lifecycle transition or premature download."""


def transition_status(current: Status, next_status: Status) -> Status:
    if next_status not in _TRANSITIONS[current]:
        raise LifecycleError(f"invalid analysis transition: {current} -> {next_status}")
    return next_status


@dataclass(frozen=True, slots=True)
class AnalysisCheckpoint:
    """Persistable non-secret state used to resume polling without duplicate jobs."""

    analysis_id: str
    status: Status
    request_digest: str

    def as_dict(self) -> dict[str, str]:
        return {"analysis_id": self.analysis_id, "status": self.status, "request_digest": self.request_digest}

    @classmethod
    def from_mapping(cls, value: Mapping[str, str]) -> "AnalysisCheckpoint":
        return cls(str(value["analysis_id"]), value["status"], str(value["request_digest"]))


def assert_downloadable(status: Status) -> None:
    if status != "ACCEPTED":
        raise LifecycleError("result downloads require ACCEPTED analysis status")


def map_result_files(preview: Mapping[str, object]) -> dict[tuple[str, str], str]:
    """Map links by explicit date/time records, independent of list order."""
    info = preview.get("analysisInfo")
    status = info.get("status") if isinstance(info, Mapping) else preview.get("status", "")
    assert_downloadable(str(status))
    result: dict[tuple[str, str], str] = {}
    records = preview.get("results", [])
    if not isinstance(records, list):
        raise ValueError("preview results must be a list")
    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError("preview result record must be an object")
        date_range = record.get("dateRange")
        time_range = record.get("timeRange")
        link = record.get("tripsWholeResultLink")
        if not isinstance(date_range, Mapping) or not isinstance(time_range, Mapping) or not isinstance(link, str):
            raise ValueError("result records need dateRange, timeRange, and tripsWholeResultLink")
        key = (json.dumps(dict(date_range), sort_keys=True, separators=(",", ":")),
               json.dumps(dict(time_range), sort_keys=True, separators=(",", ":")))
        if key in result:
            raise ValueError("duplicate dateRange/timeRange result record")
        result[key] = link
    return result
