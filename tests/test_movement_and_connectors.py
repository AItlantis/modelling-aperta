"""Tests for Phase 4 movement derivation + connector curves (spec §9).

Run with:
    python -m unittest tests.test_movement_and_connectors
"""

from __future__ import annotations

import math
import unittest

from aperta.connector_curves import CurveGates, generate_connector, validate_bidirectional_pair
from aperta.network_entities import DirectedSegment, MovementClass
from aperta.movement_derivation import (
    classify_turn,
    compare_movement_sets,
    derive_movements,
    movement_signature,
)


def _seg(sid, coords, frm, to):
    wkt = "LINESTRING (" + ", ".join(f"{x} {y}" for x, y in coords) + ")"
    return DirectedSegment(sid, [f"osm:{sid}"], frm, to, wkt, "forward", "primary")


class ClassifyTurnTest(unittest.TestCase):
    def test_through(self):
        self.assertEqual(classify_turn(0, 0), MovementClass.THROUGH)

    def test_left_and_right(self):
        # math bearings: CCW positive -> +90 is a left turn
        self.assertEqual(classify_turn(0, 90), MovementClass.LEFT)
        self.assertEqual(classify_turn(0, -90 % 360), MovementClass.RIGHT)

    def test_uturn(self):
        self.assertEqual(classify_turn(0, 180), MovementClass.UTURN)


class MovementSignatureTest(unittest.TestCase):
    def test_stable_and_order_sensitive(self):
        a = movement_signature("jct:1", "seg:a", "seg:b", "through")
        b = movement_signature("jct:1", "seg:a", "seg:b", "through")
        self.assertEqual(a, b)
        # from/to are directional -> swapping changes identity
        self.assertNotEqual(a, movement_signature("jct:1", "seg:b", "seg:a", "through"))


class DeriveMovementsTest(unittest.TestCase):
    def _cross(self):
        # a + into junction J from west; departures to north, east, south
        return [
            _seg("in_w", [(-100, 0), (0, 0)], "W", "J"),
            _seg("out_n", [(0, 0), (0, 100)], "J", "N"),
            _seg("out_e", [(0, 0), (100, 0)], "J", "E"),
            _seg("out_s", [(0, 0), (0, -100)], "J", "S"),
        ]

    def test_movements_generated_for_each_departure(self):
        mv = derive_movements(self._cross())
        # one incoming, three outgoing -> 3 movements
        self.assertEqual(len(mv), 3)
        classes = {m.movement_class for m in mv}
        self.assertIn(MovementClass.THROUGH, classes)   # W->E
        self.assertIn(MovementClass.LEFT, classes)      # W->N
        self.assertIn(MovementClass.RIGHT, classes)     # W->S

    def test_turn_restriction_marks_forbidden(self):
        mv = derive_movements(self._cross(), forbidden=[("in_w", "out_n")])
        banned = [m for m in mv if m.from_segment_id == "in_w" and m.to_segment_id == "out_n"]
        self.assertEqual(len(banned), 1)
        self.assertFalse(banned[0].allowed)

    def test_deterministic_ordering(self):
        a = [m.movement_id for m in derive_movements(self._cross())]
        b = [m.movement_id for m in derive_movements(list(reversed(self._cross())))]
        self.assertEqual(a, b)


class CompareMovementSetsTest(unittest.TestCase):
    def test_identical_sets_f1_one(self):
        mv = derive_movements([
            _seg("in_w", [(-100, 0), (0, 0)], "W", "J"),
            _seg("out_e", [(0, 0), (100, 0)], "J", "E"),
        ])
        rep = compare_movement_sets(mv, mv)
        self.assertEqual(rep["f1"], 1.0)

    def test_missing_movement_lowers_recall(self):
        full = derive_movements([
            _seg("in_w", [(-100, 0), (0, 0)], "W", "J"),
            _seg("out_e", [(0, 0), (100, 0)], "J", "E"),
            _seg("out_n", [(0, 0), (0, 100)], "J", "N"),
        ])
        partial = full[:1]
        rep = compare_movement_sets(full, partial)
        self.assertLess(rep["recall"], 1.0)
        self.assertTrue(rep["missing"])


class ConnectorCurveTest(unittest.TestCase):
    def test_bidirectional_pair_requires_both_directions(self):
        validate_bidirectional_pair({"target_id": "s1", "eTo": {"direction": "eTo"}, "eFrom": {"direction": "eFrom"}})
        with self.assertRaisesRegex(ValueError, "eFrom"):
            validate_bidirectional_pair({"target_id": "s1", "eTo": {"direction": "eTo"}})

    def test_straight_through_connector_passes_gates(self):
        res = generate_connector(
            "conn:1", "mv:1", "lane:a", "lane:b",
            start_point=(0, 0), start_tangent=(1, 0),
            end_point=(20, 0), end_tangent=(1, 0),
        )
        self.assertTrue(res.passed_gates, res.violations)
        self.assertLess(res.connector.endpoint_gap_start, 0.01)
        self.assertLess(res.connector.tangent_error_start, 1.0)

    def test_curve_endpoints_match_inputs(self):
        res = generate_connector(
            "conn:2", "mv:1", "lane:a", "lane:b",
            start_point=(0, 0), start_tangent=(1, 0),
            end_point=(10, 10), end_tangent=(0, 1),
        )
        coords = list(res.curve.coords)
        self.assertAlmostEqual(coords[0][0], 0.0, places=6)
        self.assertAlmostEqual(coords[-1][1], 10.0, places=6)

    def test_tight_turn_flags_curvature(self):
        # a very short, sharp reversal should trip the curvature gate
        res = generate_connector(
            "conn:3", "mv:1", "lane:a", "lane:b",
            start_point=(0, 0), start_tangent=(1, 0),
            end_point=(1, 0), end_tangent=(-1, 0),
            gates=CurveGates(max_curvature_1_per_m=0.1),
        )
        self.assertFalse(res.passed_gates)
        self.assertIn("curvature_exceeded", res.violations)


if __name__ == "__main__":
    unittest.main()
