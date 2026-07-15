"""Compare two Aimsun layer section GeoJSON exports."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from aperta.aimsun_geometry_quality import compare_line_sets, write_comparison_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-sections", required=True, type=Path)
    parser.add_argument("--candidate-sections", required=True, type=Path)
    parser.add_argument("--out-json", required=True, type=Path)
    parser.add_argument("--out-md", type=Path)
    parser.add_argument(
        "--crs",
        default="EPSG:32638",
        help="CRS to assign to Aimsun model-coordinate GeoJSON before measuring.",
    )
    args = parser.parse_args(argv)

    reference = _read_aimsun_geojson(args.reference_sections, args.crs)
    candidate = _read_aimsun_geojson(args.candidate_sections, args.crs)
    report = compare_line_sets(reference, candidate)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.out_md is not None:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(write_comparison_markdown(report), encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0


def _read_aimsun_geojson(path: Path, crs: str) -> gpd.GeoDataFrame:
    frame = gpd.read_file(path)
    # GeoJSON defaults to WGS84 when no CRS is stored, but the exporter writes
    # Aimsun model coordinates. Assign the caller-supplied projected CRS so
    # distance/length metrics are interpreted in metres.
    return frame.set_crs(crs, allow_override=True)


if __name__ == "__main__":
    raise SystemExit(main())
