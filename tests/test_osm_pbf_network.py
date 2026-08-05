"""Tests for `aperta.osm_pbf_network`.

No live `osmium`/`pyogrio` install or PBF file is required: `osmium` is
stubbed with plain Python objects mirroring its `SimpleHandler`/`TagList`/
`Node`/`Way` surface (mirrors the `_OsmnxStub` pattern in
`test_osm_helpers.py`), and the pure-logic functions
(`split_ways_to_links`, `largest_component_records`, `is_drivable_way`,
`osmid_of_link_id`) are fed synthetic records directly.

Run with:
    python -m unittest tests.test_osm_pbf_network
"""

from __future__ import annotations

import importlib
import sys
import unittest
from collections import Counter
from unittest import mock

import pandas as pd
from shapely.geometry import box

from aperta import osm_pbf_network
from aperta.osm_pbf_network import (
    DRIVE_HIGHWAYS,
    EXCLUDED_ACCESS_VALUES,
    collect_drive_ways,
    is_drivable_way,
    join_way_tags_from_pbf,
    largest_component_records,
    osmid_of_link_id,
    split_ways_to_links,
)

# ---------------------------------------------------------------------------
# `osmium` stub -- no real osmium install / PBF file needed.
# ---------------------------------------------------------------------------


class _FakeTag:
    def __init__(self, k, v):
        self.k = k
        self.v = v


class _FakeTagList:
    """Mimics `osmium.osm.TagList`: `.get(key)` + iteration over tags."""

    def __init__(self, tags):
        self._tags = dict(tags)

    def get(self, key, default=None):
        return self._tags.get(key, default)

    def __iter__(self):
        return iter(_FakeTag(k, v) for k, v in self._tags.items())


class _FakeNode:
    def __init__(self, ref, lon, lat):
        self.ref = ref
        self.lon = lon
        self.lat = lat


class _FakeWay:
    def __init__(self, way_id, tags, nodes):
        self.id = way_id
        self.tags = _FakeTagList(tags)
        self.nodes = [_FakeNode(ref, lon, lat) for ref, lon, lat in nodes]


class _FakeSimpleHandler:
    """Mimics `osmium.SimpleHandler`: `apply_file` replays canned ways."""

    ways_to_replay: list = []

    def apply_file(self, path, locations=True):
        for way in type(self).ways_to_replay:
            self.way(way)


class _FakeOsmiumModule:
    SimpleHandler = _FakeSimpleHandler


# ---------------------------------------------------------------------------
# is_drivable_way
# ---------------------------------------------------------------------------


class IsDrivableWayTest(unittest.TestCase):
    def test_every_drive_highway_is_drivable(self):
        for highway in DRIVE_HIGHWAYS:
            with self.subTest(highway=highway):
                self.assertTrue(is_drivable_way({"highway": highway}))

    def test_non_drive_highway_rejected(self):
        for highway in ("footway", "cycleway", "path", "steps", "pedestrian"):
            with self.subTest(highway=highway):
                self.assertFalse(is_drivable_way({"highway": highway}))

    def test_missing_highway_rejected(self):
        self.assertFalse(is_drivable_way({}))

    def test_area_yes_rejected(self):
        self.assertFalse(is_drivable_way({"highway": "residential", "area": "yes"}))

    def test_area_no_still_drivable(self):
        self.assertTrue(is_drivable_way({"highway": "residential", "area": "no"}))

    def test_excluded_access_values_rejected_on_every_access_key(self):
        for key in ("access", "motor_vehicle", "motorcar", "vehicle"):
            for value in EXCLUDED_ACCESS_VALUES:
                with self.subTest(key=key, value=value):
                    self.assertFalse(is_drivable_way({"highway": "residential", key: value}))

    def test_permitted_access_value_kept(self):
        self.assertTrue(is_drivable_way({"highway": "residential", "access": "yes"}))
        self.assertTrue(is_drivable_way({"highway": "residential", "access": "destination"}))

    def test_excluded_service_values_rejected(self):
        for value in ("parking_aisle", "driveway", "drive-through"):
            with self.subTest(value=value):
                self.assertFalse(is_drivable_way({"highway": "service", "service": value}))

    def test_other_service_values_kept(self):
        self.assertTrue(is_drivable_way({"highway": "service", "service": "alley"}))

    def test_private_roads_are_excluded_by_default(self):
        self.assertFalse(is_drivable_way({"highway": "service", "access": "private"}))
        self.assertFalse(is_drivable_way({"highway": "residential", "access": "private"}))

    def test_private_service_roads_can_be_included_without_service_exceptions(self):
        self.assertTrue(is_drivable_way({"highway": "service", "access": "private"}, include_private_service_roads=True))
        for service in ("parking_aisle", "driveway", "drive-through"):
            self.assertFalse(is_drivable_way({"highway": "service", "service": service, "access": "private"}, include_private_service_roads=True))

    def test_private_local_roads_are_opt_in(self):
        for highway in ("residential", "unclassified"):
            self.assertTrue(is_drivable_way({"highway": highway, "access": "private"}, include_private_residential_unclassified_roads=True))

    def test_custom_drive_highways_and_excluded_access_respected(self):
        self.assertTrue(
            is_drivable_way(
                {"highway": "footway"}, drive_highways=frozenset({"footway"})
            )
        )
        self.assertFalse(
            is_drivable_way(
                {"highway": "residential", "access": "customers"},
                excluded_access=frozenset({"customers"}),
            )
        )


# ---------------------------------------------------------------------------
# osmid_of_link_id
# ---------------------------------------------------------------------------


class OsmidOfLinkIdTest(unittest.TestCase):
    def test_extracts_first_token(self):
        self.assertEqual(osmid_of_link_id("100_0_1"), "100")
        self.assertEqual(osmid_of_link_id("42_5_9"), "42")

    def test_accepts_non_string_input(self):
        self.assertEqual(osmid_of_link_id(100), "100")


# ---------------------------------------------------------------------------
# split_ways_to_links -- reverse-direction splitting at a shared node.
# ---------------------------------------------------------------------------


class SplitWaysToLinksTest(unittest.TestCase):
    """A 3-way fixture: ways A (nodes 1-2-3, oneway=-1) and B (nodes 2-4,
    two-way) share node 2, so way A must split there and both of its
    segments must come out reversed (`oneway=-1` swaps from/to)."""

    def setUp(self):
        self.polygon = box(-1, -1, 3, 3)
        self.way_a = {
            "way_id": 100,
            "node_ids": [1, 2, 3],
            "coords": [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)],
            "tags": {"highway": "residential", "oneway": "-1"},
        }
        self.way_b = {
            "way_id": 200,
            "node_ids": [2, 4],
            "coords": [(1.0, 0.0), (1.0, 1.0)],
            "tags": {
                "highway": "residential",
                "junction": "roundabout",
                "ref": "R1",
                "lanes:forward": "2",
                "lanes:backward": "1",
                "turn:lanes": "left|through",
                "change:lanes": "yes|no",
                "access": "yes",
                "surface": "asphalt",
            },
        }
        self.node_counts = Counter({1: 1, 2: 2, 3: 1, 4: 1})

    def test_splits_at_shared_node(self):
        links, _ = split_ways_to_links(
            [self.way_a, self.way_b], self.node_counts, self.polygon
        )
        link_ids = {link["link_id"] for link in links}
        # way A splits into two segments at node 2; way B stays whole.
        self.assertEqual(link_ids, {"100_0_1", "100_1_2", "200_0_1"})

    def test_oneway_minus_one_reverses_from_to(self):
        links, _ = split_ways_to_links(
            [self.way_a, self.way_b], self.node_counts, self.polygon
        )
        by_id = {link["link_id"]: link for link in links}
        # Segment 1-2 (nodes [1, 2]) reversed -> from=2, to=1, direction "1".
        self.assertEqual(by_id["100_0_1"]["from_node"], "2")
        self.assertEqual(by_id["100_0_1"]["to_node"], "1")
        self.assertEqual(by_id["100_0_1"]["direction"], "1")
        # Segment 2-3 (nodes [2, 3]) reversed -> from=3, to=2, direction "1".
        self.assertEqual(by_id["100_1_2"]["from_node"], "3")
        self.assertEqual(by_id["100_1_2"]["to_node"], "2")
        self.assertEqual(by_id["100_1_2"]["direction"], "1")

    def test_two_way_segment_not_reversed(self):
        links, _ = split_ways_to_links(
            [self.way_a, self.way_b], self.node_counts, self.polygon
        )
        by_id = {link["link_id"]: link for link in links}
        self.assertEqual(by_id["200_0_1"]["from_node"], "2")
        self.assertEqual(by_id["200_0_1"]["to_node"], "4")
        self.assertEqual(by_id["200_0_1"]["direction"], "2")

    def test_preserves_geometry_review_tags(self):
        links, _ = split_ways_to_links(
            [self.way_b], Counter({2: 1, 4: 1}), self.polygon
        )
        row = links[0]
        self.assertEqual(row["junction"], "roundabout")
        self.assertEqual(row["is_roundabout"], 1)
        self.assertEqual(row["ref"], "R1")
        self.assertEqual(row["lanes_forward"], 2)
        self.assertEqual(row["lanes_backward"], 1)
        self.assertEqual(row["turn_lanes"], "left|through")
        self.assertEqual(row["change_lanes"], "yes|no")

    def test_node_points_cover_every_endpoint(self):
        _, node_points = split_ways_to_links(
            [self.way_a, self.way_b], self.node_counts, self.polygon
        )
        self.assertEqual(set(node_points), {1, 2, 3, 4})
        self.assertEqual(node_points[2], (1.0, 0.0))

    def test_segment_outside_polygon_dropped(self):
        far_way = {
            "way_id": 300,
            "node_ids": [5, 6],
            "coords": [(50.0, 50.0), (51.0, 51.0)],
            "tags": {"highway": "residential"},
        }
        links, _ = split_ways_to_links(
            [far_way], Counter({5: 1, 6: 1}), self.polygon
        )
        self.assertEqual(links, [])


# ---------------------------------------------------------------------------
# largest_component_records -- drops a disconnected island.
# ---------------------------------------------------------------------------


class LargestComponentRecordsTest(unittest.TestCase):
    def test_drops_disconnected_single_link_island(self):
        links = [
            {"link_id": "100_0_1", "from_node": "2", "to_node": "1"},
            {"link_id": "100_1_2", "from_node": "3", "to_node": "2"},
            {"link_id": "200_0_1", "from_node": "2", "to_node": "4"},
            # Disconnected island: shares no node with the group above.
            {"link_id": "999_0_1", "from_node": "9", "to_node": "10"},
        ]
        node_points = {
            1: (0.0, 0.0),
            2: (1.0, 0.0),
            3: (2.0, 0.0),
            4: (1.0, 1.0),
            9: (50.0, 50.0),
            10: (51.0, 51.0),
        }
        filtered_links, filtered_nodes = largest_component_records(links, node_points)

        self.assertEqual(
            {link["link_id"] for link in filtered_links},
            {"100_0_1", "100_1_2", "200_0_1"},
        )
        self.assertEqual(set(filtered_nodes), {1, 2, 3, 4})

    def test_empty_input_returns_empty(self):
        self.assertEqual(largest_component_records([], {}), ([], {}))


# ---------------------------------------------------------------------------
# collect_drive_ways -- stubbed osmium, no real PBF file.
# ---------------------------------------------------------------------------


class CollectDriveWaysTest(unittest.TestCase):
    def test_filters_non_drivable_and_out_of_polygon_ways(self):
        polygon = box(0, 0, 10, 10)
        drivable_inside = _FakeWay(
            1, {"highway": "residential"}, [(11, 1.0, 1.0), (12, 2.0, 2.0)]
        )
        not_drivable = _FakeWay(
            2, {"highway": "footway"}, [(13, 3.0, 3.0), (14, 4.0, 4.0)]
        )
        drivable_outside = _FakeWay(
            3, {"highway": "residential"}, [(15, 50.0, 50.0), (16, 51.0, 51.0)]
        )
        _FakeSimpleHandler.ways_to_replay = [drivable_inside, not_drivable, drivable_outside]
        try:
            with mock.patch.dict(sys.modules, {"osmium": _FakeOsmiumModule}):
                ways, node_counts = collect_drive_ways("fake.osm.pbf", polygon)
        finally:
            _FakeSimpleHandler.ways_to_replay = []

        self.assertEqual([way["way_id"] for way in ways], [1])
        self.assertEqual(ways[0]["node_ids"], [11, 12])
        self.assertEqual(node_counts[11], 1)
        self.assertEqual(node_counts[12], 1)
        self.assertNotIn(13, node_counts)

    def test_missing_osmium_raises_helpful_error(self):
        with mock.patch.dict(sys.modules, {"osmium": None}):
            with self.assertRaisesRegex(ImportError, "osmium"):
                collect_drive_ways("fake.osm.pbf", box(0, 0, 1, 1))


# ---------------------------------------------------------------------------
# Module import without osmium installed at all.
# ---------------------------------------------------------------------------


class ModuleImportsWithoutOsmiumTest(unittest.TestCase):
    def test_module_reloads_cleanly_with_osmium_absent(self):
        with mock.patch.dict(sys.modules, {"osmium": None}):
            importlib.reload(osm_pbf_network)
        # Restore normal state so later tests in this process aren't affected.
        importlib.reload(osm_pbf_network)


# ---------------------------------------------------------------------------
# join_way_tags_from_pbf -- link_id-scheme guard.
# ---------------------------------------------------------------------------


class JoinWayTagsFromPbfGuardTest(unittest.TestCase):
    def test_raises_on_osmnx_u_v_k_link_id_scheme(self):
        # First token of every link_id equals from_node -> osmnx {u}_{v}_{k}.
        links_gdf = pd.DataFrame(
            {
                "link_id": ["10_20_0", "20_30_0", "30_40_0"],
                "from_node": ["10", "20", "30"],
                "to_node": ["20", "30", "40"],
            }
        )
        nodes_gdf = pd.DataFrame({"node_id": ["10", "20", "30", "40"]})
        with self.assertRaisesRegex(ValueError, "osmnx"):
            join_way_tags_from_pbf("unused.pbf", (0, 0, 0, 0), links_gdf, nodes_gdf)

    def test_does_not_false_positive_on_osmid_seg_k_scheme(self):
        # This is the expected `{osmid}_{seg}_{k}` scheme: first token (way
        # id) never equals from_node. The guard must let this through; the
        # subsequent lazy `pyogrio` import then raises instead (no pyogrio
        # required to prove the guard didn't misfire).
        links_gdf = pd.DataFrame(
            {
                "link_id": ["100_0_1", "100_1_2", "200_0_1"],
                "from_node": ["2", "3", "2"],
                "to_node": ["1", "2", "4"],
            }
        )
        nodes_gdf = pd.DataFrame({"node_id": ["1", "2", "3", "4"]})
        with mock.patch.dict(sys.modules, {"pyogrio": None}):
            with self.assertRaises(ImportError):
                join_way_tags_from_pbf("unused.pbf", (0, 0, 0, 0), links_gdf, nodes_gdf)

    def test_missing_link_id_or_from_node_column_skips_guard(self):
        # No `from_node` column -> guard can't run -> falls through to the
        # (missing) pyogrio import rather than a spurious ValueError.
        links_gdf = pd.DataFrame({"link_id": ["10_20_0", "20_30_0"]})
        nodes_gdf = pd.DataFrame({"node_id": ["10", "20", "30"]})
        with mock.patch.dict(sys.modules, {"pyogrio": None}):
            with self.assertRaises(ImportError):
                join_way_tags_from_pbf("unused.pbf", (0, 0, 0, 0), links_gdf, nodes_gdf)


if __name__ == "__main__":
    unittest.main()
