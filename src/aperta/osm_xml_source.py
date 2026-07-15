"""Produce the OSM XML derivative the SUMO shadow harness consumes (spec §P2.2).

netconvert reads OSM XML (``--osm-files``), while the canonical pipeline works
from a frozen PBF / bbox. This module produces an OSM XML that preserves source
IDs and records a digest linking it back to its origin, so the shadow run and
the canonical build provably share one source (invariant §3.1, manifest §5.1).

Two entry points:

- :func:`osm_xml_digest` — content hash of an OSM XML for manifest linkage.
- :func:`fetch_osm_xml_bbox` — obtain OSM XML for a bounding box via the Overpass
  API (used when the pipeline works from a live bbox rather than a local PBF).

PBF→XML conversion (via ``osmium``/``osmconvert``) is intentionally left to an
external tool when a PBF is the frozen source; this module only handles the
digesting and the bbox-fetch path that the current AWR PoC uses.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def osm_xml_digest(osm_xml_path: str | Path) -> str:
    """Return ``sha256:...`` over the OSM XML bytes (manifest linkage §5.1)."""

    digest = hashlib.sha256()
    with Path(osm_xml_path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def fetch_osm_xml_bbox(
    north: float,
    south: float,
    east: float,
    west: float,
    out_path: str | Path,
    *,
    timeout_s: int = 180,
) -> Path:
    """Fetch raw OSM XML for a bbox via Overpass and write it to ``out_path``.

    Preserves relations and source node/way/relation IDs (Overpass returns the
    unmodified source objects), which is what the shadow harness needs for
    lineage. Requires network access and the ``requests`` package.

    Args:
        north/south/east/west: bbox in EPSG:4326 degrees.
        out_path: destination ``.osm.xml`` path.
        timeout_s: Overpass query timeout.

    Returns:
        The written path.
    """

    import requests  # lazy: only needed for the live-fetch path

    query = (
        f"[out:xml][timeout:{timeout_s}];"
        f"("
        f"node({south},{west},{north},{east});"
        f"way({south},{west},{north},{east});"
        f"relation({south},{west},{north},{east});"
        f");"
        f"(._;>;);"
        f"out meta;"
    )
    response = requests.post(
        "https://overpass-api.de/api/interpreter",
        data={"data": query},
        timeout=timeout_s + 30,
    )
    response.raise_for_status()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(response.content)
    return out_path
