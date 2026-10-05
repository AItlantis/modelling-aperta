"""Large-area drive-network extraction from an OSM PBF file via ``osmium``.

Promotes the ad-hoc Riyadh-specific driver scripts ``riyadh_city_pbf_prepare.py``
(way collection, drivable-way filtering, way-to-link splitting, connected-
component filtering) and ``riyadh_city_add_tags.py`` (bridge/tunnel/level +
node-``highway`` tag join from the PBF) into a single, tested, Aimsun-free,
pure-Python module. Every bbox/place-name/hardcoded path from those scripts is
now a parameter.

``osmium`` and ``pyogrio`` power-tool PBF I/O for city-to-country-scale
extracts that ``osmnx``'s Overpass-based fetchers cannot handle; both are
optional dependencies, imported lazily so this module (and its pure-logic
functions) can be imported â€” and unit-tested â€” without either installed.

Pipeline, end to end::

    ways, node_counts = collect_drive_ways(pbf_path, polygon)
    links, node_points = split_ways_to_links(ways, node_counts, polygon)
    links, node_points = largest_component_records(links, node_points)
    # ... build links_gdf / nodes_gdf from `links` / `node_points` ...
    links_gdf, nodes_gdf = join_way_tags_from_pbf(pbf_path, bbox, links_gdf, nodes_gdf)

Reuses :mod:`aperta.osm_tags` for OSM tag interpretation (``is_osm_truthy``,
``resolve_level``, ``parse_pbf_other_tags``) and :mod:`aperta.osm_link_attrs`
for lane/speed/direction parsing (``parse_lanes``, ``parse_speed_kmh``,
``normalize_direction``) rather than reimplementing either.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

import networkx as nx
from shapely.geometry import LineString, Point
from shapely.prepared import prep

from aperta.osm_link_attrs import (
    HGV_LANE_COLUMNS,
    DEFAULT_LANES_BY_HIGHWAY,
    DEFAULT_SPEED_KMH_BY_HIGHWAY,
    normalize_direction,
    parse_lanes,
    parse_speed_kmh,
)
from aperta.osm_link_attrs import (
    PT_WAY_RAW_COLUMNS,
    bus_lanes_count,
    is_hgv_restricted,
    join_signal_directions,
    node_is_signalised,
    node_is_signalised_crossing,
    raw_tag_text,
    resolve_speed_with_source,
)
from aperta.osm_tags import is_osm_truthy, parse_pbf_other_tags, resolve_level

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd

# OSM `highway` classes considered part of the drivable road network. Exact
# set from `riyadh_city_pbf_prepare.py`'s `DRIVE_HIGHWAYS`.
DRIVE_HIGHWAYS: frozenset[str] = frozenset(
    {
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "unclassified",
        "residential",
        "living_street",
        "service",
        "road",
    }
)

# OSM `access`/`motor_vehicle`/`motorcar`/`vehicle` tag values that exclude a
# way from the drivable network. Exact set from `riyadh_city_pbf_prepare.py`'s
# `EXCLUDED_ACCESS`.
EXCLUDED_ACCESS_VALUES: frozenset[str] = frozenset({"no", "private", "agricultural", "forestry"})

# OSM `service` tag values that exclude a way from the drivable network even
# when its `highway` class would otherwise qualify (parking lots, driveways).
_EXCLUDED_SERVICE_VALUES = frozenset({"parking_aisle", "driveway", "drive-through"})
_PRIVATE_LOCAL_HIGHWAYS = frozenset({"residential", "unclassified"})

# One-way-regardless-of-`oneway`-tag highway classes, matching
# `riyadh_city_pbf_prepare.py`'s `normalize_direction`.
_ONEWAY_HIGHWAYS = frozenset({"motorway", "motorway_link"})

_PT_WAY_TAGS = PT_WAY_RAW_COLUMNS


def _tag_value(tags: Any, key: str, default: str | None = None) -> str | None:
    """Return a stringified OSM tag value, or `default` if absent.

    Works identically for an `osmium` `TagList` (way/node `.tags`) and a
    plain `{key: value}` dict â€” both support `.get`.
    """

    value = tags.get(key)
    return default if value is None else str(value)


def _optional_lane_count(value: Any) -> int | None:
    """Parse a directional lane tag without applying a default."""
    if value is None or not str(value).strip():
        return None
    try:
        return max(1, int(float(str(value).replace(";", "|").replace(",", "|").split("|")[0])))
    except ValueError:
        return None


def _require_osmium():
    """Import `osmium` lazily with a helpful error if it is unavailable."""

    try:
        import osmium
    except ImportError as exc:  # pragma: no cover - exercised via unit tests
        raise ImportError(
            "`osmium` is required for this helper. Install it (e.g. `pip "
            "install osmium`) to enable PBF parsing."
        ) from exc
    return osmium


def _require_pyogrio():
    """Import `pyogrio` lazily with a helpful error if it is unavailable."""

    try:
        import pyogrio
    except ImportError as exc:  # pragma: no cover - exercised via unit tests
        raise ImportError(
            "`pyogrio` is required for this helper. Install it (e.g. `pip "
            "install pyogrio`) to enable PBF layer reads."
        ) from exc
    return pyogrio


# ---------------------------------------------------------------------------
# Pure logic â€” no PBF / no network access
# ---------------------------------------------------------------------------


def is_drivable_way(
    tags: Any,
    *,
    drive_highways: frozenset[str] = DRIVE_HIGHWAYS,
    excluded_access: frozenset[str] = EXCLUDED_ACCESS_VALUES,
    include_private_service_roads: bool = False,
    include_private_residential_unclassified_roads: bool = False,
) -> bool:
    """Return whether an OSM way's tags describe a drivable road.

    Promotes `riyadh_city_pbf_prepare.py`'s `is_drive_way` predicate,
    parameterizing the highway allow-list and excluded-access-value set.

    A way is drivable when:

    - its `highway` value is in `drive_highways`;
    - it is not `area=yes` (a mapped-as-area feature, not a real road);
    - none of `access`/`motor_vehicle`/`motorcar`/`vehicle` is in
      `excluded_access`;
    - its `service` value (if any) is not `parking_aisle`, `driveway`, or
      `drive-through`.

    Args:
        tags: An OSM way's tags â€” an `osmium` `TagList` or a plain
            `{key: value}` dict.
        drive_highways: Allowed `highway` values. Defaults to
            `DRIVE_HIGHWAYS`.
        excluded_access: `access`/`motor_vehicle`/`motorcar`/`vehicle`
            values that exclude the way. Defaults to `EXCLUDED_ACCESS_VALUES`.

    Returns:
        `True` if the way should be kept in the drive network.
    """

    highway = _tag_value(tags, "highway")
    if highway not in drive_highways:
        return False
    if _tag_value(tags, "area") == "yes":
        return False
    private_access_allowed = (
        (highway == "service" and include_private_service_roads)
        or (highway in _PRIVATE_LOCAL_HIGHWAYS and include_private_residential_unclassified_roads)
    )
    for key in ("access", "motor_vehicle", "motorcar", "vehicle"):
        access_value = _tag_value(tags, key)
        if access_value in excluded_access and (access_value != "private" or not private_access_allowed):
            return False
    if _tag_value(tags, "service") in _EXCLUDED_SERVICE_VALUES:
        return False
    return True


def osmid_of_link_id(link_id: Any) -> str:
    """Return the OSM way id encoded in a `split_ways_to_links` `link_id`.

    Promotes `_osmid_of_link`/`_osmid_of_link_id` from
    `riyadh_city_add_tags.py`. `split_ways_to_links` encodes each link id as
    `"{way_id}_{start}_{end}"`; the way id is the first `_`-separated token.

    Args:
        link_id: A link id produced by `split_ways_to_links`.

    Returns:
        The OSM way id, as a string.
    """

    return str(link_id).split("_", 1)[0]


def split_ways_to_links(
    ways: list[dict[str, Any]],
    node_counts: Counter,
    polygon: Any,
) -> tuple[list[dict[str, Any]], dict[int, tuple[float, float]]]:
    """Split collected OSM ways into directed link records at shared nodes.

    Promotes `split_ways_to_links` from `riyadh_city_pbf_prepare.py`. Each
    way is split at every interior node referenced by more than one way
    (`node_counts[node_id] > 1`), producing one link record per resulting
    segment. Segments entirely outside `polygon`, with fewer than two
    coordinates, or with zero length are dropped. `oneway=-1`/`reverse` ways
    are re-oriented so every returned link's `direction` is `"1"` or `"2"`
    (never `"-1"`).

    Args:
        ways: Way records as produced by `collect_drive_ways`, each with
            `way_id`, `node_ids`, `coords` (lon/lat tuples, one per node id,
            same order), and `tags` (plain `{key: value}` dict).
        node_counts: `{node_id: reference_count}` across every collected way
            (as returned by `collect_drive_ways`).
        polygon: Shapely polygon (EPSG:4326) â€” segments with no vertex
            covered by `polygon` are dropped.

    Returns:
        `(links, node_points)`: `links` is a list of dicts with `link_id`,
        `from_node`, `to_node`, `name`, `road_type`, `lanes`, `speed_kmh`,
        `capacity`, `direction`, `geometry` (a `LineString`, lon/lat).
        `node_points` maps every link endpoint node id to its `(lon, lat)`.
    """

    prepared = prep(polygon)
    node_points: dict[int, tuple[float, float]] = {}
    links: list[dict[str, Any]] = []

    for way in ways:
        node_ids = way["node_ids"]
        coords = way["coords"]
        tags = way["tags"]
        highway = _tag_value(tags, "highway", "road")
        lanes = parse_lanes(
            _tag_value(tags, "lanes"), highway, lane_defaults=DEFAULT_LANES_BY_HIGHWAY
        )
        speed, speed_source = resolve_speed_with_source(
            _tag_value(tags, "maxspeed"), highway, speed_defaults=DEFAULT_SPEED_KMH_BY_HIGHWAY
        )
        maxspeed_raw = raw_tag_text(_tag_value(tags, "maxspeed"))
        hgv = raw_tag_text(_tag_value(tags, "hgv"))
        hgv_restricted = is_hgv_restricted(hgv, _tag_value(tags, "access:hgv"))
        direction = normalize_direction(
            _tag_value(tags, "oneway"), highway, oneway_highways=_ONEWAY_HIGHWAYS
        )
        name = _tag_value(tags, "name") or _tag_value(tags, "ref") or ""

        split_indices = {0, len(node_ids) - 1}
        for i, node_id in enumerate(node_ids[1:-1], start=1):
            if node_counts[node_id] > 1:
                split_indices.add(i)
        sorted_indices = sorted(split_indices)

        for start, end in zip(sorted_indices, sorted_indices[1:]):
            if end <= start:
                continue
            segment_node_ids = node_ids[start : end + 1]
            segment_coords = coords[start : end + 1]
            if len(segment_coords) < 2:
                continue
            if not any(prepared.covers(Point(lon, lat)) for lon, lat in segment_coords):
                continue
            from_node = segment_node_ids[0]
            to_node = segment_node_ids[-1]
            line = LineString(segment_coords)
            if line.length == 0:
                continue
            node_points[from_node] = segment_coords[0]
            node_points[to_node] = segment_coords[-1]
            if direction == "-1":
                from_node, to_node = to_node, from_node
                segment_coords = list(reversed(segment_coords))
                line = LineString(segment_coords)
                link_direction = "1"
            else:
                link_direction = direction
            links.append(
                {
                    "link_id": f"{way['way_id']}_{start}_{end}",
                    "from_node": str(from_node),
                    "to_node": str(to_node),
                    "name": name,
                    "road_type": highway,
                    "lanes": lanes,
                    "speed_kmh": speed,
                    "speed_source": speed_source,
                    "maxspeed_raw": maxspeed_raw,
                    "oneway_pair_id": "",
                    "osm_way_id": str(way["way_id"]),
                    "hgv": hgv,
                    "hgv_restricted": hgv_restricted,
                    **{key: raw_tag_text(_tag_value(tags, key)) for key in HGV_LANE_COLUMNS},
                    "capacity": int(max(600, lanes * 900)),
                    "direction": link_direction,
                    # Preserve source semantics for post-import lane/junction
                    # review; these are copied through the typed graph path.
                    "junction": _tag_value(tags, "junction", "") or "",
                    "oneway": _tag_value(tags, "oneway", "") or "",
                    "is_roundabout": int(
                        (_tag_value(tags, "junction", "") or "").lower() == "roundabout"
                    ),
                    "ref": _tag_value(tags, "ref", "") or "",
                    "lanes_forward": _optional_lane_count(_tag_value(tags, "lanes:forward")),
                    "lanes_backward": _optional_lane_count(_tag_value(tags, "lanes:backward")),
                    "turn_lanes": _tag_value(tags, "turn:lanes", "") or "",
                    "change_lanes": _tag_value(tags, "change:lanes", "") or "",
                    "access": _tag_value(tags, "access", "") or "",
                    "surface": _tag_value(tags, "surface", "") or "",
                    "geometry": line,
                }
            )
    return links, node_points


def largest_component_records(
    links: list[dict[str, Any]],
    node_points: dict[int, tuple[float, float]],
) -> tuple[list[dict[str, Any]], dict[int, tuple[float, float]]]:
    """Keep only the links/nodes in the largest weakly-connected component.

    Promotes the flat-record variant of `largest_component` from
    `riyadh_city_pbf_prepare.py`. Builds a `networkx.MultiDiGraph` from
    `links`' `from_node`/`to_node`, keeps the largest weakly-connected
    component, and filters both `links` and `node_points` to it.

    Args:
        links: Link records as produced by `split_ways_to_links` (must
            carry `from_node`, `to_node`, `link_id`).
        node_points: `{node_id: (lon, lat)}`, as produced by
            `split_ways_to_links`.

    Returns:
        `(filtered_links, filtered_node_points)`, restricted to the largest
        component. Empty input returns `([], {})`.
    """

    graph = nx.MultiDiGraph()
    for node_id, coords in node_points.items():
        graph.add_node(str(node_id), coords=coords)
    for link in links:
        graph.add_edge(link["from_node"], link["to_node"], key=link["link_id"], link=link)

    components = sorted(nx.weakly_connected_components(graph), key=len, reverse=True)
    keep = set(components[0]) if components else set()

    filtered_links = [link for link in links if link["from_node"] in keep and link["to_node"] in keep]
    filtered_nodes = {
        node_id: coords for node_id, coords in node_points.items() if str(node_id) in keep
    }
    return filtered_links, filtered_nodes


# ---------------------------------------------------------------------------
# End-to-end extraction â€” requires osmium
# ---------------------------------------------------------------------------


def collect_drive_ways(
    pbf_path: str | Path,
    polygon: Any,
    *,
    drive_highways: frozenset[str] = DRIVE_HIGHWAYS,
    excluded_access: frozenset[str] = EXCLUDED_ACCESS_VALUES,
    include_private_service_roads: bool = False,
    include_private_residential_unclassified_roads: bool = False,
) -> tuple[list[dict[str, Any]], Counter]:
    """Collect drivable OSM ways touching `polygon` from a PBF file.

    Promotes `RiyadhWayCollector`/`collect_ways` from
    `riyadh_city_pbf_prepare.py`: a one-pass `osmium.SimpleHandler` that
    keeps every way passing `is_drivable_way` with at least one vertex
    covered by `polygon`, and tallies how many collected ways reference
    each node id (fed into `split_ways_to_links`'s split-point detection).

    Args:
        pbf_path: Path to the source `.osm.pbf` file.
        polygon: Shapely polygon (EPSG:4326) bounding the area of interest.
            Ways with no vertex inside `polygon` are dropped; ways with at
            least one vertex inside are kept whole (unclipped) for
            `split_ways_to_links` to trim.
        drive_highways: Passed through to `is_drivable_way`.
        excluded_access: Passed through to `is_drivable_way`.

    Returns:
        `(ways, node_counts)`. `ways` is a list of dicts with `way_id`
        (int), `node_ids` (list[int]), `coords` (list of `(lon, lat)`
        tuples, same order as `node_ids`), and `tags` (plain
        `{key: value}` dict). `node_counts` is a `collections.Counter`
        mapping every referenced node id to the number of collected ways
        that reference it.
    """

    osmium = _require_osmium()

    prepared = prep(polygon)
    minx, miny, maxx, maxy = polygon.bounds

    class _DriveWayCollector(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.ways: list[dict[str, Any]] = []
            self.node_counts: Counter = Counter()

        def way(self, way):
            if not is_drivable_way(
                way.tags,
                drive_highways=drive_highways,
                excluded_access=excluded_access,
                include_private_service_roads=include_private_service_roads,
                include_private_residential_unclassified_roads=include_private_residential_unclassified_roads,
            ):
                return
            coords = []
            node_ids = []
            inside_any = False
            for node in way.nodes:
                try:
                    lon = float(node.lon)
                    lat = float(node.lat)
                except (ValueError, RuntimeError):
                    # Unresolved node location (e.g. missing from the PBF's
                    # node cache) â€” the whole way is unusable.
                    return
                if lon < minx or lon > maxx or lat < miny or lat > maxy:
                    point_inside = False
                else:
                    point_inside = prepared.covers(Point(lon, lat))
                inside_any = inside_any or point_inside
                coords.append((lon, lat))
                node_ids.append(int(node.ref))
            if len(node_ids) < 2 or not inside_any:
                return
            for node_id in node_ids:
                self.node_counts[node_id] += 1
            self.ways.append(
                {
                    "way_id": int(way.id),
                    "node_ids": node_ids,
                    "coords": coords,
                    "tags": {tag.k: tag.v for tag in way.tags},
                }
            )

    collector = _DriveWayCollector()
    collector.apply_file(str(pbf_path), locations=True)
    return collector.ways, collector.node_counts


# ---------------------------------------------------------------------------
# Tag join â€” requires pyogrio
# ---------------------------------------------------------------------------


def _guard_link_id_scheme(
    links_gdf: "gpd.GeoDataFrame",
    *,
    link_id_col: str,
    from_node_col: str,
) -> None:
    """Raise if `link_id` looks like an osmnx `{u}_{v}_{k}` id, not ours.

    `osmid_of_link_id` (used by `join_way_tags_from_pbf`) assumes
    `link_id`'s first `_`-separated token is an OSM *way* id (the
    `{osmid}_{seg}_{k}` scheme `split_ways_to_links` produces). Elsewhere in
    aperta (e.g. `aimsun_gpkg_prep.collapse_reverse_pairs`), links carry the
    osmnx `{u}_{v}_{k}` scheme instead, where that same first token is a
    *node* id (`u`, matching `from_node`). Joining osmnx-scheme links would
    silently resolve every `osmid_of_link_id` to the wrong OSM way and
    mis-tag every link's bridge/tunnel/level. This detects that case by
    checking whether the first token equals `from_node` for most rows.
    """

    if link_id_col not in links_gdf.columns or from_node_col not in links_gdf.columns:
        return
    link_ids = list(links_gdf[link_id_col])
    from_nodes = list(links_gdf[from_node_col])
    if not link_ids:
        return
    matches = sum(
        str(link_id).split("_", 1)[0] == str(from_node)
        for link_id, from_node in zip(link_ids, from_nodes)
    )
    if matches / len(link_ids) > 0.5:
        raise ValueError(
            f"`{link_id_col}` looks like the osmnx `{{u}}_{{v}}_{{k}}` scheme "
            f"(its first token matches `{from_node_col}` for {matches}/"
            f"{len(link_ids)} rows), not the `{{osmid}}_{{seg}}_{{k}}` scheme "
            "this joiner expects. `osmid_of_link_id` would silently resolve "
            "to the wrong OSM way id and mis-join every bridge/tunnel/level "
            "tag. Regenerate `links_gdf` via `split_ways_to_links`, or supply "
            "a way-id-keyed link id."
        )


def join_way_tags_from_pbf(
    pbf_path: str | Path,
    bbox: tuple[float, float, float, float],
    links_gdf: "gpd.GeoDataFrame",
    nodes_gdf: "gpd.GeoDataFrame",
    *,
    link_id_col: str = "link_id",
    from_node_col: str = "from_node",
    node_id_col: str = "node_id",
) -> tuple["gpd.GeoDataFrame", "gpd.GeoDataFrame"]:
    """Join per-way bridge/tunnel/level and per-node highway tags from a PBF.

    Promotes `riyadh_city_add_tags.py`'s full join: reads the PBF's `lines`
    and `points` OGR layers (via `pyogrio`, clipped to `bbox`), derives each
    way's `bridge` (0/1), `tunnel` (0/1), and `level` (int) from its
    `other_tags` via `aperta.osm_tags`, and joins them onto `links_gdf` by
    matching `osmid_of_link_id(link_id)` to the PBF `osm_id`. Each node's
    `highway` tag is joined onto `nodes_gdf` by `node_id`.

    Args:
        pbf_path: Path to the source `.osm.pbf` file (same file used by
            `collect_drive_ways`).
        bbox: `(west, south, east, north)` bounds (EPSG:4326) to clip the
            PBF `lines`/`points` layer reads to â€” should cover `links_gdf`/
            `nodes_gdf`'s extent.
        links_gdf: Link table with a `link_id_col` column following the
            `{osmid}_{seg}_{k}` scheme (`split_ways_to_links`'s output).
        nodes_gdf: Node table with a `node_id_col` column of raw OSM node
            ids.
        link_id_col: Name of `links_gdf`'s link-id column.
        from_node_col: Name of `links_gdf`'s from-node column, used only to
            detect (and reject) an osmnx-scheme `link_id_col` â€” see
            `_guard_link_id_scheme`.
        node_id_col: Name of `nodes_gdf`'s node-id column.

    Returns:
        `(links_gdf, nodes_gdf)` copies with `links_gdf["bridge"]`,
        `links_gdf["tunnel"]`, `links_gdf["level"]`, and
        `nodes_gdf["highway"]` added (or overwritten).

    Raises:
        ValueError: if `links_gdf[link_id_col]` looks like the osmnx
            `{u}_{v}_{k}` scheme instead of the expected `{osmid}_{seg}_{k}`
            scheme (see `_guard_link_id_scheme`).
    """

    _guard_link_id_scheme(links_gdf, link_id_col=link_id_col, from_node_col=from_node_col)
    pyogrio = _require_pyogrio()

    lines = pyogrio.read_dataframe(
        str(pbf_path), layer="lines", bbox=bbox, columns=["osm_id", "highway", "other_tags", *_PT_WAY_TAGS]
    )
    way_tags: dict[str, dict[str, str | None]] = {}
    for row in lines.to_dict("records"):
        osm_id = row["osm_id"]
        other = row.get("other_tags")
        parsed = parse_pbf_other_tags(other)
        way_tags[str(osm_id)] = {
            "bridge": parsed.get("bridge"),
            "tunnel": parsed.get("tunnel"),
            "layer": parsed.get("layer"),
            **{tag: row.get(tag) or parsed.get(tag, "") for tag in _PT_WAY_TAGS},
        }

    points = pyogrio.read_dataframe(
        str(pbf_path), layer="points", bbox=bbox, columns=["osm_id", "highway", "other_tags"]
    )
    node_highway: dict[str, str] = {}
    node_signal: dict[str, tuple[int, str, str, int]] = {}
    for osm_id, highway, other in zip(points["osm_id"], points["highway"], points["other_tags"]):
        parsed_node = parse_pbf_other_tags(other)
        highway_text = highway if isinstance(highway, str) else ""
        if highway_text:
            node_highway[str(osm_id)] = highway_text
        signalised = node_is_signalised(highway_text)
        crossing_signal = node_is_signalised_crossing(parsed_node.get("crossing"))
        direction = join_signal_directions(parsed_node.get("traffic_signals:direction"))
        junction = parsed_node.get("junction", "")
        if signalised or direction or junction or crossing_signal:
            node_signal[str(osm_id)] = (signalised, direction, junction, crossing_signal)

    links_gdf = links_gdf.copy()
    nodes_gdf = nodes_gdf.copy()

    osmids = links_gdf[link_id_col].map(osmid_of_link_id)
    bridge, tunnel, level = [], [], []
    for osmid in osmids:
        way = way_tags.get(osmid, {})
        way_bridge, way_tunnel, way_layer = way.get("bridge"), way.get("tunnel"), way.get("layer")
        bridge.append(1 if is_osm_truthy(way_bridge) else 0)
        tunnel.append(1 if is_osm_truthy(way_tunnel) else 0)
        level.append(resolve_level(way_bridge, way_tunnel, way_layer))
    links_gdf["bridge"] = bridge
    links_gdf["tunnel"] = tunnel
    links_gdf["level"] = level
    for tag in _PT_WAY_TAGS:
        links_gdf[tag] = [way_tags.get(osmid, {}).get(tag, "") for osmid in osmids]
    links_gdf["bus_lanes_count"] = [
        bus_lanes_count({tag: way_tags.get(osmid, {}).get(tag, "") for tag in _PT_WAY_TAGS})
        for osmid in osmids
    ]

    node_ids = nodes_gdf[node_id_col].astype(str)
    nodes_gdf["highway"] = node_ids.map(lambda n: node_highway.get(n, ""))
    no_signal = (0, "", "", 0)
    nodes_gdf["is_signalised"] = node_ids.map(lambda n: node_signal.get(n, no_signal)[0])
    nodes_gdf["signal_direction"] = node_ids.map(lambda n: node_signal.get(n, no_signal)[1])
    nodes_gdf["junction"] = node_ids.map(lambda n: node_signal.get(n, no_signal)[2])
    nodes_gdf["is_signalised_crossing"] = node_ids.map(lambda n: node_signal.get(n, no_signal)[3])

    return links_gdf, nodes_gdf


