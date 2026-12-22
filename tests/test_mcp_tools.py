from __future__ import annotations

from pathlib import Path

import pytest

from src.mcp_client import call_tool, open_sculta_mcp
from src.script_gen import generate_script, load_specs


@pytest.mark.asyncio
async def test_mcp_tools_build_inspect_render_export(tmp_path: Path, sculta_bin: str) -> None:
    assert Path(sculta_bin).is_file()
    spec = next(s for s in load_specs() if s.id == "l_bracket")
    script = generate_script(spec, flawed=False)
    work = tmp_path / "mcp_work"

    async with open_sculta_mcp() as session:
        tools = {t.name for t in (await session.list_tools()).tools}
        assert {"build", "inspect", "render", "export"} <= tools

        built = await call_tool(
            session,
            "build",
            {
                "script": script,
                "workdir": str(work),
                "out_mesh": "part.glb",
                "unit": "mm",
                "strict": True,
            },
        )
        assert built["ok"] is True
        assert built["size_mm"][0] == pytest.approx(60, abs=0.1)
        assert built["volume_mm3"] == pytest.approx(15683.93, abs=50)
        assert Path(built["mesh_path"]).is_file()

        inspected = await call_tool(
            session,
            "inspect",
            {"mesh_path": built["mesh_path"], "unit": "mm"},
        )
        assert inspected["bore_count"] >= 2
        assert inspected["watertight"] is True
        assert inspected["volume_mm3"] == pytest.approx(15683.93, abs=50)

        rendered = await call_tool(
            session,
            "render",
            {
                "script": script,
                "workdir": str(work),
                "views": ["front", "top", "iso", "quad"],
                "size": 256,
                "unit": "mm",
            },
        )
        assert rendered["renderer"] == "sculta-native-png"
        for view, path in rendered["image_paths"].items():
            assert Path(path).is_file(), view
            assert Path(path).stat().st_size > 500

        exported = await call_tool(
            session,
            "export",
            {
                "script": script,
                "workdir": str(work),
                "formats": ["stl", "step", "glb"],
                "unit": "mm",
            },
        )
        for fmt, path in exported["exports"].items():
            assert Path(path).is_file(), fmt
            assert Path(path).stat().st_size > 100
