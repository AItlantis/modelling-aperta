"""Tests for `aperta.junction_clustering` (spec §8.1, §8.2).

Critical property (§16.2): the grade guard cannot be bypassed by proximity —
two coincident nodes at different grades never merge.

Run with:
    python -m unittest tests.test_junction_clustering
"""

from __future__ import annotations

import unittest

import geopandas as gpd
from shapely.geometry import Point

from aperta.junction_clustering import (
    ClusterConfig,
    NodeGrade,
    cluster_junctions,
    grade_guard_blocks,
)

_CRS = "EPSG:32638"


def _nodes(rows):
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=_CRS)


def _node(node_id, x, y, **kw):
    base = {"node_id": node_id, "highway": "", "bridge": "", "tunnel": "",
            "level": "", "geometry": Point(x, y)}
    base.update(kw)
    return base


class GradeGuardTest(unittest.TestCase):
    def test_differing_level_blocks(self) -> None:
        self.assertTrue(grade_guard_blocks(NodeGrade(level="0"), NodeGrade(level="1")))

    def test_bridge_mismatch_blocks(self) -> None:
        self.assertTrue(grade_guard_blocks(NodeGrade(bridge=True), NodeGrade()))

    def test_same_grade_does_not_block(self) -> None:
        self.assertFalse(grade_guard_blocks(NodeGrade(level="0"), NodeGrade(level="0")))

    def test_absent_grade_does_not_block(self) -> None:
        self.assertFalse(grade_guard_blocks(NodeGrade(), NodeGrade()))


class ClusterJunctionsTest(unittest.TestCase):
    def test_close_nodes_merge(self) -> None:
        nodes = _nodes([_node("n1", 0, 0), _node("n2", 5, 0)])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=20))
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].member_source_nodes, ["n1", "n2"])

    def test_far_nodes_stay_separate(self) -> None:
        nodes = _nodes([_node("n1", 0, 0), _node("n2", 500, 0)])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=20))
        self.assertEqual(len(clusters), 2)

    def test_grade_guard_not_bypassed_by_zero_distance(self) -> None:
        # Two coincident nodes but at different levels -> must NOT merge (§16.2).
        nodes = _nodes([
            _node("n1", 0, 0, level="0"),
            _node("n2", 0, 0, level="1"),
        ])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=50))
        self.assertEqual(len(clusters), 2)

    def test_transitive_merge_does_not_cross_grade_boundary(self) -> None:
        # A-B and B-C are close, but A and C are explicit grade-separated nodes.
        nodes = _nodes([
            _node("a", 0, 0, level="0"),
            _node("b", 5, 0),
            _node("c", 10, 0, level="1"),
        ])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=6))
        memberships = [set(cluster.member_source_nodes) for cluster in clusters]
        self.assertEqual(len(clusters), 2)
        self.assertIn({"a", "b"}, memberships)
        self.assertIn({"c"}, memberships)

    def test_bridge_over_road_not_merged(self) -> None:
        nodes = _nodes([
            _node("n1", 0, 0, bridge="yes"),
            _node("n2", 3, 0, bridge=""),
        ])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=20))
        self.assertEqual(len(clusters), 2)

    def test_exclusion_pair_blocks_merge(self) -> None:
        nodes = _nodes([_node("n1", 0, 0), _node("n2", 5, 0)])
        clusters = cluster_junctions(
            nodes,
            ClusterConfig(proximity_m=20),
            exclusion_pairs={frozenset({"n1", "n2"})},
        )
        self.assertEqual(len(clusters), 2)

    def test_cluster_ids_are_stable_and_membership_explicit(self) -> None:
        nodes = _nodes([_node("n1", 0, 0), _node("n2", 5, 0), _node("n3", 8, 0)])
        first = cluster_junctions(nodes, ClusterConfig(proximity_m=20))
        second = cluster_junctions(nodes.iloc[::-1].copy(), ClusterConfig(proximity_m=20))
        self.assertEqual(
            {c.junction_id for c in first},
            {c.junction_id for c in second},
        )

    def test_every_node_has_exactly_one_membership(self) -> None:
        nodes = _nodes([_node(f"n{i}", i * 100, 0) for i in range(5)])
        clusters = cluster_junctions(nodes, ClusterConfig(proximity_m=20))
        all_members = [m for c in clusters for m in c.member_source_nodes]
        self.assertEqual(sorted(all_members), [f"n{i}" for i in range(5)])
        self.assertEqual(len(all_members), len(set(all_members)))


if __name__ == "__main__":
    unittest.main()
