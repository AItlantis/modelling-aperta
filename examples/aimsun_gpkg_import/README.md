# Aimsun GeoPackage import spike

Minimal v1 spike for testing an Aimsun GeoPackage import mapping without
requiring Aimsun for the data-generation path.

The sample writes a tiny network:

- 2 point nodes in the `nodes` layer.
- 1 line link in the `links` layer.
- A JSON mapping that keeps `aimsun.importer_type` as `null` until the target
  Aimsun environment confirms the correct value.

## Run outside Aimsun

From the repository root:

```powershell
python examples\aimsun_gpkg_import\run_aimsun_gpkg_import.py --create --validate
```

This creates `examples/aimsun_gpkg_import/output/tiny_2node_1link.gpkg` and
validates the node/link schema and references.

Use a different output path without editing the sample mapping:

```powershell
python examples\aimsun_gpkg_import\run_aimsun_gpkg_import.py --create --validate --gpkg C:\tmp\tiny_2node_1link.gpkg
```

## Run the lazy Aimsun adapter

Configure an adapter callable either in `mapping.sample.json`:

```json
"adapter": {
  "callable": "my_aimsun_adapter:import_gpkg"
}
```

or on the command line:

```powershell
python examples\aimsun_gpkg_import\run_aimsun_gpkg_import.py --validate --run-aimsun --adapter my_aimsun_adapter:import_gpkg --model C:\path\to\model.ang
```

The adapter is imported only for `--run-aimsun`. It receives keyword arguments:
`mapping`, `gpkg_path`, `model_path`, `importer_type`, and `inside_aimsun`.
If the adapter has a narrower signature, the runner passes only matching
keyword arguments.

## Compare two Aimsun layer exports

For Riyadh-style geometry QA, first export each numeric `GKLayer` with Aimsun
Console:

```powershell
& "F:\Program Files\Aimsun\Aimsun Next 26.0.1\aconsole.exe" -v -log `
  -script examples\aimsun_gpkg_import\export_aimsun_layer_geometry.py `
  C:\path\model.ang 1306193 C:\tmp\model_layer1306193
```

Then compare the section GeoJSON files:

```powershell
python examples\aimsun_gpkg_import\compare_aimsun_layer_geometry.py `
  --reference-sections C:\tmp\reference_layer.sections.geojson `
  --candidate-sections C:\tmp\candidate_layer.sections.geojson `
  --out-json C:\tmp\geometry_report.json `
  --out-md C:\tmp\geometry_report.md
```

The comparison reports bidirectional nearest-geometry distances, endpoint
near-overlaps, short-line counts, and total-length deltas.
