"""Junction candidate clustering with hard grade guards (spec §8.1, §8.2).

Groups nearby OSM source nodes into :class:`~aperta.network_entities.JunctionCluster`
candidates so that turns/movements are generated against explicit junction
semantics rather than the raw over-noded graph.

Design constraint (invariant §3.6, guards §8.2): a cluster must **never** merge
nodes across a grade boundary — a different explicit ``layer``/``level``, or a
bridge/tunnel incompatibility, or an entry in an explicit exclusion list. The
guard is enforced *per candidate merge*, before any union, so no distance
threshold can bypass it (property test §16.2). Proximity only ever proposes a
merge; the guard can always veto it.

Clustering is a union-find over node pairs that are (a) within
``proximity_m`` and (b) not vetoed by a grade guard. Incident-edge continuity
and divided-road pairing can tighten or extend candidates later; this module
provides the proximity+guard core with stable cluster IDs.

Pure / Aimsun-free: operates on the plain ``nodes`` GeoDataFrame (columns
``node_id``, ``highway`` and a Point ``geometry``) plus an optional per-node
grade map. Geometry is kept as WKT on the emitted cluster so records stay
serializable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping

from aperta.network_entities import JunctionCluster, JunctionType
from aperta.network_identity import junction_cluster_id

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd


@dataclass(frozen=True)
class ClusterConfig:
    """Junction clustering thresholds (spec §8.1)."""

    proximity_m: float = 20.0
    # nodes tagged with these highway values are junction-relevant anchors;
    # others (e.g. bare geometry vertices) still cluster but never force a merge.
    anchor_highways: tuple[str, ...] = (
        "traffic_signals",
        "crossing",
        "mini_roundabout",
        "motorway_junction",
        "stop",
        "give_way",
    )


@dataclass
class NodeGrade:
    """Per-node grade descriptor used by the guard."""

    level: str = ""
    bridge: bool = False
    tunnel: bool = False


def _norm(value: Any) -> str:
    return "" if value is None else str(value).strip().lower()


def grade_from_row(row: Mapping[str, Any]) -> NodeGrade:
    """Build a :class:`NodeGrade` from a node/link row's grade columns."""

    def flag(key: str) -> bool:
        return _norm(row.get(key)) not in ("", "no", "0", "false")

    return NodeGrade(
        level=_norm(row.get("level")) or _norm(row.get("layer")),
        bridge=flag("bridge"),
        tunnel=flag("tunnel"),
    )


def grade_guard_blocks(a: NodeGrade, b: NodeGrade) -> bool:
    """True when a and b must NOT be merged into one junction (guard §8.2).

    A block occurs on any of:
    - both have explicit levels/layers that differ;
    - bridge status differs;
    - tunnel status differs.

    When neither node carries grade info, the guard does not block (the pair may
    still be merged on proximity) — absence of evidence is not evidence of a
    grade boundary, but *conflicting* evidence always vetoes.
    """

    if a.level and b.level and a.level != b.level:
        return True
    if a.bridge != b.bridge:
        return True
    if a.tunnel != b.tunnel:
        return True
    return False


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._members = [{i} for i in range(size)]

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def union(self, i: int, j: int) -> None:
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            root, child = min(ri, rj), max(ri, rj)
            self._parent[child] = root
            self._members[root].update(self._members[child])

    def members(self, i: int) -> set[int]:
        return set(self._members[self.find(i)])


def cluster_junctions(
    nodes: "gpd.GeoDataFrame",
    config: ClusterConfig | None = None,
    *,
    id_col: str = "node_id",
    grades: Mapping[str, NodeGrade] | None = None,
    exclusion_pairs: set[frozenset[str]] | None = None,
) -> list[JunctionCluster]:
    """Cluster nearby nodes into junction candidates (spec §8.1) under grade guards.

    Args:
        nodes: node GeoDataFrame with ``id_col`` and a Point ``geometry``.
        config: proximity + anchor configuration.
        grades: optional ``node_id -> NodeGrade`` map; when absent, grade columns
            on the node rows themselves are consulted via :func:`grade_from_row`.
        exclusion_pairs: explicit ``frozenset({node_a, node_b})`` pairs that must
            never be merged (high-confidence manual boundary, §8.2).

    Returns:
        One :class:`JunctionCluster` per multi-node cluster AND per singleton, so
        every source node has exactly one stable junction membership. Clusters
        carry the anchor point (centroid of members) as WKT.
    """

    config = config or ClusterConfig()
    exclusion_pairs = exclusion_pairs or set()
    n = len(nodes)
    ids = [str(v) for v in nodes[id_col].to_numpy()]
    geoms = list(nodes.geometry)

    def node_grade(pos: int) -> NodeGrade:
        if grades is not None and ids[pos] in grades:
            return grades[ids[pos]]
        row = {col: nodes.iloc[pos][col] for col in nodes.columns if col != "geometry"}
        return grade_from_row(row)

    uf = _UnionFind(n)
    node_grades = [node_grade(pos) for pos in range(n)]

    def blocked_by_component(left: int, right: int) -> bool:
        """Prevent a transitive merge from crossing a grade boundary."""
        return any(
            grade_guard_blocks(node_grades[pos_a], node_grades[pos_b])
            for pos_a in uf.members(left)
            for pos_b in uf.members(right)
        )

    try:
        sindex = nodes.sindex
    except (AttributeError, ValueError):  # pragma: no cover
        sindex = None

    for pos_a in range(n):
        geom_a = geoms[pos_a]
        if geom_a is None:
            continue
        bbox = geom_a.buffer(config.proximity_m).bounds
        neighbours = (
            list(sindex.intersection(bbox)) if sindex is not None else range(n)
        )
        for pos_b in neighbours:
            if pos_b <= pos_a:
                continue
            geom_b = geoms[pos_b]
            if geom_b is None:
                continue
            if geom_a.distance(geom_b) > config.proximity_m:
                continue
            if frozenset({ids[pos_a], ids[pos_b]}) in exclusion_pairs:
                continue
            # HARD guard — proximity proposes, the guard disposes (§8.2).
            if blocked_by_component(pos_a, pos_b):
                continue
            uf.union(pos_a, pos_b)

    members: dict[int, list[int]] = {}
    for pos in range(n):
        members.setdefault(uf.find(pos), []).append(pos)

    clusters: list[JunctionCluster] = []
    for positions in members.values():
        member_ids = sorted(ids[p] for p in positions)
        pts = [geoms[p] for p in positions if geoms[p] is not None]
        if pts:
            cx = sum(p.x for p in pts) / len(pts)
            cy = sum(p.y for p in pts) / len(pts)
            anchor_wkt = f"POINT ({cx} {cy})"
        else:
            anchor_wkt = None
        clusters.append(
            JunctionCluster(
                junction_id=junction_cluster_id(member_ids),
                member_source_nodes=member_ids,
                anchor_wkt=anchor_wkt,
                junction_type=JunctionType.INTERSECTION,
                confidence=1.0 if len(member_ids) == 1 else 0.7,
            )
        )
    clusters.sort(key=lambda c: c.junction_id)
    return clusters
