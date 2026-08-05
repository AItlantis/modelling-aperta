"""Bounded, credential-safe foundation for TomTom O/D analysis."""

from .client import LiveAPINotSupported, TomTomODClient
from .geojson import GeoJSONValidationError, build_region_crosswalk, validate_region, validate_regions
from .models import DateRange, ODAnalysisRequest, RequestValidationError, TimeRange
from .requests import build_dry_run_request
from .results import NormalizedODResult, normalize_result
from .observed_od import (
    AnalysisCheckpoint,
    LifecycleError,
    assert_downloadable,
    map_result_files,
    transition_status,
)
from .evidence import build_evidence_manifest, bytes_digest, canonical_digest, canonical_json_bytes

__all__ = [
    "GeoJSONValidationError",
    "DateRange",
    "LiveAPINotSupported",
    "NormalizedODResult",
    "ODAnalysisRequest",
    "RequestValidationError",
    "TimeRange",
    "TomTomODClient",
    "build_dry_run_request",
    "normalize_result",
    "validate_region",
    "validate_regions",
    "build_region_crosswalk",
    "AnalysisCheckpoint",
    "LifecycleError",
    "assert_downloadable",
    "map_result_files",
    "transition_status",
    "build_evidence_manifest",
    "bytes_digest",
    "canonical_digest",
    "canonical_json_bytes",
]
