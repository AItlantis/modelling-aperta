"""Golden-fixture regression tests (P0.4 / spec §16.3 fixture #1).

Validates the Riyadh AWR hand-fixed layer against its recorded baseline and
acceptance thresholds. This locks in the accepted structural truth: the fixed
layer has 13 sections / 76 lane connectors, zero duplicate carriageways, and
zero short sections. A regression in the exporter or the geometry-diff metrics
that changes these will fail here.

Run with:
    python -m unittest tests.test_golden_fixture
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from aperta.geometry_diff import ExportedNetwork, compare_networks

_FIXTURE = Path(__file__).parent / "fixtures" / "riyadh_awr_golden"


def _load_json(name: str) -> dict:
    return json.loads((_FIXTURE / name).read_text(encoding="utf-8"))


class GoldenFixturePresenceTest(unittest.TestCase):
    def test_all_geojson_layers_present(self):
        for kind in ("sections", "nodes", "lanes", "turns", "lane_connectors"):
            path = _FIXTURE / f"fixed.{kind}.geojson"
            self.assertTrue(path.exists(), f"missing {path.name}")
            fc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(fc["type"], "FeatureCollection")

    def test_baseline_and_thresholds_present(self):
        self.assertTrue((_FIXTURE / "baseline_metrics.json").exists())
        self.assertTrue((_FIXTURE / "acceptance_thresholds.json").exists())


class GoldenFixtureMetricsTest(unittest.TestCase):
    def setUp(self):
        self.net = ExportedNetwork.from_prefix(_FIXTURE / "fixed", "fixed")
        self.baseline = _load_json("baseline_metrics.json")
        self.thresholds = _load_json("acceptance_thresholds.json")
        # self-comparison surfaces the intra-layer structural metrics
        self.report = compare_networks(self.net, self.net).to_dict()

    def test_counts_match_baseline_exactly(self):
        counts = self.report["counts"]["left"]
        for key, expected in self.baseline["counts"].items():
            self.assertEqual(counts[key], expected, f"{key} drifted")

    def test_matches_audit_kpis(self):
        counts = self.report["counts"]["left"]
        # the two headline audit numbers for the fixed footprint
        self.assertEqual(counts["sections"], 13)
        self.assertEqual(counts["lane_connectors"], 76)

    def test_no_duplicate_carriageways(self):
        self.assertLessEqual(
            self.report["duplicate_multiplicity"]["left"],
            self.thresholds["max_duplicate_multiplicity"],
        )

    def test_no_unexplained_short_sections(self):
        self.assertLessEqual(
            self.report["short_sections"]["left"],
            self.thresholds["max_short_sections"],
        )

    def test_endpoint_near_overlaps_within_threshold(self):
        self.assertLessEqual(
            self.report["endpoint_near_overlaps"]["left"],
            self.thresholds["max_endpoint_near_overlaps"],
        )

    def test_sections_exact_threshold(self):
        self.assertEqual(
            self.report["counts"]["left"]["sections"],
            self.thresholds["sections_exact"],
        )


if __name__ == "__main__":
    unittest.main()
