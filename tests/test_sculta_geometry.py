from __future__ import annotations

from pathlib import Path

import pytest

from src.sculta_runner import parse_json_stdout, run_sculta, summarize_inspect, summarize_observation
from src.script_gen import generate_script, load_specs


def test_sculta_builds_l_bracket_with_holes(tmp_path: Path, sculta_bin: str) -> None:
    assert Path(sculta_bin).is_file()
    spec = next(s for s in load_specs() if s.id == "l_bracket")
    script = generate_script(spec, flawed=False)
    script_path = tmp_path / "model.sculta"
    script_path.write_text(script, encoding="utf-8")
    mesh = tmp_path / "part.glb"
    proc = run_sculta(
        ["eval", "--strict", "--unit", "mm", "--json", "--out", str(mesh), str(script_path)],
        cwd=tmp_path,
    )
    obs = parse_json_stdout(proc.stdout)
    summary = summarize_observation(obs)
    assert summary["watertight"] is True
    assert summary["size_mm"][0] == pytest.approx(60, abs=0.1)
    assert summary["size_mm"][1] == pytest.approx(40, abs=0.1)
    assert summary["size_mm"][2] == pytest.approx(30, abs=0.1)
    assert summary["genus"] == 2
    assert abs(summary["volume_mm3"] - 15683.93) < 50

    insp_proc = run_sculta(["inspect", "--unit", "mm", "--json", str(mesh)])
    insp = summarize_inspect(parse_json_stdout(insp_proc.stdout))
    assert insp["bore_count"] >= 2
    assert all(abs(d - 5.0) < 0.6 for d in insp["bore_diameters_mm"][:2])


def test_flawed_script_missing_holes(tmp_path: Path) -> None:
    spec = next(s for s in load_specs() if s.id == "l_bracket")
    script = generate_script(spec, flawed=True)
    assert "cut(cyl" not in script
    script_path = tmp_path / "model.sculta"
    script_path.write_text(script, encoding="utf-8")
    mesh = tmp_path / "part.glb"
    proc = run_sculta(
        ["eval", "--strict", "--unit", "mm", "--json", "--out", str(mesh), str(script_path)],
        cwd=tmp_path,
    )
    summary = summarize_observation(parse_json_stdout(proc.stdout))
    assert summary["genus"] == 0
    assert abs(summary["volume_mm3"] - 15840.0) < 1.0
