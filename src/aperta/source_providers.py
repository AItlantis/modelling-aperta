"""Explicit Chartres and Tanger-Med source-provider adapters.

These adapters are intentionally offline: acquisition/download is controlled by
the caller, while this module makes provider and geography choices explicit
before normalized artifacts enter the PSP pipeline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .source_geography import merge_activity_facts, normalize_source_geography, write_source_geography_artifacts


def normalize_chartres_source(
    geography: str | Path | dict[str, Any],
    *,
    geography_type: str,
    id_field: str,
    activity_rows: list[dict[str, Any]] | None = None,
    activity_fields: tuple[str, ...] = (),
    vintage: str | int | None = None,
    crs: str,
    source_url: str | None = None,
) -> dict[str, Any]:
    """Normalize the finest supplied INSEE-compatible Chartres geography.

    ``geography_type`` is deliberately caller-supplied: IRIS is the fallback
    only when no finer authoritative geography is available, and no H30 label
    is required by the contract.
    """
    artifacts = normalize_source_geography(
        geography,
        provider="INSEE",
        geography_type=geography_type,
        id_field=id_field,
        vintage=vintage,
        crs=crs,
        source_name="Chartres INSEE activity geography",
        source_url=source_url,
        activity_fields=activity_fields,
    )
    return merge_activity_facts(artifacts, activity_rows, indicator_fields=activity_fields) if activity_rows is not None else artifacts


def normalize_tanger_med_source(
    geography: str | Path | dict[str, Any],
    *,
    geography_type: str,
    id_field: str,
    activity_rows: list[dict[str, Any]] | None = None,
    activity_fields: tuple[str, ...] = (),
    vintage: str | int | None = None,
    crs: str,
    provider: str = "HCP",
    source_url: str | None = None,
) -> dict[str, Any]:
    """Normalize one HCP or Tanger-Med operational geography layer.

    Callers may invoke this once for HCP douar/commune units and once for
    Tanger-Med Authority operational polygons, then review/merge the resulting
    layers before producing the final model-zone geography.
    """
    artifacts = normalize_source_geography(
        geography,
        provider=provider,
        geography_type=geography_type,
        id_field=id_field,
        vintage=vintage,
        crs=crs,
        source_name="Tanger-Med source geography",
        source_url=source_url,
        activity_fields=activity_fields,
    )
    return merge_activity_facts(artifacts, activity_rows, indicator_fields=activity_fields) if activity_rows is not None else artifacts


__all__ = ["normalize_chartres_source", "normalize_tanger_med_source", "write_source_geography_artifacts"]
