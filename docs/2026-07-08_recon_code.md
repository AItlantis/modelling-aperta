# Recon & Coverage — Code Map (modelling-aperta Riyadh OSM→Aimsun) — 2026-07-08

Factual code-coverage summary for the six brief issues (I1..I6). No fixes are
proposed here. All paths absolute. Line numbers are as of this reading.

Scope files (confirmed src-layout, `src/aperta/`):
- Driver: `C:\tmp\riyadh_city_tiled_prepare.py` (334 lines)
- `C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\src\aperta\aimsun_gpkg_import.py` (799 lines)
- `C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\src\aperta\osm_helpers.py` (393 lines)
- `C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\src\aperta\network_processing.py` (1298 lines)
- `C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\src\aperta\geo_processing.py` (453 lines)
- `C:\Users\jean-noel.diltoer\software\sources\modelling-aperta\src\aperta\network_snap.py` (offset-relevant helpers)

Important driver note: the driver builds the gpkg **directly from the raw osmnx
graph** (`ox.graph_to_gdfs` at line 219). It does **not** call
`consolidate_intersections`, `lanes_per_direction`, or any `network_processing`
helper. Its own local functions (`parse_lanes`, `normalize_highway`,
`parse_speed`, `normalize_direction`, `ensure_linestring`) shadow the library
equivalents. It imports only `default_json_mapping` and `validate_gpkg` from
`aperta.aimsun_gpkg_import`. This is central to the per-issue placement below.

---

## Per-issue code map

### I1 / T1 — perpendicular end-vertex offset at merge/split nodes

**Where it must land:** BOTH driver + `src/aperta/` (new geometry helper), but
primarily a NEW library helper called from the driver's row-build loop.

**What exists today:**
- No offset logic anywhere. `Grep offset|perpendicular|parallel_offset` over
  `src/aperta/` returns only doc/comment hits, no functional shift code.
- Driver builds link geometry via `ensure_linestring` (driver lines 186-196) —
  returns the raw osmnx edge geometry or a straight `LineString([a,b])`. End
  vertices are the node coordinates verbatim; nothing offsets them.
- The brief scopes the offset to merged/split nodes (≥2 links sharing an
  endpoint). Today the driver has no per-node degree computation in the
  link-build loop (`write_aimsun_gpkg`, driver lines 258-278).

**What is missing:** (a) detection of endpoints shared by ≥2 links (a
`from_node`/`to_node` degree count over `links_out`); (b) a perpendicular-offset
geometry function that shifts the last vertex by Σ(neighbour lane counts × lane
width) along the normal to the link's end bearing; (c) lane-width source
(`default_json_mapping()["defaults"]["lane_width"] = 3.5`, line 224).

**Building blocks present (reuse):**
- `geo_processing.line_segment_bearing_at(line, dist_along)` (geo_processing
  lines 96-111) — bearing of the segment at any arclength; call at
  `dist_along=line.length` for the end-segment bearing (compass deg, 0°=+y CW).
- `geo_processing._line_segments(line)` (lines 27-48) and `_bearing_at`
  (lines 51-63) — lower-level primitives.
- `network_processing.lanes_per_direction(edge_data)` (network_processing
  lines 361-390) — per-direction lane count; relevant to the "neighbouring
  merging sections' lane counts" term. NB the driver currently computes lanes
  with its OWN `parse_lanes` (driver 131-141), not this.
- No shapely `offset_curve` wrapper exists — a normal-vector shift must be built
  (bearing → unit normal → translate last coord).

---

### I2 / T2 — collapse `direction=2` reverse pairs into one bidirectional link

**Where it must land:** BOTH. Primary fix in the **driver** (dedup before
writing the links layer); `_validate_simple_gpkg` in `src/aperta/` is where the
duplicate currently passes validation unremarked.

**What exists today — the duplication source:**
- Driver iterates `edges_gdf` row-by-row (`write_aimsun_gpkg`, driver lines
  259-277). osmnx `graph_to_gdfs` on a `MultiDiGraph` emits **both** directed
  edges `(u,v,k)` and `(v,u,k)` for a two-way street. The loop emits one link
  per directed edge → two links `f"{u}_{v}_{k}"` and `f"{v}_{u}_{k}"` for the
  same physical street.
- `normalize_direction` (driver 175-183) returns `"2"` for a non-oneway edge
  (`oneway` not in {true/yes/1/-1/reverse}). So both members of the reverse
  pair get `direction="2"` — appearing twice, exactly as I2 describes.
- No dedup step exists between the loop and `links_out.to_file` (driver 278-284).

**Where the mapping semantics live:**
- `default_json_mapping()["direction_values"] = {"single":"1","single_inverse":"-1","dual":"2"}`
  (aimsun_gpkg_import lines 220). "2" already means bidirectional/dual.
- `_validate_simple_gpkg` (aimsun_gpkg_import lines 492-566) reads `direction`
  (line 535), checks each value is in the allowed set (lines 555-559), and
  checks `link_id` uniqueness via `_check_ids` (lines 538, 621-628). Duplicate
  *reverse* links have distinct ids (`u_v_k` vs `v_u_k`) so they pass the
  uniqueness check — the validator does NOT detect reverse-pair duplication
  today. `_check_ids` is aimsun_gpkg_import lines 621-628.

**What is missing:** a canonical reverse-pair key (e.g. `frozenset({u,v})` +
`k`) dedup in the driver that keeps one link, sets its direction to the dual
code, and drops the reverse member; optionally a validator warning when two
links share endpoints with swapped from/to and `direction=dual`.

---

### I3 / T3 — explicit OSM highway → Aimsun road_type mapping

**Where it must land:** NEW config/module in `src/aperta/` + call in the driver.

**What exists today:**
- Driver passes OSM highway straight through as the Aimsun road type:
  `"road_type": highway` (driver line 271), where `highway =
  normalize_highway(edge.get("highway"))` (driver 261; `normalize_highway`
  defined 144-149, defaults to `"road"`). No mapping to Aimsun road-type
  names/ids. This is exactly I3 ("`road_type` passed through as-is").
- The gpkg `links` layer column is literally `road_type` (driver 271); the
  mapping field is `fields.links.road_type = "road_type"` (aimsun_gpkg_import
  lines 214). Validation only checks the column exists via
  `_simple_mapping_to_dataclass` required_columns (aimsun_gpkg_import 588-596)
  and (in the strict dataclass path) `all_required_columns`.
- `network_processing.OSM_HIGHWAY_RANKS` (network_processing lines 82-107) is an
  ordinal *rank* dict (motorway=7 … service=-1), NOT an Aimsun road-type map. It
  is a candidate ordering key but does not map to Aimsun classes.

**What is missing:** an explicit `{osm_highway -> aimsun_road_type}` table
(NEW). Brief Q02 requires grounding it on the road types already present in
`riyadh_small_imported.ang` (analysis of the .ang, not assumption) — that
analysis input is not in-repo and must be produced.

---

### I4 / T4 — Arabic names / UTF-8 codec

**Where it must land:** `src/aperta/aimsun_gpkg_import.py` (default) and/or the
driver's mapping JSON.

**What exists today:**
- `LayerMapping.codec` default = `"System"` (aimsun_gpkg_import line 60), and
  `from_dict` re-defaults to `"System"` (line 78, via `_optional_str(...,
  default="System")`).
- `write_xml_config` emits `<Codec>System</Codec>` when codec is not None
  (aimsun_gpkg_import lines 340-341, `_append_xml_value(lines,"Codec",...)`).
  This is exactly I4 ("`<Codec>` in importer XML defaults to System").
- `default_json_mapping()` (the mapping the driver actually uses) has **no
  `codec` key at all** (aimsun_gpkg_import 200-228) — so the simple/plain path
  never sets codec; only the dataclass `LayerMapping` path carries "System".
- The driver never builds `LayerMapping`/XML — it stops at gpkg + mapping JSON +
  `validate_gpkg`. The XML `<Codec>` is written later inside Aimsun via
  `write_xml_config`. So the codec fix is only effective in the Aimsun-side
  import path (`LayerMapping.codec` default → `"UTF-8"`, plus surfacing it in
  the plain mapping/`_simple_mapping_to_dataclass`).

**What is missing:** change the default codec to UTF-8 (line 60 and line 78),
propagate a codec value through `_simple_mapping_to_dataclass`
(aimsun_gpkg_import 569-607, which constructs `LayerMapping`s WITHOUT passing
codec, so they inherit the class default) and optionally into
`default_json_mapping()`.

---

### I5 / T5 — node attributes (e.g. OSM `highway`) carried onto imported nodes

**Where it must land:** BOTH driver (write node attribute columns) + `src/aperta/`
(node `field_mappings` / plain-mapping node fields).

**What exists today:**
- Driver's `nodes_out` GeoDataFrame carries ONLY `node_id` + `name` (both the
  osmnx index as string) and geometry (driver lines 252-256). OSM node tags
  (`highway`, etc.) from `nodes_gdf` are discarded — never copied.
- Plain node mapping is minimal: `fields.nodes = {"id":"node_id","name":"name"}`
  (aimsun_gpkg_import 209). `_simple_mapping_to_dataclass` builds the nodes
  `LayerMapping` with only `external_id_column`/`name_column`, **no
  `field_mappings`** (aimsun_gpkg_import 600-605).
- `LayerMapping.copy_gis_attributes` defaults True (aimsun_gpkg_import line 56)
  and is wired to `setCopyGISAttributesToObjects`
  (`build_aimsun_basic_importer_configuration`, line 372) — so if node columns
  existed in the gpkg they could be copied, but the driver writes none.
- OSM node `highway` today is only consumed for obstacle flags
  (`extract_obstacle_locations`, network_processing 576-625; `fetch_traffic_signals`,
  osm_helpers 359-392) — not the driver's path, which skips consolidation.

**What is missing:** driver must add OSM node tag columns to `nodes_out`
(pull from `nodes_gdf`); library node `field_mappings` (or reliance on
`copy_gis_attributes` + `<Attribute>` XML lines, written by `write_xml_config`
lines 346-350) must carry them onto Aimsun nodes.

---

### I6 / T6 — bridges/tunnels (`layer`) exported from OSM

**Where it must land:** BOTH driver (retain + write `bridge`/`tunnel`/`layer`
columns) + `src/aperta/osm_helpers.py` (no handling exists).

**What exists today:**
- `Grep bridge|tunnel|layer` over `osm_helpers.py` → **0 matches**. Neither
  `fetch_network` (osm_helpers 269-307), `fetch_road_network_components`
  (310-356), nor `fetch_traffic_signals` retain or request bridge/tunnel/layer.
- The driver fetches via its OWN `graph_from_bbox` (driver 47-52,
  `ox.graph_from_bbox`) — not the osm_helpers fetchers — and never reads
  `edge.get("bridge")` / `"tunnel"` / `"layer"` in the row loop (driver
  259-277). osmnx retains these tags on edges by default, but the driver drops
  them by not selecting them.

**What is missing:** driver row-build must read `bridge`/`tunnel`/`layer` from
`edge` and write columns; a level/`layer` column must be added to gpkg links and
mapped so Aimsun receives grade-separation. osm_helpers has no bridge/tunnel
awareness to reuse (this is greenfield there if a library helper is wanted).

---

## Existing building blocks (reuse candidates)

Exact signatures (all in `src/aperta/`):

- `geo_processing.line_segment_bearing_at(line, dist_along: float) -> float`
  (geo_processing 96-111) — end-segment bearing for T1. Compass deg, 0°=+y, CW.
- `geo_processing.line_bearings_deg(geoms: gpd.GeoSeries) -> pd.Series`
  (66-93) — midpoint bearings (vectorised); less directly useful than the `_at`
  form for end offsets.
- `geo_processing.angular_diff_deg(a, b, undirected=False)` (114-134) — for
  detecting reverse pairs by opposing bearing if needed for I2.
- `network_processing.lanes_per_direction(edge_data: dict) -> float`
  (361-390) — per-direction lane count (T1 offset magnitude, and cleaner than
  the driver's `parse_lanes`).
- `network_processing.OSM_HIGHWAY_RANKS: dict[str,int]` (82-107) and
  `network_processing._osm_highway_rank(value) -> int` (110-116) — ordering key
  for T3 (not an Aimsun map by itself).
- `network_processing.collapse_osm_highway_lists_by_rank(graph) -> None`
  (119-146) — collapses list-valued highway to top-rank string (T3 pre-step if
  a graph path is used; driver currently uses `normalize_highway` instead).
- `aimsun_gpkg_import.write_xml_config(config: AimsunImportConfig) -> Path`
  (321-353) — emits `<Codec>` (T4) and per-field `<Attribute source=.. target=..>`
  lines (T5). The chokepoint for both codec and node-attribute XML.
- `aimsun_gpkg_import.LayerMapping` dataclass (44-104) — fields
  `codec` (T4), `field_mappings` (T5), `copy_gis_attributes` (T5),
  `name_column` (T4 names).
- `aimsun_gpkg_import.default_json_mapping() -> dict` (200-228) — the mapping the
  driver uses; `direction_values` (T2), `defaults.lane_width=3.5` (T1),
  `fields.links.road_type` (T3). No `codec` key present.
- `aimsun_gpkg_import._simple_mapping_to_dataclass(path, mapping)` (569-607) —
  where plain mapping → `LayerMapping`; today drops codec + node field_mappings.
- `aimsun_gpkg_import._validate_simple_gpkg(path, mapping)` (492-566) — direction
  and id-uniqueness checks (T2 detection surface).
- `network_snap.split_two_way_edge_at_point(...)` (network_snap line 252),
  `split_edge_at_point(...)` (58) — edge-geometry manipulation reference for T1,
  but no perpendicular offset among them.

---

## File classification

| File | Tag | Change (issue IDs) |
|------|-----|--------------------|
| `C:\tmp\riyadh_city_tiled_prepare.py` | A | Add merge-node detection + perpendicular end-offset in `write_aimsun_gpkg` loop (I1); reverse-pair dedup before `to_file` (I2); apply OSM→Aimsun road_type map at `road_type` assignment line 271 (I3); add OSM node-tag columns to `nodes_out` lines 252-256 (I5); read+write `bridge`/`tunnel`/`layer` columns in the row loop (I6). T4 needs the mapping JSON to carry codec if the plain path is to set it. |
| `src\aperta\aimsun_gpkg_import.py` | A | `LayerMapping.codec` default `"System"`→`"UTF-8"` (lines 60, 78) (I4); propagate codec + node `field_mappings` through `_simple_mapping_to_dataclass` (569-607) (I4/I5); optionally add `codec` to `default_json_mapping()` (200-228) (I4); optionally add reverse-pair duplicate detection to `_validate_simple_gpkg` (492-566) (I2). |
| `src\aperta\osm_helpers.py` | A | Add `bridge`/`tunnel`/`layer` retention/handling to the fetch helpers if the library (not just the driver) is to export vertical structure (I6). If the driver keeps using its own `ox.graph_from_bbox`, this becomes optional. |
| `src\aperta\geo_processing.py` | A (or NEW helper) | Add a perpendicular end-vertex offset function reusing `line_segment_bearing_at` (I1). Could instead live in a NEW module. |
| `src\aperta\network_processing.py` | C | Reuse `lanes_per_direction`, `OSM_HIGHWAY_RANKS` as-is; no change required unless T3 map keyed off ranks lives here. |
| `src\aperta\network_snap.py` | C | Reference only; no change. |

---

## New files needed

| Proposed file | Type | Priority | Issue |
|---------------|------|----------|-------|
| `src\aperta\aimsun_road_types.py` OR `.json` data file (e.g. `src\aperta\data\osm_to_aimsun_road_types.json`) | OSM→Aimsun road_type map (dict + loader) | 1 (foundational) | I3 |
| `.ang` road-type analysis artefact (script output, e.g. under `docs/` or `C:\tmp\riyadh_aimsun_e2e\`) enumerating road types present in `riyadh_small_imported.ang` | Analysis input to ground the T3 map (Q02) | 1 (foundational; blocks I3 map values) | I3 |
| Perpendicular-offset helper (either extend `geo_processing.py` or new `src\aperta\network_geometry.py`) | Geometry function | 2 (depends on geo_processing bearing helpers) | I1 |

Note: no new file strictly required for I2/I4/I5/I6 — those are edits to
existing driver + `aimsun_gpkg_import` (+ optionally `osm_helpers`).

---

## Test coverage

Framework: **stdlib `unittest`**, `TestCase` classes, run via
`python -m unittest tests.test_<module>`. Fixtures are inline builder helpers
(`_write_gpkg`, `_toy_pois`, `_points`, `_graph`) constructing small
GeoDataFrames / networkx graphs; `tempfile.TemporaryDirectory` for gpkg round
trips; `unittest.mock.patch.dict(sys.modules, {"osmnx": stub})` to stub osmnx
(see `_OsmnxStub` in test_osm_helpers 119-148). No pytest, no external fixtures,
no network.

Existing coverage of touched functions:
- `tests\test_aimsun_gpkg_import.py` (322 lines): `default_json_mapping`,
  `load_json_mapping`, `validate_gpkg`/`_validate_simple_gpkg` (topology,
  direction, geometry-type, blank/duplicate id cases), `build_import_config`,
  `run_import` with fake importer/model. **No test** for `write_xml_config`,
  `codec`, `LayerMapping.field_mappings`, or reverse-pair dedup.
- `tests\test_osm_helpers.py` (302 lines): `osm_tag_query_for_categories`,
  `bbox_to_polygon`, `categorize_pois`, `fetch_road_network_components`,
  `fetch_traffic_signals` (via stub). **No test** for bridge/tunnel/layer
  retention.
- `tests\test_network_processing.py`: imports `consolidate_intersections`,
  `flag_node_*`, `lanes_per_direction`, etc. `lanes_per_direction` is covered.
- `tests\test_geo_processing.py`: currently only `cross_sum_within_radius`.
  **No test** for `line_segment_bearing_at` / `line_bearings_deg` (needed as the
  T1 offset base).
- Driver `C:\tmp\riyadh_city_tiled_prepare.py`: **no tests** (lives outside repo).

New tests each fix will need (unittest style, no network):
- I1: perpendicular-offset helper — offset direction/magnitude from bearing +
  lane counts; degenerate lines → no offset; offset applied only at ≥2-link
  endpoints. Reuse a small `LineString` fixture.
- I2: reverse-pair collapse — two `(u,v,k)`/`(v,u,k)` `direction=2` links →
  one bidirectional link; oneway pairs untouched. Plus a `_validate_simple_gpkg`
  case if a duplicate-warning is added.
- I3: road_type map lookup — each OSM highway → expected Aimsun class; unknown
  highway → documented fallback.
- I4: `write_xml_config` emits `<Codec>UTF-8</Codec>`; `LayerMapping` default
  codec assertion; round-trip Arabic string through a gpkg column.
- I5: node `field_mappings` produce `<Attribute>` lines; gpkg nodes layer with
  `highway` column validates and is carried.
- I6: driver/osm_helpers retains `bridge`/`tunnel`/`layer`; gpkg links layer
  gets a level column and validates.

---

## Open questions

1. **T3 grounding (Q02):** the OSM→Aimsun road-type map must be built from road
   types actually present in `riyadh_small_imported.ang`. That .ang enumeration
   is not in the repo and requires an Aimsun-side inspection step to produce
   before the map values can be finalised. Blocking for final I3 values (not for
   the map's structure/mechanism).
2. **Driver vs library ownership:** the driver bypasses `osm_helpers` fetchers
   (uses its own `graph_from_bbox`) and bypasses `network_processing`
   (`consolidate_intersections`, `lanes_per_direction`). Decision needed per
   issue: fix in the driver only, or also add library helpers (esp. I1 geometry,
   I6 osm tag retention) for reuse/testability. This changes the ADJUST vs NEW
   split for `osm_helpers.py` and `geo_processing.py`.
3. **T2 direction semantics:** `direction_values.dual = "2"` already denotes
   bidirectional. Confirm Aimsun treats a single link with `direction="2"` as a
   two-way carriageway (so collapsing the reverse pair to one `"2"` link is the
   correct target) versus needing a distinct dual code.
4. **T4 effective path:** codec only reaches Aimsun via `write_xml_config`
   `<Codec>`, which the driver does not call. Confirm the Aimsun-side import
   runner (`run_import`) is where UTF-8 must take effect, and that changing
   `LayerMapping.codec` default + `_simple_mapping_to_dataclass` is sufficient
   (the driver's mapping JSON alone will not set codec unless the key is added).
5. **T1 offset magnitude:** "neighbouring lane widths" — sum of adjacent links'
   lane counts × `lane_width` (3.5 default), or half? And offset sign/side
   convention at a merge relative to bearing is unspecified.
