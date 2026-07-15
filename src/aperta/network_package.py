"""Network Evidence Package: the canonical interpretation container (spec §4-§6).

The package is the single accepted network interpretation from which both the
Aimsun and SUMO exports are derived (guiding principle §2.2, invariant §3.4). It
holds the canonical entities, their relationships, the decision ledger, and a
source snapshot, and computes a **deterministic canonical digest** (spec §5.2):
the same input + configuration must always yield the same digest, so a re-run is
verifiably identical (invariant §3.10).

Determinism rules enforced here (§5.2):

- entity collections are sorted by canonical id before digesting;
- the digest excludes timestamps, temporary paths, process ids, and run ids;
- serialization is canonical JSON (sorted keys, no insignificant whitespace).

Serialization mirrors the §4 ``canonical/`` layout as JSON-Lines-friendly dicts
(``entities`` / ``relationships`` / ``decisions`` / ``canonical_digest``); the
GeoPackage/Parquet on-disk form is a thin writer over these dicts, kept optional
so the package is fully testable without geopandas/pyarrow.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aperta.network_entities import (
    CarriagewayGroup,
    DecisionRecord,
    DirectedSegment,
    ExportMapping,
    JunctionCluster,
    Lane,
    LaneConnector,
    Movement,
    SourceFeature,
    ledger_to_dicts,
)


@dataclass
class SourceSnapshot:
    """Frozen source identity for the run manifest (spec §5.1)."""

    pbf_sha256: str | None = None
    xml_sha256: str | None = None
    extraction_geometry_sha256: str | None = None
    osm_timestamp: str | None = None
    crs_source: str = "EPSG:4326"
    crs_working: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pbf_sha256": self.pbf_sha256,
            "xml_sha256": self.xml_sha256,
            "extraction_geometry_sha256": self.extraction_geometry_sha256,
            "osm_timestamp": self.osm_timestamp,
            "crs": {"source": self.crs_source, "working": self.crs_working},
        }


# id accessor per entity type -> the field digested for ordering
_ID_FIELD = {
    "source_features": "source_feature_id",
    "segments": "segment_id",
    "carriageway_groups": "group_id",
    "junctions": "junction_id",
    "lanes": "lane_id",
    "movements": "movement_id",
    "lane_connectors": "connector_id",
    "export_mappings": "canonical_id",
    "decisions": "decision_id",
}


@dataclass
class NetworkEvidencePackage:
    """The accepted canonical network interpretation (spec §4, §6)."""

    profile_id: str
    source: SourceSnapshot = field(default_factory=SourceSnapshot)
    source_features: list[SourceFeature] = field(default_factory=list)
    segments: list[DirectedSegment] = field(default_factory=list)
    carriageway_groups: list[CarriagewayGroup] = field(default_factory=list)
    junctions: list[JunctionCluster] = field(default_factory=list)
    lanes: list[Lane] = field(default_factory=list)
    movements: list[Movement] = field(default_factory=list)
    lane_connectors: list[LaneConnector] = field(default_factory=list)
    export_mappings: list[ExportMapping] = field(default_factory=list)
    decisions: list[DecisionRecord] = field(default_factory=list)

    # --- serialization -------------------------------------------------------

    def _entity_dicts(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "source_features": [e.to_dict() for e in self.source_features],
            "segments": [e.to_dict() for e in self.segments],
            "carriageway_groups": [e.to_dict() for e in self.carriageway_groups],
            "junctions": [e.to_dict() for e in self.junctions],
            "lanes": [e.to_dict() for e in self.lanes],
            "movements": [e.to_dict() for e in self.movements],
            "lane_connectors": [e.to_dict() for e in self.lane_connectors],
            "export_mappings": [e.to_dict() for e in self.export_mappings],
        }

    def _sorted_entity_dicts(self) -> dict[str, list[dict[str, Any]]]:
        """Entity dicts sorted by canonical id for deterministic digest (§5.2)."""

        out: dict[str, list[dict[str, Any]]] = {}
        for key, items in self._entity_dicts().items():
            id_field = _ID_FIELD[key]
            out[key] = sorted(items, key=lambda d: str(d.get(id_field, "")))
        return out

    def canonical_digest(self) -> str:
        """Deterministic content digest of the accepted entities (spec §5.2).

        Excludes the source snapshot, timestamps, paths, and run ids — only the
        accepted canonical entities and decisions (sorted by id) contribute, so
        the same interpretation always digests identically regardless of run
        context or in-memory ordering.
        """

        payload = {
            "entities": self._sorted_entity_dicts(),
            "decisions": sorted(
                ledger_to_dicts(self.decisions), key=lambda d: str(d.get("decision_id", ""))
            ),
        }
        canonical_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return "sha256:" + hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def to_manifest(self, *, run_id: str | None = None, created_at: str | None = None) -> dict[str, Any]:
        """Run manifest (spec §5.1). ``run_id``/``created_at`` are recorded but
        NOT part of the canonical digest."""

        return {
            "schema_version": "1.0",
            "run_id": run_id,
            "created_at": created_at,
            "source": self.source.to_dict(),
            "configuration": {"profile_id": self.profile_id},
            "canonical_digest": self.canonical_digest(),
            "counts": {key: len(items) for key, items in self._entity_dicts().items()},
            "decisions": len(self.decisions),
        }

    def to_dict(self) -> dict[str, Any]:
        data = self._entity_dicts()
        data["decisions"] = ledger_to_dicts(self.decisions)
        data["source"] = self.source.to_dict()
        data["profile_id"] = self.profile_id
        data["canonical_digest"] = self.canonical_digest()
        return data

    # --- disk layout (spec §4 canonical/) ------------------------------------

    def write_canonical_dir(self, canonical_dir: str | Path, *, run_id: str | None = None,
                            created_at: str | None = None) -> dict[str, Path]:
        """Write the §4 ``canonical/`` artifacts as JSON/JSONL.

        Writes ``entities.json``, ``relationships.json``, ``decisions.jsonl`` and
        ``canonical_digest.json`` + a ``manifest.json``. Returns the paths.
        """

        canonical_dir = Path(canonical_dir)
        canonical_dir.mkdir(parents=True, exist_ok=True)
        sorted_entities = self._sorted_entity_dicts()

        entities_path = canonical_dir / "entities.json"
        entities_path.write_text(
            json.dumps(sorted_entities, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        # relationships = the id-linkage edges the entities encode
        relationships = _relationships(self)
        rel_path = canonical_dir / "relationships.json"
        rel_path.write_text(json.dumps(relationships, indent=2), encoding="utf-8")

        decisions_path = canonical_dir / "decisions.jsonl"
        decisions_path.write_text(
            "\n".join(json.dumps(d, ensure_ascii=False) for d in ledger_to_dicts(self.decisions)),
            encoding="utf-8",
        )

        digest_path = canonical_dir / "canonical_digest.json"
        digest_path.write_text(
            json.dumps({"canonical_digest": self.canonical_digest()}, indent=2),
            encoding="utf-8",
        )

        manifest_path = canonical_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(self.to_manifest(run_id=run_id, created_at=created_at), indent=2),
            encoding="utf-8",
        )
        return {
            "entities": entities_path,
            "relationships": rel_path,
            "decisions": decisions_path,
            "canonical_digest": digest_path,
            "manifest": manifest_path,
        }


def _relationships(pkg: NetworkEvidencePackage) -> list[dict[str, str]]:
    """Flatten the id-linkage between entities into relationship edges."""

    rels: list[dict[str, str]] = []
    for seg in pkg.segments:
        if seg.carriageway_group_id:
            rels.append({"type": "segment_in_group", "from": seg.segment_id,
                         "to": seg.carriageway_group_id})
        if seg.from_junction_id:
            rels.append({"type": "segment_from_junction", "from": seg.segment_id,
                         "to": seg.from_junction_id})
        if seg.to_junction_id:
            rels.append({"type": "segment_to_junction", "from": seg.segment_id,
                         "to": seg.to_junction_id})
    for lane in pkg.lanes:
        rels.append({"type": "lane_of_segment", "from": lane.lane_id, "to": lane.segment_id})
    for mv in pkg.movements:
        rels.append({"type": "movement_at_junction", "from": mv.movement_id, "to": mv.junction_id})
    for lc in pkg.lane_connectors:
        rels.append({"type": "connector_of_movement", "from": lc.connector_id, "to": lc.movement_id})
    return sorted(rels, key=lambda r: (r["type"], r["from"], r["to"]))
