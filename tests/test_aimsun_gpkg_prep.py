"""Tests for `aperta.aimsun_gpkg_prep`.

Run with:
    python -m unittest tests.test_aimsun_gpkg_prep
"""

from __future__ import annotations

import unittest

import geopandas as gpd
from shapely.geometry import LineString

from aperta.aimsun_gpkg_prep import clean_placeholder_names, collapse_reverse_pairs

_CRS = "EPSG:32638"


def _links(rows: list[dict]) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=_CRS)


def _line(coords: list[tuple[float, float]]) -> LineString:
    return LineString(coords)


class CollapseReversePairsTest(unittest.TestCase):
    def test_reverse_twin_dual_pair_collapses_to_one(self) -> None:
        fwd = _line([(0.0, 0.0), (100.0, 0.0)])
        rev = _line([(100.0, 0.0), (0.0, 0.0)])
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "St", "direction": "2", "geometry": fwd},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "St", "direction": "2", "geometry": rev},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(stats["pairs_collapsed"], 1)
        self.assertEqual(stats["input_rows"], 2)
        self.assertEqual(stats["output_rows"], 1)
        self.assertEqual(stats["dual_rows_in"], 2)
        self.assertEqual(stats["dual_rows_out"], 1)
        # Deterministic keep: from_node sorts first -> "A".
        self.assertEqual(deduped.iloc[0]["from_node"], "A")
        self.assertEqual(deduped.iloc[0]["direction"], "2")

    def test_reverse_twin_with_different_osmnx_keys_collapses(self) -> None:
        links = _links([
            {"link_id": "A_B_0", "from_node": "A", "to_node": "B", "direction": "2", "geometry": _line([(0.0, 0.0), (100.0, 0.0)])},
            {"link_id": "B_A_1", "from_node": "B", "to_node": "A", "direction": "2", "geometry": _line([(100.0, 0.0), (0.0, 0.0)])},
        ])
        deduped, stats = collapse_reverse_pairs(links)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(stats["pairs_collapsed"], 1)

    def test_reverse_twin_with_conflicting_pt_tags_is_kept(self) -> None:
        links = _links([
            {"link_id": "A_B_0", "from_node": "A", "to_node": "B", "direction": "2",
             "bus:lanes": "designated|no", "geometry": _line([(0.0, 0.0), (100.0, 0.0)])},
            {"link_id": "B_A_0", "from_node": "B", "to_node": "A", "direction": "2",
             "bus:lanes": "no|designated", "geometry": _line([(100.0, 0.0), (0.0, 0.0)])},
        ])
        deduped, stats = collapse_reverse_pairs(links, preserve_columns=("bus:lanes",))
        self.assertEqual(len(deduped), 2)
        self.assertEqual(stats["pairs_collapsed"], 0)
    def test_oneway_pair_is_not_collapsed(self) -> None:
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "One", "direction": "1",
                 "geometry": _line([(0.0, 0.0), (100.0, 0.0)])},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "One", "direction": "1",
                 "geometry": _line([(100.0, 0.0), (0.0, 0.0)])},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(stats["pairs_collapsed"], 0)

    def test_parallel_roads_same_nodes_different_geometry_kept(self) -> None:
        # Two dual links between the same nodes but geometrically distinct
        # (a bowed service road) must NOT be merged.
        straight = _line([(0.0, 0.0), (100.0, 0.0)])
        bowed = _line([(100.0, 0.0), (50.0, 40.0), (0.0, 0.0)])
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "Main", "direction": "2", "geometry": straight},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "Service", "direction": "2", "geometry": bowed},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links, geom_tol=0.5)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(stats["pairs_collapsed"], 0)

    def test_reverse_twin_with_mismatched_vertex_counts_collapses(self) -> None:
        # Same physical path, but one direction has an extra vertex.
        sparse = _line([(0.0, 0.0), (100.0, 0.0)])
        densified_reverse = _line([(100.0, 0.0), (50.0, 0.0), (0.0, 0.0)])
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "Main", "direction": "2", "geometry": sparse},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "Main", "direction": "2", "geometry": densified_reverse},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links, geom_tol=0.5)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(stats["pairs_collapsed"], 1)

    def test_swapped_nodes_with_non_reversed_geometry_are_kept(self) -> None:
        # A reverse twin must carry the geometry in reverse traversal order too.
        fwd = _line([(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)])
        not_reversed = _line([(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)])
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "Main", "direction": "2", "geometry": fwd},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "Main", "direction": "2", "geometry": not_reversed},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links, geom_tol=0.5)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(stats["pairs_collapsed"], 0)

    def test_columns_and_crs_preserved(self) -> None:
        links = _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "St", "road_type": "Primary", "lanes": 2,
                 "direction": "2", "geometry": _line([(0.0, 0.0), (10.0, 0.0)])},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "St", "road_type": "Primary", "lanes": 2,
                 "direction": "2", "geometry": _line([(10.0, 0.0), (0.0, 0.0)])},
            ]
        )
        deduped, _ = collapse_reverse_pairs(links)
        self.assertEqual(list(deduped.columns), list(links.columns))
        self.assertEqual(str(deduped.crs), _CRS)

    def test_mixed_set_only_true_twins_collapse(self) -> None:
        links = _links(
            [
                # true twin pair
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": "St", "direction": "2",
                 "geometry": _line([(0.0, 0.0), (100.0, 0.0)])},
                {"link_id": "B_A_0", "from_node": "B", "to_node": "A",
                 "name": "St", "direction": "2",
                 "geometry": _line([(100.0, 0.0), (0.0, 0.0)])},
                # a lone oneway link elsewhere
                {"link_id": "C_D_0", "from_node": "C", "to_node": "D",
                 "name": "Solo", "direction": "1",
                 "geometry": _line([(0.0, 50.0), (100.0, 50.0)])},
            ]
        )
        deduped, stats = collapse_reverse_pairs(links)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(stats["pairs_collapsed"], 1)
        self.assertIn("Solo", set(deduped["name"]))


class CleanPlaceholderNamesTest(unittest.TestCase):
    def _one(self, name_value) -> gpd.GeoDataFrame:
        return _links(
            [
                {"link_id": "A_B_0", "from_node": "A", "to_node": "B",
                 "name": name_value, "direction": "1",
                 "geometry": _line([(0.0, 0.0), (1.0, 0.0)])},
            ]
        )

    def test_placeholders_blanked(self) -> None:
        for placeholder in ["nan", "NaN", "None", "none", "", "   "]:
            cleaned = clean_placeholder_names(self._one(placeholder))
            self.assertEqual(cleaned.iloc[0]["name"], "", f"failed for {placeholder!r}")

    def test_real_name_untouched(self) -> None:
        cleaned = clean_placeholder_names(self._one("Ã˜Â·Ã˜Â±Ã™Å Ã™â€š Ã˜Â§Ã™â€žÃ™â€¦Ã™â€žÃ™Æ’ Ã™ÂÃ™â€¡Ã˜Â¯"))
        self.assertEqual(cleaned.iloc[0]["name"], "Ã˜Â·Ã˜Â±Ã™Å Ã™â€š Ã˜Â§Ã™â€žÃ™â€¦Ã™â€žÃ™Æ’ Ã™ÂÃ™â€¡Ã˜Â¯")

    def test_missing_column_is_noop(self) -> None:
        gdf = self._one("St").drop(columns=["name"])
        cleaned = clean_placeholder_names(gdf)
        self.assertNotIn("name", cleaned.columns)


if __name__ == "__main__":
    unittest.main()

