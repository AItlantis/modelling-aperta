from datetime import date, time

import pytest

from aperta.providers.tomtom_od import (
    AnalysisCheckpoint,
    DateRange,
    LifecycleError,
    ODAnalysisRequest,
    TimeRange,
    build_dry_run_request,
    build_region_crosswalk,
    map_result_files,
    normalize_result,
    transition_status,
)


def regions():
    return [{"type": "Feature", "properties": {"id": "a", "name": "A"},
             "geometry": {"type": "Polygon", "coordinates": [[[1, 2], [2, 2], [2, 3], [1, 2]]]}}]


def request():
    return ODAnalysisRequest("demo", regions(), (DateRange(date(2026, 1, 1), date(2026, 1, 2)),),
                             (TimeRange(time(7), time(9)),), "UTC", trip_stats=True,
                             aggregated_trip_stats=True)


def test_official_payload_digest_and_redaction():
    dry = build_dry_run_request(request())
    assert '"origin"' not in dry.body
    assert all(field in dry.body for field in ("name", "regions", "dataSources", "dateRanges",
                                                "timeRanges", "zoneId", "timeRangeCondition",
                                                "mapType", "passMatrix", "tripStats", "aggregatedTripStats"))
    assert "REDACTED" in dry.url and len(dry.request_digest) == 64


def test_lifecycle_requires_ended_then_accepted_and_download_gate():
    assert transition_status("WAITING", "RUNNING") == "RUNNING"
    assert transition_status("RUNNING", "ENDED") == "ENDED"
    assert transition_status("ENDED", "ACCEPTED") == "ACCEPTED"
    with pytest.raises(LifecycleError):
        transition_status("RUNNING", "ACCEPTED")
    with pytest.raises(LifecycleError):
        map_result_files({"status": "ENDED", "results": []})


def test_checkpoint_is_secret_free_and_restartable():
    checkpoint = AnalysisCheckpoint("123", "ENDED", "a" * 64)
    assert AnalysisCheckpoint.from_mapping(checkpoint.as_dict()) == checkpoint
    assert "key" not in str(checkpoint.as_dict()).lower()


def test_preview_files_are_keyed_by_explicit_windows():
    preview = {"status": "ACCEPTED", "results": [
        {"dateRange": {"startDate": "2026-01-02", "endDate": "2026-01-03"},
         "timeRange": {"startTime": "09:00", "endTime": "10:00"}, "tripsWholeResultLink": "b"},
        {"dateRange": {"startDate": "2026-01-01", "endDate": "2026-01-02"},
         "timeRange": {"startTime": "07:00", "endTime": "08:00"}, "tripsWholeResultLink": "a"},
    ]}
    assert len(map_result_files(preview)) == 2


def test_json_and_csv_results_normalize():
    json_result = normalize_result({"analysisInfo": {"id": "x", "status": "ACCEPTED",
                                                        "tripsCounted": "3"},
                                    "links": [[0, 0, 0, 3]]}, accepted=True,
                                   index_crosswalk={0: "a"})
    assert json_result.links[0].trips == 3
    csv_result = normalize_result("Origin,Destination,Trips\nA,B,4\n", format="csv", accepted=True)
    assert csv_result.links[0].origin == "A" and csv_result.links[0].trips == 4


def test_region_crosswalk_is_unique_and_reversible():
    assert build_region_crosswalk(regions()) == (("a", "A"),)
    duplicate = regions() + regions()
    with pytest.raises(ValueError):
        build_region_crosswalk(duplicate)
