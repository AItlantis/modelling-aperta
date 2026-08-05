"""Tests for `aperta.osm_to_aimsun_gpkg`.

No network access, no Aimsun: builds synthetic OSMnx-shaped and
already-typed `networkx` graphs, then exercises the derive / passthrough /
inverse / write pipeline entirely in-process (a real temp `.gpkg` file is
written and re-read via `geopandas`/`fiona`, but nothing touches Aimsun or
the network).

Run with:
    python -m unittest tests.test_osm_to_aimsun_gpkg
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import networkx as nx
from shapely.geometry import LineString

from aperta.aimsun_gpkg_import import validate_gpkg
from aperta.aimsun_road_types import map_osm_highway_to_aimsun
from aperta.osm_to_aimsun_gpkg import (
    LINK_ID_COLUMNS,
    NODE_ID_COLUMNS,
    derive_aimsun_links_nodes_from_osm_graph,
    graph_to_gpkg_frames,
    gpkg_links_nodes_to_graph,
    resolve_merged_name,
    write_gpkg_layers,
)

# `LINK_ID_COLUMNS`/`NODE_ID_COLUMNS` mirror the exact GIS column names
# `aimsun_import_save_riyadh_city.py`'s `NetworkImporterConfiguration` wires
# up via `setSectionEIDGisColumn("link_id")` / `setFNodeGisColumn("from_node")`
# / ... / `setNodeIdGisColumn("node_id")` (see `osm_to_aimsun_gpkg`'s module
# docstring for the full list). Re-declared here so a change to either the
# module's constants or the import-script contract makes this test fail
# loudly rather than silently drifting.
EXPECTED_LINK_COLUMNS = (
    "link_id",
    "from_node",
    "to_node",
    "name",
    "road_type",
    "lanes",
    "speed_kmh",
    "capacity",
    "direction",
)
EXPECTED_NODE_COLUMNS = ("node_id", "name")


def _raw_osm_graph() -> nx.MultiDiGraph:
    """A 4-node cycle, OSMnx-shaped: raw OSM tags on nodes/edges, EPSG:4326."""
    g = nx.MultiDiGraph(crs="EPSG:4326")
    g.add_node(1, x=46.65, y=24.65)
    g.add_node(2, x=46.66, y=24.65)
    g.add_node(3, x=46.66, y=24.66)
    g.add_node(4, x=46.65, y=24.66, highway="mini_roundabout")
    g.add_edge(
        1, 2, highway="primary", lanes="2", maxspeed="60", oneway=True, name="Main St",
        junction="roundabout", ref="M1",
        **{
            "lanes:forward": "2",
            "lanes:backward": "1",
            "turn:lanes": "left|through",
            "change:lanes": "yes|no",
            "access": "yes",
            "surface": "asphalt",
        },
    )
    g.add_edge(2, 3, highway="residential", oneway=False)
    g.add_edge(3, 4, highway="secondary", bridge="yes")
    g.add_edge(4, 1, highway="service", tunnel="yes", layer="-1")
    return g


class DeriveAimsunLinksNodesFromOsmGraphTestCase(unittest.TestCase):
    """`derive_aimsun_links_nodes_from_osm_graph` builds Aimsun-ready
    nodes/links GeoDataFrames from a raw OSMnx-shaped graph (the **derive**
    path â€” I3 road-type mapping + Wave-1 lane/speed/direction parsing + I5/I6
    passthrough columns)."""

    def test_emits_exactly_the_import_script_required_columns(self):
        """Columns match the constants this module exports, and those
        constants match the literal `setXxxGisColumn(...)` calls in
        `aimsun_import_save_riyadh_city.py`."""
        self.assertEqual(LINK_ID_COLUMNS, EXPECTED_LINK_COLUMNS)
        self.assertEqual(NODE_ID_COLUMNS, EXPECTED_NODE_COLUMNS)

        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        for column in NODE_ID_COLUMNS:
            self.assertIn(column, nodes_gdf.columns)
        for column in LINK_ID_COLUMNS:
            self.assertIn(column, links_gdf.columns)
        self.assertIn("geometry", nodes_gdf.columns)
        self.assertIn("geometry", links_gdf.columns)

    def test_projects_to_target_crs(self):
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        self.assertEqual(nodes_gdf.crs.to_string(), "EPSG:3857")
        self.assertEqual(links_gdf.crs.to_string(), "EPSG:3857")

    def test_road_type_uses_i3_mapping(self):
        """I3: `road_type` is the Aimsun NAME, not the raw OSM class."""
        _, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        by_highway = dict(zip(links_gdf["osm_highway"], links_gdf["road_type"]))
        self.assertEqual(by_highway["primary"], "Primary")
        self.assertEqual(by_highway["residential"], "Residential")
        self.assertEqual(by_highway["service"], "Unclassified")

    def test_bridge_tunnel_level_read_from_raw_tags(self):
        """I6: bridge/tunnel/level computed from the raw `bridge`/`tunnel`/
        `layer` OSM tags."""
        _, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        by_highway = links_gdf.set_index("osm_highway")
        self.assertEqual(by_highway.loc["secondary", "bridge"], 1)
        self.assertEqual(by_highway.loc["secondary", "tunnel"], 0)
        self.assertEqual(by_highway.loc["service", "tunnel"], 1)
        self.assertEqual(by_highway.loc["service", "level"], -1)
        self.assertEqual(by_highway.loc["primary", "bridge"], 0)
        self.assertEqual(by_highway.loc["primary", "level"], 0)

    def test_node_ids_are_unique_and_non_blank(self):
        nodes_gdf, _ = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        self.assertEqual(int(nodes_gdf["node_id"].duplicated().sum()), 0)
        self.assertTrue((nodes_gdf["node_id"].astype(str).str.strip() != "").all())

    def test_preserves_geometry_review_tags_through_round_trip(self):
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        row = links_gdf.set_index("osm_highway").loc["primary"]
        self.assertEqual(row["junction"], "roundabout")
        self.assertEqual(row["is_roundabout"], 1)
        self.assertEqual(row["ref"], "M1")
        self.assertEqual(row["lanes_forward"], 2)
        self.assertEqual(row["lanes_backward"], 1)
        self.assertEqual(row["turn_lanes"], "left|through")
        self.assertEqual(row["change_lanes"], "yes|no")
        self.assertEqual(row["surface"], "asphalt")

        rebuilt = gpkg_links_nodes_to_graph(links_gdf, nodes_gdf, crs="EPSG:3857")
        nodes_again, links_again = graph_to_gpkg_frames(rebuilt)
        row_again = links_again.set_index("osm_highway").loc["primary"]
        self.assertEqual(row_again["junction"], "roundabout")
        self.assertEqual(row_again["lanes_forward"], 2)
        self.assertEqual(row_again["turn_lanes"], "left|through")
        self.assertEqual(nodes_again.set_index("node_id").loc["4", "is_roundabout"], 1)

    def test_write_gpkg_layers_then_validate_gpkg_passes(self):
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        with tempfile.TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "network.gpkg"
            write_gpkg_layers(gpkg_path, nodes=nodes_gdf, links=links_gdf)
            self.assertTrue(gpkg_path.exists())
            report = validate_gpkg(gpkg_path)
        self.assertTrue(report.is_valid, report.errors)
        self.assertEqual(report.errors, ())

    def test_write_gpkg_layers_overwrites_stale_file(self):
        """A stale file at `gpkg_path` is replaced, not appended to (GPKG
        `to_file` appends by default)."""
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        with tempfile.TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "network.gpkg"
            write_gpkg_layers(gpkg_path, nodes=nodes_gdf, links=links_gdf)
            write_gpkg_layers(gpkg_path, nodes=nodes_gdf, links=links_gdf)
            reread_links = gpd.read_file(gpkg_path, layer="links")
        self.assertEqual(len(reread_links), len(links_gdf))

    def test_gpkg_links_nodes_to_graph_round_trip(self):
        """`gpkg_links_nodes_to_graph` inverts the derive output: same node
        count, same edge count, same node id set."""
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        rebuilt = gpkg_links_nodes_to_graph(links_gdf, nodes_gdf, crs="EPSG:3857")
        self.assertEqual(rebuilt.number_of_nodes(), len(nodes_gdf))
        self.assertEqual(rebuilt.number_of_edges(), len(links_gdf))
        self.assertEqual(set(rebuilt.nodes), set(nodes_gdf["node_id"].astype(str)))
        self.assertEqual(rebuilt.graph["crs"], "EPSG:3857")

    def test_full_round_trip_through_graph_to_gpkg_frames_preserves_road_type(self):
        """derive -> gpkg_links_nodes_to_graph -> graph_to_gpkg_frames
        reproduces the same link/node counts and the SAME `road_type`
        values (the second leg is passthrough, so I3-mapped values from the
        first leg survive unchanged)."""
        nodes_gdf, links_gdf = derive_aimsun_links_nodes_from_osm_graph(
            _raw_osm_graph(), target_crs="EPSG:3857"
        )
        rebuilt = gpkg_links_nodes_to_graph(links_gdf, nodes_gdf, crs="EPSG:3857")
        nodes_again, links_again = graph_to_gpkg_frames(rebuilt)
        self.assertEqual(len(nodes_again), len(nodes_gdf))
        self.assertEqual(len(links_again), len(links_gdf))
        self.assertEqual(sorted(links_again["road_type"]), sorted(links_gdf["road_type"]))
        self.assertEqual(sorted(links_again["bridge"]), sorted(links_gdf["bridge"]))


class GraphToGpkgFramesPassthroughTestCase(unittest.TestCase):
    """`graph_to_gpkg_frames` must NOT re-derive `road_type` (or
    `bridge`/`tunnel`/`level`) from raw OSM tags â€” it is the **passthrough**
    path and reads whatever is already resolved on the graph, even where
    that diverges from what I3 mapping would produce."""

    def _typed_graph(self) -> nx.MultiDiGraph:
        g = nx.MultiDiGraph(crs="EPSG:3857")
        g.add_node("n1", x=0.0, y=0.0, highway="traffic_signals")
        g.add_node("n2", x=100.0, y=0.0, highway=None)
        # highway="motorway" maps to "Motorway" via I3 â€” deliberately give
        # this edge a DIFFERENT resolved `road_type` to prove passthrough.
        g.add_edge(
            "n1",
            "n2",
            key=0,
            name="Custom Ave",
            road_type="CustomRoadType",
            highway="motorway",
            lanes=4,
            maxspeed=90.0,
            capacity=3200,
            direction="1",
            bridge=1,
            tunnel=0,
            level=1,
            geometry=LineString([(0.0, 0.0), (100.0, 0.0)]),
        )
        return g

    def test_road_type_is_read_verbatim_not_remapped(self):
        expected_i3_mapping = map_osm_highway_to_aimsun("motorway")
        self.assertNotEqual(expected_i3_mapping, "CustomRoadType")  # sanity check on the fixture
        _, links_gdf = graph_to_gpkg_frames(self._typed_graph())
        self.assertEqual(links_gdf.loc[0, "road_type"], "CustomRoadType")
        self.assertNotEqual(links_gdf.loc[0, "road_type"], expected_i3_mapping)

    def test_bridge_tunnel_level_read_verbatim(self):
        _, links_gdf = graph_to_gpkg_frames(self._typed_graph())
        self.assertEqual(links_gdf.loc[0, "bridge"], 1)
        self.assertEqual(links_gdf.loc[0, "tunnel"], 0)
        self.assertEqual(links_gdf.loc[0, "level"], 1)

    def test_node_highway_passthrough(self):
        nodes_gdf, _ = graph_to_gpkg_frames(self._typed_graph())
        by_id = nodes_gdf.set_index("node_id")
        self.assertEqual(by_id.loc["n1", "highway"], "traffic_signals")
        self.assertEqual(by_id.loc["n2", "highway"], "")

    def test_missing_optional_fields_fall_back_to_documented_defaults(self):
        g = nx.MultiDiGraph(crs="EPSG:3857")
        g.add_node("a", x=0.0, y=0.0)
        g.add_node("b", x=10.0, y=0.0)
        g.add_edge("a", "b", key=0)  # no attrs at all
        _, links_gdf = graph_to_gpkg_frames(g)
        row = links_gdf.iloc[0]
        self.assertEqual(row["road_type"], "Unclassified")
        self.assertEqual(row["lanes"], 1)
        self.assertEqual(row["speed_kmh"], 50.0)
        self.assertEqual(row["capacity"], 600)
        self.assertEqual(row["direction"], "2")
        self.assertEqual(row["bridge"], 0)
        self.assertEqual(row["tunnel"], 0)
        self.assertEqual(row["level"], 0)
        # Missing geometry falls back to a straight line between endpoints.
        self.assertEqual(row["geometry"].geom_type, "LineString")
        self.assertEqual(list(row["geometry"].coords), [(0.0, 0.0), (10.0, 0.0)])


class ResolveMergedNameTestCase(unittest.TestCase):
    def test_prefers_higher_class_name_over_service_name(self):
        name = ["Service Road", "King Fahd Road"]
        highway = ["service", "primary"]

        self.assertEqual(resolve_merged_name(name, highway=highway), "King Fahd Road")

    def test_uses_length_as_tiebreaker_with_same_highway_priority(self):
        name = ["Short Name", "Long Segment Name"]
        highway = ["residential", "residential"]
        length = [10.0, 75.0]

        self.assertEqual(
            resolve_merged_name(name, highway=highway, length=length),
            "Long Segment Name",
        )

    def test_preserves_arabic_name(self):
        arabic_name = "Ø·Ø±ÙŠÙ‚ Ø§Ù„Ù…Ù„Ùƒ ÙÙ‡Ø¯"

        self.assertEqual(
            resolve_merged_name([None, arabic_name], highway=["service", "primary"]),
            arabic_name,
        )

    def test_falls_back_to_ref_when_names_blank(self):
        self.assertEqual(resolve_merged_name(["nan", ""], ref=["M65"]), "M65")


if __name__ == "__main__":
    unittest.main()
