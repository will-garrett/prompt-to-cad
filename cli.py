#!/usr/bin/env python3
"""cadgen CLI — prompt-to-CAD with visual self-check."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cadgen",
        description=(
            "Generate a parametric 3D part from a natural-language prompt using "
            "Sculta (via MCP), multi-angle renders, and Qwen3-VL / offline critique."
        ),
    )
    p.add_argument("--prompt", required=True, help="Natural-language part description")
    p.add_argument(
        "--out",
        required=True,
        help="Output directory for iterations, PNGs, and final CAD exports",
    )
    p.add_argument(
        "--max-iters",
        type=int,
        default=3,
        help="Maximum critique-and-repair rounds after the initial draft (default: 3)",
    )
    p.add_argument(
        "--critique",
        choices=("auto", "offline", "qwen"),
        default="auto",
        help=(
            "Critique backend: 'offline' = deterministic geometric+PNG fallback; "
            "'qwen' = live Qwen3-VL (requires QWEN_VL_BASE_URL); "
            "'auto' = Qwen when configured else offline (default)."
        ),
    )
    p.add_argument(
        "--no-initial-flaw",
        action="store_true",
        help="Disable the intentional iteration-0 missing-feature draft (demo mode keeps it on).",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Ensure repo root imports work when invoked as `python cli.py`.
    root = Path(__file__).resolve().parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    force_offline: bool | None
    if args.critique == "offline":
        force_offline = True
        os.environ["CADGEN_CRITIQUE_MODE"] = "offline"
    elif args.critique == "qwen":
        force_offline = False
        if not os.environ.get("QWEN_VL_BASE_URL"):
            print(
                "error: --critique qwen requires QWEN_VL_BASE_URL "
                "(and usually QWEN_VL_API_KEY / QWEN_VL_MODEL)",
                file=sys.stderr,
            )
            return 2
    else:
        force_offline = None  # auto

    from src.agent_loop import run_agent_loop

    result = asyncio.run(
        run_agent_loop(
            args.prompt,
            args.out,
            max_iters=args.max_iters,
            force_offline=force_offline,
            intentional_initial_flaw=not args.no_initial_flaw,
        )
    )
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
