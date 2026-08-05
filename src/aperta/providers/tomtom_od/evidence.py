"""Digestable, secret-free evidence metadata for observed O/D artifacts."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize JSON evidence with one deterministic UTF-8 policy."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    """Return a stable SHA-256 digest for JSON-compatible evidence."""
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def bytes_digest(value: bytes) -> str:
    """Return a SHA-256 digest for a downloaded raw result."""
    return hashlib.sha256(value).hexdigest()


def build_evidence_manifest(
    *,
    request: Mapping[str, Any],
    preview: Mapping[str, Any],
    raw_result_digests: Mapping[str, str],
    crosswalk_digest: str,
) -> dict[str, Any]:
    """Build a manifest containing provenance but no credentials or live URLs."""
    if any(key.lower() in {"key", "apikey", "api_key", "authorization"} for key in request):
        raise ValueError("evidence request must not contain credentials")
    sanitized_preview = _sanitize_preview(preview)
    if any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in raw_result_digests.values()):
        raise ValueError("raw result digests must be lowercase SHA-256 hex strings")
    return {
        "manifest_type": "tomtom_observed_od_evidence",
        "request_digest": canonical_digest(request),
        "preview_digest": canonical_digest(sanitized_preview),
        "raw_result_digests": dict(sorted(raw_result_digests.items())),
        "crosswalk_digest": crosswalk_digest,
    }


def _sanitize_preview(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _sanitize_preview(item)
            for key, item in value.items()
            if not any(token in str(key).lower() for token in ("key", "authorization", "owner", "developer", "url", "link"))
        }
    if isinstance(value, list):
        return [_sanitize_preview(item) for item in value]
    return value
