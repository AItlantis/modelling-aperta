"""Tests for `aperta.osm_helpers` — the pure-logic helpers (category-map
parsing + POI categorisation). The end-to-end `fetch_pois` / `fetch_network`
wrappers require osmnx + network access; they're exercised by the Swiss
prep notebook rather than unit-tested here. This file also covers the new
lazy-import wrappers with stubbed `osmnx` objects, so no live network calls
are needed.

Run with:
    python -m unittest tests.test_osm_helpers
"""

import sys
import unittest
from unittest import mock

import geopandas as gpd
import networkx as nx
import pandas as pd
from shapely.geometry import LineString, Point, box

from aperta.osm_helpers import (
    bbox_to_polygon,
    categorize_pois,
    fetch_road_network_components,
    fetch_traffic_signals,
    osm_tag_query_for_categories,
    tile_polygon,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

CATEGORY_MAP = {
    "groceries": [
        ("shop:supermarket", 1.0),
        ("shop:convenience", 0.5),
        ("shop:bakery", 0.5),
    ],
    "schools": [
        ("amenity:school", 1.0),
    ],
    # Test multi-tag-key category and integer weight.
    "transit_rail": [
        ("railway:station", 3),
        ("railway:halt", 1),
    ],
}


def _toy_pois() -> gpd.GeoDataFrame:
    """Six POIs covering: 1 supermarket, 1 convenience (also has a bus stop
    tag), 1 bakery, 1 school, 1 railway station, 1 unrelated (fuel)."""
    data = {
        "amenity": ["fuel", None, None, "school", None, "restaurant"],
        "shop": [None, "convenience", "bakery", None, None, None],
        "railway": [None, None, None, None, "station", None],
        "highway": [None, "bus_stop", None, None, None, None],
    }
    geom = [Point(i, 0) for i in range(len(data["amenity"]))]
    return gpd.GeoDataFrame(
        data,
        geometry=geom,
        index=pd.Index(["p0", "p1", "p2", "p3", "p4", "p5"], name="osm_id"),
        crs="EPSG:4326",
    )


# ---------------------------------------------------------------------------
# osm_tag_query_for_categories
# ---------------------------------------------------------------------------


class OsmTagQueryTestCase(unittest.TestCase):
    def test_unions_keys_across_categories(self):
        q = osm_tag_query_for_categories(CATEGORY_MAP)
        self.assertSetEqual(set(q.keys()), {"shop", "amenity", "railway"})

    def test_unions_values_per_key(self):
        q = osm_tag_query_for_categories(CATEGORY_MAP)
        self.assertSetEqual(set(q["shop"]), {"supermarket", "convenience", "bakery"})
        self.assertSetEqual(set(q["amenity"]), {"school"})
        self.assertSetEqual(set(q["railway"]), {"station", "halt"})

    def test_values_are_sorted_for_determinism(self):
        q = osm_tag_query_for_categories(CATEGORY_MAP)
        for key, vals in q.items():
            self.assertEqual(vals, sorted(vals), f"values for {key!r} not sorted")

    def test_duplicate_tag_across_categories_deduped(self):
        """Same (tag:value) reused across categories collapses to one value."""
        cm = {
            "a": [("shop:supermarket", 1.0)],
            "b": [("shop:supermarket", 0.5)],  # same OSM tag, different weight
        }
        q = osm_tag_query_for_categories(cm)
        self.assertEqual(q["shop"], ["supermarket"])

    def test_missing_colon_raises(self):
        with self.assertRaisesRegex(ValueError, "'key:value'"):
            osm_tag_query_for_categories({"bad": [("no_colon_here", 1.0)]})


class BboxToPolygonTestCase(unittest.TestCase):
    def test_bbox_order(self):
        poly = bbox_to_polygon(north=5.0, south=1.0, east=7.0, west=2.0)
        self.assertEqual(poly.bounds, (2.0, 1.0, 7.0, 5.0))

    def test_bbox_area(self):
        poly = bbox_to_polygon(north=4.0, south=1.0, east=6.0, west=2.0)
        self.assertEqual(poly.area, 12.0)

    def test_inverted_bounds_raise(self):
        with self.assertRaisesRegex(ValueError, "north"):
            bbox_to_polygon(north=1.0, south=2.0, east=6.0, west=2.0)
        with self.assertRaisesRegex(ValueError, "east"):
            bbox_to_polygon(north=4.0, south=1.0, east=2.0, west=6.0)


class _OsmnxStub:
    def __init__(self):
        self.graph_calls = []
        self.feature_calls = []
        self.project_calls = []

    def graph_from_polygon(self, polygon, **kwargs):
        self.graph_calls.append((polygon, kwargs))
        graph = nx.MultiDiGraph()
        graph.add_edge(1, 2, length=1.0)
        graph.add_edge(2, 3, length=1.0)
        graph.add_edge(10, 11, length=1.0)
        return graph

    def features_from_polygon(self, polygon, tags):
        self.feature_calls.append((polygon, tags))
        return gpd.GeoDataFrame(
            {
                "highway": ["traffic_signals", "traffic_signals"],
                "name": ["keep", "drop"],
                "geometry": [Point(0, 0), LineString([(0, 0), (1, 1)])],
            },
            crs="EPSG:4326",
        )

    def project_graph(self, graph, to_crs):
        self.project_calls.append((graph, to_crs))
        graph.graph["projected_to"] = to_crs
        return graph


class FetchWrapperTestCase(unittest.TestCase):
    def test_fetch_road_network_components_uses_lazy_osmnx(self):
        stub = _OsmnxStub()
        with mock.patch.dict(sys.modules, {"osmnx": stub}):
            graph, components = fetch_road_network_components(
                north=5.0,
                south=1.0,
                east=7.0,
                west=2.0,
                target_crs="EPSG:3857",
            )
        self.assertEqual(len(stub.graph_calls), 1)
        polygon, kwargs = stub.graph_calls[0]
        self.assertEqual(polygon.bounds, (2.0, 1.0, 7.0, 5.0))
        self.assertTrue(kwargs["retain_all"])
        self.assertEqual(kwargs["network_type"], "drive")
        self.assertEqual(kwargs["simplify"], True)
        self.assertEqual(len(stub.project_calls), 1)
        self.assertEqual(graph.graph["projected_to"], "EPSG:3857")
        self.assertEqual([c.number_of_nodes() for c in components], [3, 2])

    def test_fetch_traffic_signals_filters_and_projects(self):
        stub = _OsmnxStub()
        with mock.patch.dict(sys.modules, {"osmnx": stub}):
            signals = fetch_traffic_signals(
                north=5.0,
                south=1.0,
                east=7.0,
                west=2.0,
                target_crs="EPSG:3857",
            )
        self.assertEqual(len(stub.feature_calls), 1)
        polygon, tags = stub.feature_calls[0]
        self.assertEqual(polygon.bounds, (2.0, 1.0, 7.0, 5.0))
        self.assertEqual(tags, {"highway": ["traffic_signals"]})
        self.assertEqual(list(signals["name"]), ["keep"])
        self.assertEqual(signals.crs.to_string(), "EPSG:3857")

    def test_missing_osmnx_raises_helpful_error(self):
        with mock.patch.dict(sys.modules, {"osmnx": None}):
            with self.assertRaisesRegex(ImportError, "aperta\\[osm\\]"):
                fetch_traffic_signals(north=5.0, south=1.0, east=7.0, west=2.0)


# ---------------------------------------------------------------------------
# categorize_pois
# ---------------------------------------------------------------------------


class CategorizePoisTestCase(unittest.TestCase):
    def test_count_and_weight_columns_added(self):
        out = categorize_pois(_toy_pois(), CATEGORY_MAP)
        for cat in CATEGORY_MAP:
            self.assertIn(cat, out.columns)
            self.assertIn(f"{cat}_weight", out.columns)

    def test_count_values(self):
        out = categorize_pois(_toy_pois(), CATEGORY_MAP, drop_unmatched=False)
        # p0 (fuel): no match anywhere.
        self.assertEqual(out.loc["p0", "groceries"], 0)
        # p1 (shop:convenience): matches groceries (1 listed pair).
        self.assertEqual(out.loc["p1", "groceries"], 1)
        # p2 (shop:bakery): matches groceries (1 listed pair).
        self.assertEqual(out.loc["p2", "groceries"], 1)
        # p3 (amenity:school): matches schools, not groceries.
        self.assertEqual(out.loc["p3", "schools"], 1)
        self.assertEqual(out.loc["p3", "groceries"], 0)
        # p4 (railway:station): matches transit_rail.
        self.assertEqual(out.loc["p4", "transit_rail"], 1)

    def test_weight_values(self):
        out = categorize_pois(_toy_pois(), CATEGORY_MAP, drop_unmatched=False)
        # p1 (convenience): weight = 0.5.
        self.assertEqual(out.loc["p1", "groceries_weight"], 0.5)
        # p2 (bakery): weight = 0.5.
        self.assertEqual(out.loc["p2", "groceries_weight"], 0.5)
        # p4 (railway:station): weight = 3 (integer weight handled).
        self.assertEqual(out.loc["p4", "transit_rail_weight"], 3.0)

    def test_drop_unmatched(self):
        out = categorize_pois(_toy_pois(), CATEGORY_MAP, drop_unmatched=True)
        # p0 (fuel) and p5 (restaurant) match nothing → dropped.
        self.assertNotIn("p0", out.index)
        self.assertNotIn("p5", out.index)
        # The rest stay.
        self.assertSetEqual(set(out.index), {"p1", "p2", "p3", "p4"})

    def test_drop_unmatched_false_keeps_all(self):
        toy = _toy_pois()
        out = categorize_pois(toy, CATEGORY_MAP, drop_unmatched=False)
        self.assertEqual(len(out), len(toy))

    def test_missing_tag_column_silently_skipped(self):
        """If a category references a tag key the DataFrame doesn't have,
        that pair simply doesn't match — no error."""
        toy = _toy_pois().drop(columns=["railway"])
        out = categorize_pois(toy, CATEGORY_MAP, drop_unmatched=False)
        # transit_rail columns still added, but always zero.
        self.assertEqual(out["transit_rail"].sum(), 0)
        self.assertEqual(out["transit_rail_weight"].sum(), 0.0)

    def test_multi_match_within_category(self):
        """A row matching multiple (tag:value) pairs in one category gets
        count > 1 and summed weight."""
        # Make a single row that matches both shop:supermarket AND shop:bakery
        # (unusual but possible — large food hall etc.). Since we have one
        # `shop` column with a single value, simulate via a custom category.
        cm = {
            "groceries": [
                ("shop:supermarket", 1.0),
                ("amenity:supermarket", 0.5),  # second match condition
            ],
        }
        gdf = gpd.GeoDataFrame(
            {"shop": ["supermarket"], "amenity": ["supermarket"]},
            geometry=[Point(0, 0)],
            index=pd.Index(["p"], name="id"),
            crs="EPSG:4326",
        )
        out = categorize_pois(gdf, cm, drop_unmatched=False)
        self.assertEqual(out.loc["p", "groceries"], 2)
        self.assertEqual(out.loc["p", "groceries_weight"], 1.5)

    def test_custom_weight_suffix(self):
        out = categorize_pois(_toy_pois(), CATEGORY_MAP, weight_suffix="_w", drop_unmatched=False)
        self.assertIn("groceries_w", out.columns)
        self.assertNotIn("groceries_weight", out.columns)

    def test_column_name_collision_raises(self):
        """If a category name already exists as a column, raise instead of
        silently overwriting (would erase OSM tag data)."""
        toy = _toy_pois().assign(groceries="preexisting")
        with self.assertRaisesRegex(ValueError, "groceries"):
            categorize_pois(toy, CATEGORY_MAP)

    def test_input_not_mutated(self):
        toy = _toy_pois()
        cols_before = list(toy.columns)
        _ = categorize_pois(toy, CATEGORY_MAP)
        self.assertEqual(list(toy.columns), cols_before)

    def test_empty_category_map(self):
        """Empty category map = no new columns, no rows dropped."""
        toy = _toy_pois()
        out = categorize_pois(toy, {}, drop_unmatched=True)
        self.assertEqual(len(out), len(toy))
        for c in toy.columns:
            self.assertIn(c, out.columns)


# ---------------------------------------------------------------------------
# tile_polygon
# ---------------------------------------------------------------------------


class TilePolygonTestCase(unittest.TestCase):
    """`tile_polygon` covers a polygon with a `tile_size_m` grid, keeping
    only tiles whose intersection area exceeds the 1,000,000 m2 guard.
    Pure geometry - no osmnx / live fetch involved."""

    def test_full_coverage_grid_tile_count_and_ids(self):
        polygon = box(0, 0, 20_000, 20_000)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        self.assertEqual(len(tiles), 4)
        self.assertEqual([t["tile_id"] for t in tiles], [0, 1, 2, 3])

    def test_area_km2_matches_full_tile_when_fully_covered(self):
        polygon = box(0, 0, 20_000, 20_000)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        for tile in tiles:
            self.assertAlmostEqual(tile["area_km2"], 100.0)

    def test_partial_overlap_area_is_intersection_not_full_tile(self):
        """Half-covered tile reports the smaller intersection area."""
        polygon = box(0, 0, 5_000, 10_000)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        self.assertEqual(len(tiles), 1)
        self.assertAlmostEqual(tiles[0]["area_km2"], 50.0)

    def test_sliver_overlap_below_guard_is_dropped(self):
        """Overlap below 1,000,000 m2 is excluded entirely."""
        polygon = box(0, 0, 900, 900)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        self.assertEqual(tiles, [])

    def test_geometry_is_grid_aligned_box(self):
        polygon = box(0, 0, 10_000, 10_000)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        self.assertEqual(len(tiles), 1)
        self.assertEqual(tiles[0]["geometry"].bounds, (0.0, 0.0, 10_000.0, 10_000.0))

    def test_negative_origin_bounds_handled(self):
        """Tiling floors to the grid even for negative coordinates."""
        polygon = box(-5_000, -5_000, 5_000, 5_000)
        tiles = tile_polygon(polygon, tile_size_m=10_000.0)
        self.assertEqual(len(tiles), 4)


if __name__ == "__main__":
    unittest.main()
