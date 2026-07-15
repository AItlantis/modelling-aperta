"""Tests for `aperta.geometry_diff` (spec §12, P0.3).

Uses small in-memory FeatureCollections so the metrics are checkable by hand.

Run with:
    python -m unittest tests.test_geometry_diff
"""

from __future__ import annotations

import unittest

from aperta.geometry_diff import ExportedNetwork, compare_networks


def _section(sid, coords, **props):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "properties": {"section_id": sid, **props},
    }


def _connector(o_sec, d_sec, o_lane, d_lane):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
        "properties": {
            "origin_section_id": o_sec, "dest_section_id": d_sec,
            "origin_lane": o_lane, "dest_lane": d_lane,
        },
    }


class CompareNetworksTest(unittest.TestCase):
    def test_counts(self):
        left = ExportedNetwork(
            "L", sections=[_section(1, [(0, 0), (100, 0)])],
            lane_connectors=[_connector(1, 2, 0, 0)],
        )
        right = ExportedNetwork("R", sections=[_section(1, [(0, 0), (100, 0)])])
        report = compare_networks(left, right)
        self.assertEqual(report.counts["left"]["sections"], 1)
        self.assertEqual(report.counts["left"]["lane_connectors"], 1)
        self.assertEqual(report.counts["right"]["lane_connectors"], 0)

    def test_identical_networks_have_zero_nearest_distance(self):
        secs = [_section(1, [(0, 0), (100, 0)]), _section(2, [(0, 10), (100, 10)])]
        left = ExportedNetwork("L", sections=list(secs))
        right = ExportedNetwork("R", sections=list(secs))
        report = compare_networks(left, right)
        self.assertEqual(report.bidirectional_nearest["left_to_right"]["max"], 0.0)
        self.assertEqual(report.bidirectional_nearest["right_to_left"]["max"], 0.0)

    def test_offset_network_nearest_distance(self):
        left = ExportedNetwork("L", sections=[_section(1, [(0, 0), (100, 0)])])
        right = ExportedNetwork("R", sections=[_section(1, [(0, 5), (100, 5)])])
        report = compare_networks(left, right)
        self.assertAlmostEqual(
            report.bidirectional_nearest["left_to_right"]["max"], 5.0, places=3
        )

    def test_short_sections_counted(self):
        left = ExportedNetwork("L", sections=[
            _section(1, [(0, 0), (5, 0)]),      # 5 m -> short
            _section(2, [(0, 0), (100, 0)]),    # 100 m -> not short
        ])
        right = ExportedNetwork("R")
        report = compare_networks(left, right, short_section_m=10.0)
        self.assertEqual(report.short_sections["left"], 1)

    def test_endpoint_near_overlaps_counted(self):
        # Two endpoints CLOSE but not identical (0.3 m) -> a near-overlap defect
        # (two nodes that should be one). An exact shared endpoint (dist 0) is
        # proper junction connectivity and must NOT count.
        left = ExportedNetwork("L", sections=[
            _section(1, [(0, 0), (100, 0)]),
            _section(2, [(100.3, 0), (100.3, 100)]),  # near (100,0), off by 0.3 m
        ])
        right = ExportedNetwork("R")
        report = compare_networks(left, right, endpoint_tol_m=0.5)
        self.assertGreaterEqual(report.endpoint_near_overlaps["left"], 1)

    def test_exact_shared_endpoint_is_not_a_near_overlap(self):
        # proper connectivity: distance exactly 0 is not a defect
        left = ExportedNetwork("L", sections=[
            _section(1, [(0, 0), (100, 0)]),
            _section(2, [(100, 0), (100, 100)]),  # shares (100,0) exactly
        ])
        right = ExportedNetwork("R")
        report = compare_networks(left, right, endpoint_tol_m=0.5)
        self.assertEqual(report.endpoint_near_overlaps["left"], 0)

    def test_duplicate_multiplicity_detects_reverse_twin(self):
        left = ExportedNetwork("L", sections=[
            _section(1, [(0, 0), (100, 0)]),
            _section(2, [(100, 0), (0, 0)]),   # reverse duplicate
            _section(3, [(0, 50), (100, 50)]),  # distinct
        ])
        right = ExportedNetwork("R")
        report = compare_networks(left, right, duplicate_tol_m=1.0)
        self.assertEqual(report.duplicate_multiplicity["left"], 1)

    def test_lane_count_delta(self):
        left = ExportedNetwork("L", lanes=[{}, {}, {}])
        right = ExportedNetwork("R", lanes=[{}])
        report = compare_networks(left, right)
        self.assertEqual(report.lane_count_delta, -2)

    def test_connector_signature_matching(self):
        left = ExportedNetwork("L", lane_connectors=[
            _connector(1, 2, 0, 0), _connector(1, 2, 1, 1),
        ])
        right = ExportedNetwork("R", lane_connectors=[
            _connector(1, 2, 0, 0), _connector(3, 4, 0, 0),
        ])
        report = compare_networks(left, right)
        self.assertEqual(report.connector_match["shared_signatures"], 1)
        self.assertEqual(report.connector_match["left_only_signatures"], 1)
        self.assertEqual(report.connector_match["right_only_signatures"], 1)

    def test_report_is_serializable(self):
        import json

        left = ExportedNetwork("L", sections=[_section(1, [(0, 0), (100, 0)])])
        right = ExportedNetwork("R", sections=[_section(1, [(0, 0), (100, 0)])])
        report = compare_networks(left, right)
        self.assertIn("counts", json.loads(json.dumps(report.to_dict())))


if __name__ == "__main__":
    unittest.main()
