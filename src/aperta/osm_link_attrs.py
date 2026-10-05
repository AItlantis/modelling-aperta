"""OSM edge-attribute parsing and normalization helpers.

Promoted from near-duplicate inline logic in four OSM-to-Aimsun GeoPackage
driver scripts (``riyadh_city_tiled_prepare.py``, ``riyadh_city_pbf_prepare.py``,
``riyadh_small_prepare.py``, ``riyadh_small_build_full.py``) that each parsed
OSM ``lanes``/``maxspeed``/``oneway``/``highway`` tags and built straight-line
geometry fallbacks with slightly different, hand-copied logic. This module is
the single Aimsun-free, pure-Python home for that logic: the downstream
Aimsun road-type mapping (``aimsun_road_types.map_osm_highway_to_aimsun``)
depends on a normalised ``highway`` value, and the reverse-pair dedup
(``aimsun_gpkg_prep.collapse_reverse_pairs``) depends on a stable link
``direction`` encoding.

Direction encoding: ``"1"`` one-way forward (``from_node`` -> ``to_node``),
``"-1"`` one-way reverse, ``"2"`` two-way/dual. This matches
``NetworkImporterConfiguration.setSingleDirectionValue("1")`` /
``setSingleInversedDirectionValue("-1")`` / ``setDualDirectionValue("2")`` in
the Aimsun-touching ``aimsun_import_save_riyadh_city.py`` driver — the psp
import step that consumes this column.

OSM tag values may arrive as a scalar or, per osmnx convention once edges get
merged, a list of scalars. Every parser here resolves list-valued input via
:func:`first_osm_value` (or, for lane/speed parsing, by recursing across the
list and taking the max/first valid parse) before parsing.
"""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from shapely.geometry import LineString

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd

# Default free-flow speed (km/h) by OSM `highway` class, used when a link
# carries no (or an unparseable) `maxspeed` tag. Union of the defaults
# duplicated across the tmp scripts; `living_street` only appeared in the
# pbf variant and is folded in here rather than dropped.
DEFAULT_SPEED_KMH_BY_HIGHWAY: dict[str, float] = {
    "motorway": 100.0,
    "trunk": 80.0,
    "primary": 70.0,
    "secondary": 60.0,
    "tertiary": 50.0,
    "residential": 30.0,
    "living_street": 20.0,
    "service": 20.0,
    "road": 50.0,
    "unclassified": 40.0,
}

# Default lane count by OSM `highway` class, used when a link carries no
# (or an unparseable) `lanes` tag. Identical across every tmp script variant.
DEFAULT_LANES_BY_HIGHWAY: dict[str, int] = {
    "motorway": 3,
    "trunk": 3,
    "primary": 2,
    "secondary": 2,
    "tertiary": 1,
    "residential": 1,
    "service": 1,
    "road": 1,
    "unclassified": 1,
}

_MPH_TO_KMH = 1.609344
_ZONE_CODE_RE = re.compile(r"^[a-z]{2}(-[a-z0-9]+)?:")


def _is_nan(value: Any) -> bool:
    """True only for a float NaN (mirrors the `pd.isna` checks it replaces)."""

    return isinstance(value, float) and math.isnan(value)


def _highway_default(highway: Any, defaults: dict[str, Any] | None, default: Any) -> Any:
    """Resolve the highway-keyed fallback used by `parse_lanes`/`parse_speed_kmh`."""

    if defaults is not None and highway is not None:
        return defaults.get(highway, default)
    return default


def first_osm_value(value: Any, default: Any = None) -> Any:
    """Resolve a possibly list-valued OSM tag to a single scalar.

    OSM tags normally hold a scalar, but osmnx emits a list when parallel/
    merged edges disagree on a tag's value. This generalizes the `_first`
    list-first pattern repeated across the tmp scripts.

    Args:
        value: The raw tag value — a scalar, a list/tuple of scalars, or
            `None`/NaN.
        default: Returned when `value` is `None`, NaN, or an empty list/tuple.

    Returns:
        The first element of `value` if list-like and non-empty; `default`
        if `value` is `None`, NaN, or an empty list/tuple; otherwise `value`
        unchanged.
    """

    if isinstance(value, (list, tuple)):
        return value[0] if value else default
    if value is None or _is_nan(value):
        return default
    return value


def normalize_highway(value: Any, *, default: str = "road") -> str:
    """Resolve a possibly list-valued OSM `highway` tag to a single string.

    Args:
        value: The raw `highway` tag — a scalar, a list/tuple, or `None`/NaN.
        default: Returned when `value` is `None`, NaN, or an empty list.

    Returns:
        `str(value)` (first element if list-valued), or `default`.
    """

    resolved = first_osm_value(value, default)
    if resolved is None:
        return default
    return str(resolved)


def parse_lanes(
    value: Any,
    highway: str | None = None,
    *,
    lane_defaults: dict[str, int] | None = None,
    default: int = 1,
) -> int:
    """Parse an OSM `lanes` tag to an integer lane count.

    Unifies the value-only variant (`riyadh_city_tiled_prepare.py` /
    `riyadh_small_prepare.py` / `riyadh_small_build_full.py`, which pre-
    resolves the highway-keyed default into `default` before calling) and
    the value+highway variant (`riyadh_city_pbf_prepare.py`, which resolves
    the fallback internally via `highway`/`lane_defaults`). List-valued input
    is parsed recursively and the maximum across the list is returned,
    matching the recursive variant's behaviour (osmium-sourced tags, used by
    the non-recursive pbf variant, are never list-valued in practice, so
    this is a lossless superset).

    Args:
        value: Raw `lanes` tag — scalar, list/tuple, or `None`/NaN.
        highway: Normalised OSM `highway` class, used with `lane_defaults`
            to resolve the fallback when `value` is missing/unparseable.
        lane_defaults: Highway-keyed fallback lane counts (e.g.
            `DEFAULT_LANES_BY_HIGHWAY`). Ignored if `highway` is `None`.
        default: Fallback used directly, or when `highway`/`lane_defaults`
            don't resolve one.

    Returns:
        A lane count of at least 1, or the resolved fallback.
    """

    fallback = _highway_default(highway, lane_defaults, default)
    if isinstance(value, (list, tuple)):
        parsed = [
            parse_lanes(item, highway, lane_defaults=lane_defaults, default=default)
            for item in value
        ]
        return max(parsed) if parsed else fallback
    if value is None or _is_nan(value):
        return fallback
    text = str(value).replace(";", "|").replace(",", "|").split("|")[0].strip()
    try:
        return max(1, int(float(text)))
    except ValueError:
        return fallback


def parse_speed_kmh(
    value: Any,
    highway: str | None = None,
    *,
    speed_defaults: dict[str, float] | None = None,
    default: float = 50.0,
) -> float:
    """Parse an OSM `maxspeed` tag to a speed in km/h.

    Unifies the list-recursive variant (`riyadh_city_tiled_prepare.py` /
    `riyadh_small_prepare.py` / `riyadh_small_build_full.py`) and the pbf
    regex variant (`riyadh_city_pbf_prepare.py`). Strips `"kph"`/`"km/h"`
    units, takes the first `";"`/`","`-separated segment (multi-value
    `maxspeed` tags), then extracts the first number in that segment via
    regex; a `"mph"` unit converts that number to km/h.

    Args:
        value: Raw `maxspeed` tag — scalar, list/tuple, or `None`/NaN.
        highway: Normalised OSM `highway` class, used with `speed_defaults`
            to resolve the fallback when `value` is missing/unparseable.
        speed_defaults: Highway-keyed fallback speeds (e.g.
            `DEFAULT_SPEED_KMH_BY_HIGHWAY`). Ignored if `highway` is `None`.
        default: Fallback used directly, or when `highway`/`speed_defaults`
            don't resolve one.

    Returns:
        Speed in km/h, rounded to 2 decimal places, or the resolved fallback.
    """

    fallback = _highway_default(highway, speed_defaults, default)
    if isinstance(value, (list, tuple)):
        for item in value:
            speed = parse_speed_kmh(
                item, highway, speed_defaults=speed_defaults, default=default
            )
            if speed > 0:
                return speed
        return float(fallback)
    if value is None or _is_nan(value):
        return float(fallback)

    text = str(value).lower().replace("kph", "").replace("km/h", "").strip()
    text = text.replace(";", "|").split("|")[0].strip()
    if _ZONE_CODE_RE.match(text):
        # Zone codes ("RU:urban", "DE:30") are not decoded: take the fallback.
        return float(fallback)
    is_mph = "mph" in text
    if is_mph:
        text = text.replace("mph", "").strip()

    match = re.search(r"\d+(\.\d+)?", text)
    if not match:
        return float(fallback)
    speed = float(match.group(0))
    if is_mph:
        speed *= _MPH_TO_KMH
    if speed <= 0:
        # 0 is treated as a missing tag.
        return float(fallback)
    return round(speed, 2)


def normalize_direction(
    oneway: Any,
    highway: str | None = None,
    *,
    oneway_highways: frozenset[str] = frozenset(),
) -> str:
    """Resolve OSM `oneway`/`highway` tags to an Aimsun link direction code.

    Unifies the oneway-only variant (`riyadh_city_tiled_prepare.py` /
    `riyadh_small_prepare.py` / `riyadh_small_build_full.py`) and the pbf
    variant (`riyadh_city_pbf_prepare.py`), which additionally forces
    `motorway`/`motorway_link` links one-way regardless of the `oneway` tag.
    Pass `oneway_highways=frozenset({"motorway", "motorway_link"})` to
    reproduce that forcing; the default (empty set) reproduces the
    oneway-only variant.

    Args:
        oneway: Raw `oneway` tag — scalar, list/tuple, or `None`/NaN.
        highway: Normalised OSM `highway` class, checked against
            `oneway_highways` when the `oneway` tag itself doesn't resolve
            a direction.
        oneway_highways: Highway classes that are one-way regardless of the
            `oneway` tag.

    Returns:
        `"1"` one-way forward, `"-1"` one-way reverse, or `"2"` two-way —
        the encoding `NetworkImporterConfiguration.setSingleDirectionValue`/
        `setSingleInversedDirectionValue`/`setDualDirectionValue` expect.
    """

    resolved = first_osm_value(oneway, False)
    text = str(resolved).lower()
    if text in {"-1", "reverse"}:
        return "-1"
    if text in {"true", "yes", "1"}:
        return "1"
    if highway is not None and highway in oneway_highways:
        return "1"
    return "2"


def ensure_linestring(geom: Any, u: Any, v: Any, nodes_gdf: "gpd.GeoDataFrame") -> LineString:
    """Return a usable `LineString` for an edge, building one if needed.

    Promotes the `ensure_linestring` fallback repeated across
    `riyadh_city_tiled_prepare.py` / `riyadh_small_prepare.py` /
    `riyadh_small_build_full.py`: osmnx edges occasionally carry a missing,
    NaN, or `MultiLineString` geometry (the longest part of which is used);
    everything else falls back to a straight line between the edge's two
    node coordinates.

    Args:
        geom: The edge's raw geometry — a `LineString`, `MultiLineString`,
            `None`, or NaN.
        u: From-node id, used to look up `nodes_gdf` when `geom` is unusable.
        v: To-node id, used to look up `nodes_gdf` when `geom` is unusable.
        nodes_gdf: Node table indexed by node id, with a point `geometry`
            column (i.e. anything exposing `.loc[node_id].geometry`).

    Returns:
        A `LineString` — `geom` itself, its longest `MultiLineString` part,
        or a straight line from `u` to `v`.
    """

    if geom is not None and not _is_nan(geom):
        geom_type = getattr(geom, "geom_type", None)
        if geom_type == "LineString":
            return geom
        if geom_type == "MultiLineString":
            parts = list(geom.geoms)
            if parts:
                return max(parts, key=lambda part: part.length)
    return LineString([nodes_gdf.loc[u].geometry, nodes_gdf.loc[v].geometry])


# --- Public-transport / HGV / signal attribute helpers (psp_schema_version 2) --

#: Raw OSM way tags (count form) that mark bus/psv lanes without positions.
PT_COUNT_TAG_COLUMNS: tuple[str, ...] = (
    "lanes:bus", "lanes:bus:forward", "lanes:bus:backward",
    "lanes:psv", "lanes:psv:forward", "lanes:psv:backward",
)

#: Derived GPKG column: bus/psv lane count for the link (informational).
BUS_LANES_COUNT_COLUMN = "bus_lanes_count"

#: Raw OSM way tags carrying public-transport lane/priority information.
PT_WAY_RAW_COLUMNS: tuple[str, ...] = (
    "bus", "psv", "busway", "busway:left", "busway:right", "busway:both",
    "bus:lanes", "bus:lanes:forward", "bus:lanes:backward",
    "psv:lanes", "psv:lanes:forward", "psv:lanes:backward",
    "oneway:bus", "oneway:psv", "access:lanes", "access:lanes:forward", "access:lanes:backward",
    *PT_COUNT_TAG_COLUMNS,
)

#: Every PT link column in the GPKG: raw tags plus the derived lane count.
#: Single source of truth for aperta writers, the PBF join, the dedup
#: ``preserve_columns`` and the osmimporter step-10 reader.
PT_WAY_COLUMNS: tuple[str, ...] = (*PT_WAY_RAW_COLUMNS, BUS_LANES_COUNT_COLUMN)

#: HGV link columns (raw tag + derived restriction flag).
HGV_LANE_COLUMNS: tuple[str, ...] = ("hgv:lanes", "hgv:lanes:forward", "hgv:lanes:backward")
HGV_LINK_COLUMNS: tuple[str, ...] = ("hgv", "hgv_restricted", *HGV_LANE_COLUMNS)

#: OSM way tags read to derive the HGV columns (``access:hgv`` is not stored).
HGV_RAW_TAGS: tuple[str, ...] = ("hgv", "access:hgv")

HGV_RESTRICTED_VALUES: frozenset[str] = frozenset({"no", "destination", "delivery", "private"})

_PT_PIPE_KEYS: tuple[str, ...] = (
    "bus:lanes", "bus:lanes:forward", "bus:lanes:backward",
    "psv:lanes", "psv:lanes:forward", "psv:lanes:backward",
)


def tag_text(value: Any) -> str:
    """Scalar, stripped text for an optional OSM tag ("" when missing/nan/none)."""

    resolved = first_osm_value(value, "")
    text = "" if resolved is None else str(resolved).strip()
    return "" if text.lower() in {"", "nan", "none"} else text


def tag_values(value: Any) -> list[str]:
    """All lowercased, non-empty values of a tag (list-valued or ``;``-joined)."""

    items = value if isinstance(value, (list, tuple)) else [value]
    out: list[str] = []
    for item in items:
        if item is None or _is_nan(item):
            continue
        for part in str(item).split(";"):
            text = part.strip().lower()
            if text and text not in {"nan", "none"}:
                out.append(text)
    return out


def is_hgv_restricted(hgv: Any, access_hgv: Any = None) -> int:
    """1 if ``hgv`` (falling back to ``access:hgv``) is a restrictive value, else 0."""

    values = tag_values(hgv) or tag_values(access_hgv)
    return int(any(value in HGV_RESTRICTED_VALUES for value in values))


def bus_lanes_count(tags: Any) -> int:
    """Bus/psv lane count derived from a tag mapping (informational).

    Pipe form first (``bus:lanes*``/``psv:lanes*``: count of non-``no`` tokens),
    else count form (``lanes:bus*``/``lanes:psv*``), else 0. The maximum across
    the direction/mode variants is returned, so one lane tagged for both ``bus``
    and ``psv`` is not double counted. Positions stay with the importer.
    """

    pipe_counts = []
    for key in _PT_PIPE_KEYS:
        text = tag_text(tags.get(key))
        if text:
            tokens = [tok.strip().lower() for tok in text.split("|")]
            pipe_counts.append(sum(1 for tok in tokens if tok and tok != "no"))
    if any(pipe_counts):
        return max(pipe_counts)
    count_values = []
    for key in PT_COUNT_TAG_COLUMNS:
        text = tag_text(tags.get(key))
        if text:
            try:
                count_values.append(max(0, int(float(text.split(";")[0].split("|")[0]))))
            except ValueError:
                continue
    return max(count_values) if count_values else 0


def node_is_signalised(highway: Any = None, crossing: Any = None, existing: Any = None) -> int:
    """1 if a node is signalised, else 0.

    Signalised means ``highway=traffic_signals`` ONLY (junction signals).
    Pedestrian/crossing signals (``crossing=traffic_signals``) do NOT count;
    see :func:`node_is_signalised_crossing`. ``crossing`` is accepted and ignored
    for call-site compatibility. ``existing`` is an already-resolved
    ``is_signalised`` value (possibly a list after node merging); when truthy it
    wins (logical OR).
    """

    del crossing  # crossing signals are tracked by is_signalised_crossing
    if any(value in {"1", "1.0", "true", "yes"} for value in tag_values(existing)):
        return 1
    return int("traffic_signals" in tag_values(highway))


def node_is_signalised_crossing(crossing: Any = None, existing: Any = None) -> int:
    """1 if a node carries pedestrian/crossing signals (``crossing=traffic_signals``)."""

    if any(value in {"1", "1.0", "true", "yes"} for value in tag_values(existing)):
        return 1
    return int("traffic_signals" in tag_values(crossing))


def join_signal_directions(values: Any) -> str:
    """``;``-joined unique non-empty ``traffic_signals:direction`` values."""

    seen: list[str] = []
    for value in tag_values(values):
        if value not in seen:
            seen.append(value)
    return ";".join(seen)


def raw_tag_text(value: Any) -> str:
    """Raw OSM tag text for GIS storage: list values are ``;``-joined, else ``str``."""

    if isinstance(value, (list, tuple)):
        parts = [str(v).strip() for v in value if v is not None and not _is_nan(v)]
        return ";".join(part for part in parts if part)
    if value is None or _is_nan(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none"} else text


def resolve_speed_with_source(
    value: Any,
    highway: str | None = None,
    *,
    speed_defaults: dict[str, float] | None = None,
    default: float = 50.0,
) -> tuple[float, str]:
    """Return ``(speed_kmh, source)`` for a raw ``maxspeed`` tag.

    ``source`` is ``"maxspeed"`` when the tag parsed to a positive speed, else
    ``"default:<highway>"`` (``"default:global"`` when the highway has no entry
    in ``speed_defaults``). The result is always > 0.
    """

    explicit = parse_speed_kmh(value, None, default=-1.0)
    if explicit > 0:
        return explicit, "maxspeed"
    defaults = speed_defaults if speed_defaults is not None else DEFAULT_SPEED_KMH_BY_HIGHWAY
    if highway is not None and highway in defaults and float(defaults[highway]) > 0:
        return float(defaults[highway]), f"default:{highway}"
    return float(default), "default:global"
