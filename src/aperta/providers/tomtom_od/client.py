"""Credential-safe, intentionally non-live TomTom client boundary."""

from __future__ import annotations

import os

from .models import ODAnalysisRequest
from .requests import DryRunRequest, build_dry_run_request


class LiveAPINotSupported(RuntimeError):
    """The foundation does not submit requests to external services."""


class TomTomODClient:
    """Prepare O/D requests while keeping the API key out of public state."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key if api_key is not None else os.getenv("TOMTOM_JND_API_KEY")

    @property
    def has_credentials(self) -> bool:
        return bool(self._api_key)

    def build_dry_run(self, request: ODAnalysisRequest) -> DryRunRequest:
        return build_dry_run_request(request)

    def submit(self, request: ODAnalysisRequest) -> None:
        """Reject live submission explicitly; no HTTP client is imported or called."""
        del request
        raise LiveAPINotSupported("live TomTom O/D submission is disabled in this foundation")
