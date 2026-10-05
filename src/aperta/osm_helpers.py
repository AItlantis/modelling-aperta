"""
Helpers for downloading and categorizing OpenStreetMap data via osmnx.

Two concerns, separated:

1. **Categorized POI downloads** — accessibility analyses typically classify
   OSM features into user-defined categories (`groceries`, `schools`, …) that
   may bundle multiple OSM `tag:value` pairs, optionally with per-pair
   weights (a `convenience` shop might count as 0.5 of a `supermarket` for
   the `groceries` category). `fetch_pois` automates the full pipeline:
   build the OSM tag query from the category map, download via osmnx, tag
   each feature with per-category count + weighted-count columns, drop
   features matching no category.

2. **Network downloads** — `fetch_network` / `fetch_road_network_components`
   wrap `osmnx.graph_from_polygon` + `osmnx.project_graph` so the standard
   "fetch in EPSG:4326, project to a metric CRS" pattern is one line.

3. **Traffic signals** — `fetch_traffic_signals` downloads OSM nodes tagged
   `highway=traffic_signals` within a polygon and returns them as a
   GeoDataFrame.

Categorization without download (when POIs come from another source —
cached, a different provider, etc.) is also exposed as `categorize_pois`.

`osmnx` is an optional dependency (`aperta[osm]` or `aperta[examples]`);
calls to `fetch_*` import it lazily and raise a helpful error if missing.

Example category map::

    POI_CATEGORIES = {
        'groceries': [
            ('shop:supermarket', 1.0),
            ('shop:convenience', 0.5),
            ('shop:bakery',      0.5),
        ],
        'education_school': [('amenity:school', 1.0)],
        'transit_rail':     [('railway:station', 3), ('railway:halt', 1)],
    }

    pois = osm_helpers.fetch_pois(
        polygon=dest_polygon, polygon_crs='EPSG:2056',
        category_map=POI_CATEGORIES, target_crs='EPSG:2056',
    )
    # pois now has columns: geometry, name, amenity, shop, railway, ...
    # plus per-category columns: groceries, groceries_weight,
    # education_school, education_school_weight, transit_rail, transit_rail_weight.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

import geopandas as gpd
import networkx as nx
import shapely.geometry.base
from shapely.geometry import box

# A category map: `{user_category -> [(osm_tag_pair, weight), ...]}`
# where `osm_tag_pair` is a `'key:value'` string like `'shop:supermarket'`.
CategoryMap = dict[str, list[tuple[str, float]]]


# ---------------------------------------------------------------------------
# Pure logic — no network access
# ---------------------------------------------------------------------------


def osm_tag_query_for_categories(category_map: CategoryMap) -> dict[str, bool | str | list[str]]:
    """Build the osmnx `tags=` argument from a category map.

    Unions every `key:value` pair across all categories and groups by key.
    The result is the minimal query that returns *every* feature any
    category could match.

    Args:
        category_map: `{user_category -> [(tag_pair, weight), ...]}` where
            `tag_pair` is a `'key:value'` string.

    Returns:
        `{osm_tag_key -> [values, ...]}` with values sorted (deterministic
        for caching / hashing). Pass directly as the `tags` argument to
        `osmnx.features_from_polygon` / `osmnx.features_from_place`.
    """
    out: dict[str, set[str]] = {}
    for tags in category_map.values():
        for tag_pair, _weight in tags:
            if ":" not in tag_pair:
                raise ValueError(
                    f"Tag pair {tag_pair!r} must be 'key:value' (e.g. 'shop:supermarket')."
                )
            key, value = tag_pair.split(":", 1)
            out.setdefault(key, set()).add(value)
    return {k: sorted(v) for k, v in out.items()}


def bbox_to_polygon(north: float, south: float, east: float, west: float):
    """Build an EPSG:4326 shapely polygon from north/south/east/west bounds."""
    if north < south:
        raise ValueError("`north` must be greater than or equal to `south`.")
    if east < west:
        raise ValueError("`east` must be greater than or equal to `west`.")
    return box(west, south, east, north)


def categorize_pois(
    pois: gpd.GeoDataFrame,
    category_map: CategoryMap,
    *,
    weight_suffix: str = "_weight",
    drop_unmatched: bool = True,
) -> gpd.GeoDataFrame:
    """Add per-category count + weighted-count columns to a POI GeoDataFrame.

    For each `(category, [(tag:value, weight), …])` entry, two new columns
    are appended:

    - **`{category}`** (int): number of listed `(tag:value)` pairs this row
      matches. Usually 0 or 1; can be ≥ 2 if multiple of the listed pairs
      match for one feature (a feature with both `amenity=school` and
      `school=primary` for a `schools` category that lists both).
    - **`{category}{weight_suffix}`** (float): sum of weights across all
      matching pairs. Equal to the count if every weight is 1.

    Features matching no category at all are dropped if
    `drop_unmatched=True` (the typical case — saves carrying around OSM
    features that aren't of interest).

    Args:
        pois: GeoDataFrame containing the OSM tag columns referenced by
            `category_map` (e.g. `amenity`, `shop`, `leisure`). Tags missing
            from the DataFrame are silently treated as never-matching, so
            partial input works.
        category_map: `{category -> [(tag:value, weight), …]}`.
        weight_suffix: suffix for the per-category weight column. Default
            `'_weight'`. Set to e.g. `'_w'` for shorter columns.
        drop_unmatched: drop rows matching no listed `(tag:value)` pair.
            Default `True`.

    Returns:
        A copy of `pois` with two new columns per category. Original
        columns + index preserved.
    """
    pois = pois.copy()
    count_cols: list[str] = []
    for category, tags in category_map.items():
        weight_col = f"{category}{weight_suffix}"
        if category in pois.columns or weight_col in pois.columns:
            raise ValueError(
                f"Category {category!r} would overwrite an existing column "
                f"(have {category!r} / {weight_col!r}). Rename the category "
                f"or use a different `weight_suffix`."
            )
        pois[category] = 0
        pois[weight_col] = 0.0
        for tag_pair, weight in tags:
            key, value = tag_pair.split(":", 1)
            if key not in pois.columns:
                continue
            match = pois[key] == value
            pois.loc[match, category] += 1
            pois.loc[match, weight_col] += float(weight)
        count_cols.append(category)
    if drop_unmatched and count_cols:
        any_match = pois[count_cols].sum(axis=1) > 0
        pois = pois[any_match]
    return pois


def _require_osmnx():
    """Import osmnx lazily with a helpful error if it is unavailable."""
    try:
        import osmnx as ox
    except ImportError as exc:  # pragma: no cover - exercised via unit tests
        raise ImportError(
            "`osmnx` is required for this helper. Install `aperta[osm]` to enable it."
        ) from exc
    extend_osmnx_useful_tags(ox)
    return ox


#: Way tags osmnx must retain for the GPKG schema (PT lanes, HGV, directional lanes).
_EXTRA_WAY_TAGS: tuple[str, ...] = (
    "lanes:forward", "lanes:backward", "turn:lanes", "change:lanes", "surface", "layer",
    "hgv", "access:hgv", "hgv:lanes", "hgv:lanes:forward", "hgv:lanes:backward",
    "bus", "psv", "busway", "busway:left", "busway:right", "busway:both",
    "bus:lanes", "bus:lanes:forward", "bus:lanes:backward",
    "psv:lanes", "psv:lanes:forward", "psv:lanes:backward",
    "lanes:bus", "lanes:bus:forward", "lanes:bus:backward",
    "lanes:psv", "lanes:psv:forward", "lanes:psv:backward",
    "oneway:bus", "oneway:psv",
    "access:lanes", "access:lanes:forward", "access:lanes:backward",
)
#: Node tags osmnx must retain for signalised-junction / roundabout counting.
_EXTRA_NODE_TAGS: tuple[str, ...] = (
    "highway", "crossing", "traffic_signals:direction", "junction",
)


def extend_osmnx_useful_tags(ox) -> None:
    """Idempotently extend ``ox.settings.useful_tags_way``/``useful_tags_node``.

    osmnx drops every OSM tag outside these lists, so without this the raw
    (osmnx) derive path could not see ``hgv``, ``bus:lanes``/``lanes:bus``
    families or node ``crossing``/``traffic_signals:direction``.
    """
    settings = getattr(ox, "settings", None)
    if settings is None:
        return
    for attr, extra in (("useful_tags_way", _EXTRA_WAY_TAGS), ("useful_tags_node", _EXTRA_NODE_TAGS)):
        current = list(getattr(settings, attr, None) or [])
        merged = current + [tag for tag in extra if tag not in current]
        if merged != current:
            setattr(settings, attr, merged)


def _polygon_to_4326(
    polygon: shapely.geometry.base.BaseGeometry,
    polygon_crs: str,
) -> shapely.geometry.base.BaseGeometry:
    return gpd.GeoSeries([polygon], crs=polygon_crs).to_crs("EPSG:4326").iloc[0]


def _resolve_query_polygon(
    polygon: shapely.geometry.base.BaseGeometry | None,
    polygon_crs: str | None,
    *,
    north: float | None = None,
    south: float | None = None,
    east: float | None = None,
    west: float | None = None,
) -> shapely.geometry.base.BaseGeometry:
    if polygon is not None:
        if polygon_crs is None:
            return polygon
        return _polygon_to_4326(polygon, polygon_crs)
    if None not in (north, south, east, west):
        return bbox_to_polygon(north=north, south=south, east=east, west=west)
    raise ValueError(
        "Provide either `polygon` + `polygon_crs` or all four bbox bounds "
        "(`north`, `south`, `east`, `west`)."
    )


# ---------------------------------------------------------------------------
# End-to-end fetchers — require osmnx
# ---------------------------------------------------------------------------


def fetch_pois(
    polygon: shapely.geometry.base.BaseGeometry,
    polygon_crs: str,
    category_map: CategoryMap,
    *,
    target_crs: str | None = None,
    use_centroid: bool = True,
    weight_suffix: str = "_weight",
    drop_unmatched: bool = True,
) -> gpd.GeoDataFrame:
    """Fetch OSM POIs within `polygon` and tag them with category columns.

    End-to-end pipeline:
      1. Reproject `polygon` to EPSG:4326 for the osmnx query.
      2. Build the OSM tag query via `osm_tag_query_for_categories`.
      3. Call `osmnx.features_from_polygon`.
      4. Drop non-Point/Polygon geometries (lines, etc.).
      5. (Optional) reduce polygon footprints to point centroids.
      6. (Optional) reproject to `target_crs`.
      7. Categorize via `categorize_pois`.

    Args:
        polygon: shapely polygon (or multipolygon) describing the fetch area.
        polygon_crs: CRS of `polygon` (e.g. `'EPSG:2056'`).
        category_map: `{category -> [(tag:value, weight), …]}`.
        target_crs: optional CRS to project the result to. `None` keeps the
            EPSG:4326 of the OSM source.
        use_centroid: reduce polygon footprints to point centroids. Centroid
            is computed in `target_crs` if given (geometrically meaningful)
            else in EPSG:4326 (warns).
        weight_suffix, drop_unmatched: as in `categorize_pois`.

    Returns:
        GeoDataFrame indexed by OSM ID with the original OSM tag columns
        plus per-category count + weight columns.
    """
    ox = _require_osmnx()

    polygon_4326 = _polygon_to_4326(polygon, polygon_crs)
    tags_query = osm_tag_query_for_categories(category_map)
    raw = ox.features_from_polygon(polygon_4326, tags=tags_query)
    raw = raw[raw.geometry.type.isin(["Point", "Polygon", "MultiPolygon"])]
    if target_crs is not None:
        raw = raw.to_crs(target_crs)
    if use_centroid:
        # Now (after the optional reprojection) centroid is computed in
        # target_crs (typically metric) — geometrically meaningful.
        raw = raw.copy()
        raw["geometry"] = raw.geometry.centroid
    return categorize_pois(
        raw,
        category_map,
        weight_suffix=weight_suffix,
        drop_unmatched=drop_unmatched,
    )


def fetch_network(
    polygon: shapely.geometry.base.BaseGeometry,
    polygon_crs: str,
    network_type: str,
    *,
    target_crs: str | None = None,
    simplify: bool = True,
) -> nx.MultiDiGraph:
    """Fetch an OSM network within `polygon` and project to `target_crs`.

    One-line wrapper around `osmnx.graph_from_polygon` + `project_graph`.
    Removes the standard reproject-polygon-to-4326, fetch, reproject-graph
    boilerplate.

    Args:
        polygon: shapely polygon describing the fetch area.
        polygon_crs: CRS of `polygon`.
        network_type: passed through to `osmnx.graph_from_polygon` —
            `'walk'`, `'bike'`, `'drive'`, `'all'`, `'all_public'`, etc.
        target_crs: optional CRS to project the resulting graph to. `None`
            keeps EPSG:4326.
        simplify: passed through. `True` (default) consolidates degree-2
            nodes — usually what you want for routing.

    Returns:
        `networkx.MultiDiGraph`. Nodes carry `x` / `y` attributes in
        `target_crs` (or EPSG:4326 if no target).
    """
    ox = _require_osmnx()

    polygon_4326 = _polygon_to_4326(polygon, polygon_crs)
    graph = ox.graph_from_polygon(
        polygon_4326,
        network_type=network_type,
        simplify=simplify,
    )
    if target_crs is not None:
        graph = ox.project_graph(graph, to_crs=target_crs)
    return graph


def fetch_road_network_components(
    polygon: shapely.geometry.base.BaseGeometry | None = None,
    polygon_crs: str | None = None,
    network_type: str = "drive",
    *,
    north: float | None = None,
    south: float | None = None,
    east: float | None = None,
    west: float | None = None,
    target_crs: str | None = None,
    simplify: bool = True,
):
    """Fetch an OSM road network and return its connected components.

    This is a thin wrapper around `osmnx.graph_from_polygon` that preserves
    disconnected components via `retain_all=True`. Use when the caller wants
    the full road graph inside the area of interest, not just the largest
    connected subgraph. Returns the full graph plus component subgraphs sorted
    largest-first by node count.
    """
    ox = _require_osmnx()

    polygon_4326 = _resolve_query_polygon(
        polygon,
        polygon_crs,
        north=north,
        south=south,
        east=east,
        west=west,
    )
    graph = ox.graph_from_polygon(
        polygon_4326,
        network_type=network_type,
        simplify=simplify,
        retain_all=True,
    )
    if target_crs is not None:
        graph = ox.project_graph(graph, to_crs=target_crs)
    if graph.is_directed():
        component_nodes = nx.weakly_connected_components(graph)
    else:
        component_nodes = nx.connected_components(graph)
    components = [
        graph.subgraph(nodes).copy()
        for nodes in sorted(component_nodes, key=len, reverse=True)
    ]
    return graph, components


def fetch_traffic_signals(
    polygon: shapely.geometry.base.BaseGeometry | None = None,
    polygon_crs: str | None = None,
    *,
    north: float | None = None,
    south: float | None = None,
    east: float | None = None,
    west: float | None = None,
    target_crs: str | None = None,
):
    """Fetch OSM traffic-signal nodes inside `polygon`.

    Returns a GeoDataFrame of OSM nodes tagged `highway=traffic_signals`.
    The result is optionally reprojected to `target_crs`.
    """
    ox = _require_osmnx()

    polygon_4326 = _resolve_query_polygon(
        polygon,
        polygon_crs,
        north=north,
        south=south,
        east=east,
        west=west,
    )
    signals = ox.features_from_polygon(
        polygon_4326,
        tags={"highway": ["traffic_signals"]},
    )
    if "geometry" in signals.columns:
        signals = signals[signals.geometry.type == "Point"]
    if target_crs is not None:
        signals = signals.to_crs(target_crs)
    return signals


# Minimum intersection area (m²) for a tile to be kept by `tile_polygon`.
# Promotes the guard `riyadh_city_tiled_prepare.py`'s `build_tiles` used to
# drop tiles that only sliver-overlap the boundary (e.g. a tile whose corner
# just clips the boundary edge) — those tiles would fetch a near-empty OSM
# graph for the cost of a full Overpass call.
_MIN_TILE_INTERSECTION_AREA_M2 = 1_000_000


def tile_polygon(polygon_projected, tile_size_m: float) -> list[dict]:
    """Cover `polygon_projected` with a `tile_size_m` grid, keeping only
    tiles that meaningfully overlap it.

    Promotes `build_tiles` from `riyadh_city_tiled_prepare.py`: large-area
    OSM fetches (a metro region, say) hit Overpass server-side size/time
    limits as one request, so the standard workaround is to tile the
    boundary into a grid of smaller bboxes and fetch + compose each tile's
    graph separately (see `fetch_network_tiled`).

    Args:
        polygon_projected: shapely (multi)polygon in a projected (metric) CRS
            — `tile_size_m` is interpreted in that CRS's units.
        tile_size_m: edge length of each square tile, in the same units as
            `polygon_projected`'s CRS (typically metres).

    Returns:
        List of `{"tile_id": int, "geometry": shapely.Polygon, "area_km2":
        float}` dicts, one per grid cell whose intersection with
        `polygon_projected` is non-empty and exceeds
        `_MIN_TILE_INTERSECTION_AREA_M2` (1 km²). `tile_id` is a dense
        0-based index in grid (x-major, then y) traversal order. `area_km2`
        is the *intersection* area (tile ∩ polygon), not the full tile area.
    """
    minx, miny, maxx, maxy = polygon_projected.bounds
    tiles: list[dict] = []
    tile_id = 0
    x = math.floor(minx / tile_size_m) * tile_size_m
    while x < maxx:
        y = math.floor(miny / tile_size_m) * tile_size_m
        while y < maxy:
            tile_geom = box(x, y, x + tile_size_m, y + tile_size_m)
            if tile_geom.intersects(polygon_projected):
                inter = tile_geom.intersection(polygon_projected)
                if not inter.is_empty and inter.area > _MIN_TILE_INTERSECTION_AREA_M2:
                    tiles.append(
                        {
                            "tile_id": tile_id,
                            "geometry": tile_geom,
                            "area_km2": inter.area / 1_000_000,
                        }
                    )
                    tile_id += 1
            y += tile_size_m
        x += tile_size_m
    return tiles


def _graph_from_bbox(ox, bounds: tuple[float, float, float, float], network_type: str):
    """`osmnx.graph_from_bbox` across the argument-order change between
    OSMnx versions (tuple `(west, south, east, north)` vs. positional
    `north, south, east, west`)."""

    west, south, east, north = bounds
    try:
        return ox.graph_from_bbox(
            (west, south, east, north),
            network_type=network_type,
            simplify=True,
            retain_all=True,
        )
    except TypeError:
        return ox.graph_from_bbox(
            north, south, east, west, network_type=network_type, simplify=True, retain_all=True
        )


def fetch_network_tiled(
    polygon: shapely.geometry.base.BaseGeometry,
    polygon_crs: str,
    *,
    network_type: str = "drive",
    tile_size_m: float = 10_000.0,
    target_crs: str | None = None,
    cache_dir: str | Path | None = None,
    on_tile_progress: Callable[[dict], None] | None = None,
) -> nx.MultiDiGraph:
    """Fetch a large-area OSM network tile-by-tile and compose it into one graph.

    Promotes `fetch_tiles` (+ its inner `graph_from_bbox`) from
    `riyadh_city_tiled_prepare.py`: covers `polygon` with a `tile_size_m` grid
    (via `tile_polygon`), fetches (or loads from `cache_dir`, if given) each
    tile's OSM graph, and composes every non-empty tile graph into one via
    `networkx.compose_all`. Per-tile progress/errors are reported through
    `on_tile_progress` (a plain callback) instead of writing a progress JSON
    file directly, so this stays a pure library function — callers that want
    the old JSON-progress-file behaviour can pass a callback that appends to
    a list and writes it out themselves.

    A tile that raises while fetching does not abort the whole call — its
    error is reported via `on_tile_progress` (`status: "error"`) and fetching
    continues with the remaining tiles, matching the source script's
    resilience against a single flaky Overpass request. The overall call
    only raises if *no* tile yielded a non-empty graph.

    Requires `osmnx` (`aperta[osm]`), imported lazily.

    Args:
        polygon: shapely (multi)polygon describing the fetch area.
        polygon_crs: CRS of `polygon` (e.g. `'EPSG:4326'`).
        network_type: passed through to `osmnx.graph_from_bbox` for every
            tile — `'drive'` (default), `'walk'`, `'bike'`, `'all'`, etc.
        tile_size_m: edge length of each square tile, in metres. Tiling
            happens in `target_crs` if given, else a default metric working
            CRS (`EPSG:3857`) used only for the grid math.
        target_crs: optional CRS to project the final composed graph to.
            `None` keeps OSMnx's native EPSG:4326.
        cache_dir: optional directory for per-tile `.graphml` caching. When
            given, an existing `tile_{tile_id:04d}.graphml` is loaded instead
            of re-fetching, and newly-fetched tiles are saved there — the
            same "first run hits Overpass, later runs are fast" pattern the
            source script used, without hardcoding a path.
        on_tile_progress: optional callback invoked once per tile with a
            `{"tile_id", "index", "tile_count", "bounds_wgs84", "status",
            ...}` dict (`status` is `"loaded"`, `"fetched"`, or `"error"`;
            `"error"` reports also carries the exception `repr`).

    Returns:
        `networkx.MultiDiGraph` — the composed tile graphs, reprojected to
        `target_crs` if given.

    Raises:
        ValueError: `polygon` produced no tiles (check `tile_size_m` and the
            polygon's extent).
        RuntimeError: no tile yielded a non-empty graph.
    """
    ox = _require_osmnx()

    tiling_crs = target_crs if target_crs is not None else "EPSG:3857"
    polygon_projected = gpd.GeoSeries([polygon], crs=polygon_crs).to_crs(tiling_crs).iloc[0]
    tiles = tile_polygon(polygon_projected, tile_size_m)
    if not tiles:
        raise ValueError(
            "`polygon` produced no tiles — check `tile_size_m` and `polygon`'s extent."
        )
    tile_bounds_wgs84 = gpd.GeoSeries(
        [tile["geometry"] for tile in tiles], crs=tiling_crs
    ).to_crs("EPSG:4326")

    cache_path = Path(cache_dir) if cache_dir is not None else None
    if cache_path is not None:
        cache_path.mkdir(parents=True, exist_ok=True)

    graphs = []
    for index, (tile, bounds_geom) in enumerate(zip(tiles, tile_bounds_wgs84, strict=True), 1):
        bounds_wgs84 = tuple(map(float, bounds_geom.bounds))
        graphml_path = (
            cache_path / f"tile_{tile['tile_id']:04d}.graphml" if cache_path is not None else None
        )
        report: dict = {
            "tile_id": tile["tile_id"],
            "index": index,
            "tile_count": len(tiles),
            "bounds_wgs84": bounds_wgs84,
        }
        try:
            if graphml_path is not None and graphml_path.exists():
                graph = ox.load_graphml(graphml_path)
                report["status"] = "loaded"
            else:
                graph = _graph_from_bbox(ox, bounds_wgs84, network_type)
                if graphml_path is not None:
                    ox.save_graphml(graph, graphml_path)
                report["status"] = "fetched"
            report["nodes"] = graph.number_of_nodes()
            report["edges"] = graph.number_of_edges()
            if graph.number_of_nodes() > 0:
                graphs.append(graph)
        except Exception as exc:  # reported via on_tile_progress; other tiles still proceed
            report["status"] = "error"
            report["error"] = repr(exc)
        if on_tile_progress is not None:
            on_tile_progress(report)

    if not graphs:
        raise RuntimeError("No OSM tile graphs were fetched for the requested polygon.")
    graph = nx.compose_all(graphs)
    if target_crs is not None:
        graph = ox.project_graph(graph, to_crs=target_crs)
    return graph
