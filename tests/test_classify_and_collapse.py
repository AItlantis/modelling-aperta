"""Tests for `reverse_pair_classifier.classify_and_collapse` (step-7 classify path).

Asserts the multi-class dedup collapses only exact+logical duplicates, keeps
divided/parallel/ambiguous, preserves the binary collapser's stats shape, and
records a decision ledger.

Run with:
    python -m unittest tests.test_classify_and_collapse
"""

from __future__ import annotations

import unittest

import geopandas as gpd
from shapely.geometry import LineString

from aperta.reverse_pair_classifier import ClassifierConfig, classify_and_collapse

_CRS = "EPSG:32638"


def _line(coords):
    return LineString(coords)


def _row(link_id, frm, to, geom, **kw):
    base = {
        "link_id": link_id, "from_node": frm, "to_node": to, "name": "",
        "road_type": "Primary", "osm_highway": "primary", "direction": "2",
        "bridge": "", "tunnel": "", "level": "", "median": "", "geometry": geom,
    }
    base.update(kw)
    return base


def _gdf(rows):
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=_CRS)


class ClassifyAndCollapseTest(unittest.TestCase):
    def test_exact_twin_collapses_and_stats_shape(self) -> None:
        links = _gdf([
            _row("A_B_0", "A", "B", _line([(0, 0), (100, 0)]), name="St"),
            _row("B_A_0", "B", "A", _line([(100, 0), (0, 0)]), name="St"),
        ])
        deduped, stats, decisions = classify_and_collapse(links)
        self.assertEqual(stats["input_rows"], 2)
        self.assertEqual(stats["output_rows"], 1)
        self.assertEqual(stats["pairs_collapsed"], 1)
        # binary-collapser-compatible keys present
        for key in ("input_rows", "output_rows", "pairs_collapsed",
                    "dual_rows_in", "dual_rows_out"):
            self.assertIn(key, stats)
        self.assertEqual(len(decisions), 1)

    def test_divided_pair_is_kept(self) -> None:
        links = _gdf([
            _row("C_D_0", "C", "D", _line([(0, 50), (100, 50)]), median="yes"),
            _row("D_C_0", "D", "C", _line([(100, 52), (0, 52)]), median="yes"),
        ])
        deduped, stats, _ = classify_and_collapse(links)
        self.assertEqual(stats["output_rows"], 2)
        self.assertEqual(stats["pairs_collapsed"], 0)
        self.assertEqual(stats["class_counts"]["divided_pair"], 1)

    def test_mixed_set_collapses_only_duplicates(self) -> None:
        links = _gdf([
            _row("A_B_0", "A", "B", _line([(0, 0), (100, 0)]), name="St"),
            _row("B_A_0", "B", "A", _line([(100, 0), (0, 0)]), name="St"),
            _row("C_D_0", "C", "D", _line([(0, 50), (100, 50)]), median="yes"),
            _row("D_C_0", "D", "C", _line([(100, 52), (0, 52)]), median="yes"),
        ])
        deduped, stats, decisions = classify_and_collapse(links)
        self.assertEqual(stats["input_rows"], 4)
        self.assertEqual(stats["output_rows"], 3)
        self.assertEqual(stats["pairs_collapsed"], 1)
        self.assertEqual(len(decisions), 2)
        self.assertIn("A_B_0", set(deduped["link_id"]))
        self.assertTrue({"C_D_0", "D_C_0"}.issubset(set(deduped["link_id"])))

    def test_no_candidates_is_noop(self) -> None:
        links = _gdf([
            _row("A_B_0", "A", "B", _line([(0, 0), (100, 0)]), direction="1"),
        ])
        deduped, stats, decisions = classify_and_collapse(links)
        self.assertEqual(stats["output_rows"], 1)
        self.assertEqual(stats["pairs_collapsed"], 0)
        self.assertEqual(decisions, [])

    def test_columns_and_crs_preserved(self) -> None:
        links = _gdf([
            _row("A_B_0", "A", "B", _line([(0, 0), (100, 0)]), name="St"),
            _row("B_A_0", "B", "A", _line([(100, 0), (0, 0)]), name="St"),
        ])
        deduped, _, _ = classify_and_collapse(links)
        self.assertEqual(list(deduped.columns), list(links.columns))
        self.assertEqual(str(deduped.crs), _CRS)


if __name__ == "__main__":
    unittest.main()
