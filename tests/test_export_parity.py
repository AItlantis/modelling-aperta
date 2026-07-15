"""Tests for `aperta.export_parity` (spec §17.5, DG2).

Both exporters must derive from the same canonical digest with 100% segment
coverage. The netconvert round-trip is skipped when SUMO is unavailable, but the
mapping-coverage + digest-match checks run offline (SUMO exporter without
netconvert still writes the Plain XML + mapping).

Run with:
    python -m unittest tests.test_export_parity
"""

from __future__ import annotations

import tempfile
import unittest

import geopandas as gpd
from shapely.geometry import LineString, Point

from aperta.export_parity import check_export_parity
from aperta.network_package_builder import build_package

try:
    import sumolib  # noqa: F401

    from aperta.sumo_env import resolve_sumo

    try:
        _PINNED = resolve_sumo().version_matches_pin
    except Exception:  # pragma: no cover
        _PINNED = False
except ImportError:  # pragma: no cover
    _PINNED = False

_CRS = "EPSG:32638"


def _package():
    nodes = gpd.GeoDataFrame(
        [
            {"node_id": "A", "geometry": Point(0, 0)},
            {"node_id": "B", "geometry": Point(100, 0)},
            {"node_id": "C", "geometry": Point(100, 100)},
        ],
        geometry="geometry", crs=_CRS,
    )
    links = gpd.GeoDataFrame(
        [
            {"link_id": "A_B_0", "from_node": "A", "to_node": "B", "name": "St",
             "road_type": "primary", "osm_highway": "primary", "lanes": 2,
             "direction": "2", "bridge": "", "tunnel": "", "level": "", "median": "",
             "geometry": LineString([(0, 0), (100, 0)])},
            {"link_id": "B_C_0", "from_node": "B", "to_node": "C", "name": "Ave",
             "road_type": "secondary", "osm_highway": "secondary", "lanes": 1,
             "direction": "1", "bridge": "", "tunnel": "", "level": "", "median": "",
             "geometry": LineString([(100, 0), (100, 100)])},
        ],
        geometry="geometry", crs=_CRS,
    )
    return build_package(links, nodes, profile_id="test", crs_working=_CRS)


@unittest.skipUnless(_PINNED, "pinned SUMO 1.27.1 not installed")
class ExportParityTest(unittest.TestCase):
    def test_both_exports_share_canonical_digest(self):
        pkg = _package()
        with tempfile.TemporaryDirectory() as tmp:
            rep = check_export_parity(pkg, tmp, epsg=32638, run_netconvert=True)
            self.assertTrue(rep.digests_match)
            self.assertEqual(rep.aimsun_config_digest, pkg.canonical_digest())

    def test_full_segment_coverage_both_sides(self):
        pkg = _package()
        with tempfile.TemporaryDirectory() as tmp:
            rep = check_export_parity(pkg, tmp, epsg=32638, run_netconvert=True)
            self.assertEqual(rep.aimsun_coverage, 1.0)
            self.assertEqual(rep.sumo_coverage, 1.0)
            self.assertEqual(rep.missing_from_aimsun, [])
            self.assertEqual(rep.missing_from_sumo, [])

    def test_parity_ok(self):
        pkg = _package()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(check_export_parity(pkg, tmp, epsg=32638).ok)


if __name__ == "__main__":
    unittest.main()
