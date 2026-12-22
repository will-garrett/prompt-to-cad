from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Prefer repo-local Sculta install.
local_bin = ROOT / ".tools" / "sculta" / "bin" / "sculta"
home_bin = Path.home() / ".local" / "bin" / "sculta"
if local_bin.is_file():
    os.environ.setdefault("SCULTA_BIN", str(local_bin))
elif home_bin.is_file():
    os.environ.setdefault("SCULTA_BIN", str(home_bin))

os.environ.setdefault("CADGEN_CRITIQUE_MODE", "offline")


@pytest.fixture(scope="session")
def sculta_bin() -> str:
    from src.sculta_runner import find_sculta_bin

    return find_sculta_bin()
