"""Parse a SUMO ``.net.xml`` into a tool-agnostic normalized network (spec §10.2).

``parse_sumo_network`` reads a netconvert output with ``sumolib`` and flattens it
into plain dataclasses that the differential quality engine (spec §12) compares
against the canonical graph and the Aimsun import — without any SUMO objects
leaking downstream. Original OSM IDs are preserved (via ``--output.original-names``
in the shadow harness) so SUMO nodes/edges can be traced back to source lineage
(invariant §3.3).

Normalizes: junctions, edges, lanes, connections, internal connector lanes,
signals, original IDs, shapes, and (optionally) warnings from a run log.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


@dataclass
class NormNode:
    node_id: str
    node_type: str
    x: float
    y: float
    orig_id: str | None
    is_internal: bool
    tls_id: str | None
    shape: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class NormLane:
    lane_id: str
    edge_id: str
    index: int
    speed: float
    length: float
    width: float
    shape: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class NormEdge:
    edge_id: str
    from_node: str
    to_node: str
    orig_id: str | None
    function: str
    num_lanes: int
    length: float
    is_internal: bool
    lanes: list[NormLane] = field(default_factory=list)


@dataclass
class NormConnection:
    from_edge: str
    to_edge: str
    from_lane: int
    to_lane: int
    via: str | None
    direction: str | None
    tl: str | None


@dataclass
class NormalizedToolNetwork:
    """Tool-agnostic normalized network (spec §10.2)."""

    tool: str
    node_count: int
    edge_count: int
    lane_count: int
    connection_count: int
    nodes: list[NormNode] = field(default_factory=list)
    edges: list[NormEdge] = field(default_factory=list)
    connections: list[NormConnection] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _shape(obj: Any) -> list[tuple[float, float]]:
    try:
        return [(float(x), float(y)) for x, y in obj.getShape()]
    except (AttributeError, TypeError, ValueError):
        return []


def parse_sumo_network(
    net_path: str | Path,
    *,
    include_internal: bool = True,
    warnings: list[str] | None = None,
) -> NormalizedToolNetwork:
    """Read ``net_path`` with sumolib and normalize it (spec §10.2).

    Args:
        net_path: path to a ``.net.xml`` produced by netconvert.
        include_internal: keep internal (junction-internal connector) edges and
            junctions — needed for connector-geometry comparison (§12.3), which
            is why it defaults on.
        warnings: optional pre-collected warning lines (e.g. from the shadow
            run's stderr) to attach to the normalized network.

    Returns:
        A :class:`NormalizedToolNetwork`.
    """

    import sumolib  # lazy; optional dependency

    net = sumolib.net.readNet(
        str(net_path),
        withInternal=include_internal,
        withConnections=True,
    )

    nodes: list[NormNode] = []
    for node in net.getNodes():
        is_internal = bool(node.getType() == "internal" or node.getID().startswith(":"))
        if is_internal and not include_internal:
            continue
        x, y = node.getCoord()
        nodes.append(
            NormNode(
                node_id=node.getID(),
                node_type=node.getType(),
                x=float(x),
                y=float(y),
                orig_id=_orig_id(node),
                is_internal=is_internal,
                tls_id=node.getTLSID() if node.getTLSID() else None,
                shape=_shape(node),
            )
        )

    edges: list[NormEdge] = []
    lane_total = 0
    for edge in net.getEdges(withInternal=include_internal):
        is_internal = bool(edge.getFunction() == "internal" or edge.getID().startswith(":"))
        lanes: list[NormLane] = []
        for lane in edge.getLanes():
            lanes.append(
                NormLane(
                    lane_id=lane.getID(),
                    edge_id=edge.getID(),
                    index=lane.getIndex(),
                    speed=float(lane.getSpeed()),
                    length=float(lane.getLength()),
                    width=float(lane.getWidth()),
                    shape=_shape(lane),
                )
            )
        lane_total += len(lanes)
        edges.append(
            NormEdge(
                edge_id=edge.getID(),
                from_node=edge.getFromNode().getID() if edge.getFromNode() else "",
                to_node=edge.getToNode().getID() if edge.getToNode() else "",
                orig_id=_orig_id(edge),
                function=edge.getFunction() or "normal",
                num_lanes=edge.getLaneNumber(),
                length=float(edge.getLength()),
                is_internal=is_internal,
                lanes=lanes,
            )
        )

    connections: list[NormConnection] = []
    for edge in net.getEdges(withInternal=include_internal):
        # getOutgoing() maps each reachable target edge to its connection list.
        for to_edge, conns in edge.getOutgoing().items():
            for conn in conns:
                from_lane = conn.getFromLane()
                to_lane = conn.getToLane()
                connections.append(
                    NormConnection(
                        from_edge=edge.getID(),
                        to_edge=to_edge.getID() if to_edge else "",
                        from_lane=from_lane.getIndex() if from_lane else -1,
                        to_lane=to_lane.getIndex() if to_lane else -1,
                        via=_conn_via(conn),
                        direction=_conn_attr(conn, "getDirection"),
                        tl=_conn_tls(conn),
                    )
                )

    return NormalizedToolNetwork(
        tool="sumo",
        node_count=len(nodes),
        edge_count=len(edges),
        lane_count=lane_total,
        connection_count=len(connections),
        nodes=nodes,
        edges=edges,
        connections=connections,
        warnings=list(warnings or []),
    )


def _orig_id(obj: Any) -> str | None:
    """Best-effort source (OSM) identity for a SUMO node/edge (invariant §3.3).

    netconvert encodes the OSM way id directly in the edge id: a leading ``-``
    marks the reverse direction and a trailing ``#n`` marks a split segment, so
    ``-100#1`` and ``100#0`` both trace to OSM way ``100``. Internal edges
    (``:cluster_...``) have no source way. An explicit ``origId`` param (present
    on lanes when geometry is removed) is preferred when available.
    """

    try:
        explicit = obj.getParam("origId")
        if explicit:
            return explicit
    except (AttributeError, TypeError):
        pass
    try:
        raw = str(obj.getID())
    except (AttributeError, TypeError):
        return None
    if raw.startswith(":"):  # internal junction edge/node — no source way
        return None
    core = raw.lstrip("-")
    core = core.split("#", 1)[0]
    return core or None


def _conn_via(conn: Any) -> str | None:
    try:
        via = conn.getViaLaneID()
        return via or None
    except (AttributeError, TypeError):
        return None


def _conn_tls(conn: Any) -> str | None:
    """Return the TLS id controlling this connection, or None if uncontrolled."""

    try:
        if conn.getTLLinkIndex() < 0:
            return None
        tls = conn.getTLSID()
        return str(tls) if tls else None
    except (AttributeError, TypeError):
        return None


def _conn_attr(conn: Any, method: str) -> str | None:
    try:
        value = getattr(conn, method)()
        return str(value) if value not in (None, "") else None
    except (AttributeError, TypeError):
        return None
