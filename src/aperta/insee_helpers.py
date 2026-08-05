"""Helpers for fetching and flattening INSEE Melodi data.

The functions in this module are intentionally small wrappers around the
public Melodi API:

* fetch JSON payloads with explicit, injectable HTTP sessions;
* flatten observation responses into plain pandas DataFrames;
* parse Melodi geography identifiers while preserving string codes.

`requests` is an optional dependency (`aperta[insee]` or `aperta[examples]`)
and is imported lazily by the fetch helpers.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

import pandas as pd

MELODI_BASE_URL = "https://api.insee.fr/melodi"


class MelodiPaginationError(RuntimeError):
    """A page could not be fetched; no incomplete result is returned."""

    def __init__(self, message: str, *, page: int, pages: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.page = page
        self.pages = pages


def fetch_melodi_catalog(
    *,
    session: Any | None = None,
    base_url: str = MELODI_BASE_URL,
    timeout: float = 30,
) -> dict[str, Any]:
    """Fetch the Melodi dataset catalog.

    Args:
        session: Optional object with a `get(url, params=..., timeout=...)`
            method. Defaults to the `requests` module.
        base_url: Melodi API root.
        timeout: Request timeout in seconds.

    Returns:
        Parsed JSON response.
    """
    return _get_json("/catalog/all", session=session, base_url=base_url, timeout=timeout)


def fetch_melodi_dataset(
    dataset_id: str,
    filters: Mapping[str, str | Sequence[str]] | None = None,
    *,
    max_result: int | None = None,
    total_count: bool = False,
    page: int | None = None,
    session: Any | None = None,
    base_url: str = MELODI_BASE_URL,
    timeout: float = 30,
) -> dict[str, Any]:
    """Fetch a filtered Melodi dataset page as JSON.

    Multi-value filters are represented by repeated query parameters, e.g.
    `GEO=DEP-44&GEO=DEP-75`. Automatic pagination is intentionally not
    performed in v1; pass `page` explicitly to request a specific page.

    Args:
        dataset_id: Melodi dataset identifier such as
            `DS_POPULATIONS_REFERENCE`.
        filters: Mapping from dimension names to scalar strings or sequences
            of strings.
        max_result: Optional `maxResult` query parameter.
        total_count: Whether to request `totalCount=true`.
        page: Optional one-based result page.
        session: Optional HTTP session/module for testing.
        base_url: Melodi API root.
        timeout: Request timeout in seconds.

    Returns:
        Parsed JSON response.
    """
    params = _filter_params(filters)
    if max_result is not None:
        params.append(("maxResult", str(max_result)))
    if total_count:
        params.append(("totalCount", "true"))
    if page is not None:
        params.append(("page", str(page)))

    return _get_json(
        f"/data/{_quote_dataset_id(dataset_id)}",
        params=params,
        session=session,
        base_url=base_url,
        timeout=timeout,
    )


def fetch_melodi_dataset_paginated(
    dataset_id: str,
    filters: Mapping[str, str | Sequence[str]] | None = None,
    *,
    max_result: int = 1000,
    start_page: int = 1,
    max_pages: int | None = None,
    session: Any | None = None,
    base_url: str = MELODI_BASE_URL,
    timeout: float = 30,
) -> dict[str, Any]:
    """Fetch consecutive Melodi pages and return one provenance-rich payload.

    Pagination is explicit: callers must opt into this helper.  An empty page
    is a deterministic completion signal.  If a request fails, a
    :class:`MelodiPaginationError` is raised with the successful page metadata
    attached; partial observations are never presented as a complete result.
    """
    if not isinstance(max_result, int) or max_result <= 0:
        raise ValueError("max_result must be a positive integer.")
    if not isinstance(start_page, int) or start_page < 1:
        raise ValueError("start_page must be a positive integer.")
    if max_pages is not None and (not isinstance(max_pages, int) or max_pages <= 0):
        raise ValueError("max_pages must be a positive integer or None.")

    pages: list[dict[str, Any]] = []
    observations: list[Any] = []
    expected_count: int | None = None
    page = start_page
    stop_reason = "empty_page"
    while max_pages is None or len(pages) < max_pages:
        try:
            payload = fetch_melodi_dataset(
                dataset_id,
                filters,
                max_result=max_result,
                total_count=True,
                page=page,
                session=session,
                base_url=base_url,
                timeout=timeout,
            )
        except Exception as exc:
            raise MelodiPaginationError(
                f"Melodi page {page} failed for dataset {dataset_id!r}: {exc}",
                page=page,
                pages=pages,
            ) from exc
        page_observations = payload.get("observations")
        if not isinstance(page_observations, list):
            raise ValueError(f"Melodi page {page} has no list-valued 'observations' field.")
        page_meta = payload.get("paging", {})
        if not isinstance(page_meta, Mapping):
            page_meta = {}
        pages.append({"page": page, "paging": dict(page_meta), "observation_count": len(page_observations)})
        observations.extend(page_observations)
        candidate_count = page_meta.get("count", page_meta.get("totalCount"))
        if isinstance(candidate_count, int) and candidate_count >= 0:
            expected_count = candidate_count
        if not page_observations:
            break
        if expected_count is not None and len(observations) >= expected_count:
            stop_reason = "total_count"
            break
        page += 1
    else:
        stop_reason = "max_pages"

    complete = stop_reason in {"empty_page", "total_count"}
    result = dict(payload) if pages else {"observations": []}
    result["observations"] = observations
    result["paging"] = {
        **(dict(result.get("paging", {})) if isinstance(result.get("paging"), Mapping) else {}),
        "count": expected_count if expected_count is not None else len(observations),
        "page": pages[-1]["page"] if pages else start_page,
        "pages_fetched": len(pages),
        "complete": complete,
        "stop_reason": stop_reason,
    }
    result["pagination"] = {"pages": pages, "complete": complete, "stop_reason": stop_reason}
    return result


def fetch_melodi_range(
    dataset_id: str,
    *,
    session: Any | None = None,
    base_url: str = MELODI_BASE_URL,
    timeout: float = 30,
) -> dict[str, Any]:
    """Fetch dimension ranges and allowed values for a Melodi dataset."""
    return _get_json(
        f"/range/{_quote_dataset_id(dataset_id)}",
        session=session,
        base_url=base_url,
        timeout=timeout,
    )


def melodi_observations_to_frame(response: Mapping[str, Any], value_name: str = "value") -> pd.DataFrame:
    """Flatten a Melodi observation response into a long-form DataFrame.

    Dimensions become columns, each measure code becomes one numeric/value
    column, and observation attributes are copied as additional columns.
    Top-level response metadata except `observations` is copied into
    `DataFrame.attrs`.

    Args:
        response: Parsed JSON response from `GET /data/{dataset_id}`.
        value_name: Field extracted from nested measure/attribute objects.

    Returns:
        Long-form observation DataFrame.
    """
    if not isinstance(response, Mapping):
        raise TypeError("Melodi response must be a mapping.")
    if "observations" not in response:
        raise ValueError("Melodi response is missing an 'observations' field.")

    observations = response["observations"]
    if not isinstance(observations, list):
        raise ValueError("Melodi response field 'observations' must be a list.")

    rows: list[dict[str, Any]] = []
    for obs_index, observation in enumerate(observations):
        if not isinstance(observation, Mapping):
            raise ValueError(f"Observation at index {obs_index} must be a mapping.")

        dimensions = observation.get("dimensions", {})
        measures = observation.get("measures", {})
        attributes = observation.get("attributes", {})
        if not isinstance(dimensions, Mapping):
            raise ValueError(f"Observation at index {obs_index} has non-mapping dimensions.")
        if not isinstance(measures, Mapping):
            raise ValueError(f"Observation at index {obs_index} has non-mapping measures.")
        if not isinstance(attributes, Mapping):
            raise ValueError(f"Observation at index {obs_index} has non-mapping attributes.")

        row = dict(dimensions)
        _add_payload_columns(row, attributes, value_name, obs_index, "attribute")
        _add_payload_columns(row, measures, value_name, obs_index, "measure")
        rows.append(row)

    frame = pd.DataFrame(rows)
    frame.attrs.update({key: value for key, value in response.items() if key != "observations"})
    return frame


def melodi_geo_code_parts(value: str) -> dict[str, int | str | None]:
    """Parse a Melodi geography identifier.

    Supports full observation identifiers such as `2025-COM-01053`, compact
    filter identifiers such as `COM-01053`, and bare geography types such as
    `IRIS`.

    Returns:
        `{"year": int | None, "geo_type": str, "code": str | None}`.
    """
    if not isinstance(value, str):
        raise TypeError("Melodi geography code must be a string.")
    value = value.strip()
    if not value:
        raise ValueError("Melodi geography code cannot be empty.")

    parts = value.split("-")
    if len(parts) == 1:
        geo_type = parts[0]
        _validate_geo_type(geo_type, value)
        return {"year": None, "geo_type": geo_type, "code": None}

    if len(parts) == 2:
        first, code = parts
        if first.isdigit() and len(first) == 4:
            raise ValueError(
                f"Melodi geography code {value!r} is missing its code component; "
                "expected 'YYYY-TYPE-CODE'."
            )
        _validate_geo_type(first, value)
        _validate_geo_code(code, value)
        return {"year": None, "geo_type": first, "code": code}

    if len(parts) == 3:
        year_text, geo_type, code = parts
        if not (year_text.isdigit() and len(year_text) == 4):
            raise ValueError(
                f"Melodi geography code {value!r} must start with a four-digit year."
            )
        _validate_geo_type(geo_type, value)
        _validate_geo_code(code, value)
        return {"year": int(year_text), "geo_type": geo_type, "code": code}

    raise ValueError(
        f"Melodi geography code {value!r} must be 'TYPE', 'TYPE-CODE', or 'YYYY-TYPE-CODE'."
    )


def melodi_geo_range_to_frame(response: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Flatten structured Melodi `GEO` range values into a DataFrame.

    Args:
        response: Either the full `/range/{dataset_id}` response, a sequence
            of GEO value objects, or one GEO value object.

    Returns:
        DataFrame with `id`, `code`, `geo_type`, labels, and `iri`.
    """
    values = _geo_range_values(response)
    rows = [_geo_range_row(value, index) for index, value in enumerate(values)]
    return pd.DataFrame(rows, columns=["id", "code", "geo_type", "label_fr", "label_en", "iri"])


def _get_json(
    path: str,
    *,
    params: list[tuple[str, str]] | None = None,
    session: Any | None = None,
    base_url: str = MELODI_BASE_URL,
    timeout: float = 30,
) -> dict[str, Any]:
    http = session if session is not None else _requests_module()
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    response = http.get(url, params=params or [], timeout=timeout)
    response.raise_for_status()
    return response.json()


def _requests_module() -> Any:
    try:
        import requests
    except ImportError as exc:
        raise ImportError(
            "INSEE Melodi fetch helpers need the `insee` extra "
            "(`pip install 'aperta[insee]'`) - missing: " + str(exc)
        ) from None
    return requests


def _quote_dataset_id(dataset_id: str) -> str:
    if not isinstance(dataset_id, str):
        raise TypeError("dataset_id must be a string.")
    dataset_id = dataset_id.strip()
    if not dataset_id:
        raise ValueError("dataset_id cannot be empty.")
    return quote(dataset_id, safe="")


def _filter_params(filters: Mapping[str, str | Sequence[str]] | None) -> list[tuple[str, str]]:
    if filters is None:
        return []
    if not isinstance(filters, Mapping):
        raise TypeError("filters must be a mapping from names to strings or string sequences.")

    params: list[tuple[str, str]] = []
    for key, value in filters.items():
        if not isinstance(key, str) or not key:
            raise ValueError("filter names must be non-empty strings.")
        if isinstance(value, str):
            params.append((key, _filter_value(value, key)))
        elif isinstance(value, Sequence):
            for item in value:
                if not isinstance(item, str):
                    raise TypeError(f"filter {key!r} values must be strings.")
                params.append((key, _filter_value(item, key)))
        else:
            raise TypeError(f"filter {key!r} must be a string or a sequence of strings.")
    return params


def _filter_value(value: str, key: str) -> str:
    if not value:
        raise ValueError(f"filter {key!r} values cannot be empty.")
    if "," in value:
        raise ValueError(
            f"filter {key!r} value {value!r} contains a comma; "
            "pass repeated values as a sequence instead."
        )
    return value


def _add_payload_columns(
    row: dict[str, Any],
    payloads: Mapping[str, Any],
    value_name: str,
    obs_index: int,
    payload_kind: str,
) -> None:
    for key, payload in payloads.items():
        if key in row:
            raise ValueError(
                f"Observation at index {obs_index} has {payload_kind} key {key!r} "
                "that would overwrite an existing column."
            )
        row[key] = _payload_value(payload, value_name)


def _payload_value(payload: Any, value_name: str) -> Any:
    if isinstance(payload, Mapping):
        return payload.get(value_name)
    return payload


def _validate_geo_type(geo_type: str, original: str) -> None:
    if not geo_type:
        raise ValueError(f"Melodi geography code {original!r} has an empty geography type.")
    if not geo_type.replace("_", "").isalnum() or not geo_type[0].isalpha():
        raise ValueError(f"Melodi geography type {geo_type!r} in {original!r} is malformed.")


def _validate_geo_code(code: str, original: str) -> None:
    if not code:
        raise ValueError(f"Melodi geography code {original!r} has an empty code component.")
    if not code.isalnum():
        raise ValueError(f"Melodi geography code component {code!r} in {original!r} is malformed.")


def _geo_range_values(
    response: Mapping[str, Any] | Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    if isinstance(response, Mapping):
        if {"id", "code", "type"}.issubset(response.keys()):
            return [response]
        ranges = response.get("range")
        if not isinstance(ranges, list):
            raise ValueError("Melodi range response is missing a list-valued 'range' field.")
        for dimension in ranges:
            if not isinstance(dimension, Mapping):
                continue
            concept = dimension.get("concept")
            if isinstance(concept, Mapping) and concept.get("code") == "GEO":
                values = dimension.get("values")
                if not isinstance(values, list):
                    raise ValueError("Melodi GEO range has no list-valued 'values' field.")
                return values
        raise ValueError("Melodi range response does not contain a GEO dimension.")

    if isinstance(response, Sequence) and not isinstance(response, (str, bytes)):
        return list(response)

    raise TypeError("response must be a Melodi range mapping or a sequence of GEO value objects.")


def _geo_range_row(value: Mapping[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"GEO range value at index {index} must be a mapping.")
    geo_id = value.get("id")
    code = value.get("code")
    geo_type = value.get("type")
    if not isinstance(geo_id, str) or not geo_id:
        raise ValueError(f"GEO range value at index {index} is missing string field 'id'.")
    if not isinstance(code, str) or not code:
        raise ValueError(f"GEO range value at index {index} is missing string field 'code'.")
    if not isinstance(geo_type, Mapping) or not isinstance(geo_type.get("code"), str):
        raise ValueError(f"GEO range value at index {index} is missing type.code.")

    label = value.get("label", {})
    if not isinstance(label, Mapping):
        label = {}

    return {
        "id": geo_id,
        "code": code,
        "geo_type": geo_type["code"],
        "label_fr": label.get("fr"),
        "label_en": label.get("en"),
        "iri": value.get("iri"),
    }
