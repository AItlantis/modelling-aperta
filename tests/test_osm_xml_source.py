"""Tests for `aperta.osm_xml_source` (spec §P2.2, §5.1).

Only the digest path is exercised offline; the Overpass fetch needs network and
is not unit-tested here.

Run with:
    python -m unittest tests.test_osm_xml_source
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aperta.osm_xml_source import osm_xml_digest


class OsmXmlDigestTest(unittest.TestCase):
    def test_digest_is_stable_and_prefixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.osm.xml"
            path.write_text("<osm/>", encoding="utf-8")
            first = osm_xml_digest(path)
            second = osm_xml_digest(path)
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("sha256:"))
        self.assertEqual(len(first), len("sha256:") + 64)

    def test_different_content_differs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.xml"
            b = Path(tmp) / "b.xml"
            a.write_text("<osm/>", encoding="utf-8")
            b.write_text("<osm><node/></osm>", encoding="utf-8")
            self.assertNotEqual(osm_xml_digest(a), osm_xml_digest(b))


if __name__ == "__main__":
    unittest.main()
