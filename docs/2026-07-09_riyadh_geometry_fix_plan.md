# Riyadh geometry comparison and improvement plan

This plan targets the next geometry pass by comparing:

- Reference/final Aimsun geometry:
  `C:\tmp\riyadh_city_e2e\extract_hq_riyadh.ang`, geobjects in GKLayer `883128`.
- Candidate/last import:
  `C:\tmp\riyadh_city_e2e\riyadh_city_final.ang`, geobjects in GKLayer `1306193`.

The existing `C:\tmp\riyadh_city_e2e` sidecars are useful for aggregate sanity
checks, but they do not contain either of those numeric layer exports. A true
comparison must first export both layers through the Aimsun API.

## Recon summary

- The reusable Testudo exporters can extract catalog-wide sections, lanes, nodes,
  turns, and section objects, but they do not accept numeric `GKLayer` ids.
- The only existing layer walk is a building-layer path that matches by layer
  name and only keeps polygons.
- Existing reports prove the candidate import scale:
  `382,265` sections, `136,009` nodes, `780,159` turnings after consolidation.
- Existing reports do not prove geometry fidelity to `extract_hq_riyadh.ang`.
  The current consolidation result is still based on aggregate proxies such as
  node-count reduction and short-section counts.

## First layer comparison result

After reselecting the approximate `improved` geobjects in
`extract_hq_riyadh.ang`, layer export succeeded:

- Reference layer `883128` (`improved`): `129` sections, `74` nodes,
  `131` other geobjects.
- Candidate layer `1306193` (`to be improved`): `105` sections, `40` nodes,
  `108` other geobjects.

The section comparison was written to:

- `C:\tmp\riyadh_city_e2e\layer883128_vs_1306193.geometry_report.json`
- `C:\tmp\riyadh_city_e2e\layer883128_vs_1306193.geometry_report.md`

Key section-level findings:

- Candidate total length is `25,199 m`, `95.8%` of the `26,305 m` reference.
- Candidate has more stubs: `2` sections under `5 m` and `10` under `20 m`,
  versus `0` and `3` in the reference.
- Candidate has more exact/near endpoint overlaps: `16` endpoints under
  `0.5 m`, versus `4` in the reference.
- Geometry fit is poor in the tails:
  candidate-to-reference p95 distance is `125.6 m`, and
  reference-to-candidate p95 distance is `217.8 m`.
- Missing-reference coverage is the bigger problem:
  `50` reference sections are more than `10 m` from any candidate section,
  while `29` candidate sections are more than `10 m` from the reference.

This means the next fix should not simply increase/decrease the global
consolidation tolerance. The import is missing or simplifying branches within
the perimeter, and it still creates more endpoint overlaps/stubs than the
reference.

## Improved-layer topology and turn alignment

The `improved` layer is not just a section selection. It contains:

- `129` sections.
- `74` selected nodes.
- `131` turnings, all exported as `LineString` geometry.

The selected node set is partial: the `129` sections reference `118` unique
origin/destination nodes, but only `74` of those nodes were selected into the
layer. This means layer node counts are not a complete local topology count.
They are still useful for endpoint geometry checks where the referenced node
polygon is selected.

Alignment measurements:

- For selected section endpoints whose node polygon is also selected, endpoint
  distance to the node polygon is effectively `0 m`; no measured endpoint is
  more than `0.5 m` from its declared node polygon.
- `improved` has only `2` endpoint near-duplicate pairs under `0.5 m`, both on
  major-road classes.
- Turnings encode origin/destination section names in their external id. After
  resolving duplicate section names geometrically, the `improved` turn-to-section
  alignment is tight:
  - start-to-origin-section downstream endpoint median: ~`0 m`;
  - end-to-destination-section upstream endpoint median: ~`0 m`;
  - p95 offset at both ends: `4.5 m`;
  - max offset: `7.5 m`.
- The current `to be improved` import has much poorer turn alignment:
  - start offset median: `8.4 m`, p95: `81.9 m`, max: `109.7 m`;
  - end offset median: `6.3 m`, p95: `69.0 m`, max: `111.7 m`;
  - `63`/`108` turns start more than `2 m` from the origin section endpoint and
    `62`/`108` end more than `2 m` from the destination endpoint.

This points to a concrete import rule: first make section endpoint-node
alignment correct, then derive turns from those aligned endpoints. The reference
does not require every turn to start exactly at the endpoint; standard offsets
of `3.0`, `4.5`, `6.0`, and `7.5 m` appear and are acceptable. Offsets above
`10 m` should be treated as bad alignment.

## Extraction method

Use the repo-local layer exporter:

```powershell
& "F:\Program Files\Aimsun\Aimsun Next 26.0.1\aconsole.exe" -v -log `
  -script "C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\examples\aimsun_gpkg_import\export_aimsun_layer_geometry.py" `
  "C:\tmp\riyadh_city_e2e\extract_hq_riyadh.ang" 883128 `
  "C:\tmp\riyadh_city_e2e\extract_hq_riyadh_layer883128"

& "F:\Program Files\Aimsun\Aimsun Next 26.0.1\aconsole.exe" -v -log `
  -script "C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\examples\aimsun_gpkg_import\export_aimsun_layer_geometry.py" `
  "C:\tmp\riyadh_city_e2e\riyadh_city_final.ang" 1306193 `
  "C:\tmp\riyadh_city_e2e\riyadh_city_final_layer1306193"
```

Then compare:

```powershell
python "C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\examples\aimsun_gpkg_import\compare_aimsun_layer_geometry.py" `
  --reference-sections "C:\tmp\riyadh_city_e2e\extract_hq_riyadh_layer883128.sections.geojson" `
  --candidate-sections "C:\tmp\riyadh_city_e2e\riyadh_city_final_layer1306193.sections.geojson" `
  --out-json "C:\tmp\riyadh_city_e2e\layer883128_vs_1306193.geometry_report.json" `
  --out-md "C:\tmp\riyadh_city_e2e\layer883128_vs_1306193.geometry_report.md"
```

The reference model currently has a `.lck` file in the same folder. If Aimsun
has it open, close it or export from the already-open GUI context before running
the console command.

## Metrics to drive fixes

The first-pass report must include:

- Counts: line count, total length, z-coordinate presence, node/geobject counts
  from the export summaries.
- Bidirectional fit:
  candidate-to-reference nearest geometry distance and reference-to-candidate
  nearest geometry distance. Both directions matter; one catches imported
  geometry far from the reference, the other catches missing reference branches.
- Endpoint health:
  nearest endpoint distances and counts below `0.5`, `1`, `2`, `5`, and `10` m.
- Stub health:
  line counts below `5`, `10`, and `20` m.
- Attribute drift in the next iteration:
  road type, lane count, speed/capacity, Arabic name coverage, bridge/tunnel,
  and level coverage.

## Geometry definition rules

1. Treat `extract_hq_riyadh.ang` layer `883128` as the geometry target for the
   layer perimeter, not as a count-only benchmark.
2. Compare centerline geometry before lane geometry. Lane geometry is useful for
   visual QA, but source cleaning should first make section centerlines and
   junction endpoints match the target.
3. Keep bidirectional distance thresholds explicit:
   - `<= 1 m`: acceptable alignment for same centerline geometry.
   - `1-5 m`: review; often Aimsun node-space or lane-spread differences.
   - `> 5 m`: candidate mismatch or missing geometry.
   - `> 10 m`: likely wrong topology, missing branch, or over-consolidation.
4. Do not use stub count as proof that overlap is fixed. Stub count is a smoke
   metric only; endpoint nearest-neighbour and sampled junction review are the
   proof metrics.
5. Keep z/level semantics separate:
   `bridge`, `tunnel`, and `level` user attributes are not true vertical
   separation unless the Aimsun section geometry contains meaningful z values.

## Cleaning rules to evaluate

1. Replace the single global `10 m` consolidation assumption with a tolerance
   sweep on the layer perimeter: `5`, `7.5`, `10`, `12.5`, and `15 m`.
2. Reject a tolerance if reference-to-candidate distance worsens while candidate
   endpoint overlaps improve. That is an over-merge signature.
3. Preserve `name` during consolidation with `drop_edge_attrs=[]`, then resolve
   list-valued merged names by road-class priority and length contribution
   rather than arbitrary first value.
4. Tighten reverse-pair dedup only after the layer comparison proves duplicates.
   A high section count alone is not enough because Aimsun legitimately splits
   dual links.
5. Keep `service`, `living_street`, and minor classes visible in the audit even
   if they still map to `Unclassified`; the reference comparison should decide
   whether those classes need separate Aimsun road types.

## Import rules to keep

- Import with UTF-8 codec.
- Register road-type names before import and keep `setCreateNewType(False)`.
- Keep `setAvoidSectionOverlap(True)` and `setMakeNodeSpace(True)` while source
  geometry is centerline based.
- Add a post-import simplification pass for low-importance road classes:
  create or reuse a `GKGeometryConfiguration` for `Residential` and
  `Unclassified`, then assign all sections with those road types to `ExistOnly`
  in that geometry configuration. The goal is to keep these roads present for
  topology/context while simplifying their geometric treatment. Before coding,
  probe the Aimsun 26 API for the exact `GKGeometryConfiguration` creation,
  section assignment, and `ExistOnly` setter methods.
- Continue carrying `bridge`, `tunnel`, `level`, and node `highway` as user
  attributes, but document them as passive unless a later pass sets real
  z-geometry or Aimsun grade-separation semantics.

## Implementation backlog

1. Export layers `883128` and `1306193`.
2. Run `compare_aimsun_layer_geometry.py` and inspect the Markdown report.
3. Add an attribute-drift report once the layer exports are available.
4. Run a consolidation tolerance sweep and select the smallest tolerance that
   minimizes endpoint overlap without increasing reference-to-candidate gaps.
5. Probe `GKGeometryConfiguration` in Aimsun 26, then add a post-import pass
   that puts `Residential` and `Unclassified` sections into `ExistOnly`.
6. Encode the chosen name-resolution and tolerance rules in `src/aperta`, then
   add unit tests for the pure rules.
