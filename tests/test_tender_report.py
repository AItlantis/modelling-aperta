"""Tests for tender-bid-report metrics."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import networkx as nx
from shapely.geometry import LineString, Point

from aperta.network_processing import flag_node_intersection_topology
from aperta.tender_report import (
    build_tender_report,
    extent_and_coverage,
    intersections_and_complexity,
    lane_km_by_road_type,
    length_by_road_type,
    structures_bridge_tunnel,
    surface_and_completeness,
)

_CRS = "EPSG:32639"


def _links_fixture() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        [
            {
                "link_id": "1",
                "from_node": "a",
                "to_node": "b",
                "road_type": "Primary",
                "lanes": 2,
                "lanes_forward": None,
                "lanes_backward": None,
                "speed_kmh": 80.0,
                "surface": "asphalt",
                "bridge": 0,
                "tunnel": 0,
                "is_roundabout": 0,
                "geometry": LineString([(0, 0), (1000, 0)]),
            },
            {
                "link_id": "2",
                "from_node": "b",
                "to_node": "c",
                "road_type": "Residential",
                "lanes": None,
                "lanes_forward": 1,
                "lanes_backward": 1,
                "speed_kmh": None,
                "surface": None,
                "bridge": 1,
                "tunnel": 0,
                "is_roundabout": 0,
                "geometry": LineString([(1000, 0), (1500, 0)]),
            },
            {
                "link_id": "3",
                "from_node": "b",
                "to_node": "d",
                "road_type": "Residential",
                "lanes": None,
                "lanes_forward": None,
                "lanes_backward": None,
                "speed_kmh": 30.0,
                "surface": "gravel",
                "bridge": 0,
                "tunnel": 1,
                "is_roundabout": 0,
                "geometry": LineString([(1000, 0), (1000, 500)]),
            },
            {
                "link_id": "4",
                "from_node": "b",
                "to_node": "e",
                "road_type": "Residential",
                "lanes": None,
                "lanes_forward": None,
                "lanes_backward": None,
                "speed_kmh": 30.0,
                "surface": "gravel",
                "bridge": 0,
                "tunnel": 0,
                "is_roundabout": 0,
                "geometry": LineString([(1000, 0), (500, 500)]),
            },
        ],
        geometry="geometry",
        crs=_CRS,
    )


def _nodes_fixture() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        [
            {"node_id": "a", "geometry": Point(0, 0)},
            {"node_id": "b", "geometry": Point(1000, 0)},
            {"node_id": "c", "geometry": Point(1500, 0)},
            {"node_id": "d", "geometry": Point(1000, 500)},
            {"node_id": "e", "geometry": Point(500, 500)},
        ],
        geometry="geometry",
        crs=_CRS,
    )


def _empty_links() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "from_node": [],
            "to_node": [],
            "road_type": [],
            "lanes": [],
            "lanes_forward": [],
            "lanes_backward": [],
            "speed_kmh": [],
            "surface": [],
            "bridge": [],
            "tunnel": [],
            "is_roundabout": [],
            "geometry": [],
        },
        geometry="geometry",
        crs=_CRS,
    )


def _empty_nodes() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"node_id": [], "geometry": []}, geometry="geometry", crs=_CRS)


class TenderReportTest(unittest.TestCase):
    def test_length_by_road_type(self) -> None:
        result = length_by_road_type(_links_fixture())
        self.assertAlmostEqual(result["Primary"], 1.0)
        expected_residential = 0.5 + 0.5 + (500 * (2**0.5)) / 1000
        self.assertAlmostEqual(result["Residential"], round(expected_residential, 2), places=2)

    def test_extent_and_coverage(self) -> None:
        with TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "net.gpkg"
            gpkg_path.write_bytes(b"0" * 128)
            result = extent_and_coverage(_links_fixture(), _nodes_fixture(), str(gpkg_path))

        self.assertEqual(result["link_count"], 4)
        self.assertEqual(result["node_count"], 5)
        self.assertEqual(result["area_method"], "bbox")
        self.assertEqual(result["model_file_size_bytes"], 128)
        west, south, east, north = result["bbox"]
        self.assertAlmostEqual(west, 0.0)
        self.assertAlmostEqual(south, 0.0)
        self.assertAlmostEqual(east, 1500.0)
        self.assertAlmostEqual(north, 500.0)

    def test_lane_km_by_road_type(self) -> None:
        result = lane_km_by_road_type(_links_fixture())
        # Primary: 1.0 km * 2 lanes = 2.0
        self.assertAlmostEqual(result["Primary"], 2.0, places=2)
        # Residential: link 2 = 0.5km * (1+1)=2 lanes = 1.0
        #              link 3 = 0.5km * default(1) = 0.5
        #              link 4 = ~0.707km * default(1) = 0.707
        expected_residential = 1.0 + 0.5 + (500 * (2**0.5)) / 1000
        self.assertAlmostEqual(result["Residential"], round(expected_residential, 2), places=2)

    def test_structures_bridge_tunnel(self) -> None:
        result = structures_bridge_tunnel(_links_fixture())
        self.assertEqual(result["bridge"]["count"], 1)
        self.assertAlmostEqual(result["bridge"]["length_km"], 0.5, places=2)
        self.assertEqual(result["tunnel"]["count"], 1)
        self.assertAlmostEqual(result["tunnel"]["length_km"], 0.5, places=2)

    def test_intersections_and_complexity(self) -> None:
        result = intersections_and_complexity(_links_fixture(), _nodes_fixture())
        # degree: a=1, b=4, c=1, d=1, e=1
        self.assertEqual(result["dead_end"], 4)
        self.assertEqual(result["passthrough"], 0)
        self.assertEqual(result["t_junction"], 0)
        self.assertEqual(result["four_way"], 1)
        self.assertEqual(result["nodes_with_degree_gte_3"], 1)
        self.assertEqual(result["roundabout_count"], 0)
        self.assertIn("turn_count_proxy_note", result)

    def test_surface_and_completeness(self) -> None:
        result = surface_and_completeness(_links_fixture())
        self.assertAlmostEqual(result["surface_length_km"]["asphalt"], 1.0, places=2)
        self.assertAlmostEqual(result["surface_length_km"]["gravel"], round(0.5 + (500 * (2**0.5)) / 1000, 2), places=2)
        self.assertEqual(result["completeness_pct"]["lanes"], 25.0)
        self.assertEqual(result["completeness_pct"]["speed_kmh"], 75.0)
        self.assertEqual(result["completeness_pct"]["surface"], 75.0)
        self.assertEqual(result["completeness_definition"], "non_null")

    def test_surface_completeness_treats_empty_string_as_missing(self) -> None:
        # Regression: a column can be "" (empty string) rather than NaN for
        # unset OSM tags -- .notna() alone does not catch that. Confirmed
        # against a real Qatar-scale GPKG where surface was "" (not NULL)
        # for 61% of rows but completeness incorrectly reported 100%.
        links_gdf = _links_fixture()
        links_gdf["surface"] = ["asphalt", "", "gravel", "  "]
        result = surface_and_completeness(links_gdf)
        self.assertEqual(result["completeness_pct"]["surface"], 50.0)
        self.assertIn("unknown", result["surface_length_km"])
        self.assertNotIn("", result["surface_length_km"])

    def test_build_tender_report_from_gpkg(self) -> None:
        with TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "net.gpkg"
            _links_fixture().to_file(gpkg_path, layer="links", driver="GPKG")
            _nodes_fixture().to_file(gpkg_path, layer="nodes", driver="GPKG")

            report = build_tender_report(str(gpkg_path))

        self.assertEqual(
            set(report.keys()),
            {
                "length_by_road_type",
                "extent",
                "lane_km_by_road_type",
                "structures",
                "intersections",
                "surface_and_completeness",
                "data_quality_caveats",
            },
        )
        self.assertEqual(report["extent"]["link_count"], 4)
        self.assertEqual(len(report["data_quality_caveats"]), 3)
        self.assertIn("Primary", report["length_by_road_type"])

    def test_empty_network_does_not_raise(self) -> None:
        empty_links = _empty_links()
        empty_nodes = _empty_nodes()

        self.assertEqual(length_by_road_type(empty_links), {})

        with TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "empty.gpkg"
            gpkg_path.write_bytes(b"")
            extent = extent_and_coverage(empty_links, empty_nodes, str(gpkg_path))
        self.assertEqual(extent["link_count"], 0)
        self.assertEqual(extent["node_count"], 0)
        self.assertEqual(extent["bbox"], [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(extent["area_km2"], 0.0)

        self.assertEqual(lane_km_by_road_type(empty_links), {})

        structures = structures_bridge_tunnel(empty_links)
        self.assertEqual(structures["bridge"]["count"], 0)
        self.assertEqual(structures["bridge"]["length_km"], 0.0)
        self.assertEqual(structures["tunnel"]["count"], 0)
        self.assertEqual(structures["tunnel"]["length_km"], 0.0)

        intersections = intersections_and_complexity(empty_links, empty_nodes)
        self.assertEqual(intersections["dead_end"], 0)
        self.assertEqual(intersections["passthrough"], 0)
        self.assertEqual(intersections["t_junction"], 0)
        self.assertEqual(intersections["four_way"], 0)
        self.assertEqual(intersections["nodes_with_degree_gte_3"], 0)
        self.assertEqual(intersections["roundabout_count"], 0)

        completeness = surface_and_completeness(empty_links)
        self.assertEqual(completeness["surface_length_km"], {})
        self.assertEqual(completeness["completeness_pct"]["lanes"], 0.0)
        self.assertEqual(completeness["completeness_pct"]["speed_kmh"], 0.0)
        self.assertEqual(completeness["completeness_pct"]["surface"], 0.0)

    def test_degree_classification_matches_network_processing_thresholds(self) -> None:
        links_gdf = _links_fixture()
        nodes_gdf = _nodes_fixture()

        result = intersections_and_complexity(links_gdf, nodes_gdf)

        graph = nx.Graph()
        graph.add_nodes_from(nodes_gdf["node_id"])
        for _, row in links_gdf.iterrows():
            graph.add_edge(row["from_node"], row["to_node"])

        flag_node_intersection_topology(graph)

        t_junction_from_graph = sum(
            1 for _, data in graph.nodes(data=True) if data.get("is_t_junction") == 1
        )
        four_way_from_graph = sum(
            1 for _, data in graph.nodes(data=True) if data.get("is_4way") == 1
        )

        self.assertEqual(result["t_junction"], t_junction_from_graph)
        self.assertEqual(result["four_way"], four_way_from_graph)


if __name__ == "__main__":
    unittest.main()
