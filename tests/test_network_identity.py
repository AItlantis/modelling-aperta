"""Tests for `aperta.network_identity` — deterministic canonical IDs.

Covers spec §16.1 (stable ID generation) and §16.2 property tests: entity
ordering does not change IDs, symmetric relations are order-independent, and
directed segments keep orientation. Also a coarse collision smoke over many
synthetic inputs (§17.1 target: 0 collisions).

Run with:
    python -m unittest tests.test_network_identity
"""

from __future__ import annotations

import unittest

from aperta.network_identity import (
    carriageway_group_id,
    decision_id,
    directed_segment_id,
    junction_cluster_id,
    reverse_pair_key,
    source_node_id,
    source_way_id,
)


class SourceIdTest(unittest.TestCase):
    def test_source_way_id_is_stable_and_readable(self) -> None:
        self.assertEqual(source_way_id(123), "way:123")
        self.assertEqual(source_way_id("123"), "way:123")

    def test_source_node_id_is_stable(self) -> None:
        self.assertEqual(source_node_id(7), "node:7")


class DirectedSegmentIdTest(unittest.TestCase):
    def test_deterministic(self) -> None:
        self.assertEqual(
            directed_segment_id("A", "B", key=0),
            directed_segment_id("A", "B", key=0),
        )

    def test_orientation_is_preserved(self) -> None:
        # A directed segment A->B is not the same entity as B->A.
        self.assertNotEqual(
            directed_segment_id("A", "B"),
            directed_segment_id("B", "A"),
        )

    def test_key_disambiguates_parallel_edges(self) -> None:
        self.assertNotEqual(
            directed_segment_id("A", "B", key=0),
            directed_segment_id("A", "B", key=1),
        )

    def test_has_namespace_prefix(self) -> None:
        self.assertTrue(directed_segment_id("A", "B").startswith("seg:"))


class SymmetricIdTest(unittest.TestCase):
    def test_carriageway_group_is_order_independent(self) -> None:
        self.assertEqual(
            carriageway_group_id(["seg:1", "seg:2"]),
            carriageway_group_id(["seg:2", "seg:1"]),
        )

    def test_carriageway_group_dedupes_members(self) -> None:
        self.assertEqual(
            carriageway_group_id(["seg:1", "seg:2", "seg:1"]),
            carriageway_group_id(["seg:1", "seg:2"]),
        )

    def test_junction_cluster_is_order_independent(self) -> None:
        self.assertEqual(
            junction_cluster_id(["node:1", "node:2", "node:3"]),
            junction_cluster_id(["node:3", "node:1", "node:2"]),
        )

    def test_reverse_pair_key_is_order_independent(self) -> None:
        self.assertEqual(
            reverse_pair_key("seg:a", "seg:b"),
            reverse_pair_key("seg:b", "seg:a"),
        )

    def test_distinct_membership_yields_distinct_id(self) -> None:
        self.assertNotEqual(
            junction_cluster_id(["node:1", "node:2"]),
            junction_cluster_id(["node:1", "node:3"]),
        )


class DecisionIdTest(unittest.TestCase):
    def test_idempotent_for_same_rule_and_inputs(self) -> None:
        first = decision_id("collapse", ["seg:1", "seg:2"], "LOGICAL_DUP_V1")
        second = decision_id("collapse", ["seg:2", "seg:1"], "LOGICAL_DUP_V1")
        self.assertEqual(first, second)

    def test_rule_change_changes_id(self) -> None:
        self.assertNotEqual(
            decision_id("collapse", ["seg:1", "seg:2"], "RULE_A"),
            decision_id("collapse", ["seg:1", "seg:2"], "RULE_B"),
        )


class CollisionSmokeTest(unittest.TestCase):
    def test_no_collisions_over_many_segments(self) -> None:
        ids = set()
        for u in range(200):
            for v in range(200):
                if u == v:
                    continue
                ids.add(directed_segment_id(f"n{u}", f"n{v}"))
        # 200*199 = 39800 distinct directed pairs, all IDs must be unique.
        self.assertEqual(len(ids), 200 * 199)

    def test_unit_separator_prevents_boundary_collision(self) -> None:
        # ("ab","c") and ("a","bc") must not hash to the same group.
        self.assertNotEqual(
            carriageway_group_id(["ab", "c"]),
            carriageway_group_id(["a", "bc"]),
        )


if __name__ == "__main__":
    unittest.main()
