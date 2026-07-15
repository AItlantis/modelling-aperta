"""Tests for the SUMO shadow harness (spec §10, §2.5).

Option-governance tests (§10.4) run everywhere — they assert the pinned
per-profile netconvert option sets do not drift and the command is well-formed.
The live run/parse/differential tests need a real netconvert and skip when SUMO
is not installed.

Run with:
    python -m unittest tests.test_sumo_shadow
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aperta.sumo_shadow import (
    build_netconvert_command,
    profile_options,
    run_sumo_shadow,
)

try:
    import sumolib  # noqa: F401

    from aperta.sumo_env import resolve_sumo

    _HAVE_SUMO = True
    try:
        _PINNED = resolve_sumo().version_matches_pin
    except Exception:  # pragma: no cover
        _PINNED = False
except ImportError:  # pragma: no cover
    _HAVE_SUMO = False
    _PINNED = False


_TINY_OSM = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <bounds minlat="0.0" minlon="0.0" maxlat="0.01" maxlon="0.01"/>
  <node id="1" lat="0.0" lon="0.0" version="1"/>
  <node id="2" lat="0.0" lon="0.005" version="1"/>
  <node id="3" lat="0.0" lon="0.01" version="1"/>
  <node id="4" lat="0.005" lon="0.005" version="1"/>
  <way id="100" version="1">
    <nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="highway" v="primary"/><tag k="lanes" v="2"/><tag k="name" v="Main"/>
  </way>
  <way id="101" version="1">
    <nd ref="4"/><nd ref="2"/>
    <tag k="highway" v="secondary"/><tag k="lanes" v="1"/><tag k="name" v="Side"/>
  </way>
</osm>
"""


class ProfileOptionsTest(unittest.TestCase):
    def test_all_profiles_have_options(self) -> None:
        for prof in ("S0", "S1", "S2"):
            opts = profile_options(prof)
            self.assertTrue(opts)
            # lineage-preserving option is present in every profile
            flags = {flag for flag, _ in opts}
            self.assertIn("--output.original-names", flags)
            self.assertIn("--plain-output.lanes", flags)

    def test_unknown_profile_raises(self) -> None:
        with self.assertRaises(ValueError):
            profile_options("S9")  # type: ignore[arg-type]

    def test_s0_disables_guessing_s1_enables_join(self) -> None:
        s0 = dict(profile_options("S0"))
        s1 = dict(profile_options("S1"))
        self.assertEqual(s0["--junctions.join"], "false")
        self.assertEqual(s1["--junctions.join"], "true")
        self.assertEqual(s0["--ramps.guess"], "false")
        self.assertEqual(s1["--ramps.guess"], "true")

    def test_s2_enables_tls_and_geometry_removal(self) -> None:
        s2 = dict(profile_options("S2"))
        self.assertEqual(s2["--tls.guess"], "true")
        self.assertEqual(s2["--geometry.remove"], "true")

    def test_option_sets_are_stable_snapshot(self) -> None:
        # Guards against silent drift of the governed option surface (§10.4).
        s1 = profile_options("S1")
        self.assertIn(("--junctions.join-dist", "10"), s1)
        self.assertIn(("--no-turnarounds", "true"), s1)


@unittest.skipUnless(_HAVE_SUMO and _PINNED, "pinned SUMO 1.27.1 not installed")
class BuildCommandTest(unittest.TestCase):
    def test_command_references_source_and_outputs(self) -> None:
        from aperta.sumo_env import resolve_sumo

        env = resolve_sumo()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.osm.xml"
            src.write_text(_TINY_OSM, encoding="utf-8")
            argv, outputs = build_netconvert_command(src, "S1", Path(tmp), env)
            self.assertIn("--osm-files", argv)
            self.assertIn(str(src), argv)
            self.assertTrue(str(outputs["net"]).endswith("network_S1.net.xml"))


@unittest.skipUnless(_HAVE_SUMO and _PINNED, "pinned SUMO 1.27.1 not installed")
class LiveShadowRunTest(unittest.TestCase):
    def _run(self, profile):
        tmp = tempfile.mkdtemp()
        src = Path(tmp) / "in.osm.xml"
        src.write_text(_TINY_OSM, encoding="utf-8")
        return run_sumo_shadow(src, profile, Path(tmp) / "run")

    def test_s0_run_succeeds_and_writes_artifacts(self) -> None:
        res = self._run("S0")
        self.assertTrue(res.ok)
        self.assertEqual(res.exit_code, 0)
        self.assertTrue(res.version_matches_pin)
        self.assertIsNotNone(res.net_path)
        self.assertIsNotNone(res.joined_junctions_path)
        self.assertIn("net", res.artifact_digests)

    def test_parse_normalizes_network(self) -> None:
        from aperta.sumo_parse import parse_sumo_network

        res = self._run("S1")
        norm = parse_sumo_network(res.net_path)
        self.assertEqual(norm.tool, "sumo")
        self.assertEqual(norm.node_count, 4)  # 4 real OSM nodes
        self.assertGreater(norm.connection_count, 0)
        # internal connector edges captured
        self.assertTrue(any(e.is_internal for e in norm.edges))

    def test_original_ids_preserved(self) -> None:
        from aperta.sumo_parse import parse_sumo_network

        res = self._run("S0")
        norm = parse_sumo_network(res.net_path)
        orig_ids = {e.orig_id for e in norm.edges if e.orig_id}
        # the OSM way ids 100 / 101 must survive as original names
        self.assertTrue(any("100" in oid or "101" in oid for oid in orig_ids))

    def test_differential_report_between_profiles(self) -> None:
        from aperta.sumo_differential import differential_report
        from aperta.sumo_parse import parse_sumo_network

        s0 = parse_sumo_network(self._run("S0").net_path)
        s1 = parse_sumo_network(self._run("S1").net_path)
        report = differential_report(s0, s1, label_left="S0", label_right="S1")
        self.assertEqual(report.left_tool, "S0")
        self.assertGreaterEqual(report.shared_orig_ids, 0)
        # report is fully serializable
        self.assertIn("findings", report.to_dict())


if __name__ == "__main__":
    unittest.main()
