"""Map OSM ``highway`` classes to Aimsun ``GKRoadType`` names.

The Riyadh import assigned every section a single default road type because the
lowercase OSM ``highway`` strings in the GeoPackage never matched Aimsun's
named road types (docs/FEEDBACK.md I3). This module supplies an explicit map to
the 12 road-type NAMES that exist in the target model, so the driver can write
values the importer recognises.

The map lives in ``data/osm_to_aimsun_road_types.json`` (shipped as package
data). ``*_link`` ramps fold to their parent class; anything unmapped folds to
``Unclassified`` — deliberately not ``Primary``, whose silent use is what masked
the original failure.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_DATA_FILE = Path(__file__).parent / "data" / "osm_to_aimsun_road_types.json"
_DEFAULT_ROAD_TYPE = "Unclassified"
_REGISTRATION_NB_LANES = 1


@dataclass(frozen=True)
class RoadTypeResolution:
    """A road-type lookup plus whether it came from the explicit map."""

    raw_highway: Any
    highway: str
    road_type: str
    source: str

    @property
    def is_defaulted(self) -> bool:
        return self.source == "default"


@dataclass(frozen=True)
class RoadTypeRegistration:
    """A pure-Python description of the Aimsun road-type binding recipe.

    ``nb_lanes`` is intentionally scoped to registration. It mirrors the
    empirically required importer knob, but does not represent a section lane
    count and must not replace the per-link ``lanes`` column.
    """

    column_value: str
    road_type_name: str
    nb_lanes: int = _REGISTRATION_NB_LANES
    create_new_type: bool = False
    nb_lanes_scope: str = "registration_only"


@dataclass(frozen=True)
class AttributedValue:
    """A parsed value and the source used to derive it."""

    value: Any
    source: str

    @property
    def is_defaulted(self) -> bool:
        return self.source.startswith("default")


@dataclass(frozen=True)
class LinkAttributeResolution:
    """Aimsun-ready lane/speed/direction values with default/source visibility."""

    lanes: AttributedValue
    speed_kmh: AttributedValue
    direction: AttributedValue


def load_road_type_map(path: str | Path | None = None) -> dict[str, str]:
    """Load the OSM-highway → Aimsun-road-type name map.

    Args:
        path: Optional JSON file. Defaults to the packaged data file.

    Returns:
        A ``{osm_highway: aimsun_road_type_name}`` dict with lowercased keys.

    Raises:
        FileNotFoundError: If the map file does not exist.
        ValueError: If the file has no ``"map"`` object.
    """

    map_path = Path(path) if path is not None else _DATA_FILE
    with open(map_path, encoding="utf-8") as handle:
        payload = json.load(handle)
    raw = payload.get("map")
    if not isinstance(raw, dict):
        raise ValueError(f"Road-type map file has no 'map' object: {map_path}")
    return {str(key).strip().lower(): str(value) for key, value in raw.items()}


def _first_highway_value(highway: Any) -> str:
    """Normalise possibly list-valued OSM ``highway`` to a single lowered token."""

    if isinstance(highway, (list, tuple)):
        highway = highway[0] if highway else ""
    if highway is None:
        return ""
    return str(highway).strip().lower()


def map_osm_highway_to_aimsun(
    highway: Any,
    road_type_map: dict[str, str] | None = None,
    *,
    default: str = _DEFAULT_ROAD_TYPE,
) -> str:
    """Return the Aimsun road-type name for an OSM ``highway`` value.

    Args:
        highway: OSM highway class (str or list; the first item is used).
        road_type_map: Preloaded map; loaded from the default file if omitted.
        default: Fallback name for unmapped classes.

    Returns:
        An Aimsun ``GKRoadType`` name, or ``default`` when unmapped.
    """

    mapping = road_type_map if road_type_map is not None else load_road_type_map()
    key = _first_highway_value(highway)
    return mapping.get(key, default)


def resolve_road_type(
    highway: Any,
    road_type_map: dict[str, str] | None = None,
    *,
    default: str = _DEFAULT_ROAD_TYPE,
) -> RoadTypeResolution:
    """Return a road-type mapping with explicit map-vs-default attribution."""

    mapping = road_type_map if road_type_map is not None else load_road_type_map()
    key = _first_highway_value(highway)
    if key in mapping:
        return RoadTypeResolution(highway, key, mapping[key], "map")
    return RoadTypeResolution(highway, key, default, "default")


def road_type_registrations(
    road_type_map: dict[str, str] | None = None,
    *,
    template_road_type_names: set[str] | None = None,
) -> tuple[RoadTypeRegistration, ...]:
    """Build the registration rows needed for Aimsun road-type binding.

    Args:
        road_type_map: OSM-highway -> Aimsun road-type-name map.
        template_road_type_names: Optional set of road-type names known to
            exist in the Aimsun template. When provided, every mapped target
            must be present.

    Returns:
        One registration per distinct mapped Aimsun road-type name. The
        GeoPackage ``road_type`` column is expected to contain these mapped
        names, not the raw OSM highway keys. ``nb_lanes`` is always the
        importer-registration constant, never a section lane default.

    Raises:
        ValueError: If a mapped target is not present in
            ``template_road_type_names``.
    """

    mapping = road_type_map if road_type_map is not None else load_road_type_map()
    if template_road_type_names is not None:
        missing = sorted(set(mapping.values()) - template_road_type_names)
        if missing:
            raise ValueError("Mapped road type(s) missing from template: " + ", ".join(missing))
    return tuple(
        RoadTypeRegistration(column_value=target, road_type_name=target)
        for target in sorted(set(mapping.values()))
    )


def resolve_lanes_for_direction(
    lanes: Any,
    *,
    highway: str | None = None,
    direction: Any = None,
    lanes_forward: Any = None,
    lanes_backward: Any = None,
    lane_defaults: dict[str, int] | None = None,
    default: int = 1,
) -> AttributedValue:
    """Resolve section lanes while making directional lane tags explicit.

    Forward one-way links prefer ``lanes:forward`` when present, reverse links
    prefer ``lanes:backward``, and dual links sum forward/backward tags when
    both are present and the total ``lanes`` tag is absent. Otherwise the
    source ``lanes`` tag is preserved. Missing or unparseable values are marked
    as defaults.
    """

    from aperta.osm_link_attrs import (
        DEFAULT_LANES_BY_HIGHWAY,
        normalize_direction,
        parse_lanes,
    )

    resolved_defaults = lane_defaults if lane_defaults is not None else DEFAULT_LANES_BY_HIGHWAY
    direction_code = normalize_direction(direction)
    if direction_code == "1" and lanes_forward is not None:
        return AttributedValue(
            parse_lanes(lanes_forward, highway, lane_defaults=resolved_defaults, default=default),
            "lanes:forward",
        )
    if direction_code == "-1" and lanes_backward is not None:
        return AttributedValue(
            parse_lanes(lanes_backward, highway, lane_defaults=resolved_defaults, default=default),
            "lanes:backward",
        )
    if lanes is not None:
        parsed = parse_lanes(lanes, highway, lane_defaults=resolved_defaults, default=default)
        fallback = parse_lanes(None, highway, lane_defaults=resolved_defaults, default=default)
        source = (
            "lanes"
            if str(lanes).strip().lower() not in {"", "nan"}
            else f"default:{highway or 'global'}"
        )
        if parsed == fallback and not _looks_numeric_lane_value(lanes):
            source = f"default:{highway or 'global'}"
        return AttributedValue(parsed, source)
    if direction_code == "2" and lanes_forward is not None and lanes_backward is not None:
        return AttributedValue(
            parse_lanes(lanes_forward, highway, lane_defaults=resolved_defaults, default=default)
            + parse_lanes(lanes_backward, highway, lane_defaults=resolved_defaults, default=default),
            "lanes:forward+lanes:backward",
        )
    return AttributedValue(
        parse_lanes(None, highway, lane_defaults=resolved_defaults, default=default),
        f"default:{highway or 'global'}",
    )


def resolve_speed_with_source(
    maxspeed: Any,
    *,
    highway: str | None = None,
    speed_defaults: dict[str, float] | None = None,
    default: float = 50.0,
) -> AttributedValue:
    """Resolve speed while exposing whether the value is source data or a default."""

    from aperta.osm_link_attrs import DEFAULT_SPEED_KMH_BY_HIGHWAY, parse_speed_kmh

    resolved_defaults = speed_defaults if speed_defaults is not None else DEFAULT_SPEED_KMH_BY_HIGHWAY
    speed = parse_speed_kmh(maxspeed, highway, speed_defaults=resolved_defaults, default=default)
    if maxspeed is None or not _looks_numeric_speed_value(maxspeed):
        return AttributedValue(speed, f"default:{highway or 'global'}")
    return AttributedValue(speed, "maxspeed")


def resolve_link_attributes(
    tags: dict[str, Any],
    *,
    highway: str | None = None,
    lane_defaults: dict[str, int] | None = None,
    speed_defaults: dict[str, float] | None = None,
) -> LinkAttributeResolution:
    """Resolve lanes, speed, and direction with source/default attribution."""

    from aperta.osm_link_attrs import normalize_direction

    direction = normalize_direction(tags.get("oneway"), highway)
    return LinkAttributeResolution(
        lanes=resolve_lanes_for_direction(
            tags.get("lanes"),
            highway=highway,
            direction=direction,
            lanes_forward=tags.get("lanes:forward"),
            lanes_backward=tags.get("lanes:backward"),
            lane_defaults=lane_defaults,
        ),
        speed_kmh=resolve_speed_with_source(
            tags.get("maxspeed"), highway=highway, speed_defaults=speed_defaults
        ),
        direction=AttributedValue(
            direction,
            "oneway" if tags.get("oneway") is not None else "default:dual",
        ),
    )


def _looks_numeric_lane_value(value: Any) -> bool:
    if isinstance(value, (list, tuple)):
        return any(_looks_numeric_lane_value(item) for item in value)
    try:
        float(str(value).replace(";", "|").replace(",", "|").split("|")[0].strip())
        return True
    except (TypeError, ValueError):
        return False


def _looks_numeric_speed_value(value: Any) -> bool:
    if isinstance(value, (list, tuple)):
        return any(_looks_numeric_speed_value(item) for item in value)
    text = str(value).lower()
    return any(char.isdigit() for char in text)
