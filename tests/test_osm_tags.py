"""Tests for `aperta.osm_tags`.

Run with:
    python -m unittest tests.test_osm_tags
"""

from __future__ import annotations

import unittest

from aperta.osm_tags import is_osm_truthy, parse_pbf_other_tags, resolve_level


class IsOsmTruthyTest(unittest.TestCase):
    def test_truthy_values(self) -> None:
        for value in ("yes", "true", "1", "viaduct", "YES", "Viaduct"):
            self.assertTrue(is_osm_truthy(value), value)

    def test_falsey_values(self) -> None:
        for value in ("no", "false", "0", None, "", "2", "unknown"):
            self.assertFalse(is_osm_truthy(value), value)

    def test_mixed_truthy_and_falsey(self) -> None:
        values = ["yes", "no", "0", "viaduct", None, "true", "", "false", "1"]
        expected = [True, False, False, True, False, True, False, False, True]
        self.assertEqual([is_osm_truthy(v) for v in values], expected)

    def test_list_valued_takes_first(self) -> None:
        self.assertTrue(is_osm_truthy(["yes", "no"]))
        self.assertFalse(is_osm_truthy(["no", "yes"]))
        self.assertFalse(is_osm_truthy([]))


class ResolveLevelTest(unittest.TestCase):
    def test_layer_with_semicolon_separated_values(self) -> None:
        self.assertEqual(resolve_level(None, None, "1;2"), 1)
        self.assertEqual(resolve_level(None, None, "-1;0"), -1)

    def test_viaduct_bridge_value(self) -> None:
        self.assertEqual(resolve_level("viaduct", None, None), 1)
        self.assertEqual(resolve_level("viaduct", None, ""), 1)

    def test_negative_tunnel_layer(self) -> None:
        self.assertEqual(resolve_level(None, "yes", "-2"), -2)
        self.assertEqual(resolve_level(None, "yes", None), -1)

    def test_bridge_without_layer(self) -> None:
        self.assertEqual(resolve_level("yes", None, None), 1)

    def test_bridge_wins_over_tunnel_without_layer(self) -> None:
        self.assertEqual(resolve_level("yes", "yes", None), 1)

    def test_no_tags_defaults_to_zero(self) -> None:
        self.assertEqual(resolve_level(None, None, None), 0)
        self.assertEqual(resolve_level("no", "no", ""), 0)

    def test_unparseable_layer_falls_back(self) -> None:
        self.assertEqual(resolve_level("yes", None, "not-a-number"), 1)
        self.assertEqual(resolve_level(None, None, "not-a-number"), 0)

    def test_layer_takes_priority_over_bridge_and_tunnel(self) -> None:
        self.assertEqual(resolve_level("yes", "yes", "3"), 3)

    def test_list_valued_layer(self) -> None:
        self.assertEqual(resolve_level(None, None, ["2", "1"]), 2)


class ParsePbfOtherTagsTest(unittest.TestCase):
    def test_none_returns_empty_dict(self) -> None:
        self.assertEqual(parse_pbf_other_tags(None), {})

    def test_empty_string_returns_empty_dict(self) -> None:
        self.assertEqual(parse_pbf_other_tags(""), {})

    def test_single_pair(self) -> None:
        self.assertEqual(parse_pbf_other_tags('"bridge"=>"yes"'), {"bridge": "yes"})

    def test_multi_pair_with_special_characters(self) -> None:
        text = '"bridge"=>"yes","layer"=>"1","name"=>"Al Malaz St., Ext #2"'
        self.assertEqual(
            parse_pbf_other_tags(text),
            {
                "bridge": "yes",
                "layer": "1",
                "name": "Al Malaz St., Ext #2",
            },
        )

    def test_pair_with_empty_value(self) -> None:
        self.assertEqual(parse_pbf_other_tags('"note"=>""'), {"note": ""})

    def test_no_matching_pairs_returns_empty_dict(self) -> None:
        self.assertEqual(parse_pbf_other_tags("not a tag string"), {})


if __name__ == "__main__":
    unittest.main()
