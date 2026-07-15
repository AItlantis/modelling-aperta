"""List Aimsun GKLayer ids, names, and direct object counts for a model."""

from __future__ import annotations

import json
import sys
import traceback
from collections import Counter
from pathlib import Path
from typing import Any


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("usage: inspect_aimsun_layers.py MODEL.ang OUT_JSON", file=sys.stderr)
        return 2
    model_path = Path(argv[1])
    out_json = Path(argv[2])
    out_json.parent.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {"model": str(model_path)}
    try:
        import PyANGConsole  # type: ignore

        console = PyANGConsole.ANGConsole()
        opened = bool(console.open(str(model_path)))
        report["opened"] = opened
        if not opened:
            raise RuntimeError(f"Could not open model: {model_path}")
        model = console.getModel()
        catalog = model.getCatalog()
        layer_type = model.getType("GKLayer")
        layers = catalog.getObjectsByType(layer_type)
        iterable = layers.values() if hasattr(layers, "values") else layers
        rows = []
        for layer in iterable or []:
            objects = list(layer.getObjects() if hasattr(layer, "getObjects") else [])
            type_counts = Counter(_safe_type_name(obj) for obj in objects)
            rows.append(
                {
                    "id": _safe_id(layer),
                    "name": _safe_name(layer),
                    "object_count": len(objects),
                    "object_types": dict(sorted(type_counts.items())),
                    "methods": _interesting_methods(layer),
                }
            )
        report["layers"] = sorted(rows, key=lambda row: (row["id"] is None, row["id"] or 0))
        report["ok"] = True
        try:
            console.close()
        except Exception as exc:  # pylint: disable=broad-except
            report["close_error"] = repr(exc)
    except Exception as exc:  # pylint: disable=broad-except
        report["ok"] = False
        report["exception"] = repr(exc)
        report["traceback"] = traceback.format_exc()

    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


def _interesting_methods(obj: Any) -> list[str]:
    names = []
    for name in dir(obj):
        low = name.lower()
        if "object" in low or "layer" in low or "child" in low or "parent" in low:
            names.append(name)
    return sorted(names)


def _safe_call(obj: Any, method_name: str) -> Any:
    if obj is None or not hasattr(obj, method_name):
        return None
    try:
        return getattr(obj, method_name)()
    except Exception:  # pylint: disable=broad-except
        return None


def _safe_id(obj: Any) -> int | None:
    value = _safe_call(obj, "getId")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _safe_name(obj: Any) -> str | None:
    value = _safe_call(obj, "getName")
    return None if value is None else str(value)


def _safe_type_name(obj: Any) -> str:
    type_obj = _safe_call(obj, "getType")
    name = _safe_name(type_obj)
    return name or type(obj).__name__


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
