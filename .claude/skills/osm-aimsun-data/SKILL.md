---
name: osm-aimsun-data
description: Build, fix, and tag an OSM-derived nodes/links GeoPackage for Aimsun Next import. Use when preparing OSM data for Aimsun — deduplicating reverse links (I2), mapping OSM highway to Aimsun road types (I3), fixing UTF-8/Arabic names (I4), or joining OSM tags (highway/bridge/tunnel/layer) back onto a gpkg by osmid. Triggers: "prepare OSM for Aimsun", "fix the import gpkg", "road type mapping", "dedup reverse links", "restore OSM tags".
---

# OSM → Aimsun data preparation

Build and repair the nodes/links GeoPackage that feeds an Aimsun Next network
import. Covers issues I2 (dedup), I3 (road types), I4 (codec/names), and the
data-side of I5/I6 (attribute columns).

## The canonical gpkg schema

`aperta.aimsun_gpkg_import.default_json_mapping()` defines it. Two layers,
EPSG:32638 (projected metres):

- **links**: `link_id, from_node, to_node, name, road_type, lanes, speed_kmh,
  capacity, direction` (+ optional `osm_highway, bridge, tunnel, level`)
- **nodes**: `node_id, name` (+ optional `highway`)

`direction`: `"1"` single, `"-1"` single-inverse, `"2"` dual (bidirectional).
The mapping now defaults `codec` to `"UTF-8"` (was `"System"` — the I4 fix).

## The library functions (tested, reusable — in `src/aperta/`)

```python
from aperta.aimsun_gpkg_prep import collapse_reverse_pairs, clean_placeholder_names
from aperta.aimsun_road_types import load_road_type_map, map_osm_highway_to_aimsun
```

### I2 — collapse reverse pairs
`collapse_reverse_pairs(links, *, from_col, to_col, direction_col, id_col,
dual_value="2", geom_tol=0.5) -> (gdf, stats)`

Collapses osmnx reverse twins `(u,v,k)`+`(v,u,k)` (both `direction="2"`) into one
bidirectional link. **Guarded**: only collapses when both are dual AND geometry is
reverse-equal (endpoints + length + vertex count within `geom_tol`). This protects
genuine divided highways (oneway → never dual) and distinct parallel roads
(different geometry). Keeps the row whose `from_node` sorts first.

> **Scale caveat:** a driver may already emit deduplicated links (only genuine
> two-way `direction=2`, no twins) — then this correctly collapses 0. A high
> section:link ratio in the imported model is then Aimsun's normal dual-carriageway
> split, NOT doubling. Verify before assuming a dedup bug. Don't tighten the guard
> to force collapses — that risks merging real parallel roads.
>
> **Perf:** current impl is a per-row `.iloc` loop (~35s at 250k rows). Vectorize
> with a `frozenset({u,v})` groupby if you run it repeatedly at city+ scale.

### I3 — road-type mapping
`map_osm_highway_to_aimsun(highway, road_type_map=None, default="Unclassified")`
returns an Aimsun road-type NAME. `*_link` folds to parent; unknown → Unclassified
(never Primary). The map is `src/aperta/data/osm_to_aimsun_road_types.json`.

Write the mapped NAME into the gpkg `road_type` column; keep the raw OSM class in
`osm_highway`. **The name must exactly match a GKRoadType in the import template**
— see the `osm-aimsun-import-verify` skill for how the importer consumes it.

### I4 — names
`clean_placeholder_names(gdf, name_col="name")` blanks literal `"nan"/"none"/""`.
Arabic (or any UTF-8) in the gpkg is already valid — the mangling is a *codec*
problem fixed at import time, not in the data. Do NOT re-encode names here.

## Applying fixes to an EXISTING gpkg (no OSM re-fetch)

When the raw OSM graph is gone but a gpkg exists, transform it directly. Reference:
`C:\tmp\riyadh_aimsun_e2e\apply_fixes_to_gpkg.py` — reads links/nodes, remaps
`road_type` from `osm_highway` (or the existing OSM string), cleans names,
`collapse_reverse_pairs`, writes a fixed gpkg + `default_json_mapping()` (UTF-8).

## Restoring dropped OSM tags from a .pbf (I5/I6 data)

If the gpkg lacks `highway`/`bridge`/`tunnel`/`layer` (common — many builders drop
them), recover them from a `.pbf` by **osmid join** — far cheaper than re-fetching.
Reference: `C:\tmp\riyadh_city_add_tags.py`.

- Reader: **pyogrio** (GDAL OSM driver). `osmnx`/`pyrosm` are often absent; `osmium`
  is an alternative. `pyogrio.read_dataframe(pbf, layer='lines'|'points',
  bbox=(minx,miny,maxx,maxy), columns=[...])`.
- Join key: many builders encode `link_id = "{way_osmid}_{seg}_{k}"` → split on
  first `_`. `node_id` is usually the raw OSM node id.
- Minor tags (`bridge`,`tunnel`,`layer`) are packed in `lines.other_tags` as
  `"k"=>"v","k2"=>"v2"` — parse with regex `"([^"]+)"=>"([^"]*)"`.
- **Gotcha:** `other_tags` and `highway` come back as float `NaN` when absent —
  guard `isinstance(x, str)` before parsing (a bare `if x:` passes NaN).
- `level`: use OSM `layer` when present, else derive `+1` bridge / `-1` tunnel / `0`.

## Checklist before handing a gpkg to import
- [ ] CRS is EPSG:32638 (metres); assert it.
- [ ] `road_type` values are Aimsun NAMES that exist in the target template.
- [ ] mapping JSON carries `codec: "UTF-8"` and declares any extra columns
      (`highway`, `bridge`, `tunnel`, `level`) in `fields`.
- [ ] `validate_gpkg(gpkg, mapping=mapping).is_valid` is True.
- [ ] Sanity-count road types, Arabic names, bridge/tunnel before spending an import.

## Related
- Geometry/topology (consolidation, offsets): `osm-aimsun-geometry` skill.
- Importing + verifying in Aimsun: `osm-aimsun-import-verify` skill.
