"""Deterministic, non-networking Flow Matrix request construction."""

from __future__ import annotations

import json
from dataclasses import dataclass

from .models import ODAnalysisRequest
from .evidence import canonical_digest


@dataclass(frozen=True, slots=True)
class DryRunRequest:
    method: str
    url: str
    headers: dict[str, str]
    body: str
    request_digest: str


def build_dry_run_request(request: ODAnalysisRequest) -> DryRunRequest:
    body = json.dumps(request.as_payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    digest = canonical_digest(json.loads(body))
    return DryRunRequest(
        method="POST",
        url="https://api.tomtom.com/origindestination/1/analysis/flowmatrix?key=REDACTED",
        headers={"content-type": "application/json"},
        body=body,
        request_digest=digest,
    )
