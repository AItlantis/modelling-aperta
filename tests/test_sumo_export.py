"""Tests for `aperta.sumo_export` — canonical → SUMO Plain XML (spec §10.3, §17.5).

XML-shape tests run offline. The netconvert round-trip + lineage-preservation
tests need a real netconvert and skip when SUMO is absent.

Run with:
    python -m unittest tests.test_sumo_export
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Point

from aperta.sumo_export import export_sumo_plain

try:
    import sumolib  # noqa: F401

    from aperta.sumo_env import resolve_sumo

    try:
        _PINNED = resolve_sumo().version_matches_pin
    except Exception:  # pragma: no cover
        _PINNED = False
    _HAVE_SUMO = True
except ImportError:  # pragma: no cover
    _HAVE_SUMO = False
    _PINNED = False

_CRS = "EPSG:32638"


def _canonical_view():
    nodes = gpd.GeoDataFrame(
        [
            {"node_id": "A", "geometry": Point(0, 0)},
            {"node_id": "B", "geometry": Point(100, 0)},
            {"node_id": "C", "geometry": Point(100, 100)},
        ],
        geometry="geometry",
        crs=_CRS,
    )
    links = gpd.GeoDataFrame(
        [
            {"link_id": "L1", "from_node": "A", "to_node": "B", "lanes": 2,
             "direction": "2", "road_type": "primary",
             "geometry": LineString([(0, 0), (100, 0)])},
            {"link_id": "L2", "from_node": "B", "to_node": "C", "lanes": 1,
             "direction": "1", "road_type": "secondary",
             "geometry": LineString([(100, 0), (100, 100)])},
        ],
        geometry="geometry",
        crs=_CRS,
    )
    return links, nodes


class ExportXmlShapeTest(unittest.TestCase):
    def test_two_way_link_expands_to_two_edges(self) -> None:
        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(
                links, nodes, tmp, epsg=32638, run_netconvert=False
            )
            # L1 (two-way) → 2 edges, L2 (one-way) → 1 edge = 3.
            self.assertEqual(res.edge_count, 3)
            edges_text = Path(res.edges_xml).read_text(encoding="utf-8")
            self.assertIn('id="L1"', edges_text)
            self.assertIn('id="-L1"', edges_text)
            self.assertIn('id="L2"', edges_text)

    def test_canonical_id_written_as_param(self) -> None:
        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(
                links, nodes, tmp, epsg=32638, run_netconvert=False
            )
            edges_text = Path(res.edges_xml).read_text(encoding="utf-8")
            self.assertIn('key="canonical_id" value="L1"', edges_text)
            self.assertIn('key="origId" value="L1"', edges_text)

    def test_types_are_emitted_per_road_class(self) -> None:
        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(
                links, nodes, tmp, epsg=32638, run_netconvert=False
            )
            types_text = Path(res.types_xml).read_text(encoding="utf-8")
            self.assertIn("canon.primary", types_text)
            self.assertIn("canon.secondary", types_text)

    def test_mapping_covers_every_edge(self) -> None:
        import json

        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(
                links, nodes, tmp, epsg=32638, run_netconvert=False
            )
            mapping = json.loads(Path(res.mapping_path).read_text(encoding="utf-8"))
            self.assertEqual(len(mapping), res.edge_count)
            self.assertTrue(all(m["canonical_id"] for m in mapping))
            self.assertTrue(all(m["derived"] is False for m in mapping))

    def test_command_records_working_crs(self) -> None:
        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(
                links, nodes, tmp, epsg=32638, run_netconvert=False
            )
            cmd = Path(res.netconvert_command_path).read_text(encoding="utf-8")
            self.assertIn("EPSG:32638", cmd)


@unittest.skipUnless(_HAVE_SUMO and _PINNED, "pinned SUMO 1.27.1 not installed")
class ExportRoundTripTest(unittest.TestCase):
    def test_netconvert_builds_net_and_preserves_lineage(self) -> None:
        from aperta.sumo_parse import parse_sumo_network

        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(links, nodes, tmp, epsg=32638)
            self.assertTrue(res.ok, "netconvert export failed")
            norm = parse_sumo_network(res.net_path)
            self.assertEqual(norm.node_count, 3)
            real_ids = {
                e.orig_id for e in norm.edges if e.orig_id and not e.is_internal
            }
            # 100% canonical lineage on real edges (§17.5).
            self.assertEqual(real_ids, {"L1", "L2"})

    def test_export_is_independent_of_shadow(self) -> None:
        # The exporter must not require any SUMO shadow output to run (§3.4).
        links, nodes = _canonical_view()
        with tempfile.TemporaryDirectory() as tmp:
            res = export_sumo_plain(links, nodes, tmp, epsg=32638)
            self.assertTrue(res.ok)


if __name__ == "__main__":
    unittest.main()
