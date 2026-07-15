"""Tests for Aimsun geometry comparison metrics."""

from __future__ import annotations

import unittest

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, Point

from aperta.aimsun_geometry_quality import (
    compare_line_sets,
    endpoint_near_overlap_details,
    line_quality_summary,
    nearest_endpoint_distances,
    normalize_line_geometries,
)


class AimsunGeometryQualityTest(unittest.TestCase):
    def test_normalize_line_geometries_filters_and_explodes(self) -> None:
        frame = gpd.GeoDataFrame(
            [
                {"name": "a", "geometry": LineString([(0, 0), (1, 0)])},
                {
                    "name": "b",
                    "geometry": MultiLineString(
                        [LineString([(2, 0), (3, 0)]), LineString([(4, 0), (5, 0)])]
                    ),
                },
                {"name": "point", "geometry": Point(0, 0)},
            ],
            geometry="geometry",
            crs="EPSG:32638",
        )

        normalized = normalize_line_geometries(frame)

        self.assertEqual(len(normalized), 3)
        self.assertTrue(all(normalized.geometry.geom_type == "LineString"))
        self.assertEqual(str(normalized.crs), "EPSG:32638")

    def test_line_quality_summary_counts_short_lines_and_near_endpoints(self) -> None:
        frame = gpd.GeoDataFrame(
            [
                {"geometry": LineString([(0, 0), (4, 0)])},
                {"geometry": LineString([(4.2, 0), (14.2, 0)])},
            ],
            geometry="geometry",
            crs="EPSG:32638",
        )

        summary = line_quality_summary(frame)

        self.assertEqual(summary["line_count"], 2)
        self.assertEqual(summary["short_line_counts"]["lt_5m"], 1)
        self.assertEqual(summary["near_endpoint_counts"]["lt_0.5m"], 2)

    def test_nearest_endpoint_distances_returns_one_distance_per_endpoint(self) -> None:
        frame = gpd.GeoDataFrame(
            [{"geometry": LineString([(0, 0), (1, 0)])}],
            geometry="geometry",
            crs="EPSG:32638",
        )

        distances = nearest_endpoint_distances(frame)

        self.assertEqual(len(distances), 2)
        self.assertAlmostEqual(float(distances[0]), 1.0)
        self.assertAlmostEqual(float(distances[1]), 1.0)

    def test_compare_line_sets_is_bidirectional(self) -> None:
        reference = gpd.GeoDataFrame(
            [
                {"geometry": LineString([(0, 0), (10, 0)])},
                {"geometry": LineString([(100, 0), (110, 0)])},
            ],
            geometry="geometry",
            crs="EPSG:32638",
        )
        candidate = gpd.GeoDataFrame(
            [{"geometry": LineString([(0, 0.5), (10, 0.5)])}],
            geometry="geometry",
            crs="EPSG:32638",
        )

        report = compare_line_sets(reference, candidate)

        self.assertEqual(report["reference"]["line_count"], 2)
        self.assertEqual(report["candidate"]["line_count"], 1)
        self.assertLess(report["candidate_to_reference_distance_m"]["p50"], 1.0)
        self.assertGreater(report["reference_to_candidate_distance_m"]["max"], 80.0)

    def test_endpoint_near_overlap_details_identifies_feature_pair(self) -> None:
        frame = gpd.GeoDataFrame(
            [
                {"section_id": "a", "geometry": LineString([(0, 0), (10, 0)])},
                {"section_id": "b", "geometry": LineString([(10.2, 0), (20, 0)])},
                {"section_id": "c", "geometry": LineString([(100, 0), (110, 0)])},
            ],
            geometry="geometry",
            crs="EPSG:32638",
        )

        details = endpoint_near_overlap_details(
            frame,
            threshold_m=0.5,
            id_column="section_id",
        )

        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["left_feature_id"], "a")
        self.assertEqual(details[0]["left_endpoint"], "end")
        self.assertEqual(details[0]["right_feature_id"], "b")
        self.assertEqual(details[0]["right_endpoint"], "start")
        self.assertAlmostEqual(details[0]["distance_m"], 0.2)


if __name__ == "__main__":
    unittest.main()
