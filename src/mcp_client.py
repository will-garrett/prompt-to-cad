"""Helpers to call the local Sculta MCP server over stdio."""

from __future__ import annotations

import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_SCRIPT = REPO_ROOT / "mcp_server" / "sculta_mcp.py"


def _tool_payload(result: Any) -> dict[str, Any]:
    """Normalize MCP CallToolResult into a plain dict."""
    if getattr(result, "structuredContent", None):
        sc = result.structuredContent
        if isinstance(sc, dict):
            # FastMCP often wraps as {"result": ...}
            if "result" in sc and len(sc) == 1 and isinstance(sc["result"], dict):
                return sc["result"]
            return sc
    # Fall back to parsing text content blocks.
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if not text:
            continue
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    raise RuntimeError(f"unable to parse MCP tool result: {result!r}")


@asynccontextmanager
async def open_sculta_mcp() -> AsyncIterator[ClientSession]:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=None,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def call_tool(session: ClientSession, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(name, arguments=arguments)
    if getattr(result, "isError", False):
        raise RuntimeError(f"MCP tool {name} error: {result}")
    return _tool_payload(result)
