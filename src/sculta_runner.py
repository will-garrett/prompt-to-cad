"""Thin wrapper around the pinned Sculta CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def find_sculta_bin() -> str:
    """Resolve the Sculta binary path."""
    env = os.environ.get("SCULTA_BIN")
    if env and Path(env).is_file():
        return env
    candidates = [
        REPO_ROOT / ".tools" / "sculta" / "bin" / "sculta",
        Path.home() / ".local" / "bin" / "sculta",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    found = shutil.which("sculta")
    if found:
        return found
    raise FileNotFoundError(
        "Sculta binary not found. Run `make install-sculta` or set SCULTA_BIN."
    )


def run_sculta(
    args: list[str],
    *,
    cwd: Path | None = None,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    bin_path = find_sculta_bin()
    cmd = [bin_path, *args]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"sculta {' '.join(args)} failed (exit {proc.returncode}):\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc


def parse_json_stdout(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise ValueError("empty sculta stdout")
    # Some runs may print NOTE lines before JSON.
    start = text.find("{")
    if start < 0:
        raise ValueError(f"no JSON object in sculta stdout: {text[:200]!r}")
    return json.loads(text[start:])


def primary_part(observation: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    parts = observation.get("parts") or {}
    if not parts:
        raise ValueError("observation has no parts")
    if "part" in parts:
        return "part", parts["part"]
    # Prefer the last-listed / largest-volume solid.
    name, data = max(parts.items(), key=lambda kv: float(kv[1].get("volume") or 0.0))
    return name, data


def summarize_observation(observation: dict[str, Any]) -> dict[str, Any]:
    name, part = primary_part(observation)
    size = [float(x) for x in part.get("size") or [0, 0, 0]]
    bbox_min = [float(x) for x in part.get("bbox_min") or [0, 0, 0]]
    bbox_max = [float(x) for x in part.get("bbox_max") or [0, 0, 0]]
    return {
        "part_name": name,
        "size_mm": size,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "volume_mm3": float(part.get("volume") or 0.0),
        "surface_area_mm2": float(part.get("surface_area") or 0.0),
        "watertight": bool(part.get("watertight")),
        "genus": int(part.get("genus") or 0),
        "non_manifold_edges": int(part.get("non_manifold_edges") or 0),
        "ok": bool(observation.get("ok", True)),
    }


def summarize_inspect(inspect_json: dict[str, Any]) -> dict[str, Any]:
    features = inspect_json.get("features") or {}
    invariants = inspect_json.get("invariants") or {}
    cylinders = features.get("cylinders") or []
    bores = [c for c in cylinders if (c.get("kind") or "").lower() == "bore"]
    # Some meshes report cylinders without kind; treat full 360° tubes as bores.
    if not bores:
        bores = [
            c
            for c in cylinders
            if float(c.get("arc_deg") or 0.0) >= 359.0 and float(c.get("diameter") or 0.0) > 0
        ]
    diameters = [float(c.get("diameter") or 0.0) for c in bores]
    size = [float(x) for x in (features.get("size") or invariants.get("size") or [0, 0, 0])]
    volume = float(
        invariants.get("volume")
        or invariants.get("signed_volume")
        or features.get("volume")
        or 0.0
    )
    watertight = bool(invariants.get("watertight", True))
    wall = features.get("wall_thickness") or {}
    return {
        "size_mm": size,
        "volume_mm3": volume,
        "watertight": watertight,
        "genus": int(invariants.get("genus") or 0),
        "bore_count": len(bores),
        "bore_diameters_mm": diameters,
        "wall_thickness_mm": {
            "min": float(wall.get("min") or 0.0) if wall else None,
            "median": float(wall.get("median") or 0.0) if wall else None,
        },
        "cylinders": cylinders,
        "raw_features_keys": sorted(features.keys()),
    }
