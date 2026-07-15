"""Tests for `aperta.aimsun_gpkg_import`.

Run with:
    python -m unittest tests.test_aimsun_gpkg_import
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Point

from aperta.aimsun_gpkg_import import (
    build_import_config,
    default_json_mapping,
    load_json_mapping,
    run_import,
    validate_gpkg,
)


def _field(mapping: dict, group: str, name: str) -> str:
    return mapping["fields"][group][name]


def _report_errors(report) -> list[str]:
    if isinstance(report, dict):
        return list(report.get("errors", []))
    return list(getattr(report, "errors"))


def _report_is_valid(report) -> bool:
    if isinstance(report, dict):
        return bool(report.get("is_valid", report.get("valid")))
    return bool(getattr(report, "is_valid", getattr(report, "valid", False)))


def _write_gpkg(
    path: Path,
    *,
    mapping: dict | None = None,
    nodes: gpd.GeoDataFrame | None = None,
    links: gpd.GeoDataFrame | None = None,
) -> None:
    mapping = mapping or default_json_mapping()
    node_id = _field(mapping, "nodes", "id")
    link_id = _field(mapping, "links", "id")
    from_node = _field(mapping, "links", "from_node")
    to_node = _field(mapping, "links", "to_node")
    direction = _field(mapping, "links", "direction")
    dual_direction = mapping["direction_values"]["dual"]

    if nodes is None:
        nodes = gpd.GeoDataFrame(
            {node_id: ["n1", "n2"]},
            geometry=[Point(0.0, 0.0), Point(10.0, 0.0)],
            crs="EPSG:3857",
        )
    if links is None:
        links = gpd.GeoDataFrame(
            {
                link_id: ["l1"],
                from_node: ["n1"],
                to_node: ["n2"],
                direction: [dual_direction],
            },
            geometry=[LineString([(0.0, 0.0), (10.0, 0.0)])],
            crs="EPSG:3857",
        )

    nodes.to_file(path, layer=mapping["layers"]["nodes"], driver="GPKG")
    links.to_file(path, layer=mapping["layers"]["links"], driver="GPKG")


class MappingDefaultsTestCase(unittest.TestCase):
    """JSON mapping defaults and user override handling."""

    def test_default_json_mapping_has_required_layers_and_fields(self):
        mapping = default_json_mapping()

        self.assertEqual(mapping["layers"]["nodes"], "nodes")
        self.assertEqual(mapping["layers"]["links"], "links")
        self.assertIn("id", mapping["fields"]["nodes"])
        self.assertIn("id", mapping["fields"]["links"])
        self.assertIn("from_node", mapping["fields"]["links"])
        self.assertIn("to_node", mapping["fields"]["links"])
        self.assertIn("direction", mapping["fields"]["links"])

    def test_load_json_mapping_merges_overrides_with_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mapping.json"
            path.write_text(
                json.dumps(
                    {
                        "layers": {"links": "road_links"},
                        "fields": {"links": {"direction": "oneway_code"}},
                    }
                ),
                encoding="utf-8",
            )

            mapping = load_json_mapping(path)

        self.assertEqual(mapping["layers"]["nodes"], "nodes")
        self.assertEqual(mapping["layers"]["links"], "road_links")
        self.assertEqual(mapping["fields"]["links"]["from_node"], "from_node")
        self.assertEqual(mapping["fields"]["links"]["direction"], "oneway_code")

    def test_default_json_mapping_returns_independent_copies(self):
        first = default_json_mapping()
        first["layers"]["nodes"] = "mutated"

        self.assertEqual(default_json_mapping()["layers"]["nodes"], "nodes")


class GpkgValidationTestCase(unittest.TestCase):
    """Synthetic GeoPackage validation without Aimsun or network access."""

    def test_minimal_synthetic_gpkg_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "network.gpkg"
            _write_gpkg(path)

            report = validate_gpkg(path)

        self.assertTrue(_report_is_valid(report), _report_errors(report))
        self.assertEqual(_report_errors(report), [])

    def test_validation_fails_for_bad_topology(self):
        mapping = default_json_mapping()
        to_node = _field(mapping, "links", "to_node")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "network.gpkg"
            links = gpd.GeoDataFrame(
                {
                    _field(mapping, "links", "id"): ["l1"],
                    _field(mapping, "links", "from_node"): ["n1"],
                    to_node: ["missing-node"],
                    _field(mapping, "links", "direction"): [mapping["direction_values"]["dual"]],
                },
                geometry=[LineString([(0.0, 0.0), (10.0, 0.0)])],
                crs="EPSG:3857",
            )
            _write_gpkg(path, mapping=mapping, links=links)

            report = validate_gpkg(path, mapping=mapping)

        self.assertFalse(_report_is_valid(report))
        self.assertRegex("\n".join(_report_errors(report)), "topology|missing-node")

    def test_validation_fails_for_bad_direction(self):
        mapping = default_json_mapping()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "network.gpkg"
            links = gpd.GeoDataFrame(
                {
                    _field(mapping, "links", "id"): ["l1"],
                    _field(mapping, "links", "from_node"): ["n1"],
                    _field(mapping, "links", "to_node"): ["n2"],
                    _field(mapping, "links", "direction"): ["sideways"],
                },
                geometry=[LineString([(0.0, 0.0), (10.0, 0.0)])],
                crs="EPSG:3857",
            )
            _write_gpkg(path, mapping=mapping, links=links)

            report = validate_gpkg(path, mapping=mapping)

        self.assertFalse(_report_is_valid(report))
        self.assertRegex("\n".join(_report_errors(report)), "direction|sideways")

    def test_validation_fails_for_bad_geometry_type(self):
        mapping = default_json_mapping()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "network.gpkg"
            links = gpd.GeoDataFrame(
                {
                    _field(mapping, "links", "id"): ["l1"],
                    _field(mapping, "links", "from_node"): ["n1"],
                    _field(mapping, "links", "to_node"): ["n2"],
                    _field(mapping, "links", "direction"): [mapping["direction_values"]["dual"]],
                },
                geometry=[Point(5.0, 0.0)],
                crs="EPSG:3857",
            )
            _write_gpkg(path, mapping=mapping, links=links)

            report = validate_gpkg(path, mapping=mapping)

        self.assertFalse(_report_is_valid(report))
        self.assertRegex("\n".join(_report_errors(report)), "geometry|LineString")

    def test_validation_fails_for_blank_and_duplicate_ids(self):
        mapping = default_json_mapping()
        node_id = _field(mapping, "nodes", "id")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "network.gpkg"
            nodes = gpd.GeoDataFrame(
                {node_id: ["n1", "n1", ""]},
                geometry=[Point(0.0, 0.0), Point(10.0, 0.0), Point(20.0, 0.0)],
                crs="EPSG:3857",
            )
            _write_gpkg(path, mapping=mapping, nodes=nodes)

            report = validate_gpkg(path, mapping=mapping)

        self.assertFalse(_report_is_valid(report))
        self.assertRegex("\n".join(_report_errors(report)), "duplicate|blank|empty|id")


class FakeImportConfig:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeImporter:
    def __init__(self):
        self.configs: list[FakeImportConfig] = []
        self.runs: list[tuple[object, FakeImportConfig]] = []

    def create_config(self, **kwargs):
        config = FakeImportConfig(**kwargs)
        self.configs.append(config)
        return config

    def run(self, model, config):
        self.runs.append((model, config))
        return {"created_nodes": 2, "created_links": 1}


class FakeModel:
    def __init__(self):
        self.saved = False

    def save(self):
        self.saved = True


class AimsunCallWiringTestCase(unittest.TestCase):
    """Config-builder and runner wiring using fake Aimsun collaborators."""

    def test_build_import_config_passes_gpkg_mapping_and_options_to_importer(self):
        mapping = default_json_mapping()
        importer = FakeImporter()

        with tempfile.TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "network.gpkg"
            _write_gpkg(gpkg_path, mapping=mapping)

            config = build_import_config(
                gpkg_path,
                mapping=mapping,
                importer=importer,
                target_crs="EPSG:3857",
                overwrite=True,
            )

        self.assertIs(config, importer.configs[0])
        self.assertEqual(config.kwargs["gpkg_path"], gpkg_path)
        self.assertEqual(config.kwargs["mapping"], mapping)
        self.assertEqual(config.kwargs["target_crs"], "EPSG:3857")
        self.assertTrue(config.kwargs["overwrite"])

    def test_run_import_validates_builds_config_and_calls_importer(self):
        mapping = default_json_mapping()
        importer = FakeImporter()
        model = FakeModel()

        with tempfile.TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "network.gpkg"
            _write_gpkg(gpkg_path, mapping=mapping)

            result = run_import(
                model,
                gpkg_path,
                mapping=mapping,
                importer=importer,
                save_model=True,
            )

        self.assertEqual(result, {"created_nodes": 2, "created_links": 1})
        self.assertEqual(len(importer.configs), 1)
        self.assertEqual(importer.runs, [(model, importer.configs[0])])
        self.assertTrue(model.saved)

    def test_run_import_does_not_call_importer_when_validation_fails(self):
        mapping = default_json_mapping()
        importer = FakeImporter()
        model = FakeModel()

        with tempfile.TemporaryDirectory() as tmp:
            gpkg_path = Path(tmp) / "network.gpkg"
            links = gpd.GeoDataFrame(
                {
                    _field(mapping, "links", "id"): ["l1"],
                    _field(mapping, "links", "from_node"): ["n1"],
                    _field(mapping, "links", "to_node"): ["missing-node"],
                    _field(mapping, "links", "direction"): ["both"],
                },
                geometry=[LineString([(0.0, 0.0), (10.0, 0.0)])],
                crs="EPSG:3857",
            )
            _write_gpkg(gpkg_path, mapping=mapping, links=links)

            with self.assertRaisesRegex(ValueError, "validation|topology|missing-node"):
                run_import(model, gpkg_path, mapping=mapping, importer=importer)

        self.assertEqual(importer.configs, [])
        self.assertEqual(importer.runs, [])
        self.assertFalse(model.saved)


if __name__ == "__main__":
    unittest.main()
