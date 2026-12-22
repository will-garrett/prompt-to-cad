"""Spec → Sculta script → MCP build/render/inspect → critique → repair loop."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .contact_sheet import make_before_after, make_contact_sheet
from .critique import CritiqueResult, critique_part
from .mcp_client import call_tool, open_sculta_mcp
from .script_gen import PartSpec, generate_script, parse_prompt_to_spec, repair_script


@dataclass
class IterationRecord:
    index: int
    script: str
    flaws_intentional: bool
    build: dict[str, Any]
    inspection: dict[str, Any]
    renders: dict[str, str]
    critique: dict[str, Any]
    contact_sheet: str | None = None
    exports: dict[str, str] = field(default_factory=dict)


@dataclass
class AgentResult:
    prompt: str
    out_dir: str
    critique_mode: str
    iterations: list[IterationRecord]
    final_exports: dict[str, str]
    dimensional_summary: dict[str, Any]
    before_after_png: str | None
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "out_dir": self.out_dir,
            "critique_mode": self.critique_mode,
            "iterations": [asdict(i) for i in self.iterations],
            "final_exports": self.final_exports,
            "dimensional_summary": self.dimensional_summary,
            "before_after_png": self.before_after_png,
            "passed": self.passed,
        }


def _print_table(summary: dict[str, Any]) -> None:
    rows = summary.get("rows") or []
    if not rows:
        return
    headers = ["metric", "expected", "actual", "ok"]
    widths = [max(len(h), *(len(str(r.get(h, ""))) for r in rows)) for h in headers]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    print(fmt.format(*("-" * w for w in widths)))
    for row in rows:
        print(fmt.format(*(str(row.get(h, "")) for h in headers)))


def _dimensional_summary(spec: PartSpec, inspection: dict[str, Any], obs: dict[str, Any]) -> dict[str, Any]:
    expected_bbox = [float(x) for x in spec.expected.get("bbox_mm") or []]
    actual_size = [float(x) for x in (inspection.get("size_mm") or obs.get("size_mm") or [])]
    expected_vol = float(spec.expected.get("volume_mm3") or 0.0)
    actual_vol = float(inspection.get("volume_mm3") or obs.get("volume_mm3") or 0.0)
    tol = float(spec.expected.get("volume_tol_mm3") or 50.0)
    expected_holes = int(spec.expected.get("hole_count") or 0)
    actual_holes = int(inspection.get("bore_count") or obs.get("genus") or 0)
    rows = []
    for i, name in enumerate(("size_x_mm", "size_y_mm", "size_z_mm")):
        exp = expected_bbox[i] if i < len(expected_bbox) else ""
        act = actual_size[i] if i < len(actual_size) else ""
        ok = ""
        if exp != "" and act != "":
            ok = abs(float(act) - float(exp)) <= 0.75
        rows.append({"metric": name, "expected": exp, "actual": act, "ok": ok})
    rows.append(
        {
            "metric": "volume_mm3",
            "expected": f"{expected_vol}±{tol}" if expected_vol else "",
            "actual": round(actual_vol, 3),
            "ok": (abs(actual_vol - expected_vol) <= tol) if expected_vol else "",
        }
    )
    rows.append(
        {
            "metric": "holes_bores",
            "expected": expected_holes,
            "actual": actual_holes,
            "ok": actual_holes >= expected_holes if expected_holes else True,
        }
    )
    rows.append(
        {
            "metric": "watertight",
            "expected": True,
            "actual": bool(inspection.get("watertight", obs.get("watertight", False))),
            "ok": bool(inspection.get("watertight", obs.get("watertight", False))),
        }
    )
    return {
        "expected": spec.expected,
        "actual": {
            "size_mm": actual_size,
            "volume_mm3": actual_vol,
            "bore_count": actual_holes,
            "bore_diameters_mm": inspection.get("bore_diameters_mm"),
            "watertight": inspection.get("watertight", obs.get("watertight")),
        },
        "rows": rows,
    }


async def run_agent_loop(
    prompt: str,
    out_dir: Path | str,
    *,
    max_iters: int = 3,
    force_offline: bool | None = True,
    intentional_initial_flaw: bool = True,
) -> AgentResult:
    """Run the critique-and-repair loop, calling Sculta exclusively via MCP tools."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spec = parse_prompt_to_spec(prompt)
    iterations: list[IterationRecord] = []
    script = generate_script(spec, flawed=intentional_initial_flaw)
    before_sheet: Path | None = None
    final_sheet: Path | None = None
    final_exports: dict[str, str] = {}
    last_critique: CritiqueResult | None = None
    last_summary: dict[str, Any] = {}

    async with open_sculta_mcp() as session:
        tools = await session.list_tools()
        tool_names = {t.name for t in tools.tools}
        required = {"build", "inspect", "render", "export"}
        missing = required - tool_names
        if missing:
            raise RuntimeError(f"MCP server missing tools: {sorted(missing)}")

        for i in range(max_iters + 1):
            iter_dir = out / f"iter_{i}"
            iter_dir.mkdir(parents=True, exist_ok=True)
            (iter_dir / "model.sculta").write_text(script, encoding="utf-8")

            build_res = await call_tool(
                session,
                "build",
                {
                    "script": script,
                    "workdir": str(iter_dir),
                    "out_mesh": "part.glb",
                    "unit": "mm",
                    "strict": True,
                },
            )
            mesh_path = build_res.get("mesh_path") or str(iter_dir / "part.glb")
            inspect_res = await call_tool(
                session,
                "inspect",
                {"mesh_path": mesh_path, "unit": "mm"},
            )
            # Prefer volume from build observation when inspect omits it.
            if not inspect_res.get("volume_mm3"):
                inspect_res["volume_mm3"] = build_res.get("volume_mm3")
            if not inspect_res.get("size_mm"):
                inspect_res["size_mm"] = build_res.get("size_mm")

            render_res = await call_tool(
                session,
                "render",
                {
                    "script": script,
                    "workdir": str(iter_dir),
                    "views": ["front", "right", "top", "iso", "quad"],
                    "size": 512,
                    "unit": "mm",
                },
            )
            image_paths = {
                k: str(Path(v)) for k, v in (render_res.get("image_paths") or {}).items()
            }
            sheet = make_contact_sheet(
                image_paths,
                iter_dir / "contact_sheet.png",
                title=f"iteration {i}",
            )
            if i == 0:
                before_sheet = sheet

            export_res = await call_tool(
                session,
                "export",
                {
                    "script": script,
                    "workdir": str(iter_dir),
                    "formats": ["glb", "stl", "step"],
                    "unit": "mm",
                },
            )
            exports = {k: str(v) for k, v in (export_res.get("exports") or {}).items()}

            critique = critique_part(
                spec=spec,
                inspection=inspect_res,
                observation_summary={
                    "size_mm": build_res.get("size_mm"),
                    "volume_mm3": build_res.get("volume_mm3"),
                    "watertight": build_res.get("watertight"),
                    "genus": build_res.get("genus"),
                },
                render_paths=image_paths,
                force_offline=force_offline,
            )
            last_critique = critique
            last_summary = _dimensional_summary(spec, inspect_res, build_res)

            rec = IterationRecord(
                index=i,
                script=script,
                flaws_intentional=intentional_initial_flaw and i == 0,
                build=build_res,
                inspection=inspect_res,
                renders=image_paths,
                critique=critique.to_dict(),
                contact_sheet=str(sheet),
                exports=exports,
            )
            iterations.append(rec)
            (iter_dir / "critique.json").write_text(
                json.dumps(critique.to_dict(), indent=2), encoding="utf-8"
            )
            (iter_dir / "summary.json").write_text(
                json.dumps(last_summary, indent=2), encoding="utf-8"
            )

            final_sheet = sheet
            final_exports = exports

            if critique.passed:
                break
            if i >= max_iters:
                break
            script = repair_script(spec, script, critique.defects)

    # Copy final artifacts to out root for easy discovery.
    for fmt, path in final_exports.items():
        src = Path(path)
        if src.is_file():
            dest = out / f"final.{fmt}"
            dest.write_bytes(src.read_bytes())
            final_exports[fmt] = str(dest)

    before_after = None
    if before_sheet and final_sheet:
        before_after = make_before_after(
            before_sheet,
            final_sheet,
            out / "before_after.png",
        )

    result = AgentResult(
        prompt=prompt,
        out_dir=str(out),
        critique_mode=(last_critique.mode if last_critique else "unknown"),
        iterations=iterations,
        final_exports=final_exports,
        dimensional_summary=last_summary,
        before_after_png=str(before_after) if before_after else None,
        passed=bool(last_critique and last_critique.passed),
    )
    (out / "result.json").write_text(
        json.dumps(result.to_dict(), indent=2), encoding="utf-8"
    )
    (out / "dimensional_summary.json").write_text(
        json.dumps(last_summary, indent=2), encoding="utf-8"
    )
    print(f"\nCritique mode: {result.critique_mode}")
    print(f"Iterations: {len(iterations)} (max_iters={max_iters})")
    print(f"Passed: {result.passed}")
    _print_table(last_summary)
    if before_after:
        print(f"Before/after: {before_after}")
    for fmt, path in final_exports.items():
        print(f"Export .{fmt}: {path}")
    return result
