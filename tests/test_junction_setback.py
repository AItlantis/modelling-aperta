"""Tests for `aperta.junction_setback` (spec §8.4 stub).

Guards: never reverse geometry, preserve a minimum usable length, flag short
stubs rather than deleting them.

Run with:
    python -m unittest tests.test_junction_setback
"""

from __future__ import annotations

import unittest

import geopandas as gpd

from shapely.geometry import LineString, Point

from aperta.junction_setback import setback_approach, setback_incident_endpoints


class SetbackApproachTest(unittest.TestCase):
    def test_trims_junction_end(self) -> None:
        approach = LineString([(0, 0), (100, 0)])
        anchor = Point(100, 0)  # junction at the end
        result = setback_approach(approach, anchor, 10.0, min_usable_m=5.0)
        self.assertFalse(result.is_short_stub)
        self.assertAlmostEqual(result.geometry.length, 90.0, places=6)
        # start point (away from junction) preserved
        self.assertEqual(result.geometry.coords[0], (0.0, 0.0))

    def test_trims_junction_start(self) -> None:
        approach = LineString([(0, 0), (100, 0)])
        anchor = Point(0, 0)  # junction at the start
        result = setback_approach(approach, anchor, 10.0, min_usable_m=5.0)
        self.assertAlmostEqual(result.geometry.length, 90.0, places=6)
        # end point (away from junction) preserved
        self.assertEqual(result.geometry.coords[-1], (100.0, 0.0))

    def test_short_stub_flagged_and_not_trimmed(self) -> None:
        approach = LineString([(0, 0), (8, 0)])
        anchor = Point(8, 0)
        result = setback_approach(approach, anchor, 10.0, min_usable_m=5.0)
        self.assertTrue(result.is_short_stub)
        self.assertEqual(result.setback_applied_m, 0.0)
        self.assertEqual(list(result.geometry.coords), [(0.0, 0.0), (8.0, 0.0)])

    def test_min_usable_respected(self) -> None:
        approach = LineString([(0, 0), (12, 0)])
        anchor = Point(12, 0)
        # trimming 10 would leave 2 m < 5 m min -> flagged, unchanged
        result = setback_approach(approach, anchor, 10.0, min_usable_m=5.0)
        self.assertTrue(result.is_short_stub)

    def test_auto_end_detection_picks_nearest(self) -> None:
        approach = LineString([(0, 0), (50, 0), (100, 0)])
        anchor = Point(0, 0)
        result = setback_approach(approach, anchor, 10.0)
        # junction detected at start -> end preserved
        self.assertEqual(result.geometry.coords[-1], (100.0, 0.0))

    def test_degenerate_line_is_short_stub(self) -> None:
        approach = LineString([(0, 0), (0, 0)])
        result = setback_approach(approach, Point(0, 0), 5.0)
        self.assertTrue(result.is_short_stub)


if __name__ == "__main__":
    unittest.main()

class SetbackFrameTest(unittest.TestCase):
    def test_preserves_topology_and_attributes_without_mutating_input(self) -> None:
        links = gpd.GeoDataFrame({"from_node": ["a"], "to_node": ["b"], "road_type": ["Primary"], "geometry": [LineString([(0, 0), (100, 0)])]}, crs="EPSG:32630")
        nodes = gpd.GeoDataFrame({"node_id": ["a", "b"], "geometry": [Point(0, 0), Point(100, 0)]}, crs="EPSG:32630")
        updated, summary = setback_incident_endpoints(links, nodes, 10.0)
        self.assertEqual((updated.loc[0, "from_node"], updated.loc[0, "to_node"]), ("a", "b"))
        self.assertEqual(updated.loc[0, "road_type"], "Primary")
        self.assertAlmostEqual(updated.geometry.iloc[0].length, 80.0)
        self.assertEqual(summary.applied, 1)
        self.assertAlmostEqual(links.geometry.iloc[0].length, 100.0)

    def test_skips_grade_separated_missing_node_and_short(self) -> None:
        links = gpd.GeoDataFrame({"from_node": ["a", "missing", "a"], "to_node": ["b", "b", "b"], "bridge": [1, 0, 0], "level": [1, 0, 0], "geometry": [LineString([(0, 0), (100, 0)]), LineString([(0, 0), (100, 0)]), LineString([(0, 0), (8, 0)])]}, crs="EPSG:32630")
        nodes = gpd.GeoDataFrame({"node_id": ["a", "b"], "geometry": [Point(0, 0), Point(100, 0)]}, crs="EPSG:32630")
        updated, summary = setback_incident_endpoints(links, nodes, 10.0)
        self.assertEqual(updated.geometry.iloc[0], links.geometry.iloc[0])
        self.assertEqual(updated.geometry.iloc[1], links.geometry.iloc[1])
        self.assertEqual(updated.geometry.iloc[2], links.geometry.iloc[2])
        self.assertEqual(summary.skipped_grade_separated, 1)
        self.assertEqual(summary.skipped_missing_node, 1)
        self.assertGreaterEqual(summary.skipped_short, 1)
