"""Tests for `aperta.reverse_pair_classifier` (spec §7).

Focus on the safety-critical properties the audit calls out:

- exact / logical duplicates are collapsed;
- a true divided carriageway (median evidence, consistent separation) is NEVER
  collapsed (invariant §3.7, DG1);
- a grade conflict cannot be bypassed by a small distance (property §16.2);
- ambiguous pairs are surfaced, not collapsed;
- candidate generation is bounded and finds reverse twins.

Run with:
    python -m unittest tests.test_reverse_pair_classifier
"""

from __future__ import annotations

import unittest

import geopandas as gpd
from shapely.geometry import LineString

from aperta.network_entities import CarriagewayClass, DecisionType
from aperta.reverse_pair_classifier import (
    ClassifierConfig,
    classify_candidates,
    classify_pair,
    extract_features,
    generate_candidates,
)

_CRS = "EPSG:32638"


def _line(coords):
    return LineString(coords)


def _row(**kw):
    base = {
        "name": "",
        "road_type": "Primary",
        "osm_highway": "primary",
        "direction": "2",
        "bridge": "",
        "tunnel": "",
        "level": "",
        "median": "",
    }
    base.update(kw)
    return base


def _features(geom_a, row_a, geom_b, row_b, config=None):
    config = config or ClassifierConfig()
    return extract_features("seg:a", geom_a, row_a, "seg:b", geom_b, row_b, config)


class ClassifyPairTest(unittest.TestCase):
    def test_exact_duplicate_collapses(self) -> None:
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 0), (0, 0)])
        result = classify_pair(_features(fwd, _row(name="St"), rev, _row(name="St")))
        self.assertEqual(result.carriageway_class, CarriagewayClass.EXACT_DUPLICATE)
        self.assertEqual(result.decision.decision_type, DecisionType.COLLAPSE)
        self.assertEqual(len(result.decision.outputs), 1)

    def test_logical_duplicate_collapses(self) -> None:
        # Same road, small offset (< logical_max_lateral_sep), no median.
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 3.0), (0, 3.0)])
        result = classify_pair(_features(fwd, _row(name="St"), rev, _row(name="St")))
        self.assertEqual(result.carriageway_class, CarriagewayClass.LOGICAL_DUPLICATE)
        self.assertEqual(result.decision.decision_type, DecisionType.COLLAPSE)

    def test_divided_pair_with_median_evidence_is_retained(self) -> None:
        # Median tag present -> must retain separately even if geometrically close.
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 2.0), (0, 2.0)])
        result = classify_pair(
            _features(fwd, _row(median="yes"), rev, _row(median="yes"))
        )
        self.assertEqual(result.carriageway_class, CarriagewayClass.DIVIDED_PAIR)
        self.assertEqual(result.decision.decision_type, DecisionType.RETAIN)
        self.assertEqual(len(result.decision.outputs), 2)

    def test_divided_pair_by_consistent_wide_separation_is_retained(self) -> None:
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 10.0), (0, 10.0)])  # consistent 10 m apart
        result = classify_pair(_features(fwd, _row(), rev, _row()))
        self.assertEqual(result.carriageway_class, CarriagewayClass.DIVIDED_PAIR)
        self.assertEqual(result.decision.decision_type, DecisionType.RETAIN)

    def test_grade_conflict_never_collapses_even_when_close(self) -> None:
        # Geometrically an exact overlap, but one is a bridge -> must NOT collapse.
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 0), (0, 0)])
        result = classify_pair(
            _features(fwd, _row(bridge="yes"), rev, _row(bridge=""))
        )
        self.assertNotEqual(result.decision.decision_type, DecisionType.COLLAPSE)
        self.assertIn("grade_conflict", result.evidence_refs)

    def test_grade_conflict_by_level_difference(self) -> None:
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 0), (0, 0)])
        result = classify_pair(
            _features(fwd, _row(level="0"), rev, _row(level="1"))
        )
        self.assertNotEqual(result.decision.decision_type, DecisionType.COLLAPSE)

    def test_ambiguous_separation_band_is_surfaced_not_collapsed(self) -> None:
        # Separation right at the divided boundary, no median evidence -> ambiguous.
        cfg = ClassifierConfig()
        sep = cfg.divided_min_lateral_sep_m  # exactly on the boundary
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, sep), (0, sep)])
        result = classify_pair(_features(fwd, _row(), rev, _row(), cfg), cfg)
        self.assertEqual(result.carriageway_class, CarriagewayClass.AMBIGUOUS)
        self.assertNotEqual(result.decision.decision_type, DecisionType.COLLAPSE)

    def test_bowed_parallel_road_is_parallel_distinct(self) -> None:
        straight = _line([(0, 0), (100, 0)])
        bowed = _line([(100, 0), (50, 40), (0, 0)])
        result = classify_pair(
            _features(straight, _row(name="Main"), bowed, _row(name="Service"))
        )
        self.assertEqual(result.carriageway_class, CarriagewayClass.PARALLEL_DISTINCT)
        self.assertEqual(result.decision.decision_type, DecisionType.RETAIN)

    def test_decision_is_idempotent(self) -> None:
        fwd = _line([(0, 0), (100, 0)])
        rev = _line([(100, 0), (0, 0)])
        a = classify_pair(_features(fwd, _row(name="St"), rev, _row(name="St")))
        b = classify_pair(_features(fwd, _row(name="St"), rev, _row(name="St")))
        self.assertEqual(a.decision.decision_id, b.decision.decision_id)


class GenerateCandidatesTest(unittest.TestCase):
    def _gdf(self, rows):
        return gpd.GeoDataFrame(rows, geometry="geometry", crs=_CRS)

    def test_finds_reverse_twin_candidate(self) -> None:
        gdf = self._gdf([
            {**_row(name="St"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(name="St"), "link_id": "B_A_0", "from_node": "B",
             "to_node": "A", "geometry": _line([(100, 0), (0, 0)])},
        ])
        pairs = generate_candidates(gdf)
        self.assertEqual(pairs, [(0, 1)])

    def test_oneway_links_are_not_candidates(self) -> None:
        gdf = self._gdf([
            {**_row(direction="1"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(direction="1"), "link_id": "B_A_0", "from_node": "B",
             "to_node": "A", "geometry": _line([(100, 0), (0, 0)])},
        ])
        self.assertEqual(generate_candidates(gdf), [])

    def test_far_apart_links_are_not_candidates(self) -> None:
        gdf = self._gdf([
            {**_row(), "link_id": "A_B_0", "from_node": "A", "to_node": "B",
             "geometry": _line([(0, 0), (100, 0)])},
            {**_row(), "link_id": "C_D_0", "from_node": "C", "to_node": "D",
             "geometry": _line([(0, 500), (100, 500)])},
        ])
        self.assertEqual(generate_candidates(gdf), [])

    def test_same_direction_off_by_default(self) -> None:
        # Two coincident SAME-direction forward links are not candidates by
        # default (anti-parallel search only) -> back-compat.
        gdf = self._gdf([
            {**_row(direction="1"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(direction="1"), "link_id": "A_B_1", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
        ])
        self.assertEqual(generate_candidates(gdf), [])

    def test_same_direction_detected_when_enabled(self) -> None:
        gdf = self._gdf([
            {**_row(direction="1"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(direction="1"), "link_id": "A_B_1", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
        ])
        cfg = ClassifierConfig(detect_same_direction=True, exact_lateral_sep_m=0.5)
        results = classify_candidates(gdf, cfg)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].carriageway_class, CarriagewayClass.EXACT_DUPLICATE)
        self.assertEqual(results[0].decision.decision_type, DecisionType.COLLAPSE)

    def test_same_direction_distinct_parallel_not_collapsed(self) -> None:
        # Two same-direction forward links that are far apart -> not duplicates.
        gdf = self._gdf([
            {**_row(direction="1"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(direction="1"), "link_id": "C_D_0", "from_node": "C",
             "to_node": "D", "geometry": _line([(0, 30), (100, 30)])},
        ])
        cfg = ClassifierConfig(detect_same_direction=True)
        # endpoints are 30 m apart -> beyond endpoint_pair_tol -> no candidate
        self.assertEqual(generate_candidates(gdf, cfg), [])

    def test_end_to_end_classify_candidates(self) -> None:
        gdf = self._gdf([
            {**_row(name="St"), "link_id": "A_B_0", "from_node": "A",
             "to_node": "B", "geometry": _line([(0, 0), (100, 0)])},
            {**_row(name="St"), "link_id": "B_A_0", "from_node": "B",
             "to_node": "A", "geometry": _line([(100, 0), (0, 0)])},
        ])
        results = classify_candidates(gdf)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].carriageway_class, CarriagewayClass.EXACT_DUPLICATE)


if __name__ == "__main__":
    unittest.main()
