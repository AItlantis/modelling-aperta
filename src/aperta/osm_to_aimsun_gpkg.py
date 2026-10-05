"""Build Aimsun-import-ready GeoPackage link/node layers from OSM(nx) graphs.

Aimsun-free, pure Python (`osmnx` stays an optional, lazily-imported
dependency ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â see ``pyproject.toml``'s ``osm`` extra). This module is the
single home for the ``~80``-line row-build block that was duplicated, with
small hand-copied drift, across four OSM-to-Aimsun GeoPackage driver scripts
(``riyadh_city_tiled_prepare.py``, ``riyadh_small_prepare.py``,
``riyadh_small_build_full.py``, ``riyadh_city_consolidate.py``), plus the
delete-if-exists + ``to_file()`` x2 GeoPackage-writing pattern duplicated in
all five.

The link/node column schema below is not arbitrary ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â it is exactly what
``aimsun_import_save_riyadh_city.py``'s ``NetworkImporterConfiguration``
expects via ``setSectionEIDGisColumn("link_id")`` /
``setSectionNameGisColumn("name")`` / ``setFNodeGisColumn("from_node")`` /
``setTNodeGisColumn("to_node")`` / ``setSectionNBLanesGisColumn("lanes")`` /
``setSectionSpeedGisColumn("speed_kmh")`` /
``setSectionCapacityGisColumn("capacity")`` / ``setRoadTypeGisColumn("road_type")``
/ ``setSectionDirectionGisColumn("direction")`` (links) and
``setNodeIdGisColumn("node_id")`` / ``setNodeNameGisColumn("name")`` (nodes).
``aperta.aimsun_gpkg_import.default_json_mapping`` / ``validate_gpkg`` encode
the same contract from the Python side.

Two distinct GeoDataFrame builders live here, and they are **not**
interchangeable:

- :func:`derive_aimsun_links_nodes_from_osm_graph` ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â the **derive** path.
  Takes a *raw* OSMnx-shaped graph (edges carry raw OSM tags: ``highway``,
  ``lanes``, ``maxspeed``, ``oneway``, ``bridge``, ``tunnel``, ``layer``,
  ``name``/``ref``) and computes every Aimsun column from scratch: the
  road-type NAME via ``aimsun_road_types.map_osm_highway_to_aimsun`` (I3),
  lane/speed/direction parsing via ``osm_link_attrs`` (I1-era Wave-1 fixes),
  and the bridge/tunnel/level (I6) + node ``highway`` (I5) passthrough
  columns straight off the graph's OSM tags (not invented ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â the exact
  ``_yesish`` / level-from-layer logic ``riyadh_small_build_full.py``
  established).
- :func:`graph_to_gpkg_frames` ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â the **passthrough** path. Takes an
  *already-typed* graph (e.g. the output of :func:`gpkg_links_nodes_to_graph`,
  post node-consolidation) whose edges/nodes already carry resolved
  ``road_type`` / ``bridge`` / ``tunnel`` / ``level`` / ``highway`` values ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â
  it reads those columns as-is and does **not** call
  ``map_osm_highway_to_aimsun`` or any OSM-tag parsing. Promotes the rebuild
  loop in ``riyadh_city_consolidate.py`` (post-``consolidate_intersections``
  gpkg rewrite).

:func:`gpkg_links_nodes_to_graph` is the inverse of :func:`graph_to_gpkg_frames`
ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â promotes ``riyadh_city_consolidate.py``'s ``build_graph()``, letting a
saved links/nodes GeoPackage round-trip back into an
``aperta.network_processing.consolidate_intersections``-ready graph.
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
from shapely.geometry import LineString, Point

from aperta.aimsun_road_types import load_road_type_map, map_osm_highway_to_aimsun
from aperta.network_processing import largest_weakly_connected_subgraph
from aperta.osm_link_attrs import (
    DEFAULT_LANES_BY_HIGHWAY,
    DEFAULT_SPEED_KMH_BY_HIGHWAY,
    HGV_LANE_COLUMNS,
    HGV_LINK_COLUMNS,
    PT_WAY_COLUMNS,
    PT_WAY_RAW_COLUMNS,
    bus_lanes_count,
    ensure_linestring,
    first_osm_value,
    is_hgv_restricted,
    join_signal_directions,
    node_is_signalised,
    node_is_signalised_crossing,
    normalize_direction,
    normalize_highway,
    parse_lanes,
    parse_speed_kmh,
    raw_tag_text,
    resolve_speed_with_source,
    tag_text,
)

# Schema version of the nodes/links layers written by this module. Version 1
# (no marker) lacks is_signalised/hgv/speed_source/... ; readers must tolerate
# missing columns. See docs/platform/2026-10-05_qatar_tender_interfaces.md.
PSP_SCHEMA_VERSION = "2"

# Aimsun link/node column names ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â see module docstring for the
# `aimsun_import_save_riyadh_city.py` `setXxxGisColumn(...)` evidence.
LINK_ID_COLUMNS: tuple[str, ...] = (
    "link_id",
    "from_node",
    "to_node",
    "name",
    "road_type",
    "lanes",
    "speed_kmh",
    "capacity",
    "direction",
)
NODE_ID_COLUMNS: tuple[str, ...] = ("node_id", "name")

# Optional source attributes copied to Aimsun GIS attributes. They do not
# participate in the NetworkImporterConfiguration, but are required to review
# lane ordering and junction semantics after import.
GEOMETRY_REVIEW_LINK_COLUMNS: tuple[str, ...] = (
    "junction",
    "is_roundabout",
    "oneway",
    "ref",
    "lanes_forward",
    "lanes_backward",
    "turn_lanes",
    "change_lanes",
    "access",
    "surface",
)
GEOMETRY_REVIEW_NODE_COLUMNS: tuple[str, ...] = (
    "is_roundabout",
    "is_signalised",
    "signal_direction",
    "junction",
    "is_signalised_crossing",
)

# Link attributes added in schema version 2 (copied for KPI/tender reporting).
GEOMETRY_REVIEW_LINK_COLUMNS_V2: tuple[str, ...] = (
    "hgv",
    "hgv_restricted",
    "speed_source",
    "maxspeed_raw",
    "oneway_pair_id",
    "osm_way_id",
)

# OSM way attributes used to identify public-transport lanes and priority:
# PT_WAY_COLUMNS is defined once in aperta.osm_link_attrs and re-exported here.

_HIGHWAY_NAME_PRIORITY: dict[str, int] = {
    "motorway": 90,
    "motorway_link": 89,
    "trunk": 80,
    "trunk_link": 79,
    "primary": 70,
    "primary_link": 69,
    "secondary": 60,
    "secondary_link": 59,
    "tertiary": 50,
    "tertiary_link": 49,
    "residential": 40,
    "unclassified": 35,
    "living_street": 30,
    "service": 20,
    "road": 10,
}


def _yesish(value: Any) -> bool:
    """OSM `bridge`/`tunnel` truthiness (I6): promotes `_yesish` from
    `riyadh_small_build_full.py`, generalized to list-valued tags via
    `first_osm_value`.
    """

    resolved = first_osm_value(value)
    return resolved is not None and str(resolved).lower() in {"yes", "true", "1", "viaduct"}


def _level_from(bridge: Any, tunnel: Any, layer: Any) -> int:
    """OSM `layer` if present, else +1 bridge / -1 tunnel / 0 (I6).

    Promotes `_level_from` from `riyadh_small_build_full.py` verbatim.
    """

    layer_value = first_osm_value(layer)
    if layer_value is not None:
        try:
            return int(float(str(layer_value)))
        except ValueError:
            pass
    if _yesish(bridge):
        return 1
    if _yesish(tunnel):
        return -1
    return 0


def resolve_merged_name(
    name: Any,
    *,
    ref: Any = None,
    highway: Any = None,
    length: Any = None,
) -> str:
    """Choose a deterministic section name from scalar or merged OSM tags.

    OSMnx can emit list-valued tags when it consolidates/merges edges. Taking
    the first name is order-dependent and can preserve a service-road name over
    the arterial it merged into. This resolver prefers nonblank names attached
    to the highest-priority highway class, then longer source geometry, then a
    lexical fallback. ``ref`` is used only when no nonblank name exists.
    """

    name_values = _as_list(name)
    ref_values = _as_list(ref)
    highway_values = _as_list(highway)
    length_values = _as_list(length)

    candidates: list[tuple[int, float, str, str]] = []
    for index, raw_name in enumerate(name_values):
        text = _clean_name_text(raw_name)
        if not text:
            continue
        highway_text = str(_value_at(highway_values, index, "")).strip().lower()
        priority = _HIGHWAY_NAME_PRIORITY.get(highway_text, 0)
        candidates.append((priority, _float_at(length_values, index), text.casefold(), text))

    if candidates:
        return max(candidates)[3]

    refs = sorted(
        {
            ref_text
            for raw_ref in ref_values
            if (ref_text := _clean_name_text(raw_ref))
        },
        key=str.casefold,
    )
    return refs[0] if refs else ""


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    if value is None:
        return []
    return [value]


def _value_at(values: list[Any], index: int, default: Any) -> Any:
    if not values:
        return default
    if index < len(values):
        return values[index]
    return values[0]


def _float_at(values: list[Any], index: int) -> float:
    value = _value_at(values, index, 0.0)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _clean_name_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"", "nan", "none"} else text


def _tag_text(value: Any) -> str:
    """Resolve an optional OSM tag to a stable scalar GIS attribute."""

    return tag_text(value)


_NODE_SIGNAL_KEYS: tuple[str, ...] = (
    "is_signalised", "signal_direction", "junction", "is_signalised_crossing",
)


def _node_signal_fields(data: Any) -> tuple[int, str, str, int]:
    """``(is_signalised, signal_direction, junction, is_signalised_crossing)`` from node attributes.

    Reads either the raw OSM tags (``highway``/``crossing``/
    ``traffic_signals:direction``) or already-resolved columns (after merging
    or a GPKG round trip); an existing truthy ``is_signalised`` wins.
    """

    signalised = node_is_signalised(
        data.get("highway"), data.get("crossing"), data.get("is_signalised")
    )
    direction = join_signal_directions(
        [data.get("signal_direction"), data.get("traffic_signals:direction")]
    )
    crossing = node_is_signalised_crossing(
        data.get("crossing"), data.get("is_signalised_crossing")
    )
    return signalised, direction, _tag_text(data.get("junction")), crossing


def _link_tag_columns(get: Any) -> dict[str, Any]:
    """PT/HGV link columns from a ``key -> value`` getter (raw tags or columns)."""

    pt_tags = {column: _tag_text(get(column)) for column in PT_WAY_RAW_COLUMNS}
    hgv = _tag_text(get("hgv"))
    restricted = get("hgv_restricted")
    if restricted is None or tag_text(restricted) == "":
        restricted_value = is_hgv_restricted(hgv, get("access:hgv"))
    else:
        try:
            restricted_value = int(float(tag_text(restricted)) != 0)
        except ValueError:
            restricted_value = int(tag_text(restricted).lower() in {"true", "yes"})
    return {
        **pt_tags,
        "bus_lanes_count": bus_lanes_count(pt_tags),
        "hgv": hgv,
        "hgv_restricted": restricted_value,
        **{column: _tag_text(get(column)) for column in HGV_LANE_COLUMNS},
    }


def _optional_lane_count(value: Any) -> int | None:
    """Parse a directional lane tag without inventing a fallback value."""

    text = _tag_text(value)
    if not text:
        return None
    try:
        return max(1, int(float(text.replace(";", "|").replace(",", "|").split("|")[0])))
    except ValueError:
        return None


def derive_aimsun_links_nodes_from_osm_graph(
    graph: nx.MultiDiGraph,
    *,
    target_crs: str,
    road_type_map: dict[str, str] | None = None,
    speed_defaults: dict[str, float] | None = None,
    lane_defaults: dict[str, int] | None = None,
    keep_largest_component: bool = True,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Derive Aimsun-import-ready nodes/links GeoDataFrames from a raw OSM graph.

    The **derive** path (see module docstring): `graph` is a raw OSMnx-shaped
    `MultiDiGraph` whose edges carry raw OSM tags. This function projects it,
    optionally trims it to its largest weakly-connected component, and builds
    every Aimsun column from those raw tags ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â promoting the row-build loop in
    `riyadh_small_build_full.py` (the most complete "all fixes except I1"
    variant): I3 road-type mapping, Wave-1 lane/speed/direction parsing, and
    I5 (node `highway`) / I6 (link `bridge`/`tunnel`/`level`) passthrough
    columns.

    Requires `osmnx` (`aperta[osm]`), imported lazily.

    Args:
        graph: raw OSMnx `MultiDiGraph`. Nodes need `x`/`y` (in the graph's
            current CRS, per `graph.graph.get("crs")`); edges may carry any
            of the OSM tags `highway`, `lanes`, `maxspeed`, `oneway`, `name`,
            `ref`, `bridge`, `tunnel`, `layer` (all optional, all handled
            list-or-scalar via `osm_link_attrs`).
        target_crs: CRS to project `graph` into before building the output
            GeoDataFrames (e.g. a UTM/local metric CRS ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â Aimsun import wants
            metric units).
        road_type_map: `{osm_highway: aimsun_road_type_name}` map for I3.
            Defaults to `aimsun_road_types.load_road_type_map()`.
        speed_defaults: highway-keyed km/h fallback for unparseable/missing
            `maxspeed`. Defaults to `osm_link_attrs.DEFAULT_SPEED_KMH_BY_HIGHWAY`.
        lane_defaults: highway-keyed fallback lane count for unparseable/missing
            `lanes`. Defaults to `osm_link_attrs.DEFAULT_LANES_BY_HIGHWAY`.
        keep_largest_component: if True (default), trims the projected graph
            to its largest weakly-connected component
            (`network_processing.largest_weakly_connected_subgraph`) before
            building the output ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â an Aimsun import of a disconnected network
            is rarely useful and the largest component is what every source
            driver script kept.

    Returns:
        `(nodes_gdf, links_gdf)`. `nodes_gdf` has columns `node_id`, `name`,
        `highway` (I5 passthrough, `""` when absent). `links_gdf` has columns
        `link_id`, `from_node`, `to_node`, `name`, `road_type`, `osm_highway`,
        `lanes`, `speed_kmh`, `capacity`, `direction`, `bridge`, `tunnel`,
        `level` (I6 passthrough). Both carry a `geometry` column in
        `target_crs`.
    """
    import osmnx as ox

    resolved_road_type_map = road_type_map if road_type_map is not None else load_road_type_map()
    resolved_speed_defaults = (
        speed_defaults if speed_defaults is not None else DEFAULT_SPEED_KMH_BY_HIGHWAY
    )
    resolved_lane_defaults = (
        lane_defaults if lane_defaults is not None else DEFAULT_LANES_BY_HIGHWAY
    )

    projected = ox.project_graph(graph, to_crs=target_crs)
    if keep_largest_component:
        projected = largest_weakly_connected_subgraph(projected)
    if hasattr(ox, "add_edge_lengths"):
        projected = ox.add_edge_lengths(projected)

    nodes_gdf, edges_gdf = ox.graph_to_gdfs(
        projected, nodes=True, edges=True, fill_edge_geometry=True
    )

    node_highway = []
    node_roundabout = []
    node_signalised = []
    node_signal_direction = []
    node_junction = []
    node_crossing = []
    for node_id in nodes_gdf.index:
        node_data = projected.nodes[node_id]
        raw_highway = node_data.get("highway")
        highway = _tag_text(raw_highway)
        node_highway.append(highway)
        node_roundabout.append(int(highway.lower() == "mini_roundabout"))
        signalised, direction, junction, crossing_signal = _node_signal_fields(node_data)
        node_crossing.append(crossing_signal)
        node_signalised.append(signalised)
        node_signal_direction.append(direction)
        node_junction.append(junction)

    nodes_out = gpd.GeoDataFrame(
        {
            "node_id": nodes_gdf.index.astype(str),
            "name": nodes_gdf.index.astype(str),
            "highway": node_highway,
            "is_roundabout": node_roundabout,
            "is_signalised": node_signalised,
            "signal_direction": node_signal_direction,
            "junction": node_junction,
            "is_signalised_crossing": node_crossing,
        },
        geometry=[Point(xy) for xy in zip(nodes_gdf["x"], nodes_gdf["y"])],
        crs=nodes_gdf.crs,
    )

    rows = []
    for idx, edge in edges_gdf.iterrows():
        u, v, k = idx
        osm_highway = normalize_highway(edge.get("highway"))
        lanes = parse_lanes(edge.get("lanes"), osm_highway, lane_defaults=resolved_lane_defaults)
        speed_kmh, speed_source = resolve_speed_with_source(
            edge.get("maxspeed"), osm_highway, speed_defaults=resolved_speed_defaults
        )
        name_value = resolve_merged_name(
            edge.get("name"),
            ref=edge.get("ref"),
            highway=edge.get("highway"),
            length=edge.get("length"),
        )
        rows.append(
            {
                "link_id": f"{u}_{v}_{k}",
                "from_node": str(u),
                "to_node": str(v),
                "name": str(name_value),
                # I3: write the mapped Aimsun road-type NAME; keep raw OSM class.
                "road_type": map_osm_highway_to_aimsun(osm_highway, resolved_road_type_map),
                "osm_highway": osm_highway,
                "lanes": lanes,
                "speed_kmh": speed_kmh,
                "speed_source": speed_source,
                "maxspeed_raw": raw_tag_text(edge.get("maxspeed")),
                "oneway_pair_id": "",
                "osm_way_id": raw_tag_text(edge.get("osmid")),
                "capacity": int(max(600, lanes * 900)),
                "direction": normalize_direction(edge.get("oneway")),
                "oneway": _tag_text(edge.get("oneway")),
                "junction": _tag_text(edge.get("junction")),
                "is_roundabout": int(_tag_text(edge.get("junction")).lower() == "roundabout"),
                "ref": _tag_text(edge.get("ref")),
                "lanes_forward": _optional_lane_count(edge.get("lanes:forward")),
                "lanes_backward": _optional_lane_count(edge.get("lanes:backward")),
                "turn_lanes": _tag_text(edge.get("turn:lanes")),
                "change_lanes": _tag_text(edge.get("change:lanes")),
                "access": _tag_text(edge.get("access")),
                "surface": _tag_text(edge.get("surface")),
                **_link_tag_columns(edge.get),
                # I6: bridge/tunnel/level, read straight off the raw OSM tags.
                "bridge": 1 if _yesish(edge.get("bridge")) else 0,
                "tunnel": 1 if _yesish(edge.get("tunnel")) else 0,
                "level": _level_from(edge.get("bridge"), edge.get("tunnel"), edge.get("layer")),
                "geometry": ensure_linestring(edge.geometry, u, v, nodes_gdf),
            }
        )
    links_out = gpd.GeoDataFrame(rows, geometry="geometry", crs=edges_gdf.crs)
    return nodes_out, links_out


def graph_to_gpkg_frames(graph: nx.MultiDiGraph) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Rebuild Aimsun nodes/links GeoDataFrames from an ALREADY-TYPED graph.

    The **passthrough** path (see module docstring): `graph`'s nodes/edges
    already carry resolved Aimsun-ready values (typically the output of
    :func:`gpkg_links_nodes_to_graph`, after
    `aperta.network_processing.consolidate_intersections`). This function
    reads those columns as-is ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â it does **not** call
    `aimsun_road_types.map_osm_highway_to_aimsun` or any OSM-tag parsing, so
    it is safe (and cheap) to call repeatedly across a rebuild pipeline
    without silently re-deriving (and potentially drifting) `road_type` /
    `bridge` / `tunnel` / `level`.

    Promotes the rebuild loop in `riyadh_city_consolidate.py` (run after
    `consolidate_intersections` to rewrite the consolidated gpkg).

    Args:
        graph: a `MultiDiGraph` whose nodes carry `x`, `y`, and (optionally)
            `highway`, and whose edges carry `name`, `road_type`,
            `osm_highway`, `lanes`, `maxspeed` (speed km/h), `capacity`,
            `direction`, `bridge`, `tunnel`, `level`, and (optionally)
            `geometry`. Missing per-edge values fall back exactly as
            `riyadh_city_consolidate.py` does: `road_type` -> `"Unclassified"`,
            `lanes` -> `1`, `maxspeed` -> `50`, `capacity` -> `600`,
            `direction` -> `"2"`, `bridge`/`tunnel`/`level` -> `0`. Missing
            edge `geometry` falls back to a straight line between the two
            endpoint node positions.

    Returns:
        `(nodes_gdf, links_gdf)` in `graph.graph.get("crs")` (may be `None` if
        the input graph never set a CRS ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â the caller's responsibility).
    """
    crs = graph.graph.get("crs")

    node_rows = []
    for node_id, data in graph.nodes(data=True):
        node_rows.append(
            {
                "node_id": str(node_id),
                "name": str(node_id),
                "highway": str(first_osm_value(data.get("highway")) or ""),
                "is_roundabout": int(
                    bool(first_osm_value(data.get("is_roundabout"), False))
                    or _tag_text(data.get("highway")).lower() == "mini_roundabout"
                ),
                **dict(zip(_NODE_SIGNAL_KEYS, _node_signal_fields(data))),
                "geometry": Point(float(data["x"]), float(data["y"])),
            }
        )
    nodes_out = gpd.GeoDataFrame(node_rows, geometry="geometry", crs=crs)

    link_rows = []
    for u, v, k, data in graph.edges(keys=True, data=True):
        geom = data.get("geometry")
        if geom is None or getattr(geom, "geom_type", None) != "LineString":
            g_u, g_v = graph.nodes[u], graph.nodes[v]
            geom = LineString([(g_u["x"], g_u["y"]), (g_v["x"], g_v["y"])])
        link_rows.append(
            {
                "link_id": f"{u}_{v}_{k}",
                "from_node": str(u),
                "to_node": str(v),
                "name": resolve_merged_name(
                    data.get("name"),
                    ref=data.get("ref"),
                    highway=data.get("highway"),
                    length=data.get("length"),
                ),
                "road_type": first_osm_value(data.get("road_type")) or "Unclassified",
                "osm_highway": str(first_osm_value(data.get("highway")) or ""),
                "lanes": int(first_osm_value(data.get("lanes")) or 1),
                "speed_kmh": float(first_osm_value(data.get("maxspeed")) or 50),
                "speed_source": _tag_text(data.get("speed_source")),
                "maxspeed_raw": raw_tag_text(data.get("maxspeed_raw")),
                "oneway_pair_id": _tag_text(data.get("oneway_pair_id")),
                "osm_way_id": raw_tag_text(data.get("osm_way_id")),
                "capacity": int(first_osm_value(data.get("capacity")) or 600),
                "direction": str(first_osm_value(data.get("direction")) or "2"),
                "oneway": _tag_text(data.get("source_oneway", data.get("oneway"))),
                "junction": _tag_text(data.get("junction")),
                "is_roundabout": int(
                    bool(first_osm_value(data.get("is_roundabout"), False))
                    or _tag_text(data.get("junction")).lower() == "roundabout"
                ),
                "ref": _tag_text(data.get("ref")),
                "lanes_forward": _optional_lane_count(data.get("lanes_forward")),
                "lanes_backward": _optional_lane_count(data.get("lanes_backward")),
                "turn_lanes": _tag_text(data.get("turn_lanes")),
                "change_lanes": _tag_text(data.get("change_lanes")),
                "access": _tag_text(data.get("access")),
                "surface": _tag_text(data.get("surface")),
                **_link_tag_columns(data.get),
                "bridge": int(first_osm_value(data.get("bridge")) or 0),
                "tunnel": int(first_osm_value(data.get("tunnel")) or 0),
                "level": int(first_osm_value(data.get("level")) or 0),
                "geometry": geom,
            }
        )
    links_out = gpd.GeoDataFrame(link_rows, geometry="geometry", crs=crs)
    return nodes_out, links_out


def gpkg_links_nodes_to_graph(
    links_gdf: gpd.GeoDataFrame,
    nodes_gdf: gpd.GeoDataFrame,
    *,
    crs: str,
) -> nx.MultiDiGraph:
    """Build an aperta-ready `MultiDiGraph` from Aimsun links/nodes GeoDataFrames.

    The inverse of :func:`graph_to_gpkg_frames` ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â promotes `build_graph()`
    from `riyadh_city_consolidate.py`, which reconstructs a
    `consolidate_intersections`-ready graph from a previously-written,
    already-tagged (I3/I5/I6) links/nodes GeoPackage.

    Args:
        links_gdf: links GeoDataFrame with at least `link_id`, `from_node`,
            `to_node`, `direction`, `geometry`. `name`, `road_type`,
            `osm_highway`, `lanes`, `speed_kmh`, `capacity`, `bridge`,
            `tunnel`, `level` are read if present (`None`/absent columns
            degrade gracefully via `GeoDataFrame.get`).
        nodes_gdf: nodes GeoDataFrame with at least `node_id`, `geometry`.
            `highway` is read if present.
        crs: CRS to record on the returned graph's `graph["crs"]` (does not
            reproject the input geometries ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â caller's responsibility to pass
            GeoDataFrames already in this CRS).

    Returns:
        `nx.MultiDiGraph` with node attrs `x`, `y`, `highway`, and edge attrs
        `osmid`, `name`, `highway` (= `osm_highway`), `lanes`, `maxspeed`
        (= `speed_kmh`), `oneway`, `direction`, `road_type`, `capacity`,
        `bridge`, `tunnel`, `level`, `geometry`, `length`.
    """
    graph = nx.MultiDiGraph()
    graph.graph["crs"] = crs

    for _, node in nodes_gdf.iterrows():
        point = node.geometry
        graph.add_node(
            str(node["node_id"]),
            x=float(point.x),
            y=float(point.y),
            highway=(node.get("highway") or None),
            is_roundabout=int(first_osm_value(node.get("is_roundabout"), 0) or 0),
            is_signalised=node_is_signalised(
                node.get("highway"), node.get("crossing"), node.get("is_signalised")
            ),
            signal_direction=join_signal_directions(node.get("signal_direction")),
            junction=_tag_text(node.get("junction")),
            is_signalised_crossing=node_is_signalised_crossing(
                node.get("crossing"), node.get("is_signalised_crossing")
            ),
        )

    for _, link in links_gdf.iterrows():
        direction = link.get("direction")
        graph.add_edge(
            str(link["from_node"]),
            str(link["to_node"]),
            osmid=str(link["link_id"]),
            name=(link.get("name") or None),
            highway=link.get("osm_highway"),
            lanes=link.get("lanes"),
            maxspeed=link.get("speed_kmh"),
            oneway=(direction is not None and str(direction) != "2"),
            source_oneway=link.get("oneway"),
            direction=direction,
            road_type=link.get("road_type"),
            capacity=link.get("capacity"),
            bridge=link.get("bridge"),
            tunnel=link.get("tunnel"),
            level=link.get("level"),
            junction=link.get("junction"),
            is_roundabout=int(first_osm_value(link.get("is_roundabout"), 0) or 0),
            ref=link.get("ref"),
            lanes_forward=link.get("lanes_forward"),
            lanes_backward=link.get("lanes_backward"),
            turn_lanes=link.get("turn_lanes"),
            change_lanes=link.get("change_lanes"),
            access=link.get("access"),
            surface=link.get("surface"),
            **{column: link.get(column) for column in (*PT_WAY_COLUMNS, *HGV_LINK_COLUMNS)},
            speed_source=link.get("speed_source"),
            maxspeed_raw=link.get("maxspeed_raw"),
            oneway_pair_id=link.get("oneway_pair_id"),
            osm_way_id=link.get("osm_way_id"),
            geometry=link.geometry,
            length=float(link.geometry.length),
        )
    return graph


def write_gpkg_layers(
    gpkg_path: str | Path,
    *,
    nodes: gpd.GeoDataFrame,
    links: gpd.GeoDataFrame,
) -> None:
    """Write `nodes`/`links` GeoDataFrames as fresh `"nodes"`/`"links"` layers.

    Promotes the delete-if-exists + `to_file(layer=...)` x2 pattern duplicated
    across every gpkg-producing driver script. GeoPackage's `to_file` appends
    to an existing file rather than replacing layers in place, so a stale
    file from a previous run must be removed first or old rows/layers linger
    alongside the new ones.

    Args:
        gpkg_path: destination `.gpkg` path. Deleted first if it already
            exists.
        nodes: nodes GeoDataFrame, written as the `"nodes"` layer.
        links: links GeoDataFrame, written as the `"links"` layer.
    """
    path = Path(gpkg_path)
    if path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    links.to_file(path, layer="links", driver="GPKG")
    nodes.to_file(path, layer="nodes", driver="GPKG")
    _write_schema_version(path)


def _write_schema_version(path: Path) -> None:
    """Record ``psp_schema_version`` in a plain key/value table (not a feature layer)."""
    import sqlite3

    with closing(sqlite3.connect(str(path))) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS psp_metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT OR REPLACE INTO psp_metadata (key, value) VALUES (?, ?)",
            ("psp_schema_version", PSP_SCHEMA_VERSION),
        )
        connection.commit()


def read_psp_schema_version(gpkg_path: str | Path) -> str:
    """``psp_schema_version`` of a GPKG; ``"1"`` when the marker is absent (old cache)."""
    import sqlite3

    try:
        uri = Path(gpkg_path).resolve().as_uri() + "?mode=ro"  # never create a missing file
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            row = connection.execute(
                "SELECT value FROM psp_metadata WHERE key = 'psp_schema_version'"
            ).fetchone()
    except sqlite3.Error:
        return "1"
    return str(row[0]) if row and row[0] else "1"
