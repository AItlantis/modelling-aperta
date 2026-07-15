"""Interpret OSM ``bridge``/``tunnel``/``layer`` tags and PBF ``other_tags``.

Promotes the inline tag-interpretation logic duplicated across two ad-hoc
Riyadh import scripts (``riyadh_city_add_tags.py`` and
``riyadh_small_build_full.py``) into a single, tested, Aimsun-free module.
Both scripts independently reimplemented:

- a "truthy" check for OSM boolean-ish tag values (``yes``/``true``/``1``/
  ``viaduct``), used to decide whether a way is a bridge or a tunnel
  (docs/FEEDBACK.md I6);
- an integer vertical ``level`` derived from ``bridge``/``tunnel``/``layer``
  (``+1`` bridge, ``-1`` tunnel, ``0`` otherwise, overridden by an explicit
  ``layer`` tag when present);
- a regex parser for osmium's PBF ``other_tags`` column, which packs the
  tags osmium does not promote to their own columns into a single
  ``"k"=>"v","k2"=>"v2"`` string (docs/FEEDBACK.md I5).

This module is the single source of truth for that logic going forward.
"""

from __future__ import annotations

import re
from typing import Any

# Matches one `"key"=>"value"` pair in an osmium PBF `other_tags` string.
# Keys must be non-empty; values may be empty. Mirrors the exact regex used
# by the source scripts (no escaped-quote handling — neither script had it).
_OTHER_TAGS_RE = re.compile(r'"([^"]+)"=>"([^"]*)"')

# The exact OSM tag values treated as "truthy" by both source scripts.
_TRUTHY_VALUES = {"yes", "true", "1", "viaduct"}


def _first(value: Any) -> Any:
    """Reduce a possibly list-valued OSM tag to its first element.

    OSM graph edge attributes (e.g. from osmnx) can be list-valued when
    parallel ways were merged. Non-list values pass through unchanged.
    """

    if isinstance(value, list):
        return value[0] if value else None
    return value


def is_osm_truthy(value: Any) -> bool:
    """Return whether an OSM tag value counts as "truthy".

    Matches the ``_yesish`` helper duplicated in both source scripts: a
    value is truthy if it is not ``None``/empty and its lowercased string
    form is one of ``yes``, ``true``, ``1``, ``viaduct`` (the last covers
    ``bridge=viaduct``, a distinct-but-still-a-bridge OSM value).

    Args:
        value: A raw OSM tag value. May be a string, ``None``, or a
            list (the first element is used, matching osmnx's handling of
            merged-edge tag lists).

    Returns:
        ``True`` for a recognised truthy value, ``False`` otherwise
        (including ``None``, ``""``, ``"no"``, ``"false"``, ``"0"``).
    """

    resolved = _first(value)
    if resolved is None:
        return False
    return str(resolved).lower() in _TRUTHY_VALUES


def resolve_level(bridge: Any, tunnel: Any, layer: Any) -> int:
    """Derive an integer vertical level from ``bridge``/``tunnel``/``layer``.

    Promotes the ``_level``/``_level_from`` helpers duplicated in both
    source scripts. An explicit, non-empty ``layer`` tag always wins:
    ``;``-separated values (e.g. ``"1;2"``) take the first token, which is
    parsed as a float then truncated to ``int``. When ``layer`` is absent
    or unparseable, the level falls back to ``+1`` for a truthy ``bridge``,
    ``-1`` for a truthy ``tunnel`` (bridges checked first, so a way tagged
    as both resolves to a bridge), else ``0``.

    Args:
        bridge: Raw OSM ``bridge`` tag value.
        tunnel: Raw OSM ``tunnel`` tag value.
        layer: Raw OSM ``layer`` tag value. May be ``;``-separated
            (e.g. ``"1;2"``) or list-valued.

    Returns:
        An integer level: positive above ground, negative below,
        ``0`` at grade.
    """

    resolved_layer = _first(layer)
    if resolved_layer not in (None, ""):
        try:
            first_token = str(resolved_layer).split(";")[0]
            return int(float(first_token))
        except ValueError:
            pass
    if is_osm_truthy(bridge):
        return 1
    if is_osm_truthy(tunnel):
        return -1
    return 0


def parse_pbf_other_tags(text: str | None) -> dict[str, str]:
    """Parse an osmium PBF ``other_tags`` string into a ``{key: value}`` dict.

    The osmium PBF driver packs any OSM tag it does not promote to its own
    column into a single ``other_tags`` string formatted as
    ``"k"=>"v","k2"=>"v2"``. This promotes the regex parser duplicated in
    both source scripts.

    Args:
        text: The raw ``other_tags`` string, or ``None``/empty.

    Returns:
        A ``{key: value}`` dict of every ``"k"=>"v"`` pair found. Empty
        dict for ``None``, ``""``, or a string with no matching pairs.
    """

    if not isinstance(text, str) or not text:
        return {}
    return dict(_OTHER_TAGS_RE.findall(text))
