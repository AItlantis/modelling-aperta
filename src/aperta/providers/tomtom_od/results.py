"""Normalization of Flow Matrix preview, JSON-link, and CSV results."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Any, Literal, Mapping

from .observed_od import LifecycleError

Status = Literal["WAITING", "RUNNING", "ENDED", "FAILED", "CANCELLED", "ACCEPTED", "REJECTED", "UNKNOWN"]


@dataclass(frozen=True, slots=True)
class ODLink:
    origin: int | str
    destination: int | str
    via: int | str | None
    trips: int


@dataclass(frozen=True, slots=True)
class NormalizedODResult:
    request_id: str | None
    status: Status
    lifecycle: Literal["pending", "running", "completed", "failed", "cancelled", "unknown"]
    observed_probe_trips: int | None
    provenance: str
    links: tuple[ODLink, ...]


def normalize_result(
    payload: Mapping[str, Any] | str,
    *,
    format: Literal["json", "csv"] = "json",
    region_crosswalk: Mapping[str, str] | None = None,
    index_crosswalk: Mapping[int, str] | None = None,
    accepted: bool = False,
) -> NormalizedODResult:
    if format == "csv":
        if not accepted:
            raise LifecycleError("downloaded results require an accepted preview")
        return _normalize_csv(payload if isinstance(payload, str) else str(payload), region_crosswalk)
    if not isinstance(payload, Mapping):
        raise ValueError("JSON result must be an object")
    info = payload.get("analysisInfo", {})
    if not isinstance(info, Mapping):
        raise ValueError("analysisInfo must be an object")
    result_payload = "links" in payload and not info
    if result_payload and not accepted:
        raise LifecycleError("downloaded results require an accepted preview")
    status_text = str(info.get("status", "ACCEPTED" if result_payload else "UNKNOWN")).upper()
    status: Status = status_text if status_text in {"WAITING", "RUNNING", "ENDED", "FAILED", "CANCELLED", "ACCEPTED", "REJECTED"} else "UNKNOWN"
    lifecycle = {"WAITING": "pending", "ACCEPTED": "completed", "RUNNING": "running", "ENDED": "pending", "FAILED": "failed", "REJECTED": "failed", "CANCELLED": "cancelled"}.get(status, "unknown")
    trips = info.get("tripsCounted")
    trips = int(trips) if trips is not None else None
    if trips is not None and trips < 0:
        raise ValueError("tripsCounted must be non-negative")
    links = payload.get("links", [])
    if not isinstance(links, list):
        raise ValueError("links must be an array")
    normalized_links = tuple(_link(row, index_crosswalk) for row in links)
    if trips is None and normalized_links:
        trips = sum(link.trips for link in normalized_links)
    return NormalizedODResult(str(info["id"]) if info.get("id") is not None else None, status, lifecycle, trips, "observed_probe_trips", normalized_links)


def _link(row: Any, index_crosswalk: Mapping[int, str] | None = None) -> ODLink:
    if not isinstance(row, (list, tuple)) or len(row) != 4 or not all(isinstance(v, int) for v in row) or row[3] < 0:
        raise ValueError("JSON links must be [origin, destination, via, trips]")
    if index_crosswalk is None:
        return ODLink(*row)
    mapped = []
    for index in row[:3]:
        if index not in index_crosswalk:
            raise ValueError(f"result region index is absent from the submitted crosswalk: {index}")
        mapped.append(index_crosswalk[index])
    return ODLink(mapped[0], mapped[1], mapped[2], row[3])


def _normalize_csv(text: str, region_crosswalk: Mapping[str, str] | None) -> NormalizedODResult:
    rows = csv.DictReader(io.StringIO(text))
    links = []
    for row in rows:
        try:
            trips = int(row["Trips"])
            if trips < 0:
                raise ValueError("Trips must be non-negative")
            origin = _map_region(row["Origin"], region_crosswalk)
            destination = _map_region(row["Destination"], region_crosswalk)
            links.append(ODLink(origin, destination, None, trips))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("CSV must contain Origin,Destination,Trips columns") from exc
    return NormalizedODResult(None, "ACCEPTED", "completed", sum(link.trips for link in links), "observed_probe_trips", tuple(links))


def _map_region(value: str, crosswalk: Mapping[str, str] | None) -> str:
    if crosswalk is None or value == "External":
        return value
    if value not in crosswalk:
        raise ValueError(f"result region is absent from the submitted crosswalk: {value}")
    return crosswalk[value]
