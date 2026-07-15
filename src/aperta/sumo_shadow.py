"""SUMO shadow harness — run netconvert on the frozen source (spec §10.1, §10.4).

Runs SUMO's ``netconvert`` on the same OSM source the canonical builder consumes
and captures its interpretation as an independent reviewer (invariant §3.5: it
proposes, it never mutates the canonical graph). Three profiles, each a fully
explicit, pinned option set (spec §10.4 — no reliance on undocumented defaults):

- ``S0`` source-preserving: import the OSM graph with geometry and IDs kept as
  faithfully as possible; minimal guessing. The baseline for "what did SUMO see".
- ``S1`` topology proposal: enable junction joining, ramp and roundabout
  guessing — SUMO's structural opinion, used as a differential oracle for the
  canonical carriageway/junction decisions.
- ``S2`` simulation-ready: S1 plus TLS guessing and geometry simplification — a
  runnable network. Not used to judge canonical structure, only to prove the
  export is simulation-viable.

Every run writes Plain XML (nodes/edges/connections), a joined-junction report
and the exact command, and records the netconvert version + artifact digests so
the run manifest is reproducible.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Literal

from aperta.sumo_env import SumoEnv, resolve_sumo

Profile = Literal["S0", "S1", "S2"]


# --- pinned per-profile netconvert options (spec §10.4) ----------------------
#
# Stored as ordered (flag, value) tuples; value None means a boolean flag. These
# are the governed surface — a regression test asserts they do not drift.

_COMMON_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("--proj.utm", None),          # deterministic UTM projection
    ("--offset.disable-normalization", "true"),
    ("--osm.all-attributes", "true"),   # keep tags for lineage
    ("--output.original-names", "true"),  # preserve OSM IDs → lineage (§3.3)
    ("--plain-output.lanes", "true"),
    ("--no-turnarounds", "true"),
)

_S0_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("--junctions.join", "false"),
    ("--ramps.guess", "false"),
    ("--roundabouts.guess", "false"),
    ("--tls.guess", "false"),
    ("--geometry.remove", "false"),
)

_S1_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("--junctions.join", "true"),
    ("--junctions.join-dist", "10"),
    ("--ramps.guess", "true"),
    ("--roundabouts.guess", "true"),
    ("--tls.guess", "false"),
    ("--geometry.remove", "false"),
)

_S2_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("--junctions.join", "true"),
    ("--junctions.join-dist", "10"),
    ("--ramps.guess", "true"),
    ("--roundabouts.guess", "true"),
    ("--tls.guess", "true"),
    ("--geometry.remove", "true"),
)

_PROFILE_OPTIONS: dict[str, tuple[tuple[str, str | None], ...]] = {
    "S0": _S0_OPTIONS,
    "S1": _S1_OPTIONS,
    "S2": _S2_OPTIONS,
}


def profile_options(profile: Profile) -> list[tuple[str, str | None]]:
    """Return the full, ordered option list for a profile (common + profile)."""

    if profile not in _PROFILE_OPTIONS:
        raise ValueError(f"unknown SUMO profile {profile!r}; expected S0/S1/S2")
    return list(_COMMON_OPTIONS) + list(_PROFILE_OPTIONS[profile])


@dataclass
class SumoRunResult:
    """Outcome of one shadow run (spec §10.1)."""

    profile: str
    exit_code: int
    command: list[str]
    sumo_version: str
    version_matches_pin: bool
    net_path: str | None
    plain_prefix: str | None
    nodes_path: str | None
    edges_path: str | None
    connections_path: str | None
    joined_junctions_path: str | None
    stdout_path: str
    stderr_path: str
    warning_count: int
    artifact_digests: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and self.net_path is not None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def _count_warnings(stderr_text: str) -> int:
    return sum(1 for line in stderr_text.splitlines() if "Warning:" in line)


def build_netconvert_command(
    source_osm_xml: Path,
    profile: Profile,
    run_dir: Path,
    env: SumoEnv,
) -> tuple[list[str], dict[str, Path]]:
    """Assemble the exact netconvert argv and the paths it will write.

    Returns ``(argv, outputs)`` where ``outputs`` maps logical names
    (``net``, ``plain_prefix``, ``nodes``, ``edges``, ``connections``,
    ``joined``, ``command``) to concrete paths under ``run_dir``.
    """

    run_dir.mkdir(parents=True, exist_ok=True)
    net_path = run_dir / f"network_{profile}.net.xml"
    plain_prefix = run_dir / f"plain_{profile}"
    joined_path = run_dir / f"joined_junctions_{profile}.xml"

    argv: list[str] = [
        env.netconvert,
        "--osm-files",
        str(source_osm_xml),
        "--output-file",
        str(net_path),
        "--plain-output-prefix",
        str(plain_prefix),
        "--junctions.join-output",
        str(joined_path),
    ]
    for flag, value in profile_options(profile):
        argv.append(flag)
        if value is not None:
            argv.append(value)

    outputs = {
        "net": net_path,
        "plain_prefix": plain_prefix,
        "nodes": Path(f"{plain_prefix}.nod.xml"),
        "edges": Path(f"{plain_prefix}.edg.xml"),
        "connections": Path(f"{plain_prefix}.con.xml"),
        "joined": joined_path,
        "command": run_dir / f"netconvert_command_{profile}.txt",
    }
    return argv, outputs


def run_sumo_shadow(
    source_osm_xml: str | Path,
    profile: Profile,
    run_dir: str | Path,
    *,
    sumo_home: str | Path | None = None,
    netconvert: str | Path | None = None,
    timeout_s: float = 900.0,
) -> SumoRunResult:
    """Run netconvert on ``source_osm_xml`` under ``profile`` (spec §10.1).

    The ``sumo_home`` argument is accepted for interface parity with the spec;
    the binary itself is resolved via :func:`aperta.sumo_env.resolve_sumo`
    (which already honours ``SUMO_HOME``). Pass ``netconvert`` to override.

    Never raises on a netconvert failure — a non-zero exit becomes a
    :class:`SumoRunResult` with the captured logs so the caller can turn it into
    a structured finding (§18.4 resilience).
    """

    import os

    source = Path(source_osm_xml)
    run_dir = Path(run_dir)
    if sumo_home is not None:
        os.environ.setdefault("SUMO_HOME", str(sumo_home))
    env = resolve_sumo(netconvert)

    argv, outputs = build_netconvert_command(source, profile, run_dir, env)
    outputs["command"].write_text(" ".join(argv), encoding="utf-8")

    stdout_path = run_dir / f"netconvert_{profile}.out.txt"
    stderr_path = run_dir / f"netconvert_{profile}.err.txt"

    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
        stdout_text, stderr_text, exit_code = (
            completed.stdout,
            completed.stderr,
            completed.returncode,
        )
    except subprocess.TimeoutExpired as exc:
        stdout_text = exc.stdout or ""
        stderr_text = (exc.stderr or "") + f"\nTimeoutExpired after {timeout_s}s"
        exit_code = 124

    stdout_path.write_text(stdout_text, encoding="utf-8")
    stderr_path.write_text(stderr_text, encoding="utf-8")

    net_path = outputs["net"] if outputs["net"].exists() else None
    digests: dict[str, str] = {}
    for name in ("net", "nodes", "edges", "connections", "joined"):
        path = outputs[name]
        if path.exists():
            digests[name] = _sha256(path)

    return SumoRunResult(
        profile=profile,
        exit_code=exit_code,
        command=argv,
        sumo_version=env.version,
        version_matches_pin=env.version_matches_pin,
        net_path=str(net_path) if net_path else None,
        plain_prefix=str(outputs["plain_prefix"]),
        nodes_path=str(outputs["nodes"]) if outputs["nodes"].exists() else None,
        edges_path=str(outputs["edges"]) if outputs["edges"].exists() else None,
        connections_path=(
            str(outputs["connections"]) if outputs["connections"].exists() else None
        ),
        joined_junctions_path=(
            str(outputs["joined"]) if outputs["joined"].exists() else None
        ),
        stdout_path=str(stdout_path),
        stderr_path=str(stderr_path),
        warning_count=_count_warnings(stderr_text),
        artifact_digests=digests,
    )


def write_run_result(result: SumoRunResult, run_dir: str | Path) -> Path:
    """Persist a run result as ``sumo_run_<profile>.json`` for the manifest."""

    path = Path(run_dir) / f"sumo_run_{result.profile}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path
