"""Schema-v2 attributes: signalised nodes, HGV, speed source, PT lane forms, pair ids."""

from __future__ import annotations

import unittest

import networkx as nx
from shapely.geometry import LineString

from aperta.aimsun_gpkg_prep import assign_oneway_pair_ids
from aperta.network_processing import consolidate_intersections
from aperta.osm_link_attrs import (
    HGV_LINK_COLUMNS,
    PT_WAY_COLUMNS,
    PT_WAY_RAW_COLUMNS,
    bus_lanes_count,
    is_hgv_restricted,
    join_signal_directions,
    node_is_signalised,
    node_is_signalised_crossing,
    parse_speed_kmh,
    raw_tag_text,
    resolve_speed_with_source,
)
from aperta.osm_to_aimsun_gpkg import (
    GEOMETRY_REVIEW_NODE_COLUMNS,
    derive_aimsun_links_nodes_from_osm_graph,
    gpkg_links_nodes_to_graph,
    graph_to_gpkg_frames,
)
from aperta import osm_to_aimsun_gpkg, osm_pbf_network


class LinkAttrHelpersTestCase(unittest.TestCase):
    def test_pt_columns_single_source_and_extended(self):
        self.assertEqual(len(PT_WAY_RAW_COLUMNS), 23)
        self.assertEqual(PT_WAY_COLUMNS[-1], "bus_lanes_count")
        for column in ("lanes:bus", "lanes:psv:backward", "bus:lanes", "busway:both"):
            self.assertIn(column, PT_WAY_COLUMNS)
        self.assertIs(osm_to_aimsun_gpkg.PT_WAY_COLUMNS, PT_WAY_COLUMNS)
        self.assertIs(osm_pbf_network._PT_WAY_TAGS, PT_WAY_RAW_COLUMNS)  # pylint: disable=protected-access

    def test_signalised(self):
        self.assertEqual(node_is_signalised("traffic_signals"), 1)
        self.assertEqual(node_is_signalised(None, "traffic_signals"), 0)  # crossing signals do not count
        self.assertEqual(node_is_signalised_crossing("traffic_signals"), 1)
        self.assertEqual(node_is_signalised_crossing("marked"), 0)
        self.assertEqual(node_is_signalised(["stop", "traffic_signals"]), 1)
        self.assertEqual(node_is_signalised("mini_roundabout", "marked"), 0)
        self.assertEqual(node_is_signalised(None, None, 1), 1)
        self.assertEqual(node_is_signalised(None, None, float("nan")), 0)
        self.assertEqual(join_signal_directions(["forward", "", "both", "forward", None]), "forward;both")

    def test_hgv_restricted(self):
        for value in ("no", "destination", "delivery", "private"):
            self.assertEqual(is_hgv_restricted(value), 1)
        self.assertEqual(is_hgv_restricted("yes"), 0)
        self.assertEqual(is_hgv_restricted(""), 0)
        self.assertEqual(is_hgv_restricted(None, "no"), 1)  # fallback to access:hgv
        self.assertEqual(is_hgv_restricted("yes", "no"), 0)  # hgv wins when set

    def test_bus_lanes_count(self):
        self.assertEqual(bus_lanes_count({"bus:lanes": "no|no|designated"}), 1)
        self.assertEqual(bus_lanes_count({"psv:lanes:forward": "designated|no|designated"}), 2)
        self.assertEqual(bus_lanes_count({"lanes:bus": "2"}), 2)
        self.assertEqual(bus_lanes_count({"lanes:psv:backward": "1"}), 1)
        self.assertEqual(bus_lanes_count({"bus": "yes"}), 0)
        self.assertEqual(bus_lanes_count({}), 0)

    def test_speed_zero_and_zone_codes_are_missing(self):
        self.assertEqual(parse_speed_kmh("0", "residential", speed_defaults={"residential": 30.0}), 30.0)
        self.assertEqual(parse_speed_kmh("DE:30", None, default=50.0), 50.0)
        self.assertEqual(parse_speed_kmh("RU:urban", None, default=50.0), 50.0)
        self.assertEqual(parse_speed_kmh("30 mph", None), 48.28)

    def test_resolve_speed_with_source(self):
        self.assertEqual(resolve_speed_with_source("50", "primary"), (50.0, "maxspeed"))
        self.assertEqual(resolve_speed_with_source("30 mph", "primary"), (48.28, "maxspeed"))
        self.assertEqual(resolve_speed_with_source("walk", "residential"), (30.0, "default:residential"))
        self.assertEqual(resolve_speed_with_source(None, "bridleway"), (50.0, "default:global"))
        self.assertEqual(raw_tag_text(["50", "80"]), "50;80")
        self.assertEqual(raw_tag_text(float("nan")), "")


def _raw_graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph(crs="EPSG:4326")
    g.add_node(1, x=46.65, y=24.65, highway="traffic_signals", **{"traffic_signals:direction": "forward"})
    g.add_node(2, x=46.66, y=24.65, crossing="traffic_signals")
    g.add_node(3, x=46.66, y=24.66, highway="mini_roundabout", junction="circular")
    g.add_node(4, x=46.65, y=24.66)
    g.add_edge(1, 2, highway="primary", maxspeed="30 mph", hgv="no", **{"lanes:bus": "1"})
    g.add_edge(2, 3, highway="residential", **{"access:hgv": "delivery", "bus:lanes": "no|designated"})
    g.add_edge(3, 4, highway="service", maxspeed="walk", hgv="yes")
    g.add_edge(4, 1, highway="secondary", maxspeed=["60", "80"])
    return g


class DerivePathTestCase(unittest.TestCase):
    def test_raw_derive_path_columns(self):
        nodes, links = derive_aimsun_links_nodes_from_osm_graph(_raw_graph(), target_crs="EPSG:3857")
        by_id = nodes.set_index("node_id")
        self.assertEqual(int(by_id.loc["1", "is_signalised"]), 1)
        self.assertEqual(by_id.loc["1", "signal_direction"], "forward")
        self.assertEqual(int(by_id.loc["2", "is_signalised"]), 0)  # crossing-only node
        self.assertEqual(int(by_id.loc["2", "is_signalised_crossing"]), 1)
        self.assertEqual(int(by_id.loc["1", "is_signalised_crossing"]), 0)
        self.assertEqual(int(by_id.loc["3", "is_signalised"]), 0)
        self.assertEqual(by_id.loc["3", "junction"], "circular")
        self.assertEqual(int(by_id.loc["4", "is_signalised"]), 0)
        for column in ("is_signalised", "signal_direction", "junction"):
            self.assertIn(column, GEOMETRY_REVIEW_NODE_COLUMNS)

        by_link = links.set_index("link_id")
        primary = by_link.loc["1_2_0"]
        self.assertEqual((primary["speed_kmh"], primary["speed_source"]), (48.28, "maxspeed"))
        self.assertEqual(primary["maxspeed_raw"], "30 mph")
        self.assertEqual((primary["hgv"], int(primary["hgv_restricted"])), ("no", 1))
        self.assertEqual(int(primary["bus_lanes_count"]), 1)
        self.assertEqual(primary["lanes:bus"], "1")
        res = by_link.loc["2_3_0"]
        self.assertEqual(int(res["hgv_restricted"]), 1)  # access:hgv fallback
        self.assertEqual(int(res["bus_lanes_count"]), 1)
        service = by_link.loc["3_4_0"]
        self.assertEqual((service["speed_kmh"], service["speed_source"]), (20.0, "default:service"))
        self.assertEqual(int(service["hgv_restricted"]), 0)
        sec = by_link.loc["4_1_0"]
        self.assertEqual(sec["maxspeed_raw"], "60;80")
        self.assertEqual(sec["speed_kmh"], 60.0)
        self.assertTrue((links["speed_kmh"] > 0).all())
        self.assertTrue((links["oneway_pair_id"] == "").all())

    def test_osm_way_id_survives_derive_and_round_trip(self):
        graph = _raw_graph()
        graph.add_edge(1, 3, highway="primary", osmid=[11, 12])
        _, links = derive_aimsun_links_nodes_from_osm_graph(graph, target_crs="EPSG:3857")
        by_link = links.set_index("link_id")
        self.assertEqual(by_link.loc["1_3_0", "osm_way_id"], "11;12")
        nodes, _ = derive_aimsun_links_nodes_from_osm_graph(graph, target_crs="EPSG:3857")
        _, links2 = graph_to_gpkg_frames(gpkg_links_nodes_to_graph(links, nodes, crs="EPSG:3857"))
        self.assertEqual(links2.set_index("link_id").loc["1_3_0", "osm_way_id"], "11;12")

    def test_typed_passthrough_and_inverse_round_trip(self):
        nodes, links = derive_aimsun_links_nodes_from_osm_graph(_raw_graph(), target_crs="EPSG:3857")
        graph = gpkg_links_nodes_to_graph(links, nodes, crs="EPSG:3857")
        nodes2, links2 = graph_to_gpkg_frames(graph)
        self.assertEqual(
            list(nodes2.set_index("node_id")["is_signalised"].astype(int).sort_index()),
            list(nodes.set_index("node_id")["is_signalised"].astype(int).sort_index()),
        )
        self.assertEqual(nodes2.set_index("node_id").loc["1", "signal_direction"], "forward")
        l1 = links2.set_index("link_id").loc["1_2_0"]
        self.assertEqual(l1["speed_source"], "maxspeed")
        self.assertEqual(l1["maxspeed_raw"], "30 mph")
        self.assertEqual((l1["hgv"], int(l1["hgv_restricted"])), ("no", 1))
        self.assertEqual(int(l1["bus_lanes_count"]), 1)
        self.assertEqual(l1["lanes:bus"], "1")

    def test_old_frames_missing_new_columns_are_tolerated(self):
        nodes, links = derive_aimsun_links_nodes_from_osm_graph(_raw_graph(), target_crs="EPSG:3857")
        old_nodes = nodes.drop(columns=["is_signalised", "signal_direction", "junction"])
        old_links = links.drop(
            columns=[*PT_WAY_COLUMNS, *HGV_LINK_COLUMNS, "speed_source", "maxspeed_raw", "oneway_pair_id"]
        )
        graph = gpkg_links_nodes_to_graph(old_links, old_nodes, crs="EPSG:3857")
        nodes2, links2 = graph_to_gpkg_frames(graph)
        # v1 nodes without a highway tag column signal fall back to the highway attr (still present)
        self.assertIn("is_signalised", nodes2.columns)
        self.assertTrue((links2["hgv_restricted"] == 0).all())
        self.assertTrue((links2["hgv"] == "").all())
        self.assertTrue((links2["speed_source"] == "").all())


class ConsolidationSignalOrTestCase(unittest.TestCase):
    def test_merged_node_is_signalised_if_any_member_was(self):
        g = nx.MultiDiGraph(crs="EPSG:2056")
        g.add_node(1, x=1000.0, y=1000.0)
        for n, (x, y) in zip([2, 3, 4, 5], [(1100, 1000), (900, 1000), (1000, 1100), (1000, 900)]):
            g.add_node(n, x=float(x), y=float(y))
        g.add_node(6, x=1005.0, y=1005.0, highway="traffic_signals", **{"traffic_signals:direction": "both"})
        for u, v in [(1, 2), (1, 3), (1, 4), (1, 5)]:
            g.add_edge(u, v)
            g.add_edge(v, u)
        g.add_edge(2, 6)
        g.add_edge(6, 1)
        out = consolidate_intersections(g, tolerance=20.0, obstacle_buffer=30.0)
        merged = [d for _, d in out.nodes(data=True) if isinstance(d.get("osmid_original"), list)]
        self.assertTrue(merged)
        signalised = [d for d in merged if d["is_signalised"] == 1]
        self.assertEqual(len(signalised), 1)
        self.assertEqual(signalised[0]["signal_direction"], "both")
        plain = [d for d in out.nodes(data=True) if d[1].get("is_signalised") == 0]
        self.assertTrue(plain)


class CrossingOnlyConsolidationTestCase(unittest.TestCase):
    def test_crossing_only_member_does_not_signalise_merged_node(self):
        g = nx.MultiDiGraph(crs="EPSG:2056")
        g.add_node(1, x=1000.0, y=1000.0)
        for n, (x, y) in zip([2, 3, 4, 5], [(1100, 1000), (900, 1000), (1000, 1100), (1000, 900)]):
            g.add_node(n, x=float(x), y=float(y))
        g.add_node(6, x=1005.0, y=1005.0, crossing="traffic_signals")
        for u, v in [(1, 2), (1, 3), (1, 4), (1, 5)]:
            g.add_edge(u, v)
            g.add_edge(v, u)
        g.add_edge(2, 6)
        g.add_edge(6, 1)
        out = consolidate_intersections(g, tolerance=20.0, obstacle_buffer=30.0)
        merged = [d for _, d in out.nodes(data=True) if isinstance(d.get("osmid_original"), list)]
        self.assertTrue(merged)
        self.assertTrue(all(d["is_signalised"] == 0 for d in merged))
        self.assertEqual(sum(d["is_signalised_crossing"] for d in merged), 1)


class WriterCreatesParentTestCase(unittest.TestCase):
    def test_write_gpkg_layers_creates_missing_output_dir(self):
        import tempfile
        from pathlib import Path

        from aperta.osm_to_aimsun_gpkg import write_gpkg_layers

        nodes, links = derive_aimsun_links_nodes_from_osm_graph(_raw_graph(), target_crs="EPSG:3857")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "does" / "not" / "exist" / "n.gpkg"
            write_gpkg_layers(target, nodes=nodes, links=links)
            self.assertTrue(target.is_file())


class OnewayPairIdTestCase(unittest.TestCase):
    def test_pairs_and_one_way(self):
        import geopandas as gpd

        links = gpd.GeoDataFrame(
            {
                "link_id": ["a", "b", "c", "d"],
                "from_node": ["1", "2", "1", "3"],
                "to_node": ["2", "1", "2", "4"],
            },
            geometry=[
                LineString([(0, 0), (10, 0)]),
                LineString([(10, 0), (0, 0)]),
                LineString([(0, 0), (5, 8), (10, 0)]),  # parallel distinct road, not a twin
                LineString([(0, 5), (10, 5)]),
            ],
            crs="EPSG:3857",
        )
        out = assign_oneway_pair_ids(links)
        ids = dict(zip(out["link_id"], out["oneway_pair_id"]))
        self.assertEqual(ids["a"], ids["b"])
        self.assertNotEqual(ids["a"], "")
        self.assertEqual(ids["c"], "")
        self.assertEqual(ids["d"], "")
        self.assertNotIn("oneway_pair_id", links.columns)


class SchemaVersionTestCase(unittest.TestCase):
    def test_marker_written_and_old_gpkg_is_v1(self):
        import tempfile
        from pathlib import Path

        import geopandas as gpd

        from aperta.osm_to_aimsun_gpkg import read_psp_schema_version, write_gpkg_layers

        nodes, links = derive_aimsun_links_nodes_from_osm_graph(_raw_graph(), target_crs="EPSG:3857")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.gpkg"
            write_gpkg_layers(path, nodes=nodes, links=links)
            self.assertEqual(read_psp_schema_version(path), "2")
            self.assertEqual(len(gpd.read_file(path, layer="links")), len(links))
            old = Path(tmp) / "old.gpkg"
            links.to_file(old, layer="links", driver="GPKG")
            self.assertEqual(read_psp_schema_version(old), "1")


class PbfSplitTestCase(unittest.TestCase):
    def test_split_ways_adds_speed_and_hgv(self):
        from collections import Counter

        from shapely.geometry import box

        way = {
            "way_id": 7,
            "node_ids": [1, 2],
            "coords": [(46.65, 24.65), (46.66, 24.65)],
            "tags": {"highway": "primary", "maxspeed": "50", "hgv": "destination"},
        }
        links, _ = osm_pbf_network.split_ways_to_links(
            [way], Counter({1: 1, 2: 1}), box(46.6, 24.6, 46.7, 24.7)
        )
        self.assertEqual(links[0]["speed_source"], "maxspeed")
        self.assertEqual(links[0]["osm_way_id"], "7")
        self.assertEqual(links[0]["maxspeed_raw"], "50")
        self.assertEqual((links[0]["hgv"], links[0]["hgv_restricted"]), ("destination", 1))
        way["tags"] = {"highway": "service", "access:hgv": "no"}
        links, _ = osm_pbf_network.split_ways_to_links(
            [way], Counter({1: 1, 2: 1}), box(46.6, 24.6, 46.7, 24.7)
        )
        self.assertEqual(links[0]["speed_source"], "default:service")
        self.assertEqual(links[0]["hgv_restricted"], 1)


if __name__ == "__main__":
    unittest.main()
