"""GeoDataFrame transforms that clean an OSM-derived link/node table before it
is written to a GeoPackage for Aimsun import.

These helpers operate on the plain ``links`` / ``nodes`` GeoDataFrames the
pipeline driver builds (columns ``link_id``, ``from_node``, ``to_node``,
``name``, ``road_type``, ``lanes``, ``direction`` â€¦). They are Aimsun-free and
unit-testable without a running kernel.

- :func:`collapse_reverse_pairs` fixes the duplicate-carriageway problem
  (docs/FEEDBACK.md I2): OSMnx emits both directed edges ``(u, v, k)`` and
  ``(v, u, k)`` of a two-way street as separate rows, both flagged
  ``direction="2"`` (dual), so a single physical street imports as two â€” and,
  after Aimsun's own dual-carriageway split, four â€” overlapping sections. This
  collapses each reverse-twin pair to one bidirectional link.
- :func:`clean_placeholder_names` removes literal ``"nan"`` / ``"None"``
  placeholder strings the driver produces when an OSM name is missing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from shapely.geometry import LineString

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd


def _parse_key_index(link_id: Any) -> int:
    """Return the OSMnx edge key ``k`` from a ``"{u}_{v}_{k}"`` link id.

    Falls back to ``0`` when the id has no parseable trailing key.
    """

    text = str(link_id)
    tail = text.rsplit("_", 1)[-1]
    try:
        return int(tail)
    except (TypeError, ValueError):
        return 0


def _reverse_equal(geom_a: Any, geom_b: Any, tol: float) -> bool:
    """True when ``geom_b`` is ``geom_a`` traversed in the opposite direction.

    Requires matching endpoints (startâ†”end within ``tol`` metres) AND a matching
    full path: equal length and either vertex-to-vertex equality or reversed
    path Hausdorff distance within ``tol``. The path check is what distinguishes
    a true reverse twin from a distinct parallel road that merely shares the
    same two junctions (e.g. a bowed service road).
    """

    if geom_a is None or geom_b is None:
        return False
    try:
        a_coords = list(geom_a.coords)
        b_coords = list(geom_b.coords)
    except (AttributeError, NotImplementedError):
        return False
    if len(a_coords) < 2 or len(b_coords) < 2:
        return False

    def _close(p_1: tuple[float, ...], p_2: tuple[float, ...]) -> bool:
        return (
            (p_1[0] - p_2[0]) ** 2 + (p_1[1] - p_2[1]) ** 2
        ) ** 0.5 <= tol

    a_start, a_end = a_coords[0], a_coords[-1]
    b_start, b_end = b_coords[0], b_coords[-1]
    if not (_close(a_start, b_end) and _close(a_end, b_start)):
        return False

    # Distinct parallel roads share endpoints but differ in length/shape.
    try:
        if abs(float(geom_a.length) - float(geom_b.length)) > tol:
            return False
    except (AttributeError, TypeError):
        return False

    # Vertex-by-vertex against the reversed twin when counts line up.
    if len(a_coords) == len(b_coords):
        b_reversed = list(reversed(b_coords))
        return all(_close(pa, pb) for pa, pb in zip(a_coords, b_reversed))

    # Some extracts densify one direction differently. After endpoint and length
    # guards, compare the full reversed path shape instead of accepting the pair
    # based on endpoints alone.
    try:
        b_reversed_geom = LineString(reversed(b_coords))
        return float(geom_a.hausdorff_distance(b_reversed_geom)) <= tol
    except (AttributeError, TypeError, ValueError):
        return False


def collapse_reverse_pairs(
    links: "gpd.GeoDataFrame",
    *,
    from_col: str = "from_node",
    to_col: str = "to_node",
    direction_col: str = "direction",
    id_col: str = "link_id",
    dual_value: str = "2",
    geom_tol: float = 0.5,
    preserve_columns: tuple[str, ...] = (),
) -> tuple["gpd.GeoDataFrame", dict[str, int]]:
    """Collapse OSMnx reverse-twin dual links into single bidirectional links.

    Two rows form a reverse twin when they connect the same node pair in
    opposite orientations, both carry ``direction == dual_value``, and their
    geometries are reverse-equal within ``geom_tol`` metres. Exactly one row of
    each such pair is kept (the one whose ``from_node`` sorts first, for
    determinism), its direction left at the dual code; the twin is dropped.

    Rows that fail any guard are all preserved untouched. This protects genuine
    divided highways (tagged ``oneway`` â†’ ``direction`` "1"/"-1", never dual)
    and distinct parallel carriageways between the same nodes (different
    geometry).

    Args:
        links: Link GeoDataFrame with the named columns and a geometry column.
        from_col: Origin-node column name.
        to_col: Destination-node column name.
        direction_col: Direction column name.
        id_col: Link-id column, used to recover the OSMnx edge key ``k``.
        dual_value: The direction value denoting a bidirectional link.
        geom_tol: Endpoint match tolerance in CRS units (metres).

    Returns:
        ``(deduped_links, stats)`` where ``stats`` counts input/output rows,
        pairs collapsed, and dual rows in/out. Column set and CRS are preserved.
    """

    dual_in = int((links[direction_col].astype(str) == dual_value).sum())
    geoms = list(links.geometry)
    from_values = [str(value) for value in links[from_col].to_numpy()]
    to_values = [str(value) for value in links[to_col].to_numpy()]
    direction_values = [str(value) for value in links[direction_col].to_numpy()]
    # Reverse endpoints and geometry identify twins even when OSMnx edge keys differ.
    seen: dict[tuple[str, str], list[int]] = {}
    drop_positions: set[int] = set()
    pairs_collapsed = 0

    for pos in range(len(links)):
        if direction_values[pos] != dual_value:
            continue
        a = from_values[pos]
        b = to_values[pos]
        key = tuple(sorted((a, b)))
        candidate_positions = seen.setdefault(key, [])
        matched_pos: int | None = None
        for candidate_pos in candidate_positions:
            if candidate_pos in drop_positions:
                continue
            reversed_orientation = (
                from_values[candidate_pos] == b and to_values[candidate_pos] == a
            )
            if reversed_orientation and _reverse_equal(
                geoms[candidate_pos], geoms[pos], geom_tol
            ) and _preserved_values_equal(links, candidate_pos, pos, preserve_columns):
                matched_pos = candidate_pos
                break
        if matched_pos is None:
            candidate_positions.append(pos)
            continue

        # Keep the row whose from_node sorts first; drop the other.
        keep_pos, drop_pos = (matched_pos, pos)
        if a < from_values[matched_pos]:
            keep_pos, drop_pos = (pos, matched_pos)
        drop_positions.add(drop_pos)
        if keep_pos == pos:
            candidate_positions.append(pos)
        pairs_collapsed += 1

    if drop_positions:
        keep_mask = [pos not in drop_positions for pos in range(len(links))]
        deduped = links.iloc[keep_mask].copy()
    else:
        deduped = links.copy()

    dual_out = int((deduped[direction_col].astype(str) == dual_value).sum())
    stats = {
        "input_rows": int(len(links)),
        "output_rows": int(len(deduped)),
        "pairs_collapsed": int(pairs_collapsed),
        "dual_rows_in": dual_in,
        "dual_rows_out": dual_out,
    }
    return deduped, stats


def assign_oneway_pair_ids(
    links: "gpd.GeoDataFrame",
    *,
    from_col: str = "from_node",
    to_col: str = "to_node",
    out_col: str = "oneway_pair_id",
    geom_tol: float = 0.5,
) -> "gpd.GeoDataFrame":
    """Label the two directed links of one physical road with a shared id.

    Two rows are a pair when they connect the same node pair in opposite
    orientations and their geometries are reverse-equal within ``geom_tol``
    metres (the same test as :func:`collapse_reverse_pairs`). Both rows get the
    id ``"<min_node>|<max_node>|<n>"``; every other row (true one-way, dual
    ``direction == "2"`` rows, parallel distinct roads) gets ``""``. Returns a
    copy; the input is not mutated.
    """

    result = links.copy()
    geoms = list(result.geometry)
    from_values = [str(v) for v in result[from_col].to_numpy()]
    to_values = [str(v) for v in result[to_col].to_numpy()]
    ids = [""] * len(result)
    seen: dict[tuple[str, str], list[int]] = {}
    paired: set[int] = set()
    counters: dict[tuple[str, str], int] = {}
    for pos in range(len(result)):
        a, b = from_values[pos], to_values[pos]
        if a == b:
            continue
        key = tuple(sorted((a, b)))
        candidates = seen.setdefault(key, [])
        match = None
        for cand in candidates:
            if cand in paired:
                continue
            if (
                from_values[cand] == b
                and to_values[cand] == a
                and _reverse_equal(geoms[cand], geoms[pos], geom_tol)
            ):
                match = cand
                break
        if match is None:
            candidates.append(pos)
            continue
        counters[key] = counters.get(key, 0) + 1
        pair_id = f"{key[0]}|{key[1]}|{counters[key]}"
        ids[match] = ids[pos] = pair_id
        paired.update((match, pos))
    result[out_col] = ids
    return result


def _preserved_values_equal(
    links: "gpd.GeoDataFrame",
    left: int,
    right: int,
    columns: tuple[str, ...],
) -> bool:
    """Keep reverse twins separate when a preserved semantic tag differs."""
    for column in columns:
        if column not in links.columns:
            continue
        left_value = links.iloc[left][column]
        right_value = links.iloc[right][column]
        left_text = "" if left_value is None else str(left_value).strip()
        right_text = "" if right_value is None else str(right_value).strip()
        if left_text.casefold() != right_text.casefold():
            return False
    return True


def clean_placeholder_names(
    gdf: "gpd.GeoDataFrame",
    *,
    name_col: str = "name",
    placeholders: tuple[str, ...] = ("nan", "none", ""),
) -> "gpd.GeoDataFrame":
    """Blank out literal placeholder names left by string-casting missing values.

    The driver stringifies missing OSM names, producing literals like ``"nan"``
    or ``"None"`` in the ``name`` column. These become GKSection names in
    Aimsun. This replaces any value matching ``placeholders`` (case-insensitive,
    whitespace-trimmed) with an empty string. Genuine names are untouched.

    Args:
        gdf: GeoDataFrame to clean (not mutated).
        name_col: Column to clean; a no-op if absent.
        placeholders: Lowercased placeholder strings to blank.

    Returns:
        A copy of ``gdf`` with placeholder names blanked.
    """

    result = gdf.copy()
    if name_col not in result.columns:
        return result
    blank = {p.strip().lower() for p in placeholders}

    def _clean(value: Any) -> str:
        text = "" if value is None else str(value)
        return "" if text.strip().lower() in blank else text

    result[name_col] = result[name_col].map(_clean)
    return result
