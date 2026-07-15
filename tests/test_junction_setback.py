"""Tests for `aperta.junction_setback` (spec §8.4 stub).

Guards: never reverse geometry, preserve a minimum usable length, flag short
stubs rather than deleting them.

Run with:
    python -m unittest tests.test_junction_setback
"""

from __future__ import annotations

import unittest

from shapely.geometry import LineString, Point

from aperta.junction_setback import setback_approach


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
