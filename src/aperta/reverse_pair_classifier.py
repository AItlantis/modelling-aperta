"""Reverse-pair candidate generation and multi-class carriageway classifier.

Implements spec §7 (reverse-pair classification) on the plain ``links``
GeoDataFrame the OSM→Aimsun pipeline builds (columns ``link_id``, ``from_node``,
``to_node``, ``name``, ``road_type``, ``osm_highway``, ``lanes``, ``direction``,
``bridge``, ``tunnel``, ``level`` + geometry).

Two stages, deliberately separated:

1. :func:`generate_candidates` (P1.2 / spec §7.1) — a *bounded* spatial-index
   pass that emits only plausible pairs: bbox overlap within a distance,
   opposite/paired direction, projected overlap, pairable endpoints, compatible
   road class. It never decides anything.
2. :func:`classify_pair` / :func:`classify_candidates` (P1.3 / spec §7.3) —
   assigns each candidate one of
   ``exact_duplicate | logical_duplicate | divided_pair | parallel_distinct |
   ambiguous`` with evidence refs and a confidence, and emits a
   :class:`~aperta.network_entities.DecisionRecord`. Ambiguous pairs are NEVER
   auto-collapsed (invariant §3.7); grade-separated / median-evidenced pairs are
   retained separately (invariants §3.6, guards §8.2).

This generalises the binary :func:`aperta.aimsun_gpkg_prep.collapse_reverse_pairs`
(which only ever produced "collapse or keep"). The classifier's ``exact`` and
``logical`` classes correspond to that collapse; ``divided``/``parallel`` keep
both rows; ``ambiguous`` defers to review.

Pure / Aimsun-free; depends only on shapely + (optionally) geopandas for the
spatial index. Feature extraction takes shapely geometries, so it is unit
testable without a GeoDataFrame.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable

from shapely.geometry import LineString

from aperta.network_entities import (
    ApprovalStatus,
    CarriagewayClass,
    DecisionRecord,
    DecisionType,
    MedianEvidence,
)
from aperta.network_identity import decision_id, reverse_pair_key

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd


# --- configuration -----------------------------------------------------------


@dataclass(frozen=True)
class ClassifierConfig:
    """Thresholds for candidate generation and classification (spec §7).

    All distances are in the working CRS units (metres). Defaults are the
    conservative starting points from the audit; they are meant to be tuned on
    the held-out set, never on the 13-section fixed layer (plan §5.3).
    """

    # candidate generation (§7.1)
    bbox_pad_m: float = 40.0
    min_overlap_ratio: float = 0.5
    max_bearing_from_opposite_deg: float = 25.0
    endpoint_pair_tol_m: float = 25.0

    # exact duplicate (§7.3)
    exact_lateral_sep_m: float = 0.5
    exact_overlap_ratio: float = 0.95

    # logical duplicate vs divided pair boundary
    logical_max_lateral_sep_m: float = 6.0
    logical_min_overlap_ratio: float = 0.6
    divided_min_lateral_sep_m: float = 6.0
    divided_max_sep_variance: float = 12.0

    # ambiguity band around the logical/divided boundary
    ambiguous_sep_band_m: float = 2.0

    # also pair near-PARALLEL (same-direction) links as candidates, to catch
    # forward duplicates (two same-direction sections on the same road) that the
    # anti-parallel-only default never considers. Off by default for
    # back-compat; the reverse-twin behaviour is unchanged.
    detect_same_direction: bool = False
    max_bearing_from_parallel_deg: float = 15.0


# --- pair features (§7.2) ----------------------------------------------------


@dataclass
class PairFeatures:
    """Geometry + semantic features for one candidate pair (spec §7.2)."""

    segment_a: str
    segment_b: str
    # geometry
    hausdorff_m: float
    reversed_hausdorff_m: float
    median_lateral_sep_m: float
    lateral_sep_variance: float
    overlap_ratio: float
    bearing_diff_deg: float
    endpoint_pair_cost_m: float
    length_ratio: float
    # source semantics
    same_name: bool
    same_road_class: bool
    both_dual: bool
    grade_conflict: bool
    median_evidence: MedianEvidence

    def to_dict(self) -> dict[str, Any]:
        data = {
            key: value
            for key, value in self.__dict__.items()
            if key != "median_evidence"
        }
        data["median_evidence"] = self.median_evidence.value
        return data


@dataclass
class Classification:
    """Result of classifying one candidate pair."""

    segment_a: str
    segment_b: str
    carriageway_class: CarriagewayClass
    confidence: float
    evidence_refs: list[str]
    decision: DecisionRecord
    features: PairFeatures = field(repr=False)


# --- geometry helpers --------------------------------------------------------


def _bearing(line: LineString) -> float:
    """Compass-ish bearing of a line's start→end chord, in degrees [0, 360)."""

    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
    return math.degrees(math.atan2(y1 - y0, x1 - x0)) % 360.0


def _bearing_diff_from_opposite(line_a: LineString, line_b: LineString) -> float:
    """How far the pair is from being exactly anti-parallel, in degrees [0, 180].

    0 means ``b`` runs exactly opposite to ``a`` (a reverse twin); 180 means
    same direction.
    """

    diff = abs(_bearing(line_a) - _bearing(line_b)) % 360.0
    if diff > 180.0:
        diff = 360.0 - diff
    return abs(180.0 - diff)


def _bearing_diff_from_parallel(line_a: LineString, line_b: LineString) -> float:
    """How far the pair is from being exactly parallel (same heading), in [0, 180].

    0 means ``b`` runs in the same direction as ``a`` (a forward duplicate).
    """

    diff = abs(_bearing(line_a) - _bearing(line_b)) % 360.0
    if diff > 180.0:
        diff = 360.0 - diff
    return diff


def _sample_points(line: LineString, count: int) -> list[tuple[float, float]]:
    if count < 2:
        count = 2
    length = line.length
    if length == 0:
        return [line.coords[0], line.coords[-1]]
    return [line.interpolate(length * i / (count - 1)).coords[0] for i in range(count)]


def _lateral_separation(
    line_a: LineString, line_b: LineString, samples: int = 12
) -> tuple[float, float]:
    """Median and variance of the point-to-line distance from ``a`` to ``b``.

    Used to separate a logical duplicate (near-zero, low variance) from a true
    divided carriageway (consistent non-zero separation, low variance) and from
    a bowed parallel road (high variance).
    """

    from shapely.geometry import Point  # local import keeps top clean

    dists = [line_b.distance(Point(pt)) for pt in _sample_points(line_a, samples)]
    if not dists:
        return 0.0, 0.0
    dists.sort()
    n = len(dists)
    median = dists[n // 2] if n % 2 else 0.5 * (dists[n // 2 - 1] + dists[n // 2])
    mean = sum(dists) / n
    variance = sum((d - mean) ** 2 for d in dists) / n
    return median, variance


def _overlap_ratio(line_a: LineString, line_b: LineString, tol: float) -> float:
    """Fraction of ``a`` whose sampled points lie within ``tol`` of ``b``."""

    from shapely.geometry import Point

    pts = _sample_points(line_a, 20)
    within = sum(1 for pt in pts if line_b.distance(Point(pt)) <= tol)
    return within / len(pts) if pts else 0.0


def _endpoint_pair_cost(line_a: LineString, line_b: LineString) -> float:
    """Cost of pairing ``a``'s endpoints to ``b``'s in reversed orientation."""

    (ax0, ay0), (ax1, ay1) = line_a.coords[0], line_a.coords[-1]
    (bx0, by0), (bx1, by1) = line_b.coords[0], line_b.coords[-1]

    def dist(p, q):
        return math.hypot(p[0] - q[0], p[1] - q[1])

    # reverse-twin pairing: a.start↔b.end, a.end↔b.start
    return 0.5 * (dist((ax0, ay0), (bx1, by1)) + dist((ax1, ay1), (bx0, by0)))


def _endpoint_pair_cost_same_dir(line_a: LineString, line_b: LineString) -> float:
    """Cost of pairing ``a``'s endpoints to ``b``'s in the SAME orientation.

    Used for same-direction (forward) duplicate candidates: a.start↔b.start,
    a.end↔b.end.
    """

    (ax0, ay0), (ax1, ay1) = line_a.coords[0], line_a.coords[-1]
    (bx0, by0), (bx1, by1) = line_b.coords[0], line_b.coords[-1]

    def dist(p, q):
        return math.hypot(p[0] - q[0], p[1] - q[1])

    return 0.5 * (dist((ax0, ay0), (bx0, by0)) + dist((ax1, ay1), (bx1, by1)))


_GRADE_KEYS = ("bridge", "tunnel", "level")


def _grade_conflict(row_a: dict[str, Any], row_b: dict[str, Any]) -> bool:
    """True when the pair straddles a grade boundary (guard §8.2, invariant §3.6).

    A conflict exists when explicit ``level`` differs, or bridge/tunnel status
    differs — a strong signal the two carriageways are at different grades and
    must never be collapsed.
    """

    def norm(value: Any) -> str:
        return "" if value is None else str(value).strip().lower()

    level_a, level_b = norm(row_a.get("level")), norm(row_b.get("level"))
    if level_a and level_b and level_a != level_b:
        return True
    for key in ("bridge", "tunnel"):
        a_set = norm(row_a.get(key)) not in ("", "no", "0", "false")
        b_set = norm(row_b.get(key)) not in ("", "no", "0", "false")
        if a_set != b_set:
            return True
    return False


def _median_evidence(row_a: dict[str, Any], row_b: dict[str, Any]) -> MedianEvidence:
    """Source-derived median evidence for the pair.

    Only source tags are consulted here (imagery/external evidence enters later,
    §7.2). A ``dual_carriageway`` hint or an explicit median tag yields SOURCE;
    otherwise the source is silent → UNRESOLVED (never NONE, which would falsely
    assert "no median exists").
    """

    def norm(value: Any) -> str:
        return "" if value is None else str(value).strip().lower()

    for row in (row_a, row_b):
        if "dual" in norm(row.get("osm_highway")) or "dual" in norm(row.get("name")):
            return MedianEvidence.SOURCE
        if norm(row.get("median")) not in ("", "no"):
            return MedianEvidence.SOURCE
    return MedianEvidence.UNRESOLVED


# --- feature extraction ------------------------------------------------------


def extract_features(
    segment_a: str,
    geom_a: LineString,
    row_a: dict[str, Any],
    segment_b: str,
    geom_b: LineString,
    row_b: dict[str, Any],
    config: ClassifierConfig,
) -> PairFeatures:
    """Compute the full §7.2 feature vector for one candidate pair."""

    geom_b_rev = LineString(list(reversed(list(geom_b.coords))))
    median_sep, sep_var = _lateral_separation(geom_a, geom_b)
    length_a, length_b = geom_a.length, geom_b.length
    length_ratio = (
        min(length_a, length_b) / max(length_a, length_b)
        if max(length_a, length_b) > 0
        else 0.0
    )

    def norm(value: Any) -> str:
        return "" if value is None else str(value).strip().lower()

    return PairFeatures(
        segment_a=segment_a,
        segment_b=segment_b,
        hausdorff_m=float(geom_a.hausdorff_distance(geom_b)),
        reversed_hausdorff_m=float(geom_a.hausdorff_distance(geom_b_rev)),
        median_lateral_sep_m=median_sep,
        lateral_sep_variance=sep_var,
        overlap_ratio=_overlap_ratio(geom_a, geom_b, config.logical_max_lateral_sep_m),
        bearing_diff_deg=_bearing_diff_from_opposite(geom_a, geom_b),
        endpoint_pair_cost_m=_endpoint_pair_cost(geom_a, geom_b),
        length_ratio=length_ratio,
        same_name=bool(norm(row_a.get("name")) and norm(row_a.get("name")) == norm(row_b.get("name"))),
        same_road_class=norm(row_a.get("road_type")) == norm(row_b.get("road_type")),
        both_dual=norm(row_a.get("direction")) == "2" and norm(row_b.get("direction")) == "2",
        grade_conflict=_grade_conflict(row_a, row_b),
        median_evidence=_median_evidence(row_a, row_b),
    )


# --- classification (§7.3) ---------------------------------------------------


def _rule_and_class(
    features: PairFeatures, config: ClassifierConfig
) -> tuple[CarriagewayClass, DecisionType, float, list[str], str]:
    """Core decision logic. Returns (class, decision_type, confidence, evidence, rule_id)."""

    evidence: list[str] = []

    # Hard guard first: grade conflict is never collapsed (invariant §3.6, §8.2).
    if features.grade_conflict:
        evidence.append("grade_conflict")
        return (
            CarriagewayClass.PARALLEL_DISTINCT,
            DecisionType.RETAIN,
            0.9,
            evidence,
            "GRADE_GUARD_V1",
        )

    # Median evidence forces divided-pair retention (§7.3 divided pair).
    if features.median_evidence == MedianEvidence.SOURCE:
        evidence.append("source_median")
        return (
            CarriagewayClass.DIVIDED_PAIR,
            DecisionType.RETAIN,
            0.85,
            evidence,
            "MEDIAN_DIVIDED_V1",
        )

    sep = features.median_lateral_sep_m
    overlap = features.overlap_ratio

    # Exact duplicate: very high overlap, near-zero lateral separation (§7.3).
    if (
        overlap >= config.exact_overlap_ratio
        and sep <= config.exact_lateral_sep_m
        and features.length_ratio >= 0.95
    ):
        evidence.extend(["high_overlap", "near_zero_separation"])
        return (
            CarriagewayClass.EXACT_DUPLICATE,
            DecisionType.COLLAPSE,
            0.98,
            evidence,
            "EXACT_DUP_V1",
        )

    # Ambiguity band straddling the logical/divided boundary — defer (§3.7).
    lo = config.divided_min_lateral_sep_m - config.ambiguous_sep_band_m
    hi = config.divided_min_lateral_sep_m + config.ambiguous_sep_band_m
    if lo <= sep <= hi and features.median_evidence == MedianEvidence.UNRESOLVED:
        evidence.append("separation_in_ambiguity_band")
        return (
            CarriagewayClass.AMBIGUOUS,
            DecisionType.OVERRIDE,
            0.4,
            evidence,
            "AMBIGUOUS_SEP_V1",
        )

    # Logical duplicate: same physical road, high overlap, low separation, no
    # median evidence, low separation variance (§7.3 logical duplicate).
    if (
        overlap >= config.logical_min_overlap_ratio
        and sep <= config.logical_max_lateral_sep_m
        and features.lateral_sep_variance <= config.divided_max_sep_variance
    ):
        evidence.extend(["high_overlap", "no_median_evidence"])
        if features.same_name:
            evidence.append("same_name")
        return (
            CarriagewayClass.LOGICAL_DUPLICATE,
            DecisionType.COLLAPSE,
            0.8,
            evidence,
            "LOGICAL_DUP_V1",
        )

    # Divided pair: consistent non-zero separation, low variance, opposite dirs.
    if (
        sep >= config.divided_min_lateral_sep_m
        and features.lateral_sep_variance <= config.divided_max_sep_variance
    ):
        evidence.append("consistent_lateral_separation")
        return (
            CarriagewayClass.DIVIDED_PAIR,
            DecisionType.RETAIN,
            0.75,
            evidence,
            "DIVIDED_SEP_V1",
        )

    # Everything else: distinct parallel road (high variance / low overlap).
    evidence.append("high_variance_or_low_overlap")
    return (
        CarriagewayClass.PARALLEL_DISTINCT,
        DecisionType.RETAIN,
        0.7,
        evidence,
        "PARALLEL_DISTINCT_V1",
    )


def classify_pair(
    features: PairFeatures,
    config: ClassifierConfig | None = None,
) -> Classification:
    """Classify one candidate pair (spec §7.3), emitting a DecisionRecord."""

    config = config or ClassifierConfig()
    cw_class, decision_type, confidence, evidence, rule_id = _rule_and_class(
        features, config
    )
    inputs = [features.segment_a, features.segment_b]
    # Collapse produces one canonical output; retain/override keep both.
    outputs = (
        [sorted(inputs)[0]]
        if decision_type == DecisionType.COLLAPSE
        else list(inputs)
    )
    decision = DecisionRecord(
        decision_id=decision_id(decision_type.value, inputs, rule_id),
        decision_type=decision_type,
        inputs=inputs,
        outputs=outputs,
        rule_id=rule_id,
        evidence_refs=evidence,
        confidence=confidence,
        approval_status=ApprovalStatus.PROPOSED,
        reason=f"{cw_class.value} via {rule_id}",
        metrics=features.to_dict(),
    )
    return Classification(
        segment_a=features.segment_a,
        segment_b=features.segment_b,
        carriageway_class=cw_class,
        confidence=confidence,
        evidence_refs=evidence,
        decision=decision,
        features=features,
    )


def _preserved_values_equal(
    links: "gpd.GeoDataFrame",
    left: int,
    right: int,
    columns: tuple[str, ...],
) -> bool:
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

# --- candidate generation (§7.1) ---------------------------------------------


def _row_dict(links: "gpd.GeoDataFrame", pos: int, columns: Iterable[str]) -> dict[str, Any]:
    return {col: links.iloc[pos][col] for col in columns if col in links.columns}


def generate_candidates(
    links: "gpd.GeoDataFrame",
    config: ClassifierConfig | None = None,
    *,
    id_col: str = "link_id",
    from_col: str = "from_node",
    to_col: str = "to_node",
    direction_col: str = "direction",
    dual_value: str = "2",
) -> list[tuple[int, int]]:
    """Bounded reverse-pair candidate generation (spec §7.1, §18.3).

    Returns index pairs ``(pos_a, pos_b)`` into ``links`` that pass all cheap
    gates: both dual, bbox overlap within ``bbox_pad_m``, near-anti-parallel
    bearing, and pairable endpoints. Uses geopandas' spatial index so the pass
    is near-linear rather than O(n²). The heavy §7.2 features are computed only
    for surviving candidates by :func:`classify_candidates`.
    """

    config = config or ClassifierConfig()
    geoms = list(links.geometry)
    directions = [str(v) for v in links[direction_col].to_numpy()]
    from_vals = [str(v) for v in links[from_col].to_numpy()]
    to_vals = [str(v) for v in links[to_col].to_numpy()]

    try:
        sindex = links.sindex
    except (AttributeError, ValueError):  # pragma: no cover - no spatial index
        sindex = None

    seen: set[tuple[int, int]] = set()
    candidates: list[tuple[int, int]] = []

    for pos_a in range(len(links)):
        geom_a = geoms[pos_a]
        if geom_a is None:
            continue
        a_is_dual = directions[pos_a] == dual_value
        # A dual link anchors reverse-twin search; any link can anchor a
        # same-direction search when that mode is enabled.
        if not a_is_dual and not config.detect_same_direction:
            continue
        bbox = geom_a.buffer(config.bbox_pad_m).bounds
        if sindex is not None:
            neighbours = list(sindex.intersection(bbox))
        else:  # fallback: scan all
            neighbours = range(len(links))

        for pos_b in neighbours:
            if pos_b <= pos_a:
                continue
            geom_b = geoms[pos_b]
            if geom_b is None:
                continue
            key = (pos_a, pos_b)
            if key in seen:
                continue
            b_is_dual = directions[pos_b] == dual_value

            # (1) reverse-twin candidate: both dual, near-anti-parallel, endpoints
            #     pair in reversed orientation.
            is_reverse = (
                a_is_dual and b_is_dual
                and _bearing_diff_from_opposite(geom_a, geom_b)
                <= config.max_bearing_from_opposite_deg
                and _endpoint_pair_cost(geom_a, geom_b) <= config.endpoint_pair_tol_m
            )

            # (2) same-direction candidate (opt-in): near-parallel, endpoints
            #     pair in the SAME orientation. Catches forward duplicates that
            #     the anti-parallel search never sees.
            is_same_dir = (
                config.detect_same_direction
                and _bearing_diff_from_parallel(geom_a, geom_b)
                <= config.max_bearing_from_parallel_deg
                and _endpoint_pair_cost_same_dir(geom_a, geom_b)
                <= config.endpoint_pair_tol_m
            )

            if is_reverse or is_same_dir:
                seen.add(key)
                candidates.append(key)

    return candidates


def classify_candidates(
    links: "gpd.GeoDataFrame",
    config: ClassifierConfig | None = None,
    *,
    id_col: str = "link_id",
    feature_columns: Iterable[str] = (
        "name",
        "road_type",
        "osm_highway",
        "direction",
        "bridge",
        "tunnel",
        "level",
        "median",
    ),
) -> list[Classification]:
    """End-to-end P1.2→P1.3: candidates → features → class + DecisionRecord.

    Returns one :class:`Classification` per candidate pair. Callers apply the
    resulting decisions (collapse exact/logical, keep divided/parallel, defer
    ambiguous) — this function decides but never mutates ``links``.
    """

    config = config or ClassifierConfig()
    candidates = generate_candidates(links, config, id_col=id_col)
    geoms = list(links.geometry)
    ids = [str(v) for v in links[id_col].to_numpy()]

    results: list[Classification] = []
    for pos_a, pos_b in candidates:
        features = extract_features(
            ids[pos_a],
            geoms[pos_a],
            _row_dict(links, pos_a, feature_columns),
            ids[pos_b],
            geoms[pos_b],
            _row_dict(links, pos_b, feature_columns),
            config,
        )
        results.append(classify_pair(features, config))
    return results


_COLLAPSE_CLASSES = (
    CarriagewayClass.EXACT_DUPLICATE,
    CarriagewayClass.LOGICAL_DUPLICATE,
)


def classify_and_collapse(
    links: "gpd.GeoDataFrame",
    config: ClassifierConfig | None = None,
    *,
    id_col: str = "link_id",
    from_col: str = "from_node",
    preserve_columns: tuple[str, ...] = (),
) -> tuple["gpd.GeoDataFrame", dict[str, Any], list[DecisionRecord]]:
    """Multi-class dedup: collapse exact+logical duplicates, keep everything else.

    Drop-in richer sibling of :func:`aperta.aimsun_gpkg_prep.collapse_reverse_pairs`
    for the osmimporter step-7 ``dedup_strategy="classify"`` path. For every
    candidate pair classified ``exact_duplicate``/``logical_duplicate`` one row
    is dropped (the row whose ``from_col`` sorts later, for determinism);
    ``divided_pair``/``parallel_distinct``/``ambiguous`` keep both rows.

    Returns ``(deduped_links, stats, decisions)``. ``stats`` is shaped like the
    binary collapser's (``input_rows``/``output_rows``/``pairs_collapsed``/
    ``dual_rows_in``/``dual_rows_out``) plus a ``class_counts`` breakdown and
    ``ambiguous_pairs``. ``decisions`` is the ledger of every classification.
    """

    config = config or ClassifierConfig()
    classifications = classify_candidates(links, config, id_col=id_col)

    id_to_pos = {str(v): i for i, v in enumerate(links[id_col].to_numpy())}
    from_vals = [str(v) for v in links[from_col].to_numpy()]
    direction_in = int((links["direction"].astype(str) == "2").sum()) if "direction" in links.columns else 0

    drop_positions: set[int] = set()
    class_counts: dict[str, int] = {c.value: 0 for c in CarriagewayClass}
    pairs_collapsed = 0
    ambiguous_pairs = 0
    decisions: list[DecisionRecord] = []

    for result in classifications:
        class_counts[result.carriageway_class.value] += 1
        decisions.append(result.decision)
        if result.carriageway_class == CarriagewayClass.AMBIGUOUS:
            ambiguous_pairs += 1
        if result.carriageway_class not in _COLLAPSE_CLASSES:
            continue
        pos_a = id_to_pos.get(result.segment_a)
        pos_b = id_to_pos.get(result.segment_b)
        if pos_a is None or pos_b is None:
            continue
        if pos_a in drop_positions or pos_b in drop_positions:
            continue
        # keep the row whose from_node sorts first; drop the other (determinism)
        drop_pos = pos_b if from_vals[pos_a] <= from_vals[pos_b] else pos_a
        drop_positions.add(drop_pos)
        pairs_collapsed += 1

    if drop_positions:
        keep_mask = [pos not in drop_positions for pos in range(len(links))]
        deduped = links.iloc[keep_mask].copy()
    else:
        deduped = links.copy()

    direction_out = (
        int((deduped["direction"].astype(str) == "2").sum())
        if "direction" in deduped.columns
        else 0
    )
    stats = {
        "input_rows": int(len(links)),
        "output_rows": int(len(deduped)),
        "pairs_collapsed": int(pairs_collapsed),
        "dual_rows_in": direction_in,
        "dual_rows_out": direction_out,
        "class_counts": class_counts,
        "ambiguous_pairs": int(ambiguous_pairs),
        "candidates": int(len(classifications)),
    }
    return deduped, stats, decisions
