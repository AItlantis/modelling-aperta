"""Typed and validated request models for TomTom Flow Matrix."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Any, Literal, Mapping, Sequence

from .geojson import validate_regions


class RequestValidationError(ValueError):
    """Raised when a Flow Matrix request is invalid."""


@dataclass(frozen=True, slots=True)
class DateRange:
    start_date: date
    end_date: date
    exclusions: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        if self.end_date < self.start_date:
            raise RequestValidationError("end_date must not precede start_date")
        if any(item < self.start_date or item > self.end_date for item in self.exclusions):
            raise RequestValidationError("date exclusions must be inside the date range")

    def as_dict(self) -> dict[str, Any]:
        return {
            "startDate": self.start_date.isoformat(),
            "endDate": self.end_date.isoformat(),
            "exclusions": [item.isoformat() for item in self.exclusions],
        }


@dataclass(frozen=True, slots=True)
class TimeRange:
    start_time: time
    end_time: time

    def as_dict(self) -> dict[str, str]:
        if self.start_time.second or self.start_time.microsecond or self.end_time.second or self.end_time.microsecond:
            raise RequestValidationError("time ranges must use HH:mm precision")
        if self.start_time == self.end_time and self.start_time != time(0, 0):
            raise RequestValidationError("time ranges must have non-zero duration")
        return {"startTime": self.start_time.strftime("%H:%M"), "endTime": self.end_time.strftime("%H:%M")}


@dataclass(frozen=True, slots=True)
class ODAnalysisRequest:
    """A credential-free Flow Matrix creation request."""

    name: str
    regions: Mapping[str, Any] | Sequence[Mapping[str, Any]]
    date_ranges: tuple[DateRange, ...]
    time_ranges: tuple[TimeRange, ...]
    zone_id: str
    days_of_week: tuple[str, ...] = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY")
    data_sources: str = "ALL"
    time_range_condition: Literal["WHOLE", "STARTS", "ANY_PART"] = "WHOLE"
    map_type: Literal["ORBIS", "GENESIS"] = "ORBIS"
    pass_matrix: bool = False
    trip_stats: bool = False
    aggregated_trip_stats: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise RequestValidationError("name must not be empty")
        if not self.zone_id.strip():
            raise RequestValidationError("zone_id must not be empty")
        if not self.date_ranges or not self.time_ranges:
            raise RequestValidationError("at least one date range and time range are required")
        if len(self.date_ranges) > 4 or len(self.time_ranges) > 24:
            raise RequestValidationError("TomTom allows at most four date ranges and 24 time ranges")
        if not self.days_of_week or any(day not in {"MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"} for day in self.days_of_week):
            raise RequestValidationError("days_of_week must contain valid weekday names")
        validate_regions(self.regions)
        if self.data_sources not in {"ALL_PASSENGER", "ALL_FLEET", "ALL"}:
            raise RequestValidationError("data_sources must be ALL_PASSENGER, ALL_FLEET, or ALL")
        if self.aggregated_trip_stats and not self.trip_stats:
            raise RequestValidationError("aggregated_trip_stats requires trip_stats")

    def as_payload(self) -> dict[str, Any]:
        if isinstance(self.regions, Mapping):
            regions = self.regions["features"]
        else:
            regions = list(self.regions)
        return {
            "name": self.name,
            "regions": regions,
            "dataSources": self.data_sources,
            "time": {
                "dateRanges": [item.as_dict() for item in self.date_ranges],
                "timeRanges": [item.as_dict() for item in self.time_ranges],
                "zoneId": self.zone_id,
                "timeRangeCondition": self.time_range_condition,
                "daysOfWeek": list(self.days_of_week),
            },
            "mapType": self.map_type,
            "passMatrix": self.pass_matrix,
            "tripStats": self.trip_stats,
            "aggregatedTripStats": self.aggregated_trip_stats,
        }
