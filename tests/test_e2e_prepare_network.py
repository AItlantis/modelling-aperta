"""End-to-end network-prep test (spec §20 definition-of-done, all phases).

Drives `prepare_network` over a small synthetic Riyadh-shaped view: classify ->
canonical package (digest) -> movements -> dual export (Aimsun + SUMO) -> parity
-> RunResult. Asserts the §20 properties:

- same input + config -> same canonical digest (determinism, §3.10);
- both exports derive from that one digest with 100% coverage (§17.5);
- status is success with no blocking findings;
- a missing SUMO runtime degrades to `partial`, not `failed` (§18.4).

The SUMO-backed assertions skip when pinned SUMO 1.27.1 is absent; the
determinism + partial-result logic run everywhere.

Run with:
    python -m unittest tests.test_e2e_prepare_network
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Point

from aperta.prepare_network import prepare_network
from aperta.reverse_pair_classifier import ClassifierConfig
from aperta.run_result import RunStatus

try:
    from aperta.sumo_env import resolve_sumo

    _PINNED = resolve_sumo().version_matches_pin
except Exception:  # pragma: no cover
    _PINNED = False

_CRS = "EPSG:32638"


def _view():
    """A small grid with one exact reverse-twin pair (A<->B) to exercise dedup."""

    nodes = gpd.GeoDataFrame(
        [
            {"node_id": "A", "geometry": Point(0, 0)},
            {"node_id": "B", "geometry": Point(100, 0)},
            {"node_id": "C", "geometry": Point(100, 100)},
            {"node_id": "D", "geometry": Point(0, 100)},
        ],
        geometry="geometry", crs=_CRS,
    )

    def link(lid, frm, to, coords, direction="2"):
        return {
            "link_id": lid, "from_node": frm, "to_node": to, "name": "St",
            "road_type": "primary", "osm_highway": "primary", "lanes": 2,
            "direction": direction, "bridge": "", "tunnel": "", "level": "",
            "median": "", "geometry": LineString(coords),
        }

    links = gpd.GeoDataFrame(
        [
            link("A_B_0", "A", "B", [(0, 0), (100, 0)]),
            link("B_A_1", "B", "A", [(100, 0), (0, 0)]),   # exact reverse twin
            link("B_C_0", "B", "C", [(100, 0), (100, 100)]),
            link("C_D_0", "C", "D", [(100, 100), (0, 100)]),
        ],
        geometry="geometry", crs=_CRS,
    )
    return links, nodes


class E2EDeterminismTest(unittest.TestCase):
    def test_same_input_same_digest(self):
        links, nodes = _view()
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            r1 = prepare_network(links, nodes, t1, profile_id="riyadh-road-v1",
                                 epsg=32638, run_netconvert=False)
            r2 = prepare_network(links, nodes, t2, profile_id="riyadh-road-v1",
                                 epsg=32638, run_netconvert=False)
            self.assertEqual(r1.canonical_digest, r2.canonical_digest)
            self.assertIsNotNone(r1.canonical_digest)

    def test_partial_when_sumo_absent(self):
        # run_netconvert=False models the "SUMO runtime unavailable" case:
        # canonical + aimsun succeed, sumo output absent -> partial, not failed.
        links, nodes = _view()
        with tempfile.TemporaryDirectory() as tmp:
            r = prepare_network(links, nodes, tmp, profile_id="p",
                                epsg=32638, run_netconvert=False)
            self.assertEqual(r.status, RunStatus.PARTIAL)
            self.assertIn("sumo", r.missing_outputs)
            self.assertTrue(r.outputs["canonical"])
            self.assertTrue(r.outputs["aimsun"])
            # a recovery action was recorded, not a hard failure
            self.assertTrue(any("SUMO" in w for w in r.warnings))

    def test_movements_and_metrics_present(self):
        links, nodes = _view()
        with tempfile.TemporaryDirectory() as tmp:
            r = prepare_network(links, nodes, tmp, profile_id="p",
                                epsg=32638, run_netconvert=False)
            self.assertGreater(r.metrics["movements"], 0)
            self.assertEqual(r.metrics["aimsun_coverage"], 1.0)
            # no blocking findings on a clean grid
            self.assertEqual(len(r.blocking_findings), 0)


@unittest.skipUnless(_PINNED, "pinned SUMO 1.27.1 not installed")
class E2EFullExportTest(unittest.TestCase):
    def test_success_with_both_exports(self):
        links, nodes = _view()
        with tempfile.TemporaryDirectory() as tmp:
            r = prepare_network(links, nodes, tmp, profile_id="riyadh-road-v1",
                                epsg=32638, run_netconvert=True,
                                classifier_config=ClassifierConfig(exact_lateral_sep_m=0.5))
            self.assertEqual(r.status, RunStatus.SUCCESS)
            self.assertTrue(r.outputs["canonical"])
            self.assertTrue(r.outputs["aimsun"])
            self.assertTrue(r.outputs["sumo"])
            self.assertEqual(r.metrics["aimsun_coverage"], 1.0)
            self.assertEqual(r.metrics["sumo_coverage"], 1.0)
            self.assertEqual(len(r.blocking_findings), 0)


if __name__ == "__main__":
    unittest.main()
