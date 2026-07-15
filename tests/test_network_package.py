"""Tests for `aperta.network_package` (spec §4-§6, P3.1/P3.2).

Determinism (§5.2, invariant §3.10) is the load-bearing property: the canonical
digest must be identical for the same accepted entities regardless of in-memory
ordering, and must NOT change when only run_id / timestamp change.

Run with:
    python -m unittest tests.test_network_package
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aperta.network_entities import (
    CarriagewayClass,
    CarriagewayGroup,
    DecisionRecord,
    DecisionType,
    DirectedSegment,
    Lane,
    Movement,
    MovementClass,
)
from aperta.network_package import NetworkEvidencePackage, SourceSnapshot


def _pkg(**kw):
    base = dict(
        profile_id="riyadh-road-v1",
        segments=[
            DirectedSegment("seg:1", ["osm:way:100"], "jct:a", "jct:b",
                            "LINESTRING (0 0, 100 0)", "forward", "primary",
                            carriageway_group_id="cwg:1", lane_count=2),
            DirectedSegment("seg:2", ["osm:way:101"], "jct:b", "jct:c",
                            "LINESTRING (100 0, 200 0)", "forward", "secondary"),
        ],
        carriageway_groups=[
            CarriagewayGroup("cwg:1", ["seg:1"], CarriagewayClass.DIVIDED_PAIR),
        ],
        lanes=[Lane("lane:1", "seg:1", 0, 1, width=3.5)],
        movements=[Movement("mv:1", "jct:b", "seg:1", "seg:2", MovementClass.THROUGH)],
        decisions=[
            DecisionRecord("dec:1", DecisionType.COLLAPSE, ["seg:x", "seg:y"],
                           ["seg:x"], "LOGICAL_DUP_V1", ["geometry_overlap"], 0.8),
        ],
    )
    base.update(kw)
    return NetworkEvidencePackage(**base)


class CanonicalDigestTest(unittest.TestCase):
    def test_digest_is_stable_across_calls(self):
        pkg = _pkg()
        self.assertEqual(pkg.canonical_digest(), pkg.canonical_digest())

    def test_digest_prefixed_and_sized(self):
        d = _pkg().canonical_digest()
        self.assertTrue(d.startswith("sha256:"))
        self.assertEqual(len(d), len("sha256:") + 64)

    def test_digest_independent_of_entity_order(self):
        pkg_a = _pkg()
        # reversed segment order -> same accepted interpretation -> same digest
        pkg_b = _pkg(segments=list(reversed(pkg_a.segments)))
        self.assertEqual(pkg_a.canonical_digest(), pkg_b.canonical_digest())

    def test_digest_excludes_run_context(self):
        pkg = _pkg()
        m1 = pkg.to_manifest(run_id="run-A", created_at="2026-01-01T00:00:00Z")
        m2 = pkg.to_manifest(run_id="run-B", created_at="2026-12-31T23:59:59Z")
        # run_id / created_at differ but the canonical digest does not
        self.assertNotEqual(m1["run_id"], m2["run_id"])
        self.assertEqual(m1["canonical_digest"], m2["canonical_digest"])

    def test_digest_changes_when_entities_change(self):
        pkg_a = _pkg()
        seg3 = DirectedSegment("seg:3", ["osm:way:102"], "jct:c", "jct:d",
                               "LINESTRING (200 0, 300 0)", "forward", "primary")
        pkg_b = _pkg(segments=[*pkg_a.segments, seg3])
        self.assertNotEqual(pkg_a.canonical_digest(), pkg_b.canonical_digest())

    def test_digest_excludes_source_snapshot(self):
        # Two packages with identical entities but different source hashes must
        # share a canonical digest (the digest is over the interpretation, not
        # the source bytes; source identity lives in the manifest).
        pkg_a = _pkg(source=SourceSnapshot(pbf_sha256="sha256:aaa"))
        pkg_b = _pkg(source=SourceSnapshot(pbf_sha256="sha256:bbb"))
        self.assertEqual(pkg_a.canonical_digest(), pkg_b.canonical_digest())


class ManifestTest(unittest.TestCase):
    def test_manifest_has_counts_and_digest(self):
        m = _pkg().to_manifest()
        self.assertEqual(m["counts"]["segments"], 2)
        self.assertEqual(m["counts"]["carriageway_groups"], 1)
        self.assertEqual(m["decisions"], 1)
        self.assertIn("canonical_digest", m)

    def test_manifest_is_json_serializable(self):
        json.dumps(_pkg().to_manifest())


class WriteCanonicalDirTest(unittest.TestCase):
    def test_writes_all_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = _pkg().write_canonical_dir(tmp)
            for key in ("entities", "relationships", "decisions",
                        "canonical_digest", "manifest"):
                self.assertTrue(paths[key].exists(), key)

    def test_digest_file_matches_computed(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = _pkg()
            paths = pkg.write_canonical_dir(tmp)
            written = json.loads(paths["canonical_digest"].read_text(encoding="utf-8"))
            self.assertEqual(written["canonical_digest"], pkg.canonical_digest())

    def test_relationships_capture_linkage(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = _pkg().write_canonical_dir(tmp)
            rels = json.loads(paths["relationships"].read_text(encoding="utf-8"))
            types = {r["type"] for r in rels}
            self.assertIn("segment_in_group", types)
            self.assertIn("lane_of_segment", types)
            self.assertIn("movement_at_junction", types)

    def test_decisions_jsonl_one_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = _pkg().write_canonical_dir(tmp)
            lines = [l for l in paths["decisions"].read_text(encoding="utf-8").splitlines() if l]
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])["decision_id"], "dec:1")


if __name__ == "__main__":
    unittest.main()
