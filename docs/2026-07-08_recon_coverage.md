# Recon & Coverage — modelling-aperta (Riyadh OSM→Aimsun E2E) — 2026-07-08

Combined summary of two background recon passes:
- Code map → `docs/2026-07-08_recon_code.md`
- Data artefacts → `docs/2026-07-08_recon_data.md`

This project is `aperta` (standalone Python), not `aimsun-psp`, so there is no
`aimsun_psf` package. "PSF coverage" below is reframed as **reuse coverage
inside `src/aperta/`**.

---

## Central finding

The pipeline driver `C:\tmp\riyadh_city_tiled_prepare.py` builds the gpkg
**directly from the raw osmnx graph** (`ox.graph_to_gdfs`) and **bypasses**
`aperta`'s network helpers — it does not call `consolidate_intersections`,
`lanes_per_direction`, `osm_helpers.fetch_*`, and has its own shadow functions
(`parse_lanes`, `normalize_highway`, `parse_speed`, `normalize_direction`,
`ensure_linestring`). It imports only `default_json_mapping` + `validate_gpkg`
from `aperta.aimsun_gpkg_import`. **Consequence: most fixes land in the driver**,
with a smaller set in `src/aperta/aimsun_gpkg_import.py`.

The `.ang` files are Aimsun's **proprietary binary** (not SQLite; the `.sqlite`
sidecar is 0 bytes). Per-object geometry and the exact section ids in GKLayer
`99967` cannot be extracted without the Aimsun kernel. Object counts come from
the JSON run reports; road-type / name / attribute facts come from string
extraction of the decompressed blob.

---

## Reuse coverage (per issue)

| Issue | Reuse in `src/aperta/` | Functions / symbols | Coverage |
|-------|------------------------|---------------------|----------|
| I1 | `geo_processing` | `line_segment_bearing_at(line, dist_along)` (96–111), `_line_segments`, `angular_diff_deg`; `network_processing.lanes_per_direction(edge_data)` (361–390) | Partial — bearing primitives exist; **no perpendicular-offset function** |
| I2 | driver dedup + `aimsun_gpkg_import._validate_simple_gpkg` (492–566) | `direction_values.dual="2"` (mapping) | None — **no reverse-pair dedup** anywhere |
| I3 | `network_processing.OSM_HIGHWAY_RANKS` (82–107) | ordinal ranks only | None — **no OSM→Aimsun road-type map** |
| I4 | `aimsun_gpkg_import` | `LayerMapping.codec` (60/78), `write_xml_config` `<Codec>` (340–341) | Present but wrong default (`"System"`) |
| I5 | `aimsun_gpkg_import` | `LayerMapping.field_mappings`, `copy_gis_attributes` (56), `write_xml_config` `<Attribute>` (346–350) | Mechanism exists; **driver writes no node attrs** |
| I6 | `osm_helpers` | none | None — **no bridge/tunnel/layer handling** |

**GShapeImporter knobs available** (from `gshape_config_probe.json`) — the real
Aimsun-side levers: `ColumnRoadType`, `setSectionDirectionType`,
`setDefaultSectionLaneWidth`, `getAvoidSectionOverlap`, `DualDirValue=2`,
`SingleInversedDirValue=-1`, `shareLanesInDualDirection=1`, node F/T columns.

---

## Quantified evidence (data recon)

| ID | Evidence | Numbers |
|----|----------|---------|
| I2 | dir=2 rows all have a reverse twin | `direction`: **2→9066, 1→1695**; **4522** doubled undirected pairs; model = **19827 GKSections from 10761 links (~1.84×)**; 3941 nodes imported vs 4106 in gpkg |
| I3 | road_type passed through verbatim | 10 OSM classes (residential 9114 … motorway 34); model GKRoadType=12 (10 OSM strings + ~2 Aimsun defaults, e.g. `Freeway`) |
| I4 | gpkg Arabic valid UTF-8; codec wrong | 8916/10761 link names Arabic, valid UTF-8; all 4 XMLs `<Codec>System`; clean names 0× in .ang = mojibake |
| I5 | nodes carry only id+name (name=id) | 4106 nodes, no `highway`; `highway` token 0× in both models |
| I6 | no vertical structure | no bridge/tunnel/layer column anywhere; tokens 0× in both models |
| I1 | not string-observable | `unoverlapSections=1`/`avoid_section_overlap=true` set but insufficient; no source-geometry endpoint offset |

Note: importer XML uses `<LaneWidth>3</LaneWidth>` (not the mapping default 3.5).

---

## File classification

| File | Tag | Change (issue IDs) |
|------|-----|--------------------|
| `C:\tmp\riyadh_city_tiled_prepare.py` | **A** | I1 merge-node detection + perpendicular end-offset in `write_aimsun_gpkg` loop; I2 reverse-pair dedup before `to_file`; I3 apply OSM→Aimsun road_type map at `road_type` assignment (line 271); I5 add OSM node-tag columns to `nodes_out` (252–256); I6 read+write `bridge`/`tunnel`/`layer` in row loop; carry `codec` into mapping JSON for I4 |
| `src\aperta\aimsun_gpkg_import.py` | **A** | I4 `LayerMapping.codec` `"System"`→`"UTF-8"` (60, 78) + propagate via `_simple_mapping_to_dataclass` (569–607) + add `codec` to `default_json_mapping()`; I5 node `field_mappings` propagation; I2 optional reverse-pair warning in `_validate_simple_gpkg` |
| `src\aperta\geo_processing.py` | **A** | I1 add perpendicular end-vertex offset helper reusing `line_segment_bearing_at` |
| `src\aperta\osm_helpers.py` | **A** (optional) | I6 retain `bridge`/`tunnel`/`layer` in fetch helpers — only if library-level reuse is wanted; driver-only fix otherwise |
| `src\aperta\network_processing.py` | **C** | Reuse `lanes_per_direction`, `OSM_HIGHWAY_RANKS`; no change |
| `src\aperta\network_snap.py` | **C** | Reference only |

---

## New files needed

| Proposed file | Type | Priority | Issue |
|---------------|------|----------|-------|
| `src\aperta\data\osm_to_aimsun_road_types.json` (+ loader in a small module, e.g. `src\aperta\aimsun_road_types.py`) | OSM→Aimsun road-type map + loader | 1 (foundational) | I3 |
| Perpendicular-offset helper (extend `geo_processing.py`) | Geometry function | 1 | I1 |
| New unit tests per fix (see below) | Tests | 2 | all |

No new file strictly needed for I2/I4/I5/I6 — those are edits to the driver +
`aimsun_gpkg_import`.

---

## Test coverage

Framework: **stdlib `unittest`**; inline GeoDataFrame/networkx fixtures;
`tempfile` gpkg round-trips; osmnx stubbed via `mock.patch.dict(sys.modules)`.

Gaps needing new tests: `write_xml_config`/`codec` (I4), node `field_mappings`
(I5), `line_segment_bearing_at` + new offset helper (I1), reverse-pair dedup
(I2), road-type map lookup (I3), bridge/tunnel/layer retention (I6). Driver has
no tests today (lives outside the repo at `C:\tmp\...`).

---

## Open questions

| Q# | Question | Blocking? |
|----|----------|-----------|
| Q01 | **T3 map values** grounded on the 12 GKRoadType present in `riyadh_small_imported.ang` — those are 10 OSM-named strings + ~2 Aimsun defaults (only `Freeway` enumerable from binary). Should the target be Aimsun's semantic hierarchy (Freeway/Arterial/Collector/Local…) requiring the actual Aimsun default road-type names, or keep OSM-named types but assign correct attributes? Needs an Aimsun-side road-type enumeration. | Partially — blocks final map *values*, not structure |
| Q02 | **Driver vs library ownership** — fix I1/I6 in the driver only, or also add reusable helpers in `geo_processing`/`osm_helpers`? | No — plan will recommend |
| Q03 | **T1 offset magnitude & side** — Σ(neighbour lane counts × lane_width) or half; which side/sign relative to end bearing; lane_width 3 (XML) vs 3.5 (mapping)? | No — plan will propose, confirm at approval |
| Q04 | **T4 effective path** — codec reaches Aimsun only via `write_xml_config` `<Codec>` (driver doesn't call it). Confirm the Aimsun-side `run_import` is where UTF-8 takes effect. | No |
| Q05 | **T6 representation** — is OSM `layer` mapped to an Aimsun section level/z, a user attribute, or both? Aimsun-side capability TBD. | Partially — blocks final I6 import mechanism |

---

## Kernel-verified ground truth (aconsole export, Aimsun 26.0.1)

A self-contained aconsole exporter (`C:\tmp\riyadh_aimsun_e2e\export_ang_geometry.py`)
opened `riyadh_small_imported.ang` and extracted geometry + attributes. This
**corrects and hardens** the earlier string-based data recon:

- **I3 confirmed at the kernel level.** The model has **12 GKRoadType**, and they
  are **Aimsun's default named types with functional classes**, NOT raw OSM
  strings: Cycleway(fc5), Motorway(fc1), Pedestrian Area(fc5), Primary(fc3),
  Rail(fc1), Residential(fc5), Secondary(fc3), Subway(fc3), Tertiary(fc3),
  Tram(fc3), Trunk(fc2), Unclassified(fc4).
  **Every one of the 19,827 sections is assigned to `Primary` (fc3).** The
  importer ignored the gpkg `road_type` column entirely and dropped all links
  onto a single default. → T3 = map OSM `highway` → one of these 12 Aimsun
  **road-type names** AND make the importer honour it (`ColumnRoadType`).
- **I2 confirmed at the kernel level.** Export counted **19,827 GKSection** and
  **3,941 GKNode** (matches `aimsun_import_report.json`) — ~1.84× the 10,761
  links, the doubling of dual carriageways.
- **T1 input measured.** `lane_width` is **None on all 19,827 sections** (the
  importer applied its global `LaneWidth=3`, not per-section widths).
  `num_lanes` distribution: 1→18675, 2→587, 3→394, 4→128, 5→42, 6→1. So the
  offset math must supply/represent lane width explicitly.
- Artefacts written: `baseline_all.gpkg` (layers sections/nodes),
  `baseline_all.roadtypes.json`, `baseline_all.summary.json`.

**Reusable tooling produced** (both in `C:\tmp\riyadh_aimsun_e2e\`):
`export_ang_geometry.py` (aconsole, stdlib-only GeoJSON + road-type/lane export,
GKLayer-id filter) and `convert_geojson_to_gpkg.py` (Codex Python, GeoJSON→gpkg).
Aimsun 26 bundled Python has no geopandas/shapely, hence the two-stage design.

### Manual-edit layer 99967 — MEASURED T1/T2 target (GUI export)

The manual-edit `.ang` fails headless open (`code 3`, LandUse plugin can't
reconstruct a content type without the GUI). Exported instead from the Aimsun 26
**GUI Script Manager** via `export_layer99967_gui.py` (reads the already-open
model, no re-open). Layer 99967 = **17 sections, 7 nodes**. Analysis vs baseline
(`analyse_99967.py`) gives concrete offset numbers:

- **T1 — endpoints were MOVED, not redrawn.** All 17 edited section ids also
  exist in the baseline (0 newly drawn). Endpoint displacement baseline→manual
  is **~3–11.5 m** (e.g. id 611 start +5.0 m/end +6.0 m; id 612 +8.8/+11.5;
  id 1357 +4.8/+5.6). Sections whose endpoints were already fine moved 0 m.
- **T1 — offset scales with junction size / lane count.** At a shared merge
  node the section endpoints are held **3–17 m apart** instead of collapsing to
  one point; the spread tracks lane count — node 24226 (feeds a 5-lane section)
  has a 9 m endpoint gap and a **33×29 m** node polygon, while a 1-lane junction
  (node 20677) has ~3 m gap. Node polygons across the layer span **7–33 m**
  (Aimsun "made node space" ∝ merging section widths).
- **T2 — confirmed dedup target.** Among the 17 edited sections, **every
  undirected node-pair has exactly ONE section** (0 reverse pairs). The manual
  fix collapsed bidirectional carriageways to single links.
- **T3/lane width NOT the manual focus.** Edited sections are still `Primary`
  (fc3) with `lane_width=None` — the manual pass fixed geometry/topology, not
  road classes; T3 + lane width stay pipeline-side fixes.

Artefacts: `manual_layer99967.gpkg` (17 sections, 7 nodes),
`manual_layer99967.{sections,nodes}.geojson`, `.roadtypes.json`, `.summary.json`.
Design implication for T1: target endpoint offset ≈ **half the merging
neighbour's carriageway width** (lanes × ~3.5 m), applied perpendicular to the
end bearing, only at nodes where ≥2 links meet — matching the 3–11 m observed
range for 1–5-lane sections.

## Summary counts

| Category | Count |
|----------|-------|
| ADJUST (existing files) | 4 (driver, aimsun_gpkg_import, geo_processing, osm_helpers*) |
| COPY (reuse, no change) | 2 (network_processing, network_snap) |
| NEW (config + helper + tests) | road-type map + offset helper + test modules |
| Issues mapped | 6/6 |
| Reuse gaps | I1, I2, I3, I6 (mechanism-level) |
