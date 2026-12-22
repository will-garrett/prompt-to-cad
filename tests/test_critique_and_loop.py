from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.agent_loop import run_agent_loop
from src.critique import offline_critique
from src.script_gen import generate_script, load_specs
from src.sculta_runner import parse_json_stdout, run_sculta, summarize_inspect, summarize_observation


def test_offline_critique_detects_missing_holes(tmp_path: Path) -> None:
    spec = next(s for s in load_specs() if s.id == "l_bracket")
    script = generate_script(spec, flawed=True)
    script_path = tmp_path / "model.sculta"
    script_path.write_text(script, encoding="utf-8")
    mesh = tmp_path / "part.glb"
    proc = run_sculta(
        [
            "eval",
            "--strict",
            "--unit",
            "mm",
            "--json",
            "--out",
            str(mesh),
            "--render",
            str(tmp_path / "view_top.png"),
            "--view",
            "top",
            "--size",
            "256",
            str(script_path),
        ],
        cwd=tmp_path,
    )
    obs = summarize_observation(parse_json_stdout(proc.stdout))
    insp = summarize_inspect(
        parse_json_stdout(run_sculta(["inspect", "--unit", "mm", "--json", str(mesh)]).stdout)
    )
    result = offline_critique(
        spec=spec,
        inspection=insp,
        observation_summary=obs,
        render_paths={"top": str(tmp_path / "view_top.png")},
    )
    assert result.mode == "offline_fallback"
    assert result.passed is False
    assert any("hole" in d.lower() or "bore" in d.lower() for d in result.defects)


@pytest.mark.asyncio
async def test_agent_loop_repairs_l_bracket(tmp_path: Path) -> None:
    out = tmp_path / "part1"
    result = await run_agent_loop(
        "L-bracket, 60x40x30mm, 4mm wall thickness, two 5mm mounting holes centered on the base",
        out,
        max_iters=3,
        force_offline=True,
        intentional_initial_flaw=True,
    )
    assert len(result.iterations) >= 2
    assert result.iterations[0].critique["passed"] is False
    assert result.iterations[0].flaws_intentional is True
    assert result.passed is True
    assert result.critique_mode == "offline_fallback"
    assert Path(result.before_after_png).is_file()
    assert Path(result.iterations[0].contact_sheet).is_file()
    assert Path(result.iterations[-1].contact_sheet).is_file()
    for fmt in ("glb", "stl", "step"):
        assert fmt in result.final_exports
        assert Path(result.final_exports[fmt]).is_file()
    summary = json.loads((out / "dimensional_summary.json").read_text(encoding="utf-8"))
    assert summary["actual"]["size_mm"][0] == pytest.approx(60, abs=0.75)
    assert summary["actual"]["bore_count"] >= 2
