# OSM + INSEE Migration Plan for Aperta

## Summary

Build v1 as a small `aperta[insee]` extension plus one France-focused example, preserving Aperta's current pure-function design. The implementation should use OSM for networks and POIs, INSEE Melodi for maintained local statistical datasets, then convert both into the existing `cells -> zones -> OD -> accessibility` workflow.

Keep this document internal under `docs/dev`. Do not add `docs/dev` to Sphinx navigation unless explicitly requested later.

## Repository Fit

Aperta is currently a pure Python library with algorithm modules that accept plain `networkx`, `pandas`, `geopandas`, and `numpy` objects. It has optional extras for external data providers and heavy dependencies, for example `osm`, `topo`, and `h3`. The INSEE work should follow that pattern: small helper functions, lazy optional imports, no global project state, no filesystem cache, and no orchestration framework.

The existing workflow already has the right integration points:

- `osm_helpers.fetch_network()` and `osm_helpers.fetch_pois()` fetch OSM networks and categorized POIs.
- `geo_processing.build_h3_grid()` creates analysis cells.
- `geo_mapping` maps points and polygons between geographic layers.
- `network_snap.snap_to_network_nodes()` links cells and zones to routable OSM nodes.
- `od_pairs`, `routing`, and `accessibility` compute OD costs and accessibility outputs.

## INSEE API Target

Target INSEE Melodi first. The live INSEE API catalog identifies:

- `Melodi` v1.13.1 at `https://api.insee.fr/melodi`, described as freely accessible without subscription with a 30 requests/minute limit.
- `Donnees locales` v1.2 at `https://api.insee.fr/donnees-locales`, marked by the portal as no longer updated, with local-data dissemination now integrated into Melodi.
- `API Sirene` v3.11 at `https://api.insee.fr/api-sirene/3.11`, which returns `401` without `X-INSEE-Api-Key-Integration` and should be treated as phase 2.

Confirmed Melodi endpoint families from official OpenAPI/docs:

- `GET /catalog/all` lists datasets.
- `GET /catalog/{id}` returns dataset metadata.
- `GET /data/{id}` returns filtered observations as JSON.
- `GET /data/{id}/to-csv` returns filtered CSV, with documented result limits.
- `GET /range/{id}` returns dimensions and allowed values.
- `GET /file/{idDataset}/{idFichier}` downloads dataset products.
- `GET /referentiel/geo_object` lists geographic object types.

A documented population example is `DS_POPULATIONS_REFERENCE`, with filters such as `GEO=DEP-44`. Live observations use shapes like:

```json
{
  "dimensions": {
    "GEO": "2025-DEP-44",
    "FREQ": "A",
    "TIME_PERIOD": "2023",
    "POPREF_MEASURE": "PTOT"
  },
  "measures": {
    "OBS_VALUE_NIVEAU": {"value": 1517043.0}
  }
}
```

Live format probes on 2026-07-02 confirm that `DS_POPULATIONS_REFERENCE` is suitable for tabular ingestion, but not sufficient by itself for geographic integration:

- `GET /data/DS_POPULATIONS_REFERENCE?GEO=DEP-44&maxResult=5&totalCount=true` returns top-level keys `identifier`, `observations`, `paging`, `publisher`, and `title`.
- Each observation has `dimensions` and `measures`; flattening produces long-form rows with columns such as `GEO`, `FREQ`, `TIME_PERIOD`, `POPREF_MEASURE`, and `OBS_VALUE_NIVEAU`.
- `DEP-44` returns three population-measure rows: `PTOT`, `PCAP`, and `PMUN`. For an Aperta-ready resident-population column, filter to `POPREF_MEASURE=PMUN` or pivot measures before joining. Do not sum raw rows because `PTOT = PMUN + PCAP`.
- Repeated query parameters work, for example `GEO=DEP-44&GEO=DEP-75`. Comma-separated values such as `POPREF_MEASURE=PTOT,PCAP` return `400`.
- `page=N` works and should be exposed explicitly. Do not rely on `paging.next`; compute page numbers from `paging.count` and `maxResult` when full pagination is added.
- Error responses are not guaranteed to have the observation shape. Use `raise_for_status()` or equivalent before flattening and surface clear errors for `400`, `401`, `403`, and `429`.
- `GET /range/DS_POPULATIONS_REFERENCE` returns structured `GEO` range objects with `code`, `id`, `iri`, `label`, and `type`, not just strings. Codes must remain strings because leading zeros and alphanumeric codes are valid, for example `DEP-02`, `COM-01053`, `DEP-2A`, `COM-2B025`, and `FRANCE-FM`.
- Melodi data endpoints and `/referentiel/geo_object` do not provide polygon geometries. The example cannot map INSEE data onto cells/zones until a boundary geometry source matching the Melodi geography vintage is selected.

## Implementation Plan

### 1. Add the Optional INSEE Extra

Add a new optional dependency group in `pyproject.toml`:

```toml
insee = ["requests>=2.28"]
```

Keep `requests` imported lazily inside INSEE helper functions, matching the current style used for OSM/topography dependencies.

### 2. Add `aperta.insee_helpers`

Create `src/aperta/insee_helpers.py` with these public functions:

- `fetch_melodi_catalog()`
- `fetch_melodi_dataset(dataset_id, filters, max_result=None, total_count=False, page=None, timeout=30)`
- `fetch_melodi_range(dataset_id)`
- `melodi_observations_to_frame(response, value_name="value")`
- `melodi_geo_code_parts(value)`
- `melodi_geo_range_to_frame(response)` or equivalent helper for structured `GEO` range values

Design requirements:

- Return plain Python objects or `pandas.DataFrame`.
- Accept an optional injectable HTTP session for tests.
- Preserve Melodi paging metadata in the returned raw response and/or `DataFrame.attrs`.
- Do not auto-follow pagination in v1. Add that later only behind an explicit `fetch_all=True` argument.
- Expose `page` now so callers can intentionally request page 2+ without bypassing the helper.
- Treat `filters` as `Mapping[str, str | Sequence[str]]` and convert it to request parameters that preserve repeated values, e.g. `GEO=DEP-44&GEO=DEP-75`.
- Reject or document comma-separated multi-value filters because the live API returns `400` for shapes such as `POPREF_MEASURE=PTOT,PCAP`.
- Call `raise_for_status()` or provide equivalent status handling before flattening. Surface `400`, `401`, `403`, and `429` with clear messages and preserve any `Retry-After` or JSON error payload where available.
- Raise clear errors for malformed Melodi geo codes.

`melodi_geo_code_parts()` should normalize values such as:

- `2025-DEP-44` -> `year=2025`, `geo_type=DEP`, `code=44`
- `2025-DEP-02` -> `year=2025`, `geo_type=DEP`, `code=02`
- `2025-COM-01053` -> `year=2025`, `geo_type=COM`, `code=01053`
- `2025-ARM-75101` -> `year=2025`, `geo_type=ARM`, `code=75101`
- `2025-DEP-2A` -> `year=2025`, `geo_type=DEP`, `code=2A`
- `2025-COM-2B025` -> `year=2025`, `geo_type=COM`, `code=2B025`
- `2025-FRANCE-FM` -> `year=2025`, `geo_type=FRANCE`, `code=FM`
- `IRIS` -> `year=None`, `geo_type=IRIS`, `code=None`

Return `code` as a string. Never cast it to an integer because leading zeros and alphanumeric Corsica/France codes are semantically significant.

`melodi_geo_range_to_frame()` should preserve at least:

- `id`, for example `2025-COM-01053`,
- `code`, for example `01053`,
- `geo_type`, from `type.code`,
- `label_fr` / `label_en` where present,
- `iri`.

### 3. Add a France OSM + INSEE Example

Add a lightweight example under `examples/` that demonstrates the integration without becoming a CLI or pipeline engine.

Suggested file:

- `examples/france_insee_osm/accessibility.py`

The example should:

- choose a small French study area,
- fetch an OSM network and POIs with existing `osm_helpers`; follow the current example convention of fetching `network_type="all"` and preparing a walk network with `routing_prep.prepare_network(..., "walk")` instead of directly relying on a raw walk graph,
- fetch INSEE Melodi population data such as `DS_POPULATIONS_REFERENCE`,
- flatten Melodi observations into a DataFrame,
- filter to a single population measure such as `POPREF_MEASURE=PMUN`, or pivot `POPREF_MEASURE` into separate columns before any join,
- join or map INSEE geographic data onto cells/zones only after selecting a boundary geometry source matching Melodi `2025-*` geography codes,
- snap cells/zones to OSM nodes,
- build OD pairs,
- compute travel times,
- compute cumulative accessibility.

Recommended live smoke slice for a small complete Melodi population sample:

```text
https://api.insee.fr/melodi/data/DS_POPULATIONS_REFERENCE
  ?GEO=COM-44109
  &GEO=COM-44143
  &GEO=COM-44190
  &FREQ=A
  &TIME_PERIOD=2023
  &POPREF_MEASURE=PMUN
  &maxResult=20
  &totalCount=true
```

The same query without `POPREF_MEASURE=PMUN` returns 9 rows, three communes times three measures. Use that shape only to test long-form flattening or measure pivoting.

Open geometry gate before making the example public:

- choose a boundary source for the same geography vintage as the Melodi `GEO` values, ideally 2025 commune or arrondissement-municipal polygons;
- prove every selected Melodi code joins exactly one polygon;
- decide whether those polygons are used directly as zones or whether population is allocated from polygons to H3 cells;
- assert population conservation after mapping, for example `sum(cells.population) == sum(zones.population) == sum(Melodi PMUN)`.

Keep the example explicit and script/notebook-friendly. Do not add local caching or hidden state in v1.

### 4. Keep SIRENE as Phase 2

Do not add SIRENE support in the first implementation pass. Add a section in the docs noting that SIRENE can enrich establishments/business opportunities later, but requires API-key handling via `X-INSEE-Api-Key-Integration`.

Phase 2 SIRENE support should include:

- explicit API key argument or environment-variable helper,
- no implicit global credential lookup in low-level functions,
- establishment query helpers for `siret` searches,
- careful handling of rate limits and `401`/`403` responses.

## Deferred INSEE Follow-Up Backlog

- Geometry integration: choose a 2025-compatible French boundary source for Melodi `GEO` codes, validate that every selected code joins exactly one polygon, then decide whether polygons are zones directly or are allocated into H3 cells. Add population-conservation tests before exposing the example as end-to-end.
- Pagination: keep v1 single-page by default. Add explicit `fetch_all=True` later, computing page numbers from `paging.count` and `maxResult` rather than relying on `paging.next`.
- SIRENE phase 2: add establishment/business opportunity helpers only after API-key handling is designed. Require explicit API key argument or environment-variable helper, support `X-INSEE-Api-Key-Integration`, and test `401`, `403`, `429`, and rate-limit metadata.

## Test Plan

Add unit tests in `tests/test_insee_helpers.py`.

Test response flattening:

- one observation with dimensions and one measure,
- observations with optional attributes,
- missing measure value,
- multiple measures,
- multiple long-form `POPREF_MEASURE` rows for one `GEO`,
- empty observations,
- response metadata copied into `DataFrame.attrs`.
- exact flattened columns for the population fixture: `GEO`, `FREQ`, `TIME_PERIOD`, `POPREF_MEASURE`, `OBS_VALUE_NIVEAU`.

Test geo parsing:

- `2025-DEP-44`,
- `2025-DEP-02`,
- `2025-COM-01053`,
- `2025-COM-75056`,
- `2025-ARM-75101`,
- `2025-DEP-2A`,
- `2025-COM-2B025`,
- `2025-FRANCE-FM`,
- `IRIS`,
- missing year with malformed hyphenated value,
- empty string,
- non-string value.
- codes are returned as strings, preserving leading zeros and letters.

Test `GEO` range flattening:

- range values preserve `id`, `code`, `geo_type`, labels, and `iri`,
- leading-zero codes such as `01053` remain strings,
- unsupported or malformed range objects fail clearly.

Test request construction without network calls:

- fake session captures URL, params, and timeout,
- repeated filter values become repeated query params,
- comma-separated multi-value filters are not generated by the helper,
- `max_result` maps to `maxResult`,
- `total_count=True` maps to `totalCount=true`,
- `page=2` maps to `page=2`,
- custom `base_url` is honored.
- HTTP errors call `raise_for_status()` or raise the helper's clear equivalent before flattening.
- `429` handling surfaces the API message and any retry metadata without silently sleeping.

Add one integration test skipped by default unless explicitly enabled by environment variable, for example:

```text
APERTA_RUN_INSEE_INTEGRATION=1
```

Integration endpoint:

```text
https://api.insee.fr/melodi/data/DS_POPULATIONS_REFERENCE?GEO=COM-44109&GEO=COM-44143&GEO=COM-44190&FREQ=A&TIME_PERIOD=2023&POPREF_MEASURE=PMUN&maxResult=20&totalCount=true
```

Expected integration assertions:

- response status is `200`;
- `paging.count == 3`;
- flattened frame has 3 rows;
- `GEO` values are `2025-COM-44109`, `2025-COM-44143`, and `2025-COM-44190`;
- all rows have `POPREF_MEASURE == "PMUN"`;
- `OBS_VALUE_NIVEAU` is numeric and non-null.

Optional live edge-case probes, still gated by the same environment variable:

- `GEO=DEP-02` succeeds and returns `2025-DEP-02`;
- `GEO=DEP-2` returns `400`;
- repeated filters work as repeated query parameters.

Do not include geometry integration in the live API test until the boundary source is chosen. Once selected, add a separate integration test that all selected Melodi `GEO` codes join exactly one polygon and population totals are conserved after cell/zone mapping.

Run:

```bash
python -m unittest discover -s tests -t .
```

## Documentation Plan

Keep this migration plan in `docs/dev/insee_osm_migration_plan.md`.

After implementation, add user-facing API documentation only if the helper module is accepted as public API:

- `docs/api/insee_helpers.md`
- one entry in `docs/api/index.md`
- a short README mention under optional extras

Do not publish the internal dev plan in Sphinx navigation unless requested.

## Assumptions and Defaults

- Scope is library helpers plus example, not a full pipeline CLI.
- INSEE Melodi is the v1 data target.
- Melodi `DS_POPULATIONS_REFERENCE` passes for tabular ingestion but does not provide geometries.
- End-to-end cells/zones integration is blocked until a 2025-compatible boundary geometry source is selected and validated.
- Resident-population examples should default to `POPREF_MEASURE=PMUN`; use `PTOT` only when total population, including population counted apart, is intentionally desired.
- Legacy `Donnees locales` is not implemented because the official portal marks it as no longer updated.
- SIRENE is deferred because it requires API-key authentication.
- No filesystem cache is added in v1.
- No automatic pagination is added in v1.
- No global credentials or project configuration are added in v1.

## Source Facts Checked

Official API facts were checked from:

- `https://portail-api.insee.fr/assets/config.json`
- `https://api-apimanager.insee.fr/portal/environments/DEFAULT/apis?size=100`
- `https://api-apimanager.insee.fr/portal/environments/DEFAULT/apis/a890b735-159c-4c91-90b7-35159c7c9126/pages/712a242a-9d5c-4675-aa24-2a9d5c4675c4?include=content`
- `https://api-apimanager.insee.fr/portal/environments/DEFAULT/apis/a890b735-159c-4c91-90b7-35159c7c9126/pages/ee625968-272a-4637-a259-68272aa63766?include=content`
