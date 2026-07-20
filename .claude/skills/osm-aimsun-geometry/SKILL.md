---
name: osm-aimsun-geometry
description: Geometry and topology logic for OSM→Aimsun networks — junction/merge-node handling, intersection consolidation, endpoint-offset decisions, and preserving attributes through graph rebuilds. Use when fixing overlapping merge geometry (I1), choosing a consolidation tolerance, deciding offset-vs-consolidation, or when consolidation silently drops attributes. Triggers: "merge nodes overlap", "consolidate intersections", "junction geometry", "endpoint offset", "lost names after consolidation".
---

# OSM → Aimsun geometry & topology

How to make junction geometry sane in the imported model (issue I1), and the traps
in rebuilding an OSM graph.

## The I1 decision: consolidation, NOT perpendicular offset

The intuitive fix for "merge endpoints overlap" is to offset each link's last
vertex perpendicular to its bearing by the neighbour's lane width. **This was tried
and rejected — do not default to it.** Evidence from the measured hand-fixed
reference (Aimsun GKLayer of manually-corrected sections):

- The manual fix was a **longitudinal setback + node consolidation**, not a
  perpendicular shift (displacement was ~90–99% along-bearing).
- Lateral moves had **no consistent left/right sign** — so there is no
  "offset right of travel" rule to encode.
- Aimsun's own `unoverlapSections` / `setMakeNodeSpace` already spread endpoints at
  import — a source-side offset would **double-offset**.
- A large fraction of urban sections are shorter than a lane-width offset (2,533
  sections <10m in the Riyadh small extract); offsetting inverts them.

**Use `aperta.network_processing.consolidate_intersections(graph, tolerance)`**
instead — merge the multi-node junction clusters, then let Aimsun make node space.

## Consolidation how-to

```python
from aperta.network_processing import consolidate_intersections
g = consolidate_intersections(graph, tolerance=10.0, drop_edge_attrs=[])
```

- `graph` must be a **projected** osmnx-style `MultiDiGraph` (CRS in metres);
  `tolerance` is in metres.
- **`drop_edge_attrs=[]` is mandatory if you care about names.** The wrapper's
  default `_DEFAULT_DROP_EDGE_ATTRS=["name"]` silently drops OSM `name` — this
  wiped all Arabic names until caught. Merged edges then carry **list-valued**
  `name`/`highway`; take the first element when writing gpkg rows.
- Consolidation assigns **new integer node ids** and rebuilds edges — any external
  id→node mapping must be recomputed afterward. It preserves `highway`, `bridge`,
  `tunnel`, `oneway`, `name` (with `drop_edge_attrs=[]`) and adds topology flags
  (`is_traffic_signal`, `is_roundabout`, `n_streets`, `is_4way`, …).

### Choosing tolerance (do a sweep, don't guess)
Reference sweep on Riyadh (from `riyadh_small_consolidate_test.py`), 4,116 nodes:

| tol | nodes | note |
|-----|-------|------|
| 5m  | 3,838 | timid — leaves dual-carriageway clusters split |
| 10m | 3,432 | **chosen** — merges ~40m multi-node junctions |
| 15m | 3,095 | starts merging adjacent junctions in dense grids |
| 20m | 2,454 | over-merges — distinct intersections collapse |

10m suited dense Riyadh. **Always sweep and eyeball a dense area** — a single global
tolerance can over-merge distinct intersections in tight grids (this is the #1
correctness risk; see the handoff's ATTACK notes). Consider per-road-class or
degree-aware tolerance for mixed networks.

### Verifying I1 actually worked
Stub-section count (<5m) is a proxy, not proof. Also check:
- endpoint spread at sampled merge nodes vs baseline (should shrink, not explode);
- turnings remain valid (no impossible/duplicate movements at merged nodes);
- the *original* overlap symptom is gone at specific nodes, not just on average.

## Reconstructing a graph from a gpkg (when the OSM graph is gone)

To consolidate a network you only have as a gpkg, rebuild a `MultiDiGraph`:
`add_node(id, x=, y=, highway=)`, `add_edge(u, v, osmid=, name=, highway=, lanes=,
oneway=, geometry=, length=geom.length, ...)`, set `g.graph["crs"]`. Reference:
`C:\tmp\riyadh_city_consolidate.py`. Then consolidate, then rebuild gpkg rows from
the consolidated graph (take `_first()` of any list-valued attr).

## Geometry gotchas
- `nx.selfloop_edges(g, keys=True)` — materialize to a `list(...)` before
  `remove_edges_from`, else "dictionary changed size during iteration".
- osmnx `graph_to_gdfs(..., fill_edge_geometry=True)` to guarantee edge geometry;
  raw `simplify=True` graphs omit geometry on ~10% of straight edges.
- Bridge/tunnel `level` gives a passive attribute, **not** true z-separation —
  overlapping sections still intersect in plan. Real grade separation needs section
  z-order / elevation, which this pipeline does not set (open item).

## Related
- Building/tagging the gpkg: `osm-aimsun-data` skill.
- Import + measurement in Aimsun: `osm-aimsun-import-verify` skill.
