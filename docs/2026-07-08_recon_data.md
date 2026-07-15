# Recon — DATA artefacts (Riyadh OSM→Aimsun 26 E2E) — 2026-07-08

Factual inspection of `C:\tmp\riyadh_aimsun_e2e`. Read-only. Runtime:
Codex primary-runtime Python (geopandas 0.x / fiona 1.10.1 / sqlite3).
Scripts in scratchpad; nothing under `C:\tmp` was modified.

## 0. Artefact inventory
| File | Kind | Notes |
|------|------|-------|
| `riyadh_small_import_ready.gpkg` | GeoPackage | layers `nodes`,`links` (import-ready) |
| `riyadh_small_links_only.gpkg` | GeoPackage | layer `links` only |
| `riyadh_small_nodes_only.gpkg` | GeoPackage | layer `nodes` only |
| `riyadh_small_links_first.gpkg` | GeoPackage | layers `links`,`nodes` — this is the file the importer actually read |
| `riyadh_small_mapping.json` | JSON | field mapping |
| `*.shp_aimsun.xml` (4) | XML | importer configs |
| `riyadh_small_imported.ang` | Aimsun binary | BASELINE model (11.9 MB) |
| `riyadh_small_imported_manual edits.ang` | Aimsun binary | MANUAL-EDIT reference (adds GKLayer id 99967) |
| `riyadh_small_imported.sqlite` | — | **0 bytes / empty** (not usable) |
| `aimsun_import_report.json`, `aimsun_import_save_report.json`, `summary.json`, `gshape_config_probe.json`, `model_create_probe.json` | JSON | run reports |
| `aimsun_import_variants_report.json` | JSON | 85 MB (not opened in full) |

**IMPORTANT format note:** the `.ang` files are **NOT SQLite** (magic `f5 3d a5 1d`,
Aimsun's proprietary container). `sqlite3` cannot open them. They contain one large
zlib stream (`78 9c` at offset 415) that decompresses to ~55 MB. Inside, object
class names / user-attribute names / OSM road-type strings / GKLayer XML are stored
as **UTF-16LE**; bulk object payloads (geometry, per-object ids like 99967) are binary
and NOT decodable without the Aimsun kernel. All model findings below come from string
extraction of that decompressed blob, so object-instance counts of GKSection/GKNode are
only reliable from the JSON run reports, not from string counts.

## 1. GeoPackage schemas (all CRS = EPSG:32638, projected metres)
- **nodes** (4106 rows, Point): columns `node_id`(str), `name`(str). NOTHING ELSE.
- **links** (10761 rows, LineString): `link_id`(str), `from_node`(str), `to_node`(str),
  `name`(str), `road_type`(str), `lanes`(int64), `speed_kmh`(float64), `capacity`(int64),
  `direction`(str).
- `links_only`/`nodes_only`/`links_first` carry the identical schema (10761 / 4106 rows).
- Columns that are ABSENT everywhere: `highway`, `bridge`, `tunnel`, `layer`/`level`, `oneway`.
  Node layer has **no** attribute beyond id+name.

## 2. I2 — direction=2 duplicate links (QUANTIFIED)
Links `direction` values: **`2` → 9066 rows, `1` → 1695 rows** (matches `summary.json`
`direction_counts`). `direction` is stored as a **string** ("1"/"2"); mapping declares
single=1, single_inverse=-1, dual=2.
- Every one of the **9066 direction=2 rows has its reverse `(to,from)` present as another row**
  (twins = 9066 / 9066).
- These collapse to **4522 distinct undirected node-pairs, each stored twice** with
  direction=2 (i.e. both carriageways drawn as two separate one-way-shaped rows that both
  claim "dual"). 4522/4522 of those pairs have direction=2 on at least one side.
- 36 exact-duplicate `(from,to)` same-orientation pairs also exist.
- Consequence in the model: the baseline import produced **19827 GKSection** objects from
  10761 links (`aimsun_import_report.json`) — ~1.84×, i.e. dual links were doubled into
  two sections. This is the concrete I2 doubling.
- T2 target: collapse each reverse pair into a single bidirectional link.

## 3. I3 — road types
gpkg `road_type` distinct values + counts (pass-through OSM `highway` classes):
`residential 9114, primary 604, tertiary 556, primary_link 160, secondary 125,
unclassified 61, tertiary_link 58, motorway_link 35, motorway 34, secondary_link 14`
(10 classes).

In the imported model (`riyadh_small_imported.ang`, decompressed): the import report
says **GKRoadType count = 12**. String extraction confirms the road types are stored as
the **literal OSM class strings** — `residential (×8498 refs), tertiary, primary,
primary_link, secondary, unclassified, tertiary_link, motorway, secondary_link,
motorway_link` (the same 10 OSM names) — PLUS Aimsun defaults, of which only `Freeway`
was found by name. So 10 OSM classes + ~2 Aimsun defaults = the 12 GKRoadType objects.
This grounds T3: **the OSM `road_type` string is imported verbatim as the GKRoadType
name**; there is no OSM→Aimsun class map, so all links land on OSM-named types rather
than Aimsun's semantic hierarchy (Freeway/Arterial/…). Aimsun default road-type names
were not otherwise enumerable from the binary (need kernel); `Freeway` is the one that
surfaced.

## 4. I4 — Arabic names
- In the **gpkg**: Arabic is present and **perfectly valid UTF-8**. 8916 / 10761 link
  names contain Arabic; 1120 distinct link names. Sample (renders correctly):
  `طريق الملك فهد`, `طريق مكة المكرمة`, `شارع العليا الفرعي`,
  `طريق الأمير تركي بن عبدالعزيز الأول`. UTF-8 round-trips cleanly.
  (Node `name` = the numeric node id, never Arabic — see I5.)
- Importer XML `<Codec>` = **`System`** in ALL four `*.shp_aimsun.xml` files, and
  `mapping.json` has no codec key (defaults to System). This is the I4 root cause: the
  importer decodes the UTF-8 gpkg bytes with the Windows system codepage.
- In the **imported .ang**: the clean name `طريق الملك فهد` (and substrings `الملك`,
  `طريق`) is found **0 times** in any of UTF-8 / UTF-16LE / windows-1256. Latin strings
  (`GKSection`, `residential`, …) extract cleanly as UTF-16LE, but the Arabic region is
  incoherent 1–2 char fragments = **mojibake**. Confirmed: names are corrupted at import,
  not in the source. Fix = set `<Codec>`/`LayerMapping.codec` to `UTF-8`.

## 5. I5 — node attributes
- gpkg nodes carry ONLY `node_id` + `name`, and `name` **equals the node id** (e.g.
  `207207724`) — 4106 distinct, 0 null, 0 Arabic. No `highway` / signal / stop attribute.
- `mapping.json` node `fields`: only `id→node_id`, `name→name`. Importer XML maps only
  `ColumnNodeId=node_id`, `ColumnNodeName=name`. No node attribute copy configured.
- In the imported model, GIS attributes WERE materialised as user attributes on objects
  (`GKNode::name/to_node/lanes/link_id`, `road_type` all present as attribute names), but
  the token **`highway` appears 0 times** in either model. So no node semantics were
  carried. T5 requires exporting `highway` (and copying it) — it is not in the pipeline today.

## 6. I6 — bridges / tunnels
- No `bridge`, `tunnel`, or `layer`/`level` OSM column in ANY gpkg.
- In both .ang models the tokens `highway`, `bridge`, `tunnel` = **0 occurrences**.
  `layer`/`level` appear only as generic Aimsun terms (GKLayer tree XML, behavioural
  "level" attrs), never as OSM vertical-structure data. **Vertical structure is entirely
  absent** end-to-end — confirmed clean absence. T6 must add `bridge`/`tunnel`/`layer`
  export + import.

## 7. Manual-edit baseline — GKLayer 99967 (T1/T2 target)
- `99967` appears (UTF-16LE) only in the **manual-edit** file, **not** in the baseline.
  Context: the GListView tree XML near end-of-file lists it as a user layer, open:
  `<layer id="99967" open="1" />` alongside the default layers (27, 491, 237, 240, 28).
  So 99967 is a hand-created working layer holding the manually fixed objects.
- Cannot enumerate the individual edited sections/junctions by id — object payloads and
  the 99967 id itself are binary; no per-object sqlite exists. What IS observable are the
  metadata/attribute-definition string-count deltas (manual − baseline), which indicate the
  kinds of objects added/edited in the fix layer:
  `GKBusStop +6, GKPolygon +5, GKSectionObject +4, GKDetector +2, GKTurning +2,
   GKRoadType +2, GKCenConnection +2, GKLayer +2 (the new layer + defs);
   GKSection −2, GKSection-method −4` (sections re-drawn/replaced).
  Decompressed size grew +302 KB (55.18 MB vs 54.88 MB).
- Interpretation for targets: the manual reference re-draws/repairs sections at merge
  nodes (T1 geometry offset) and consolidates duplicated carriageways (T2), and adds
  infrastructure (stops/detectors/polygons). Exact geometry deltas need the Aimsun kernel
  to read; the string diff bounds *what changed*, not *where*.

## 8. mapping.json + run reports (key facts)
- **mapping.json**: version 1. layers nodes/links. link fields id→link_id, name→name,
  from_node, to_node, road_type→road_type, lanes→lanes, speed→speed_kmh,
  capacity→capacity, direction→direction. node fields id→node_id, name→name.
  direction_values single=1 / single_inverse=-1 / dual=2. defaults: lane_width=3.5,
  capacity_per_lane=false, avoid_section_overlap=true, make_node_space=true.
  **No `codec` key** (→ System). `aimsun.importer_type=null`.
- **summary.json**: bbox 46.65–46.70 E / 24.65–24.70 N; target_crs EPSG:32638;
  raw_nodes 4116, raw_edges 10769; largest component 4106 nodes / 10761 links (kept);
  `validation_is_valid=true`, `validation_errors=[]`; road_types + direction_counts as above.
- **aimsun_import_report.json**: import ok, base_gpkg = `riyadh_small_links_first.gpkg`;
  imported counts **GKSection 19827, GKNode 3941, GKTurning 75541, GKRoadType 12**;
  save ok, reopen counts identical. (Note 19827 sections ≈ 2× the 9066 dual links + 1695
  single — direct evidence of I2 doubling; 3941 nodes < 4106 gpkg nodes → some nodes
  dropped/merged during import.)
- **aimsun_import_save_report.json**: save+reopen consistent (11.9 MB project).
- **gshape_config_probe.json**: enumerates GShapeImporter setter API
  (SectionRoadType via `ColumnRoadType`, `setSectionDirectionType`, `getAvoidSectionOverlap`,
  `setDefaultSectionLaneWidth`, node F/T columns, etc.) — the knobs available to the fixes.
- Importer XML notables (all 3 network configs): `<LaneWidth>3</LaneWidth>` (NOTE: 3, not
  the mapping default 3.5), `unoverlapSections=1`, `shareLanesInDualDirection=1`,
  `swapFromToInvertedLinks=0`, `DualDirValue=2`, `SingleInversedDirValue=-1`,
  `ColumnRoadType=road_type`. `links_only` config has empty `<GPKGNodes>`/`<FileNode>`.

## 9. Root-cause map (issue → concrete evidence)
| ID | Evidence | Fix locus |
|----|----------|-----------|
| I2 | 9066 dir=2 rows, all with reverse twin → 4522 doubled pairs; model has 19827 sections from 10761 links | collapse reverse pairs in gpkg build / direction handling |
| I3 | road_type passed through verbatim; model GKRoadType names = 10 OSM class strings (+~2 defaults)=12 | add OSM→Aimsun road-type map, grounded on these 12 |
| I4 | gpkg names valid UTF-8 Arabic; `<Codec>=System`; clean names absent from .ang (mojibake) | set codec UTF-8 in mapping + XML |
| I5 | nodes gpkg = id+name only (name=id); no `highway` mapped; `highway` absent from model | export+map node `highway` |
| I6 | no bridge/tunnel/layer column anywhere; tokens absent from both models | export OSM bridge/tunnel/layer |
| I1 | (geometry, not string-observable here) `avoid_section_overlap=true`/`unoverlapSections=1` set but no perpendicular endpoint offset in source geometry | add merge-node endpoint offset |
