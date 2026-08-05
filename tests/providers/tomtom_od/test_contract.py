from datetime import date, time

import pytest

from aperta.providers.tomtom_od import (
    AnalysisCheckpoint,
    GeoJSONValidationError,
    LifecycleError,
    ODAnalysisRequest,
    TimeRange,
    build_dry_run_request,
    build_evidence_manifest,
    build_region_crosswalk,
    bytes_digest,
    canonical_digest,
    map_result_files,
    normalize_result,
    transition_status,
)
from aperta.providers.tomtom_od.models import DateRange, RequestValidationError


def _regions():
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "z1", "name": "Zone 1"},
                "geometry": {"type": "Polygon", "coordinates": [[[1, 1], [2, 1], [2, 2], [1, 1]]]},
            },
            {
                "type": "Feature",
                "properties": {"id": "z2", "name": "Zone 2"},
                "geometry": {"type": "Polygon", "coordinates": [[[2, 1], [3, 1], [3, 2], [2, 1]]]},
            },
        ],
    }


def _request():
    return ODAnalysisRequest(
        name="chartres-am",
        regions=_regions(),
        date_ranges=(DateRange(date(2025, 4, 7), date(2025, 4, 11)),),
        time_ranges=(TimeRange(time(7), time(10)),),
        zone_id="Europe/Paris",
        time_range_condition="STARTS",
        trip_stats=True,
        aggregated_trip_stats=True,
    )


def test_dry_run_is_canonical_and_secret_free():
    request = build_dry_run_request(_request())
    assert request.url.endswith("key=REDACTED")
    assert "TOMTOM" not in request.body
    assert request.request_digest == canonical_digest(__import__("json").loads(request.body))
    assert "dateRanges" in request.body and "timeRanges" in request.body


def test_invalid_region_and_source_are_rejected():
    with pytest.raises(GeoJSONValidationError):
        build_region_crosswalk([{"type": "Polygon", "coordinates": []}])
    with pytest.raises(RequestValidationError):
        ODAnalysisRequest(
            name="x",
            regions=_regions(),
            date_ranges=(DateRange(date(2025, 4, 7), date(2025, 4, 11), (date(2025, 4, 12),)),),
            time_ranges=(TimeRange(time(7), time(8)),),
            zone_id="Europe/Paris",
        )


def test_whole_day_and_unicode_digest_are_supported():
    request = _request()
    whole_day = ODAnalysisRequest(
        name="Île-de-France",
        regions=request.regions,
        date_ranges=request.date_ranges,
        time_ranges=(TimeRange(time(0), time(0)),),
        zone_id="Europe/Paris",
    )
    dry_run = build_dry_run_request(whole_day)
    assert "Île-de-France" in dry_run.body
    assert dry_run.request_digest == canonical_digest(__import__("json").loads(dry_run.body))


def test_lifecycle_requires_explicit_acceptance_before_download():
    assert transition_status("WAITING", "RUNNING") == "RUNNING"
    assert transition_status("RUNNING", "ENDED") == "ENDED"
    with pytest.raises(LifecycleError):
        map_result_files({"status": "ENDED", "results": []})
    assert map_result_files({"status": "ACCEPTED", "results": [{"dateRange": {"id": 1}, "timeRange": {"id": 2}, "tripsWholeResultLink": "signed-link"}]})
    with pytest.raises(LifecycleError):
        transition_status("ENDED", "RUNNING")


def test_csv_result_maps_names_and_preserves_external():
    result = normalize_result(
        "Origin,Destination,Trips\nZone 1,Zone 2,10\nZone 2,External,4\n",
        format="csv",
        region_crosswalk={"Zone 1": "z1", "Zone 2": "z2"},
        accepted=True,
    )
    assert result.observed_probe_trips == 14
    assert [(link.origin, link.destination, link.trips) for link in result.links] == [("z1", "z2", 10), ("z2", "External", 4)]
    assert result.provenance == "observed_probe_trips"


def test_evidence_manifest_is_deterministic_and_secret_free():
    manifest = build_evidence_manifest(
        request={"name": "x"},
        preview={"analysisInfo": {"id": "42", "status": "ACCEPTED"}},
        raw_result_digests={"0/0": "a" * 64},
        crosswalk_digest="crosswalk",
    )
    assert manifest["manifest_type"] == "tomtom_observed_od_evidence"
    with pytest.raises(ValueError):
        build_evidence_manifest(
            request={"name": "x", "key": "must-not-be-present"},
            preview={},
            raw_result_digests={},
            crosswalk_digest="crosswalk",
        )
    assert AnalysisCheckpoint("42", "ACCEPTED", "digest").as_dict()["analysis_id"] == "42"


def test_offline_e2e_contract_produces_approved_observed_od_artifact():
    request = _request()
    dry_run = build_dry_run_request(request)
    transition_status("WAITING", "RUNNING")
    transition_status("RUNNING", "ENDED")
    transition_status("ENDED", "ACCEPTED")
    preview = {
        "analysisInfo": {"id": "fixture-42", "status": "ACCEPTED"},
        "results": [{
            "dateRange": request.date_ranges[0].as_dict(),
            "timeRange": request.time_ranges[0].as_dict(),
            "tripsWholeResultLink": "fixture://chartres-am",
        }],
    }
    result_windows = map_result_files(preview)
    assert len(result_windows) == 1
    raw_csv = b"Origin,Destination,Trips\nZone 1,Zone 2,12\nZone 2,External,3\n"
    result = normalize_result(
        raw_csv.decode("utf-8"),
        format="csv",
        region_crosswalk={"Zone 1": "z1", "Zone 2": "z2"},
        accepted=True,
    )
    manifest = build_evidence_manifest(
        request=__import__("json").loads(dry_run.body),
        preview=preview,
        raw_result_digests={"chartres-am": bytes_digest(raw_csv)},
        crosswalk_digest=canonical_digest({"z1": "Zone 1", "z2": "Zone 2"}),
    )
    assert result.observed_probe_trips == 15
    assert manifest["request_digest"] == dry_run.request_digest
    assert manifest["raw_result_digests"]["chartres-am"]
