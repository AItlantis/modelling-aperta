"""Export a canonical network to SUMO Plain XML + netconvert (spec §10.3, §3.4).

``export_sumo_plain`` writes SUMO Plain XML (node / edge / connection / type
files) from the canonical link/node view and then invokes ``netconvert`` to
assemble the ``.net.xml`` — it never hand-authors the final network (spec §10.3:
"must not directly hand-author final .net.xml"). Every emitted edge/node carries
its canonical/source id as an ``origId`` param so the export is traceable
(invariant §3.3, acceptance §17.5), and simulator-generated internal objects are
left to netconvert and labelled as derived.

The exporter is independent of the Aimsun exporter (invariant §3.4): both read
the same canonical view; neither consumes the other's output.

Input contract — a canonical view with:

- ``nodes``: rows with ``node_id`` and a projected Point ``geometry``;
- ``links``: rows with ``link_id``, ``from_node``, ``to_node``, ``lanes``,
  ``direction`` (``"1"``/``"-1"`` one-way, ``"2"`` two-way), ``road_type`` and a
  projected LineString ``geometry``.

CRS: the node/link geometry must already be in the working projected CRS; its
EPSG is written into the netconvert command so the network keeps real metres.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from aperta.sumo_env import resolve_sumo

if TYPE_CHECKING:  # pragma: no cover - typing only
    import geopandas as gpd


@dataclass
class SumoExportResult:
    nodes_xml: str
    edges_xml: str
    connections_xml: str
    types_xml: str
    netconvert_command_path: str
    net_path: str | None
    netconvert_exit_code: int | None
    edge_count: int
    node_count: int
    mapping_path: str
    derived_note: str = "internal junction lanes/connectors are netconvert-derived"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def ok(self) -> bool:
        return self.net_path is not None and self.netconvert_exit_code == 0


_ROAD_TYPE_SPEED = {  # m/s defaults per canonical road class
    "motorway": 33.3,
    "trunk": 27.8,
    "primary": 22.2,
    "secondary": 16.7,
    "tertiary": 13.9,
    "residential": 8.3,
    "default": 13.9,
}


def _type_id(road_type: Any) -> str:
    return "canon." + str(road_type or "default").strip().lower().replace(" ", "_")


def _speed_for(road_type: Any) -> float:
    key = str(road_type or "default").strip().lower()
    return _ROAD_TYPE_SPEED.get(key, _ROAD_TYPE_SPEED["default"])


def _param(key: str, value: Any) -> str:
    return f'<param key="{escape(key)}" value="{escape(str(value))}"/>'


def _write_nodes(nodes: "gpd.GeoDataFrame", id_col: str) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<nodes>"]
    for _, row in nodes.iterrows():
        geom = row.geometry
        if geom is None:
            continue
        nid = escape(str(row[id_col]))
        lines.append(
            f'  <node id="{nid}" x="{geom.x:.3f}" y="{geom.y:.3f}">'
            f"{_param('canonical_node_id', row[id_col])}</node>"
        )
    lines.append("</nodes>")
    return "\n".join(lines) + "\n"


def _shape_attr(geom: Any) -> str:
    pts = " ".join(f"{x:.3f},{y:.3f}" for x, y in geom.coords)
    return f'shape="{pts}"'


def _write_edges(
    links: "gpd.GeoDataFrame",
    id_col: str,
    from_col: str,
    to_col: str,
    lanes_col: str,
    direction_col: str,
    road_type_col: str,
) -> tuple[str, int, list[dict[str, Any]]]:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<edges>"]
    mapping: list[dict[str, Any]] = []
    count = 0

    def emit(edge_id: str, frm: str, to: str, lanes: int, rtype: Any, geom: Any, canon_id: Any):
        nonlocal count
        count += 1
        lines.append(
            f'  <edge id="{escape(edge_id)}" from="{escape(frm)}" to="{escape(to)}" '
            f'type="{escape(_type_id(rtype))}" numLanes="{max(1, lanes)}" '
            f'{_shape_attr(geom)}>'
            f"{_param('origId', canon_id)}{_param('canonical_id', canon_id)}</edge>"
        )
        mapping.append(
            {"canonical_id": str(canon_id), "target": "sumo", "target_type": "edge",
             "target_id": edge_id, "derived": False}
        )

    for _, row in links.iterrows():
        geom = row.geometry
        if geom is None:
            continue
        canon_id = row[id_col]
        frm, to = str(row[from_col]), str(row[to_col])
        try:
            lanes = int(float(row[lanes_col])) if lanes_col in links.columns else 1
        except (TypeError, ValueError):
            lanes = 1
        rtype = row[road_type_col] if road_type_col in links.columns else "default"
        direction = str(row[direction_col]) if direction_col in links.columns else "2"

        if direction == "-1":
            emit(f"-{canon_id}", to, frm, lanes, rtype, _reverse(geom), canon_id)
        else:
            emit(str(canon_id), frm, to, lanes, rtype, geom, canon_id)
            if direction == "2":
                emit(f"-{canon_id}", to, frm, lanes, rtype, _reverse(geom), canon_id)

    lines.append("</edges>")
    return "\n".join(lines) + "\n", count, mapping


def _reverse(geom: Any):
    from shapely.geometry import LineString

    return LineString(list(reversed(list(geom.coords))))


def _write_types(links: "gpd.GeoDataFrame", road_type_col: str) -> str:
    seen: set[str] = set()
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<types>"]
    rtypes = (
        links[road_type_col].tolist() if road_type_col in links.columns else ["default"]
    )
    for rtype in rtypes:
        tid = _type_id(rtype)
        if tid in seen:
            continue
        seen.add(tid)
        lines.append(
            f'  <type id="{escape(tid)}" priority="1" numLanes="1" '
            f'speed="{_speed_for(rtype):.2f}"/>'
        )
    lines.append("</types>")
    return "\n".join(lines) + "\n"


def export_sumo_plain(
    links: "gpd.GeoDataFrame",
    nodes: "gpd.GeoDataFrame",
    output_dir: str | Path,
    *,
    epsg: int,
    id_col: str = "link_id",
    node_id_col: str = "node_id",
    from_col: str = "from_node",
    to_col: str = "to_node",
    lanes_col: str = "lanes",
    direction_col: str = "direction",
    road_type_col: str = "road_type",
    run_netconvert: bool = True,
    netconvert: str | Path | None = None,
) -> SumoExportResult:
    """Write SUMO Plain XML from the canonical view and (optionally) build the net.

    Args:
        links/nodes: canonical link/node GeoDataFrames in the projected CRS.
        output_dir: destination directory.
        epsg: EPSG of the projected geometry (written into the netconvert command).
        run_netconvert: when True, invoke netconvert to assemble ``.net.xml``.
        netconvert: override the resolved binary.

    Returns:
        A :class:`SumoExportResult` with the XML paths, the exact netconvert
        command, the assembled net path (if built) and a canonical→edge mapping.
    """

    import json

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    nodes_xml = output_dir / "nodes.nod.xml"
    edges_xml = output_dir / "edges.edg.xml"
    conns_xml = output_dir / "connections.con.xml"
    types_xml = output_dir / "types.typ.xml"
    net_xml = output_dir / "network.net.xml"
    command_path = output_dir / "netconvert_command.txt"
    mapping_path = output_dir / "mapping.json"

    nodes_xml.write_text(_write_nodes(nodes, node_id_col), encoding="utf-8")
    edges_text, edge_count, mapping = _write_edges(
        links, id_col, from_col, to_col, lanes_col, direction_col, road_type_col
    )
    edges_xml.write_text(edges_text, encoding="utf-8")
    # Let netconvert generate connections from topology; an empty spec is valid.
    conns_xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<connections/>\n', encoding="utf-8"
    )
    types_xml.write_text(_write_types(links, road_type_col), encoding="utf-8")
    mapping_path.write_text(json.dumps(mapping, indent=2), encoding="utf-8")

    env = resolve_sumo(netconvert)
    # The Plain XML coordinates are already projected metres in the working CRS,
    # so netconvert must treat them as Cartesian (no --proj re-projection). The
    # working EPSG is recorded in the mapping/manifest, not applied here.
    argv = [
        env.netconvert,
        "--node-files", str(nodes_xml),
        "--edge-files", str(edges_xml),
        "--connection-files", str(conns_xml),
        "--type-files", str(types_xml),
        "--output-file", str(net_xml),
        "--offset.disable-normalization", "true",
        "--no-turnarounds", "true",
    ]
    command_path.write_text(
        f"# working CRS: EPSG:{epsg} (coordinates are projected metres)\n"
        + " ".join(argv),
        encoding="utf-8",
    )

    exit_code: int | None = None
    net_path: str | None = None
    if run_netconvert:
        completed = subprocess.run(argv, capture_output=True, text=True, check=False)
        exit_code = completed.returncode
        if net_xml.exists() and exit_code == 0:
            net_path = str(net_xml)
        else:
            (output_dir / "netconvert_export.err.txt").write_text(
                completed.stderr, encoding="utf-8"
            )

    return SumoExportResult(
        nodes_xml=str(nodes_xml),
        edges_xml=str(edges_xml),
        connections_xml=str(conns_xml),
        types_xml=str(types_xml),
        netconvert_command_path=str(command_path),
        net_path=net_path,
        netconvert_exit_code=exit_code,
        edge_count=edge_count,
        node_count=int(len(nodes)),
        mapping_path=str(mapping_path),
    )
