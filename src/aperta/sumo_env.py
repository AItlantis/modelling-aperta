"""Pinned SUMO environment resolution for the shadow/export adapters.

The OSM→Aimsun/SUMO technical specification (§10.4, §18.1) requires the SUMO
toolchain to be pinned and its version + binary identity recorded in the run
manifest, with no reliance on undocumented defaults. This module is the single
chokepoint that locates ``netconvert`` and reports what was found — everything
downstream (shadow harness, Plain XML exporter) resolves the binary through
:func:`resolve_sumo`, never by hardcoding a path.

Resolution order for the binary:

1. an explicit ``netconvert`` path passed by the caller;
2. ``sumolib.checkBinary("netconvert")`` (honours ``SUMO_HOME`` / ``PATH`` and
   the ``eclipse-sumo`` wheel layout);

The pinned target is SUMO ``1.27.1``; a mismatch is reported (not silently
accepted) so a run manifest never claims a version it did not use.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

PINNED_SUMO_VERSION = "1.27.1"

_VERSION_RE = re.compile(r"SUMO\s+\w+\s+(\d+\.\d+\.\d+)")


class SumoNotFoundError(RuntimeError):
    """Raised when no ``netconvert`` binary can be resolved."""


@dataclass(frozen=True)
class SumoEnv:
    """Resolved SUMO toolchain identity for the run manifest.

    ``version_matches_pin`` is ``False`` when the located binary is not the
    pinned :data:`PINNED_SUMO_VERSION`; callers decide whether that is a
    blocking finding for their profile.
    """

    netconvert: str
    version: str
    version_matches_pin: bool
    sha256: str
    sumo_home: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def _query_version(netconvert: Path) -> str:
    """Return the ``x.y.z`` version string reported by ``netconvert --version``."""

    try:
        completed = subprocess.run(
            [str(netconvert), "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - env
        raise SumoNotFoundError(f"could not run {netconvert}: {exc}") from exc
    match = _VERSION_RE.search(completed.stdout or completed.stderr or "")
    return match.group(1) if match else "unknown"


def _locate_netconvert(explicit: str | os.PathLike[str] | None) -> Path:
    if explicit is not None:
        candidate = Path(explicit)
        if candidate.exists():
            return candidate
        raise SumoNotFoundError(f"netconvert not found at {candidate}")
    try:
        import sumolib  # noqa: PLC0415 - optional dependency, resolved lazily
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SumoNotFoundError(
            "sumolib is not installed; install eclipse-sumo==1.27.1 and "
            "sumolib==1.27.1, or pass an explicit netconvert path"
        ) from exc
    located = sumolib.checkBinary("netconvert")
    candidate = Path(located)
    if not candidate.exists():
        raise SumoNotFoundError(
            f"sumolib.checkBinary returned {located!r}, which does not exist; "
            "set SUMO_HOME or pass an explicit netconvert path"
        )
    return candidate


def resolve_sumo(
    netconvert: str | os.PathLike[str] | None = None,
    *,
    require_pin: bool = False,
) -> SumoEnv:
    """Locate ``netconvert`` and capture its pinned identity.

    Args:
        netconvert: explicit binary path; when ``None``, resolved via
            ``sumolib.checkBinary`` (honouring ``SUMO_HOME`` / ``PATH``).
        require_pin: when ``True``, raise if the located version is not
            :data:`PINNED_SUMO_VERSION` instead of merely flagging it.

    Returns:
        A :class:`SumoEnv` with the binary path, version, pin match, content
        digest and ``SUMO_HOME``.

    Raises:
        SumoNotFoundError: no binary could be resolved, or ``require_pin`` and
            the version does not match the pin.
    """

    binary = _locate_netconvert(netconvert)
    version = _query_version(binary)
    matches = version == PINNED_SUMO_VERSION
    if require_pin and not matches:
        raise SumoNotFoundError(
            f"SUMO {version} does not match pinned {PINNED_SUMO_VERSION} "
            f"(binary: {binary})"
        )
    return SumoEnv(
        netconvert=str(binary),
        version=version,
        version_matches_pin=matches,
        sha256=_sha256(binary),
        sumo_home=os.environ.get("SUMO_HOME"),
    )
