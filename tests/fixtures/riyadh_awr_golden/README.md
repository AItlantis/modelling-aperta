# Riyadh AWR golden fixture (P0.4 / spec §16.3 fixture #1)

The hand-fixed **`fixes`** layer (Aimsun object id 21979) of the Riyadh AWR PoC
subnetwork, extracted from `riyadh_awr_imported_withfixes.ang` under Aimsun Next
27.0.0 by `cli/run_export_geometry_aconsole.py` (P0.1).

This is the **accepted structural truth** for the AWR footprint: a modeller's
corrected carriageway/junction/turn layout. Downstream structural work
(carriageway classification, junction clustering, geometry comparison) is
regression-tested against it.

## Contents

| File | What |
|------|------|
| `fixed.sections.geojson` | 13 accepted section centerlines + attrs |
| `fixed.nodes.geojson` | 5 junction nodes |
| `fixed.lanes.geojson` | 28 per-lane centerlines |
| `fixed.turns.geojson` | 28 turn bezier polylines |
| `fixed.lane_connectors.geojson` | 76 per-lane turn connectors (origin/dest lane) |
| `baseline_metrics.json` | counts + structural metrics measured on the layer |
| `acceptance_thresholds.json` | gates a rebuilt extract must satisfy |

## Baseline (matches the 2026-07-14 audit KPIs)

- **13 sections** — the audit's fixed count in the "73 raw / 13 fixed" ratio.
- **76 lane connectors** — the audit's "195 raw / 76 fixed" real-connector count.
- **0 duplicate multiplicity**, **0 short sections (<10 m)** — the fixed layer is
  structurally clean, which is the property the classifier + comparison must
  preserve/reproduce.

## Provenance & privacy

Riyadh AWR is the sanctioned proof-of-concept dataset. These are derived
geometry counts/centerlines in projected EPSG:32638 metres with no
client-restricted content (spec §18.5). Coordinates are the network geometry
only; no demand, signal timing, or proprietary attributes are included.

CRS: **EPSG:32638** (UTM 38N). Regenerate with:

```
aconsole -script cli/run_export_geometry_aconsole.py \
  --model output/riyadh_awr_imported_withfixes.ang \
  --out   <prefix> --layer 21979        # under Aimsun Next 27.0.0
```
