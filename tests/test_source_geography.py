import json
import tempfile
import unittest
from pathlib import Path

from aperta.source_geography import merge_activity_facts, normalize_source_geography, write_source_geography_artifacts


def _collection():
    return {
        "type": "FeatureCollection",
        "source_version": "fixture-v1",
        "features": [
            {
                "type": "Feature",
                "properties": {"code": "28110", "population": 12, "name": "Chartres"},
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
            },
            {
                "type": "Feature",
                "properties": {"code": "D-7", "population": 4},
                "geometry": {"type": "MultiPolygon", "coordinates": [[[[2, 2], [3, 2], [3, 3], [2, 2]]]]},
            },
        ],
    }


class SourceGeographyTest(unittest.TestCase):
    def test_normalizes_mixed_polygon_sources_without_provider_assumptions(self):
        artifacts = normalize_source_geography(
            _collection(), provider="HCP", geography_type="douar", id_field="code",
            vintage=2024, crs="EPSG:4326", activity_fields=("population",),
            metadata_fields=("source_version",),
        )
        self.assertEqual(artifacts["source_snapshot_manifest"]["feature_count"], 2)
        self.assertEqual(artifacts["source_snapshot_manifest"]["source"]["vintage"], "2024")
        self.assertEqual(artifacts["activity_facts"][0]["population"], 12)
        self.assertEqual(artifacts["source_geography"]["features"][1]["geometry"]["type"], "MultiPolygon")
        self.assertEqual(artifacts["geography_crosswalk"]["rows"][0]["source_geography_id"], "HCP:douar:28110")
        self.assertEqual(artifacts["geography_crosswalk"]["rows"][0]["model_zone_id"], "28110")

    def test_activity_table_is_joined_and_conserved(self):
        artifacts = normalize_source_geography(
            _collection(), provider="HCP", geography_type="douar", id_field="code",
            vintage=2024, crs="EPSG:4326",
        )
        merged = merge_activity_facts(
            artifacts,
            [{"source_id": "28110", "population": 10}, {"source_id": "28110", "population": 2}, {"source_id": "D-7", "population": 0}],
            indicator_fields=("population",),
        )
        self.assertEqual([row["population"] for row in merged["activity_facts"]], [12.0, 0.0])

    def test_rejects_missing_or_duplicate_stable_ids(self):
        source = _collection()
        source["features"][1]["properties"]["code"] = "28110"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            normalize_source_geography(source, provider="INSEE", geography_type="IRIS", id_field="code")

        source = _collection()
        del source["features"][0]["properties"]["code"]
        with self.assertRaisesRegex(ValueError, "stable source ID"):
            normalize_source_geography(source, provider="INSEE", geography_type="IRIS", id_field="code")

    def test_writes_compatible_artifact_filenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            artifacts = normalize_source_geography(_collection(), provider="INSEE", geography_type="IRIS", id_field="code")
            paths = write_source_geography_artifacts(artifacts, tmp)
            self.assertEqual(set(paths), {"source_snapshot_manifest", "activity_facts", "source_geography", "geography_crosswalk"})
            self.assertTrue(Path(tmp, "source_geography.geojson").exists())
            self.assertEqual(json.loads(Path(tmp, "source_geography.geojson").read_text())["type"], "FeatureCollection")


if __name__ == "__main__":
    unittest.main()
