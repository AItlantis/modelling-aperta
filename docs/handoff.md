# Handoff — Riyadh OSM → Aimsun Next 26 import fixes (I1–I6)

**Audience:** an antagonist reviewer. Your job is to break this, not to admire it.
**Date:** 2026-07-08/09 · **Aimsun:** Next 26.0.1 · **Package:** `aperta` (src-layout, requires-python ≥3.11)

This document is deliberately adversarial. Each section ends with **ATTACK THIS**
— concrete failure hypotheses worth disproving. If you can make one true, the fix
is wrong. The full trace lives in the session docs (see §8); this is the map.

---

## 1. What was asked (docs/FEEDBACK.md)

End-to-end flow: OSM → network definition (nodes+links GeoPackage) → Aimsun Next 26
import, for Riyadh. Six defects (I1–I6) with targets (T1–T6):

| ID | Defect | Target |
|----|--------|--------|
| I1 | Merge-link endpoints overlap (lane width ignored) | Offset last vertex by neighbour lanes, only at merge/split nodes |
| I2 | `direction=2` links exist/import twice | Collapse reverse pair → one bidirectional link |
| I3 | All links get one road type | Map OSM highway → the corresponding Aimsun road type |
| I4 | Arabic names mangled | Import Arabic intact |
| I5 | Node attributes (e.g. `highway`) not imported | Carry node `highway` onto imported nodes |
| I6 | Bridges/tunnels not exported | Bridge/tunnel level available in the model |

---

## 2. What was actually built and verified

Two models were produced and inspected with the Aimsun kernel (aconsole export):

- **Small** (5×5 km bbox, 10,761 links): `C:\tmp\riyadh_aimsun_e2e\riyadh_final.ang`
- **Full city** (Riyadh Governorate, 250,755 links): `C:\tmp\riyadh_city_e2e\riyadh_city_final.ang`

| ID | Small-model verdict | Full-city verdict |
|----|--------------------|-------------------|
| I1 | consolidation @10m; stub sections <5m: **104** (was 2,533 <10m) | 168,297→**143,278 nodes** |
| I2 | reverse-pair dedup 10,761→**6,240 links**; model 19,827→**10,785 sections** | **no-op — see §4.2** |
| I3 | **6 road types** distributed (was all Primary) | **7 road types** (Residential 150,426 … Trunk 994) |
| I4 | **8,113 Arabic** section names | **138,797 named links** preserved through consolidation |
| I5 | `highway` on 31 nodes | `highway` on **395 nodes** |
| I6 | 7 bridge / 29 tunnel / 35 level | **611 bridge / 322 tunnel / 1,258 level** (real ±2 from OSM `layer`) |

**None of these numbers were assumed** — every one is a count read back from the
imported `.ang` via the Aimsun kernel. But counts ≠ correctness; see the ATTACK sections.

---

## 3. File inventory (what to review)

### 3.1 `aperta` library — the reusable, tested core (all NEW this session unless noted)
| File | Status | What it does |
|------|--------|--------------|
| `src/aperta/aimsun_gpkg_prep.py` | NEW | `collapse_reverse_pairs` (I2), `clean_placeholder_names` |
| `src/aperta/aimsun_road_types.py` | NEW | `load_road_type_map`, `map_osm_highway_to_aimsun` (I3) |
| `src/aperta/data/osm_to_aimsun_road_types.json` | NEW | OSM highway → Aimsun road-type name map |
| `src/aperta/aimsun_gpkg_import.py` | MODIFIED | I4: default codec `System`→`UTF-8` (lines ~59, 78, 230, 582) |
| `pyproject.toml` | MODIFIED | ships `aperta/data/*.json` as package data |
| `tests/test_aimsun_gpkg_prep.py` | NEW | 8 tests (dedup guards, name cleanup) |
| `tests/test_aimsun_road_types.py` | NEW | 8 tests (mapping, fallbacks) |

> NOTE: `network_processing.py`, `osm_helpers.py`, `README.md`, `__init__.py` also
> show as modified in `git status` — those are **pre-existing** repo changes, NOT
> from this work. Do not attribute them here.

### 3.2 Operational tooling — under `C:\tmp` (NOT in the repo; see §6 for why this matters)
| File | Role |
|------|------|
| `riyadh_small_prepare.py` | small-bbox driver (fetch → fixes → gpkg) |
| `riyadh_small_build_full.py` | small build from saved graph pickle (I1/I5/I6) |
| `riyadh_aimsun_e2e/apply_fixes_to_gpkg.py` | apply I2/I3/I4 to an existing gpkg (no re-fetch) |
| `riyadh_aimsun_e2e/import_network_gpkg.py` | **the import runner** — NetworkImporterConfiguration |
| `riyadh_aimsun_e2e/export_ang_geometry.py` | aconsole geometry+attr exporter (verification) |
| `riyadh_aimsun_e2e/apply_node_highway.py` | I5 post-import node-highway pass |
| `riyadh_aimsun_e2e/measure_import.py` / `check_attr_values.py` | verification measures |
| `riyadh_city_add_tags.py` | city I5/I6: pbf tag join by osmid |
| `riyadh_city_consolidate.py` | city I1: rebuild graph → consolidate |

---

## 4. Design decisions and their soft spots

### 4.1 I1 — consolidation, NOT the offset the brief asked for
The brief (T1) asked for a **perpendicular endpoint offset**. An independent
advisor pass disproved that using the measured manual-edit layer (GKLayer 99967):
the hand-fix was a **longitudinal setback + node consolidation**, the lateral moves
had **no consistent left/right sign** (2 left, 2 right), Aimsun's own
`unoverlapSections` already spreads endpoints (double-offset risk), and 2,533
sections are shorter than the proposed offset. So I1 was re-scoped to
`consolidate_intersections(tolerance=10m)`.

**ATTACK THIS:**
- 10m is a single global tolerance for the whole city. Find a dense grid (e.g.
  central Riyadh superblocks) where 10m merges two **genuinely distinct**
  intersections into one — that's a topology corruption, not a fix. Where is the
  tolerance-sweep evidence that 10m is safe *everywhere*, not just on average?
- Consolidation assigns **new integer node ids** and rebuilds edges. Prove that
  turn/connectivity at a merged junction still matches reality (the model has
  780,159 turnings — are any now impossible/duplicated?).
- Consolidation did NOT actually verify the *original* T1 symptom (overlapping
  endpoints) is gone — only that stub-section count dropped. Overlap ≠ stub count.
  Show a merge node where endpoints still overlap after consolidation.
- The offset was abandoned but never A/B-compared against consolidation on the
  same junctions. Maybe both were needed.

### 4.2 I2 — dedup is a no-op on the city, and that is *claimed* to be correct
On the small (osmnx-built) model, osmnx emitted reverse-twin rows → dedup collapsed
4,521 pairs. On the **city** gpkg, `collapse_reverse_pairs` collapsed **0** — the
claim is that the city driver already deduplicated (only 471 true reverse pairs in
250k links; `direction=2` = genuine two-way; the 424k sections are Aimsun's correct
dual-carriageway split, not doubling).

**ATTACK THIS:**
- This is the biggest assumption in the whole handoff. **Verify it independently.**
  Is the city really free of wrongful duplicates, or does `collapse_reverse_pairs`'
  geometry guard (`_reverse_equal`, endpoint + length + vertex-count match within
  0.5m) simply **fail to recognize** the city's twins because its `link_id`/geometry
  format differs? 471 "true reverse pairs" of which only 9 pass the length guard —
  is the guard too strict, silently leaving real duplicates in?
- The guard rejects pairs with different vertex counts. OSM two-way streets can be
  digitized with different node counts per direction. Are real duplicates escaping?

### 4.3 I3 — road-type registration recipe is fragile and empirically derived
The importer ignored the `road_type` column until the exact recipe was found by a
4-strategy experiment: `getOrCreateRoadType(value)` + `setGKRoadType` +
**`setNbLanes(1)`** + `setCreateNewType(False)`. Without `setNbLanes` the import
produces **0 sections**; with `setCreateNewType(True)` everything defaults to Primary.

**ATTACK THIS:**
- `setNbLanes(1)` is a magic constant with no documented meaning here. It may be
  overriding real per-section lane counts. Does registering a road type with
  `NbLanes=1` clobber the `lanes` column on sections of that type? (Check GKSection
  lane counts vs the gpkg `lanes` for, say, Motorway.)
- The map folds `*_link` → parent and unknown → Unclassified. `service`,
  `living_street`, `pedestrian`, `cycleway` → is folding them defensible, or does it
  lose behaviourally-important classes (service roads with different speed/capacity)?
- Only road types **present in the template** are matched by name. A value not in
  the 12 template types silently becomes Unclassified — is that ever wrong for
  Riyadh (e.g. `busway`, `raceway`)?

### 4.4 I4 — codec, and the consolidation name-drop trap
Default codec `System` mangled UTF-8 Arabic; changed to `UTF-8`. Separately,
`aperta.consolidate_intersections` has `_DEFAULT_DROP_EDGE_ATTRS=["name"]` — it
drops names by default, which silently wiped Arabic after consolidation until
`drop_edge_attrs=[]` was passed.

**ATTACK THIS:**
- Merged edges carry **list-valued** names; the build takes `_first()`. At a merge
  of "طريق الملك فهد" and a service road, the kept name is arbitrary (first in list).
  How often is the *wrong* name kept? Is there a principled choice (longest? highest
  road class?)?
- UTF-8 is now the hard default in `aperta` for ALL users. Does any existing
  `aperta` consumer rely on `System`? (Backward-compat.)
- 138,797 of 222,639 city links are named — the other 84k are blank. Is blank
  correct (genuinely unnamed OSM ways) or lost in the join/consolidation?

### 4.5 I5/I6 — attributes carried, but as passive columns
I5: the network importer does **not** copy node GIS attributes, so `highway` is
added by a **post-import pass** (`apply_node_highway.py`) as a user column, and
`Signalized` could NOT be set (no such node setter — signalization is control-plan
based). I6: `bridge`/`tunnel`/`level` are user columns on sections; `level` from OSM
`layer` where present, else derived (+1 bridge / −1 tunnel).

**ATTACK THIS:**
- These are **inert attributes**, not behaviour. A `level` column does not create
  actual grade separation / z-geometry in Aimsun — overlapping bridge/road sections
  still intersect in the plane. Does T6 ("bridge/tunnel levels available in the
  model") mean a passive attribute, or real vertical separation? If the latter, I6
  is not solved.
- I5 `highway` is a string column no Aimsun behaviour reads. Traffic signals should
  arguably become control plans / actuated nodes. Is a string attribute the deliverable?
- The derived-level heuristic (+1/−1) is wrong when a bridge and the road under it
  are both tagged but only one has `layer`. Find a stacked interchange where derived
  levels collide.

---

## 5. OSM data completeness (explicitly in scope for review)

What is currently pulled from OSM and what is dropped:

| Used | Dropped / ignored |
|------|-------------------|
| `highway` (way + node), `name`, `lanes`, `maxspeed`, `oneway`, `bridge`, `tunnel`, `layer` | `ref`, `junction` (roundabout), `access`, `width`, `surface`, `service`, turn lanes (`turn:lanes`), `lanes:forward/backward`, `maxspeed:conditional`, `oneway:bicycle`, PT (`route=bus`), `barrier`, `traffic_calming`, `crossing` detail |

**ATTACK THIS:**
- `lanes:forward` / `lanes:backward` are ignored — after collapsing a two-way link,
  the single `lanes` value may double or halve capacity. The advisor flagged this
  (R4) and it was NOT addressed. Verify city Motorway capacities are sane.
- `junction=roundabout` is available (consolidation reads it) but roundabouts are
  not explicitly modelled as Aimsun roundabout nodes.
- `turn:lanes` / turn restrictions (`restriction` relations) are entirely absent —
  the 780k turnings are auto-generated, not OSM-faithful. Is that acceptable?
- Speed/lane **defaults** fill missing values (e.g. residential→30km/h, 1 lane).
  Quantify how many links use a default vs real OSM data.

---

## 6. Production-readiness, performance, scalability, reusability

**ATTACK THIS — this section is where the work is weakest:**
- **The tooling lives in `C:\tmp`, not the repo.** `import_network_gpkg.py`,
  `export_ang_geometry.py`, the city scripts — none are versioned, tested, or
  packaged. Only the `aperta` library core is. A handoff recipient cannot reproduce
  the models from the repo alone.
- **Hardcoded absolute paths everywhere** (`F:\Program Files\Aimsun\...`,
  `C:\Users\...\osmnx`, `C:\tmp\...`). Zero portability.
- **`collapse_reverse_pairs` uses per-row `.iloc`** → O(n) Python loop, ~35s at
  250k rows. Vectorize (groupby on `frozenset({u,v})`). Prove it doesn't degrade to
  minutes on a larger extract.
- **The city driver that built `riyadh_city_import_ready.gpkg` is NOT on disk** —
  the on-repo `riyadh_city_tiled_prepare.py` expects 110 tiles but only 4 exist; the
  real source was the pbf. So the *first* pipeline stage (OSM→gpkg) is
  unreproducible. This is a real gap.
- **No test covers the aconsole import/export path** — it needs a live Aimsun
  license, so it's unit-test-invisible. All import verification was manual.
- **`aimsun_gpkg_import.py` still uses the Basic importer** in `run_import`; the
  working path is the Network importer, which lives only in the `C:\tmp` script.
  The library and the working code have diverged.
- Consolidation is ~2.5 min at 250k edges and single-threaded. At province/national
  scale (millions of edges) is this viable? Memory footprint?

---

## 7. Reproduce the verification (needs a live Aimsun 26 license)

```powershell
$AIM = "F:\Program Files\Aimsun\Aimsun Next 26.0.1\aconsole.exe"
$PY  = "C:\Users\jean-noel.diltoer\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

# unit tests (no Aimsun needed)
cd C:\Users\jean-noel.diltoer\software\sources\modelling-aperta
$env:PYTHONPATH="src"; & $PY -m unittest tests.test_aimsun_gpkg_prep tests.test_aimsun_road_types

# re-import the small fixed model + measure
& $AIM -v -log -script C:\tmp\riyadh_aimsun_e2e\import_network_gpkg.py `
   C:\tmp\riyadh_small_e2e\riyadh_small_consolidated.gpkg `
   C:\tmp\riyadh_small_e2e\riyadh_small_consolidated_mapping.json `
   C:\tmp\out.ang C:\tmp\report.json
& $AIM -v -log -script C:\tmp\riyadh_aimsun_e2e\export_ang_geometry.py C:\tmp\out.ang C:\tmp\exp
& $PY C:\tmp\riyadh_aimsun_e2e\measure_import.py C:\tmp\exp
```

Final models to inspect directly in the GUI:
`C:\tmp\riyadh_aimsun_e2e\riyadh_final.ang` (small),
`C:\tmp\riyadh_city_e2e\riyadh_city_final.ang` (full city).

---

## 8. Full trace (read if you dispute a number)

- `docs/2026-07-08_brief.md` — request + resolved context
- `docs/2026-07-08_recon_coverage.md` (+ `_recon_code.md`, `_recon_data.md`) — kernel-verified baseline
- `docs/2026-07-08_plan.md` (v1.1) — design + advisor revisions
- `docs/2026-07-08_approval.md` — decisions log + **every verification result** incl. full-city
- Skills: `.claude/skills/osm-aimsun-*` — the reusable how-to for data / geometry / import-verify

---

## 9. Top 10 things to break first (ranked)

> **2026-07-12 antagonist follow-up:** subagents were run against these findings.
> Repo-verifiable fixes landed for reverse-pair recognition/performance, road-type
> registration-vs-section-lane attribution, lane/speed default attribution,
> directional lane tags, deterministic merged-name selection, and row-level
> endpoint near-overlap evidence. Items requiring live Aimsun/Riyadh data remain
> open; see the follow-up record below.

### 9.A Antagonist follow-up record (2026-07-12)

Subagents were run against the ranked antagonist findings in this handoff. The
code changes below address the findings that can be fixed or instrumented from
the repo without a live Aimsun license, the Riyadh `.ang` files, or the original
city OSM extract.

| Finding | Result |
|---|---|
| 1 / 10: city reverse-pair no-op and `collapse_reverse_pairs` performance | `src/aperta/aimsun_gpkg_prep.py` now buckets candidates by canonical node pair + edge key, avoids the previous per-row `.iloc` main-loop pattern, and recognises densified reverse geometries via reversed-path Hausdorff distance after endpoint and length guards. Tests now prove true densified twins collapse, but swapped endpoints with non-reversed geometry remain preserved. A synthetic 100k-row sanity run collapsed 50k pairs in about 1.9s. This improves the repo-side recogniser, but the city no-op claim still needs the city GPKG/model rows. |
| 2: `setNbLanes(1)` might clobber section lane counts | `src/aperta/aimsun_road_types.py` now has `road_type_registrations()` with `nb_lanes_scope = "registration_only"` and tests proving source section `lanes` resolution is separate from the registration constant. This does not prove Aimsun's importer behavior in a live model; it prevents the repo code from conflating the two concepts. |
| 6 / 8: defaults and `lanes:forward/backward` visibility | Added lane/speed attribution helpers in `aimsun_road_types.py`: lane and speed values now can report `lanes`, `lanes:forward`, `lanes:backward`, `lanes:forward+lanes:backward`, `maxspeed`, or `default:<highway>`. Dual-direction links can sum forward/backward lane tags when total `lanes` is absent. This gives the next city audit the counters needed to quantify defaulted values. |
| 7: arbitrary merged-name selection | `src/aperta/osm_to_aimsun_gpkg.py` now uses `resolve_merged_name()` instead of first-list-item selection. The rule prefers nonblank names from the highest-priority highway class, then longer source geometry, then deterministic lexical fallback; tests cover primary-over-service selection, same-class length tiebreak, Arabic preservation, and `ref` fallback. |
| 5 / 9: endpoint overlap and turning validity need row-level evidence | `src/aperta/aimsun_geometry_quality.py` now includes `endpoint_near_overlap_details()`, returning concrete feature/endpoint pairs and distances instead of aggregate overlap counts only. This supports the requested junction-level attack; actual Riyadh proof still requires exported candidate/reference layers. |

Still open because they need external evidence:

- 3: Repo-alone full model reproduction is still not closed. Some reusable pieces
  are in `examples/aimsun_gpkg_import/` and the library modules, but the original
  full-city first-stage PBF driver and live Aimsun network-import runner are not
  fully versioned as a one-command reproducible pipeline.
- 4: I6 remains a passive `bridge` / `tunnel` / `level` attribute solution unless
  a live Aimsun review proves those attributes satisfy the deliverable. No code
  here creates true z-geometry or grade-separated control logic.
- 5: Whether 10m consolidation merges distinct Riyadh intersections still needs
  the city GPKG/model and a tolerance sweep over real junctions.
- 7: Wrong-name frequency and blank-name rate still need the city links before
  and after consolidation. The resolver prevents one known arbitrary behavior;
  it does not quantify the historical output.
- 9: Turning validity still needs Aimsun-exported turnings from the `.ang`; the
  repo can provide comparison metrics, not prove all generated turnings.
- A live compatibility question remains for the UTF-8 default: no in-repo test can
  prove that no downstream consumer relied on `System` codec behavior.

Verification from this pass:

```powershell
$env:PYTHONPATH='src'
& 'C:\Users\jean-noel.diltoer\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' `
  -m unittest `
  tests.test_aimsun_gpkg_prep `
  tests.test_aimsun_road_types `
  tests.test_aimsun_geometry_quality `
  tests.test_osm_link_attrs `
  tests.test_osm_to_aimsun_gpkg.GraphToGpkgFramesPassthroughTestCase `
  tests.test_osm_to_aimsun_gpkg.ResolveMergedNameTestCase
# Ran 107 tests in 0.075s - OK

& 'C:\Users\jean-noel.diltoer\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' `
  -m py_compile `
  src\aperta\aimsun_gpkg_prep.py `
  src\aperta\aimsun_road_types.py `
  src\aperta\aimsun_geometry_quality.py `
  src\aperta\osm_to_aimsun_gpkg.py `
  tests\test_aimsun_gpkg_prep.py `
  tests\test_aimsun_road_types.py `
  tests\test_aimsun_geometry_quality.py `
  tests\test_osm_to_aimsun_gpkg.py
# OK
```

Attempted broader test command:

```powershell
$env:PYTHONPATH='src'
& 'C:\Users\jean-noel.diltoer\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' `
  -m unittest `
  tests.test_aimsun_gpkg_prep `
  tests.test_aimsun_road_types `
  tests.test_aimsun_geometry_quality `
  tests.test_osm_to_aimsun_gpkg `
  tests.test_osm_link_attrs
```

This ran 116 tests but the nine derive-path tests in
`tests.test_osm_to_aimsun_gpkg.DeriveAimsunLinksNodesFromOsmGraphTestCase`
errored before assertions because this runtime does not have optional `osmnx`
installed. The non-OSMnx subset above is the passing verification for this pass.

1. §4.2 — independently prove/disprove "city I2 dedup no-op is correct" (biggest assumption).
2. §4.3 — does `setNbLanes(1)` on road-type registration clobber real lane counts?
3. §6 — reproduce a model from the **repo alone** (you can't — tooling is in `C:\tmp`).
4. §4.5 — is I6 real grade separation or an inert `level` column? (probably inert)
5. §4.1 — find a junction where 10m consolidation merges two distinct intersections.
6. §5 — quantify how many links ride on defaults vs real OSM lanes/speed.
7. §4.4 — wrong name kept at a merge; blank-name rate.
8. §5 — `lanes:forward/backward` ignored → capacity error after two-way collapse.
9. §4.1 — verify turnings are still valid after consolidation.
10. §6 — vectorize `collapse_reverse_pairs`; measure at 1M edges.
