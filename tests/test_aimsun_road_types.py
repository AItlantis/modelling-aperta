"""Tests for `aperta.aimsun_road_types`.

Run with:
    python -m unittest tests.test_aimsun_road_types
"""

from __future__ import annotations

import unittest

from aperta.aimsun_road_types import (
    load_road_type_map,
    map_osm_highway_to_aimsun,
    resolve_lanes_for_direction,
    resolve_link_attributes,
    resolve_road_type,
    resolve_speed_with_source,
    road_type_registrations,
)

# The 12 road-type names that exist in the Riyadh target model.
_AIMSUN_NAMES = {
    "Cycleway", "Motorway", "Pedestrian Area", "Primary", "Rail",
    "Residential", "Secondary", "Subway", "Tertiary", "Tram",
    "Trunk", "Unclassified",
}


class LoadRoadTypeMapTest(unittest.TestCase):
    def test_loads_packaged_map(self) -> None:
        mapping = load_road_type_map()
        self.assertIsInstance(mapping, dict)
        for key in ("residential", "primary", "motorway", "tertiary"):
            self.assertIn(key, mapping)
        # Every mapped value must be one of the real Aimsun names.
        for value in mapping.values():
            self.assertIn(value, _AIMSUN_NAMES)


class MapOsmHighwayTest(unittest.TestCase):
    def test_direct_classes(self) -> None:
        cases = {
            "residential": "Residential",
            "primary": "Primary",
            "secondary": "Secondary",
            "tertiary": "Tertiary",
            "motorway": "Motorway",
            "unclassified": "Unclassified",
            "trunk": "Trunk",
        }
        for osm, expected in cases.items():
            self.assertEqual(map_osm_highway_to_aimsun(osm), expected)

    def test_link_classes_fold_to_parent(self) -> None:
        self.assertEqual(map_osm_highway_to_aimsun("primary_link"), "Primary")
        self.assertEqual(map_osm_highway_to_aimsun("motorway_link"), "Motorway")
        self.assertEqual(map_osm_highway_to_aimsun("secondary_link"), "Secondary")
        self.assertEqual(map_osm_highway_to_aimsun("tertiary_link"), "Tertiary")

    def test_unknown_folds_to_unclassified(self) -> None:
        self.assertEqual(map_osm_highway_to_aimsun("footway"), "Unclassified")
        self.assertEqual(map_osm_highway_to_aimsun("weird_thing"), "Unclassified")

    def test_case_and_whitespace_insensitive(self) -> None:
        self.assertEqual(map_osm_highway_to_aimsun("  Primary "), "Primary")
        self.assertEqual(map_osm_highway_to_aimsun("MOTORWAY"), "Motorway")

    def test_list_input_takes_first(self) -> None:
        self.assertEqual(map_osm_highway_to_aimsun(["motorway", "primary"]), "Motorway")

    def test_none_folds_to_default(self) -> None:
        self.assertEqual(map_osm_highway_to_aimsun(None), "Unclassified")

    def test_preloaded_map_is_used(self) -> None:
        mapping = load_road_type_map()
        self.assertEqual(map_osm_highway_to_aimsun("primary", mapping), "Primary")


class ResolveRoadTypeTest(unittest.TestCase):
    def test_known_mapping_reports_map_source(self) -> None:
        resolved = resolve_road_type("primary")
        self.assertEqual(resolved.highway, "primary")
        self.assertEqual(resolved.road_type, "Primary")
        self.assertEqual(resolved.source, "map")
        self.assertFalse(resolved.is_defaulted)

    def test_unknown_mapping_reports_default_source(self) -> None:
        resolved = resolve_road_type("busway")
        self.assertEqual(resolved.road_type, "Unclassified")
        self.assertEqual(resolved.source, "default")
        self.assertTrue(resolved.is_defaulted)


class RoadTypeRegistrationTest(unittest.TestCase):
    def test_registration_lane_constant_is_scoped_to_registration_only(self) -> None:
        registrations = road_type_registrations(
            {"motorway": "Motorway", "motorway_link": "Motorway"}
        )
        self.assertEqual(len(registrations), 1)
        registration = registrations[0]
        self.assertEqual(registration.column_value, "Motorway")
        self.assertEqual(registration.road_type_name, "Motorway")
        self.assertEqual(registration.nb_lanes, 1)
        self.assertEqual(registration.nb_lanes_scope, "registration_only")
        self.assertFalse(registration.create_new_type)

    def test_registration_validates_template_names_when_provided(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing from template"):
            road_type_registrations(
                {"motorway": "Motorway", "busway": "Busway"},
                template_road_type_names={"Motorway"},
            )


class LaneDirectionResolutionTest(unittest.TestCase):
    def test_source_lanes_are_preserved_over_registration_lane_constant(self) -> None:
        resolved = resolve_lanes_for_direction("4", highway="motorway", direction="1")
        self.assertEqual(resolved.value, 4)
        self.assertEqual(resolved.source, "lanes")
        self.assertFalse(resolved.is_defaulted)

    def test_forward_oneway_prefers_lanes_forward(self) -> None:
        resolved = resolve_lanes_for_direction(
            "5",
            highway="primary",
            direction="1",
            lanes_forward="2",
            lanes_backward="3",
        )
        self.assertEqual(resolved.value, 2)
        self.assertEqual(resolved.source, "lanes:forward")

    def test_reverse_oneway_prefers_lanes_backward(self) -> None:
        resolved = resolve_lanes_for_direction(
            "5",
            highway="primary",
            direction="-1",
            lanes_forward="2",
            lanes_backward="3",
        )
        self.assertEqual(resolved.value, 3)
        self.assertEqual(resolved.source, "lanes:backward")

    def test_dual_direction_sums_directional_lanes_when_total_lanes_missing(self) -> None:
        resolved = resolve_lanes_for_direction(
            None,
            highway="primary",
            direction="2",
            lanes_forward="2",
            lanes_backward="1",
        )
        self.assertEqual(resolved.value, 3)
        self.assertEqual(resolved.source, "lanes:forward+lanes:backward")

    def test_missing_lanes_reports_highway_default_source(self) -> None:
        resolved = resolve_lanes_for_direction(None, highway="motorway")
        self.assertEqual(resolved.value, 3)
        self.assertEqual(resolved.source, "default:motorway")
        self.assertTrue(resolved.is_defaulted)


class SpeedAttributionTest(unittest.TestCase):
    def test_source_maxspeed_reports_source(self) -> None:
        resolved = resolve_speed_with_source("80 km/h", highway="primary")
        self.assertEqual(resolved.value, 80.0)
        self.assertEqual(resolved.source, "maxspeed")
        self.assertFalse(resolved.is_defaulted)

    def test_missing_speed_reports_highway_default_source(self) -> None:
        resolved = resolve_speed_with_source(None, highway="residential")
        self.assertEqual(resolved.value, 30.0)
        self.assertEqual(resolved.source, "default:residential")
        self.assertTrue(resolved.is_defaulted)

    def test_unparseable_speed_reports_default_source(self) -> None:
        resolved = resolve_speed_with_source("signals", highway="residential")
        self.assertEqual(resolved.value, 30.0)
        self.assertEqual(resolved.source, "default:residential")


class LinkAttributeResolutionTest(unittest.TestCase):
    def test_resolves_values_and_sources_together(self) -> None:
        resolved = resolve_link_attributes(
            {
                "oneway": "yes",
                "lanes": "4",
                "lanes:forward": "2",
                "lanes:backward": "2",
                "maxspeed": None,
            },
            highway="primary",
        )
        self.assertEqual(resolved.direction.value, "1")
        self.assertEqual(resolved.direction.source, "oneway")
        self.assertEqual(resolved.lanes.value, 2)
        self.assertEqual(resolved.lanes.source, "lanes:forward")
        self.assertEqual(resolved.speed_kmh.value, 70.0)
        self.assertEqual(resolved.speed_kmh.source, "default:primary")


if __name__ == "__main__":
    unittest.main()
