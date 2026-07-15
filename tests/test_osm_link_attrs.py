"""Tests for `aperta.osm_link_attrs`.

Run with:
    python -m unittest tests.test_osm_link_attrs
"""

from __future__ import annotations

import math
import unittest
from dataclasses import dataclass
from typing import Any

from shapely.geometry import LineString, MultiLineString, Point

from aperta.osm_link_attrs import (
    DEFAULT_LANES_BY_HIGHWAY,
    DEFAULT_SPEED_KMH_BY_HIGHWAY,
    ensure_linestring,
    first_osm_value,
    normalize_direction,
    normalize_highway,
    parse_lanes,
    parse_speed_kmh,
)


@dataclass
class _Row:
    geometry: Any


class _FakeLoc:
    """Minimal stand-in for `GeoDataFrame.loc` — no geopandas dependency."""

    def __init__(self, rows: dict[Any, _Row]) -> None:
        self._rows = rows

    def __getitem__(self, node_id: Any) -> _Row:
        return self._rows[node_id]


class _FakeNodesGdf:
    """Minimal stand-in for a nodes GeoDataFrame: `.loc[node_id].geometry`."""

    def __init__(self, points: dict[Any, Point]) -> None:
        self.loc = _FakeLoc({key: _Row(geometry=point) for key, point in points.items()})


class FirstOsmValueTest(unittest.TestCase):
    def test_scalar_passes_through(self) -> None:
        self.assertEqual(first_osm_value("residential"), "residential")

    def test_list_returns_first_element(self) -> None:
        self.assertEqual(first_osm_value(["primary", "secondary"]), "primary")

    def test_empty_list_returns_default(self) -> None:
        self.assertEqual(first_osm_value([], "fallback"), "fallback")

    def test_tuple_returns_first_element(self) -> None:
        self.assertEqual(first_osm_value(("a", "b")), "a")

    def test_none_returns_default(self) -> None:
        self.assertIsNone(first_osm_value(None))
        self.assertEqual(first_osm_value(None, "fallback"), "fallback")

    def test_nan_returns_default(self) -> None:
        self.assertEqual(first_osm_value(float("nan"), "fallback"), "fallback")


class NormalizeHighwayTest(unittest.TestCase):
    def test_scalar(self) -> None:
        self.assertEqual(normalize_highway("primary"), "primary")

    def test_list_takes_first(self) -> None:
        self.assertEqual(normalize_highway(["motorway", "trunk"]), "motorway")

    def test_empty_list_falls_back_to_default(self) -> None:
        self.assertEqual(normalize_highway([]), "road")

    def test_none_falls_back_to_default(self) -> None:
        self.assertEqual(normalize_highway(None), "road")

    def test_nan_falls_back_to_default(self) -> None:
        self.assertEqual(normalize_highway(float("nan")), "road")

    def test_custom_default(self) -> None:
        self.assertEqual(normalize_highway(None, default="unclassified"), "unclassified")

    def test_non_string_value_is_stringified(self) -> None:
        self.assertEqual(normalize_highway(123), "123")


class ParseLanesTest(unittest.TestCase):
    def test_plain_integer_string(self) -> None:
        self.assertEqual(parse_lanes("3"), 3)

    def test_float_like_string_truncates(self) -> None:
        self.assertEqual(parse_lanes("2.0"), 2)

    def test_semicolon_separated_takes_first(self) -> None:
        self.assertEqual(parse_lanes("2;4"), 2)

    def test_comma_separated_takes_first(self) -> None:
        self.assertEqual(parse_lanes("3,1"), 3)

    def test_minimum_of_one_lane(self) -> None:
        self.assertEqual(parse_lanes("0"), 1)

    def test_none_returns_default(self) -> None:
        self.assertEqual(parse_lanes(None), 1)
        self.assertEqual(parse_lanes(None, default=2), 2)

    def test_nan_returns_default(self) -> None:
        self.assertEqual(parse_lanes(float("nan"), default=5), 5)

    def test_unparseable_text_returns_default(self) -> None:
        self.assertEqual(parse_lanes("many", default=2), 2)

    def test_list_returns_max_parsed_value(self) -> None:
        self.assertEqual(parse_lanes(["2", "4", "1"]), 4)

    def test_empty_list_returns_default(self) -> None:
        self.assertEqual(parse_lanes([], default=3), 3)

    def test_highway_fallback_when_value_missing(self) -> None:
        self.assertEqual(
            parse_lanes(None, "motorway", lane_defaults=DEFAULT_LANES_BY_HIGHWAY), 3
        )

    def test_highway_fallback_when_value_unparseable(self) -> None:
        self.assertEqual(
            parse_lanes("many", "primary", lane_defaults=DEFAULT_LANES_BY_HIGHWAY), 2
        )

    def test_highway_defaults_ignored_without_highway(self) -> None:
        # No `highway` passed -> `lane_defaults` is ignored, plain `default` used.
        self.assertEqual(parse_lanes(None, lane_defaults=DEFAULT_LANES_BY_HIGHWAY), 1)

    def test_unmapped_highway_falls_back_to_default(self) -> None:
        self.assertEqual(
            parse_lanes(None, "footway", lane_defaults=DEFAULT_LANES_BY_HIGHWAY, default=1), 1
        )


class ParseSpeedKmhTest(unittest.TestCase):
    def test_plain_number_string(self) -> None:
        self.assertEqual(parse_speed_kmh("50"), 50.0)

    def test_kph_suffix_stripped(self) -> None:
        self.assertEqual(parse_speed_kmh("60kph"), 60.0)

    def test_km_h_suffix_stripped(self) -> None:
        self.assertEqual(parse_speed_kmh("60 km/h"), 60.0)

    def test_mph_converts_to_kmh(self) -> None:
        self.assertEqual(parse_speed_kmh("50 mph"), round(50 * 1.609344, 2))

    def test_mph_without_space_converts_to_kmh(self) -> None:
        self.assertEqual(parse_speed_kmh("30mph"), round(30 * 1.609344, 2))

    def test_semicolon_separated_takes_first_segment(self) -> None:
        self.assertEqual(parse_speed_kmh("30;40"), 30.0)

    def test_none_returns_default(self) -> None:
        self.assertEqual(parse_speed_kmh(None), 50.0)
        self.assertEqual(parse_speed_kmh(None, default=42.0), 42.0)

    def test_nan_returns_default(self) -> None:
        self.assertEqual(parse_speed_kmh(float("nan"), default=42.0), 42.0)

    def test_unparseable_text_returns_default(self) -> None:
        self.assertEqual(parse_speed_kmh("signals", default=42.0), 42.0)

    def test_list_returns_first_truthy_parsed_value(self) -> None:
        self.assertEqual(parse_speed_kmh(["50", "60"]), 50.0)

    def test_empty_list_returns_default(self) -> None:
        self.assertEqual(parse_speed_kmh([], default=42.0), 42.0)

    def test_highway_fallback_when_value_missing(self) -> None:
        self.assertEqual(
            parse_speed_kmh(None, "motorway", speed_defaults=DEFAULT_SPEED_KMH_BY_HIGHWAY),
            100.0,
        )

    def test_highway_fallback_when_value_unparseable(self) -> None:
        self.assertEqual(
            parse_speed_kmh("signals", "residential", speed_defaults=DEFAULT_SPEED_KMH_BY_HIGHWAY),
            30.0,
        )

    def test_highway_defaults_ignored_without_highway(self) -> None:
        self.assertEqual(
            parse_speed_kmh(None, speed_defaults=DEFAULT_SPEED_KMH_BY_HIGHWAY), 50.0
        )


class NormalizeDirectionTest(unittest.TestCase):
    def test_yes_is_single_direction(self) -> None:
        self.assertEqual(normalize_direction("yes"), "1")

    def test_true_is_single_direction(self) -> None:
        self.assertEqual(normalize_direction("true"), "1")

    def test_one_is_single_direction(self) -> None:
        self.assertEqual(normalize_direction("1"), "1")

    def test_reverse_is_inverted_direction(self) -> None:
        self.assertEqual(normalize_direction("reverse"), "-1")

    def test_minus_one_is_inverted_direction(self) -> None:
        self.assertEqual(normalize_direction("-1"), "-1")

    def test_no_is_dual_direction(self) -> None:
        self.assertEqual(normalize_direction("no"), "2")

    def test_none_is_dual_direction(self) -> None:
        self.assertEqual(normalize_direction(None), "2")

    def test_list_takes_first_element(self) -> None:
        self.assertEqual(normalize_direction(["yes", "no"]), "1")

    def test_empty_list_is_dual_direction(self) -> None:
        self.assertEqual(normalize_direction([]), "2")

    def test_motorway_forced_oneway_when_configured(self) -> None:
        forced = frozenset({"motorway", "motorway_link"})
        self.assertEqual(normalize_direction(None, "motorway", oneway_highways=forced), "1")
        self.assertEqual(
            normalize_direction(None, "motorway_link", oneway_highways=forced), "1"
        )

    def test_motorway_not_forced_without_oneway_highways(self) -> None:
        # Reproduces the oneway-only variant: no forcing without the kwarg.
        self.assertEqual(normalize_direction(None, "motorway"), "2")

    def test_reverse_tag_wins_over_forced_highway(self) -> None:
        forced = frozenset({"motorway"})
        self.assertEqual(
            normalize_direction("-1", "motorway", oneway_highways=forced), "-1"
        )

    def test_non_forced_highway_is_dual_direction(self) -> None:
        forced = frozenset({"motorway"})
        self.assertEqual(normalize_direction(None, "residential", oneway_highways=forced), "2")


class EnsureLinestringTest(unittest.TestCase):
    def setUp(self) -> None:
        self.nodes = _FakeNodesGdf({"u": Point(0.0, 0.0), "v": Point(10.0, 0.0)})

    def test_valid_linestring_passes_through(self) -> None:
        line = LineString([(0.0, 0.0), (5.0, 5.0)])
        result = ensure_linestring(line, "u", "v", self.nodes)
        self.assertIs(result, line)

    def test_none_geometry_builds_straight_line(self) -> None:
        result = ensure_linestring(None, "u", "v", self.nodes)
        self.assertIsInstance(result, LineString)
        self.assertEqual(list(result.coords), [(0.0, 0.0), (10.0, 0.0)])

    def test_nan_geometry_builds_straight_line(self) -> None:
        result = ensure_linestring(float("nan"), "u", "v", self.nodes)
        self.assertEqual(list(result.coords), [(0.0, 0.0), (10.0, 0.0)])

    def test_multilinestring_returns_longest_part(self) -> None:
        short_part = LineString([(0.0, 0.0), (1.0, 0.0)])
        long_part = LineString([(0.0, 0.0), (100.0, 0.0)])
        multi = MultiLineString([short_part, long_part])
        result = ensure_linestring(multi, "u", "v", self.nodes)
        self.assertEqual(result.length, long_part.length)

    def test_empty_multilinestring_builds_straight_line(self) -> None:
        empty_multi = MultiLineString([])
        result = ensure_linestring(empty_multi, "u", "v", self.nodes)
        self.assertEqual(list(result.coords), [(0.0, 0.0), (10.0, 0.0)])

    def test_point_geometry_builds_straight_line(self) -> None:
        # Neither LineString nor MultiLineString -> falls back to node coords.
        result = ensure_linestring(Point(1.0, 1.0), "u", "v", self.nodes)
        self.assertEqual(list(result.coords), [(0.0, 0.0), (10.0, 0.0)])


class DefaultDictsTest(unittest.TestCase):
    def test_speed_defaults_cover_expected_highways(self) -> None:
        for highway in ("motorway", "trunk", "primary", "secondary", "tertiary",
                         "residential", "living_street", "service", "road", "unclassified"):
            self.assertIn(highway, DEFAULT_SPEED_KMH_BY_HIGHWAY)
            self.assertIsInstance(DEFAULT_SPEED_KMH_BY_HIGHWAY[highway], float)

    def test_lane_defaults_cover_expected_highways(self) -> None:
        for highway in ("motorway", "trunk", "primary", "secondary", "tertiary",
                         "residential", "service", "road", "unclassified"):
            self.assertIn(highway, DEFAULT_LANES_BY_HIGHWAY)
            self.assertIsInstance(DEFAULT_LANES_BY_HIGHWAY[highway], int)

    def test_not_a_number_sanity(self) -> None:
        # Guard against accidental NaN literals creeping into the defaults.
        for value in DEFAULT_SPEED_KMH_BY_HIGHWAY.values():
            self.assertFalse(math.isnan(value))


if __name__ == "__main__":
    unittest.main()
