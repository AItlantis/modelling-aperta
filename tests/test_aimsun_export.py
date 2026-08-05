"""Tests for `aperta.network_package_builder` + `aperta.aimsun_export` (P3.3).

Covers the canonical builder (links/nodes -> package with deterministic digest)
and the canonical->Aimsun GPKG export (import config + mapping with 100%
canonical lineage). GPKG-write + aconsole round-trip are exercised separately on
real data; here the config/mapping shape is checked offline.

Run with:
    python -m unittest tests.test_aimsun_export
"""

from __future__ import annotations

import json
import tempfile
import unittest

import geopandas as gpd
from shapely.geometry import LineString, Point

from aperta.aimsun_export import export_aimsun_gpkg
from aperta.junction_clustering import ClusterConfig
from aperta.network_package_builder import build_package
from aperta.reverse_pair_classifier import ClassifierConfig, classify_candidates

_CRS = "EPSG:32638"


def _view():
    nodes = gpd.GeoDataFrame(
        [
            {"node_id": "A", "geometry": Point(0, 0)},
            {"node_id": "B", "geometry": Point(100, 0)},
        ],
        geometry="geometry", crs=_CRS,
    )
    links = gpd.GeoDataFrame(
        [
            {"link_id": "A_B_0", "from_node": "A", "to_node": "B", "name": "St",
             "road_type": "primary", "osm_highway": "primary", "lanes": 2,
             "direction": "2", "bridge": "", "tunnel": "", "level": "", "median": "",
             "geometry": LineString([(0, 0), (100, 0)])},
            {"link_id": "B_A_0", "from_node": "B", "to_node": "A", "name": "St",
             "road_type": "primary", "osm_highway": "primary", "lanes": 2,
             "direction": "2", "bridge": "", "tunnel": "", "level": "", "median": "",
             "geometry": LineString([(100, 0), (0, 0)])},
        ],
        geometry="geometry", crs=_CRS,
    )
    return links, nodes


class BuildPackageTest(unittest.TestCase):
    def test_builds_segments_and_junctions(self):
        links, nodes = _view()
        pkg = build_package(links, nodes, profile_id="p", crs_working=_CRS)
        self.assertEqual(len(pkg.segments), 2)
        self.assertEqual(len(pkg.junctions), 2)
        # every segment has a source ref (lineage, invariant 3.3)
        self.assertTrue(all(s.source_refs for s in pkg.segments))

    def test_close_source_nodes_share_clustered_junction(self):
        nodes = gpd.GeoDataFrame(
            [
                {"node_id": "A", "geometry": Point(0, 0)},
                {"node_id": "B", "geometry": Point(5, 0)},
            ],
            geometry="geometry", crs=_CRS,
        )
        links = gpd.GeoDataFrame(
            [{"link_id": "A_B_0", "from_node": "A", "to_node": "B",
              "road_type": "primary", "lanes": 1, "direction": "1",
              "geometry": LineString([(0, 0), (5, 0)])}],
            geometry="geometry", crs=_CRS,
        )
        pkg = build_package(
            links, nodes, profile_id="p",
            junction_config=ClusterConfig(proximity_m=10),
        )
        self.assertEqual(len(pkg.junctions), 1)
        self.assertEqual(pkg.segments[0].from_junction_id, pkg.segments[0].to_junction_id)

    def test_classifications_populate_groups_and_ledger(self):
        links, nodes = _view()
        cls = classify_candidates(links, ClassifierConfig(exact_lateral_sep_m=0.5))
        pkg = build_package(links, nodes, profile_id="p", classifications=cls)
        self.assertGreaterEqual(len(pkg.carriageway_groups), 1)
        self.assertEqual(len(pkg.decisions), len(cls))

    def test_digest_is_deterministic(self):
        links, nodes = _view()
        a = build_package(links, nodes, profile_id="p").canonical_digest()
        b = build_package(links, nodes, profile_id="p").canonical_digest()
        self.assertEqual(a, b)


class ExportAimsunTest(unittest.TestCase):
    def test_config_and_mapping_written(self):
        links, nodes = _view()
        pkg = build_package(links, nodes, profile_id="p", crs_working=_CRS)
        with tempfile.TemporaryDirectory() as tmp:
            res = export_aimsun_gpkg(pkg, tmp, epsg=32638, write_gpkg=False)
            config = json.loads(open(res.import_config_path, encoding="utf-8").read())
            self.assertEqual(config["crs"], "EPSG:32638")
            self.assertEqual(config["canonical_digest"], pkg.canonical_digest())
            mapping = json.loads(open(res.mapping_path, encoding="utf-8").read())
            # every section mapping carries a canonical id (100% lineage, 17.5)
            sections = [m for m in mapping if m["target_type"] == "section"]
            self.assertEqual(len(sections), 2)
            self.assertTrue(all(m["canonical_id"] for m in mapping))
            self.assertTrue(all(m["derived"] is False for m in mapping))

    def test_link_and_node_counts(self):
        links, nodes = _view()
        pkg = build_package(links, nodes, profile_id="p", crs_working=_CRS)
        with tempfile.TemporaryDirectory() as tmp:
            res = export_aimsun_gpkg(pkg, tmp, epsg=32638, write_gpkg=False)
            self.assertEqual(res.link_count, 2)
            self.assertEqual(res.node_count, 2)
            self.assertEqual(res.mapped_segments, 2)

    def test_gpkg_written_with_layers(self):
        links, nodes = _view()
        pkg = build_package(links, nodes, profile_id="p", crs_working=_CRS)
        with tempfile.TemporaryDirectory() as tmp:
            res = export_aimsun_gpkg(pkg, tmp, epsg=32638, write_gpkg=True)
            self.assertIsNotNone(res.gpkg_path)
            from pyogrio import list_layers

            layers = {row[0] for row in list_layers(res.gpkg_path)}
            self.assertEqual(layers, {"links", "nodes"})


if __name__ == "__main__":
    unittest.main()
