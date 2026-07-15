"""Deterministic canonical identity service (spec §5.2, §6, §17.1).

Every canonical entity needs a stable ID that is:

- **deterministic** — the same logical input always yields the same ID, so a
  re-run produces an identical canonical digest (invariant §3.10);
- **source-anchored** — derived from source lineage, never from a simulator ID
  (invariant §3.2);
- **collision-free** in practice — content-addressed from the full ordered
  input tuple (spec §17.1 target: 0 collisions).

IDs are minted from a namespaced, order-normalised key hashed to a short hex
digest. Order normalisation matters for symmetric relationships (a carriageway
group or reverse pair {A,B} must mint the same ID regardless of member order),
while directed entities (segments) deliberately keep orientation in the key.

The functions here are pure and Aimsun-free; they take strings/IDs only and
carry no geometry, matching the :mod:`aperta.network_entities` dataclasses.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

# Short digest length (hex chars). 12 hex = 48 bits; for the entity counts in a
# city-scale extract (< ~10^6) the birthday-collision probability is < 10^-6.
_DIGEST_LEN = 12


def _digest(namespace: str, parts: Iterable[str]) -> str:
    """Namespaced content hash over an ordered sequence of string parts.

    A unit separator (0x1f) joins parts so that ``["a", "bc"]`` and
    ``["ab", "c"]`` never collide.
    """

    payload = namespace + "\x1f" + "\x1f".join(parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return digest[:_DIGEST_LEN]


def source_way_id(osm_way_id: int | str) -> str:
    """Canonical ID for an immutable OSM source way (spec §6.1)."""

    return f"way:{osm_way_id}"


def source_node_id(osm_node_id: int | str) -> str:
    """Canonical ID for an immutable OSM source node."""

    return f"node:{osm_node_id}"


def directed_segment_id(
    from_node: str,
    to_node: str,
    *,
    key: int | str = 0,
) -> str:
    """Stable ID for one directed travel segment (spec §6.2).

    Orientation is preserved: ``(A, B)`` and ``(B, A)`` mint different IDs, since
    they are distinct directed segments. ``key`` disambiguates parallel edges
    between the same node pair (the OSMnx edge key ``k``).
    """

    return "seg:" + _digest("segment", [str(from_node), str(to_node), str(key)])


def carriageway_group_id(member_segment_ids: Iterable[str]) -> str:
    """Stable ID for a carriageway group (spec §6.3).

    Symmetric: the group ID is independent of member order, so pairing segments
    ``{X, Y}`` in either order yields the same group.
    """

    members = sorted({str(sid) for sid in member_segment_ids})
    return "cwg:" + _digest("carriageway_group", members)


def junction_cluster_id(member_source_nodes: Iterable[str]) -> str:
    """Stable ID for a junction cluster (spec §6.4).

    Symmetric over its member source nodes: cluster membership order and
    discovery order do not change the ID, only the set of nodes does.
    """

    members = sorted({str(nid) for nid in member_source_nodes})
    return "jct:" + _digest("junction_cluster", members)


def reverse_pair_key(segment_a: str, segment_b: str) -> str:
    """Order-independent key identifying a candidate reverse/carriageway pair.

    Used to deduplicate candidate pairs and to key decision records so that the
    same pair is never classified twice under swapped order.
    """

    lo, hi = sorted((str(segment_a), str(segment_b)))
    return "pair:" + _digest("reverse_pair", [lo, hi])


def decision_id(
    decision_type: str,
    inputs: Iterable[str],
    rule_id: str,
) -> str:
    """Deterministic ID for a decision-ledger row (spec §6.9).

    Content-addressed from the decision type, its (order-normalised) inputs and
    the applied rule, so re-running the same rule on the same inputs produces a
    stable, idempotent ledger row (property test §16.2: applying an accepted
    decision twice is idempotent).
    """

    normalised_inputs = sorted({str(item) for item in inputs})
    return "dec:" + _digest("decision", [decision_type, rule_id, *normalised_inputs])
