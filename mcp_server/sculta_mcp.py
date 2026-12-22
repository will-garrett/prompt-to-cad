#!/usr/bin/env python3
"""MCP stdio server wrapping the real Sculta CLI.

Tools
-----
build   Evaluate a Sculta-Pipe script (``sculta eval``) and optionally export.
inspect Inspect a mesh with ``sculta inspect --json`` (bbox, volume, bores…).
render  Render multi-angle studio PNGs with Sculta's built-in zero-GPU rasterizer.
export  Export / convert geometry to STEP/STL/OBJ/GLB/etc. via ``sculta eval`` or
        ``sculta convert``.

Structured responses always include bounding-box / volume fields when available
plus image paths for render outputs.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

# Allow running as `python mcp_server/sculta_mcp.py` without install.
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.getLogger("mcp").setLevel(logging.WARNING)
logging.getLogger("mcp.server").setLevel(logging.WARNING)
logging.getLogger("mcp.server.lowlevel").setLevel(logging.WARNING)

from mcp.server.fastmcp import FastMCP

from src.sculta_runner import (
    parse_json_stdout,
    run_sculta,
    summarize_inspect,
    summarize_observation,
)

mcp = FastMCP("sculta-prompt-to-cad")

DEFAULT_VIEWS = ("front", "right", "top", "iso")


def _ensure_dir(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


@mcp.tool()
def build(
    script: str,
    workdir: str,
    out_mesh: str | None = None,
    unit: str = "mm",
    strict: bool = True,
) -> dict[str, Any]:
    """Build geometry from a Sculta-Pipe script via ``sculta eval --json``.

    Returns structured observation summary (bbox, volume, watertight, genus)
    plus paths to the written script and optional mesh export.
    """
    wd = _ensure_dir(Path(workdir))
    script_path = wd / "model.sculta"
    script_path.write_text(script, encoding="utf-8")
    args = ["eval", "--unit", unit, "--json"]
    if strict:
        args.append("--strict")
    else:
        args.append("--no-strict")
    mesh_path = None
    if out_mesh:
        mesh_path = Path(out_mesh)
        if not mesh_path.is_absolute():
            mesh_path = wd / mesh_path
        mesh_path.parent.mkdir(parents=True, exist_ok=True)
        args.extend(["--out", str(mesh_path)])
    args.append(str(script_path))
    proc = run_sculta(args, cwd=wd, check=True)
    observation = parse_json_stdout(proc.stdout)
    summary = summarize_observation(observation)
    return {
        "ok": summary["ok"],
        "script_path": str(script_path),
        "mesh_path": str(mesh_path) if mesh_path else None,
        "bbox_min": summary["bbox_min"],
        "bbox_max": summary["bbox_max"],
        "size_mm": summary["size_mm"],
        "volume_mm3": summary["volume_mm3"],
        "watertight": summary["watertight"],
        "genus": summary["genus"],
        "part_name": summary["part_name"],
        "observation": observation,
        "stderr": proc.stderr.strip() or None,
    }


@mcp.tool()
def inspect(mesh_path: str, unit: str = "mm") -> dict[str, Any]:
    """Inspect a mesh with ``sculta inspect --json``.

    Returns bounding box, volume, watertightness, bore/cylinder features, and
    wall-thickness estimates.
    """
    path = Path(mesh_path)
    if not path.is_file():
        raise FileNotFoundError(f"mesh not found: {mesh_path}")
    proc = run_sculta(["inspect", "--unit", unit, "--json", str(path)], check=True)
    raw = parse_json_stdout(proc.stdout)
    summary = summarize_inspect(raw)
    return {
        "mesh_path": str(path),
        "bbox_min": (raw.get("features") or {}).get("bbox_min")
        or (raw.get("invariants") or {}).get("bbox_min"),
        "bbox_max": (raw.get("features") or {}).get("bbox_max")
        or (raw.get("invariants") or {}).get("bbox_max"),
        "size_mm": summary["size_mm"],
        "volume_mm3": summary["volume_mm3"],
        "watertight": summary["watertight"],
        "genus": summary["genus"],
        "bore_count": summary["bore_count"],
        "bore_diameters_mm": summary["bore_diameters_mm"],
        "wall_thickness_mm": summary["wall_thickness_mm"],
        "features": raw.get("features"),
        "invariants": raw.get("invariants"),
    }


@mcp.tool()
def render(
    script: str,
    workdir: str,
    views: list[str] | None = None,
    size: int = 512,
    unit: str = "mm",
) -> dict[str, Any]:
    """Render multi-angle preview PNGs using Sculta's native studio renderer.

    Sculta ships a built-in zero-GPU software rasterizer; we call
    ``sculta render --view … --out …`` for each requested angle and also emit a
    ``quad`` contact-style preview when requested.
    """
    wd = _ensure_dir(Path(workdir))
    script_path = wd / "model.sculta"
    if script.strip():
        script_path.write_text(script, encoding="utf-8")
    if not script_path.is_file():
        raise FileNotFoundError(f"script missing: {script_path}")

    view_list = list(views) if views else list(DEFAULT_VIEWS)
    if "quad" not in view_list:
        view_list = [*view_list, "quad"]

    images: dict[str, str] = {}
    for view in view_list:
        out_png = wd / f"view_{view}.png"
        args = [
            "render",
            "--unit",
            unit,
            "--strict",
            "--view",
            view,
            "--size",
            str(size),
            "--out",
            str(out_png),
            str(script_path),
        ]
        run_sculta(args, cwd=wd, check=True)
        images[view] = str(out_png)

    return {
        "workdir": str(wd),
        "script_path": str(script_path),
        "image_paths": images,
        "views": view_list,
        "renderer": "sculta-native-png",
        "notes": (
            "Rendered with Sculta's built-in zero-GPU studio PNG rasterizer "
            "(no external matplotlib/trimesh fallback required)."
        ),
    }


@mcp.tool()
def export(
    script: str,
    workdir: str,
    formats: list[str] | None = None,
    unit: str = "mm",
) -> dict[str, Any]:
    """Export the model to one or more CAD/mesh formats via ``sculta eval --out``.

    Supported extensions include ``.glb``, ``.stl``, ``.obj``, ``.step``, ``.3mf``.
    """
    wd = _ensure_dir(Path(workdir))
    script_path = wd / "model.sculta"
    if script.strip():
        script_path.write_text(script, encoding="utf-8")
    fmts = formats or ["glb", "stl", "step"]
    exported: dict[str, str] = {}
    last_obs: dict[str, Any] | None = None
    for fmt in fmts:
        ext = fmt if fmt.startswith(".") else f".{fmt}"
        out_path = wd / f"part{ext}"
        args = [
            "eval",
            "--unit",
            unit,
            "--strict",
            "--json",
            "--out",
            str(out_path),
            str(script_path),
        ]
        proc = run_sculta(args, cwd=wd, check=True)
        last_obs = parse_json_stdout(proc.stdout)
        exported[ext.lstrip(".")] = str(out_path)

    summary = summarize_observation(last_obs) if last_obs else {}
    return {
        "workdir": str(wd),
        "exports": exported,
        "size_mm": summary.get("size_mm"),
        "volume_mm3": summary.get("volume_mm3"),
        "bbox_min": summary.get("bbox_min"),
        "bbox_max": summary.get("bbox_max"),
        "watertight": summary.get("watertight"),
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
