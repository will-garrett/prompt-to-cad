from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cadgen_cli_l_bracket_demo(tmp_path: Path) -> None:
    out = tmp_path / "part1"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "cli.py"),
            "--prompt",
            "L-bracket, 60x40x30mm, 4mm wall thickness, two 5mm mounting holes centered on the base",
            "--out",
            str(out),
            "--critique",
            "offline",
            "--max-iters",
            "3",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        env={
            **dict(**{k: v for k, v in __import__("os").environ.items()}),
            "CADGEN_CRITIQUE_MODE": "offline",
        },
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert (out / "before_after.png").is_file()
    assert (out / "dimensional_summary.json").is_file()
    assert (out / "final.glb").is_file()
    assert (out / "final.stl").is_file()
    assert (out / "final.step").is_file()
    assert (out / "iter_0" / "contact_sheet.png").is_file()
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result["passed"] is True
    assert result["critique_mode"] == "offline_fallback"
    assert len(result["iterations"]) >= 2
