"""End-to-end network preparation orchestrator (spec §2, §19).

Ties the phases into one governed run over a links/nodes view:

  classify reverse pairs (P1.3)
    -> build canonical Network Evidence Package + digest (P3.1)
    -> derive movements (P4.1)
    -> dual export: Aimsun GPKG + SUMO Plain XML from one digest (P3.3/P3.4)
    -> export parity check (P3.5)
    -> structured RunResult with findings (P6/§19)

Every derived artifact traces to the canonical digest, and the result status is
derived from findings + produced outputs (partial when a runtime is absent, spec
§18.4). This is the function the E2E Riyadh test drives.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from aperta.export_parity import check_export_parity
from aperta.movement_derivation import derive_movements
from aperta.network_package_builder import build_package
from aperta.reverse_pair_classifier import ClassifierConfig, classify_candidates
from aperta.run_result import RunResult, Severity, Finding, advisory, blocking

if TYPE_CHECKING:  # pragma: no cover
    import geopandas as gpd


def prepare_network(
    links: "gpd.GeoDataFrame",
    nodes: "gpd.GeoDataFrame",
    output_dir: str | Path,
    *,
    profile_id: str,
    epsg: int,
    run_netconvert: bool = True,
    classifier_config: ClassifierConfig | None = None,
    tool_versions: dict[str, str] | None = None,
) -> RunResult:
    """Run the full classify -> canonical -> dual-export chain to a RunResult.

    Returns a :class:`RunResult` whose ``status`` reflects what was produced:
    ``success`` when canonical + both exports succeed with no blocking findings;
    ``partial`` when (e.g.) SUMO's netconvert is unavailable but canonical +
    Aimsun still export; ``failed`` on a blocking finding (e.g. export parity
    mismatch).
    """

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg = classifier_config or ClassifierConfig()
    result = RunResult(
        expected_outputs=["canonical", "aimsun", "sumo"],
        tool_versions=tool_versions or {},
    )

    # --- classify + canonical package ---------------------------------------
    classifications = classify_candidates(links, cfg)
    package = build_package(
        links, nodes, profile_id=profile_id, classifications=classifications,
        crs_working=f"EPSG:{epsg}",
    )
    digest = package.canonical_digest()
    result.canonical_digest = digest

    canonical_paths = package.write_canonical_dir(output_dir / "canonical")
    result.set_output("canonical", str(canonical_paths["manifest"]))

    # --- movements (P4) ------------------------------------------------------
    movements = derive_movements(package.segments)
    package.movements = movements

    # --- dual export + parity ------------------------------------------------
    parity = check_export_parity(
        package, output_dir / "exports", epsg=epsg, run_netconvert=run_netconvert,
    )
    result.set_output("aimsun", parity.aimsun_config_digest and
                      str(output_dir / "exports" / "aimsun" / "import_config.json"))
    # sumo output present only if netconvert actually built the .net.xml
    sumo_ok = parity.sumo_net_built
    result.set_output(
        "sumo",
        str(output_dir / "exports" / "sumo" / "network.net.xml") if sumo_ok else None,
    )

    # --- findings ------------------------------------------------------------
    if not parity.digests_match:
        result.add_finding(blocking(
            "parity-digest", "differential", "CANONICAL_DIGEST_MISMATCH",
            "Aimsun export config digest does not match canonical package digest",
            metrics={"canonical": digest, "aimsun": parity.aimsun_config_digest},
        ))
    if parity.aimsun_coverage < 1.0:
        result.add_finding(blocking(
            "parity-aimsun", "aimsun", "EXPORT_MAPPING_INCOMPLETE",
            f"Aimsun export covers only {parity.aimsun_coverage:.0%} of canonical segments",
            metrics={"missing": parity.missing_from_aimsun[:20]},
        ))
    if parity.sumo_net_built and parity.sumo_coverage < 1.0:
        result.add_finding(blocking(
            "parity-sumo", "sumo", "EXPORT_MAPPING_INCOMPLETE",
            f"SUMO export covers only {parity.sumo_coverage:.0%} of canonical segments",
        ))
    if not sumo_ok:
        result.warnings.append(
            "SUMO netconvert did not run or produced no edges; SUMO output is unavailable "
            "(recovery: install pinned SUMO 1.27.1 and re-run export)."
        )

    # ambiguous carriageway pairs -> advisory review findings (§3.7)
    ambiguous = [c for c in classifications
                 if c.carriageway_class.value == "ambiguous"]
    for amb in ambiguous:
        result.add_finding(Finding(
            finding_id=f"amb-{amb.segment_a}-{amb.segment_b}",
            stage="canonical", rule_id="AMBIGUOUS_CARRIAGEWAY",
            severity=Severity.MEDIUM,
            message="ambiguous carriageway pair needs review (not auto-collapsed)",
            entity_ids=[amb.segment_a, amb.segment_b], requires_approval=True,
        ))

    # --- metrics -------------------------------------------------------------
    result.metrics.update({
        "segments": len(package.segments),
        "junctions": len(package.junctions),
        "carriageway_groups": len(package.carriageway_groups),
        "movements": len(movements),
        "movements_allowed": sum(1 for m in movements if m.allowed),
        "aimsun_coverage": parity.aimsun_coverage,
        "sumo_coverage": parity.sumo_coverage,
        "sumo_edge_count": parity.sumo_edge_count,
        "ambiguous_pairs": len(ambiguous),
    })
    return result
