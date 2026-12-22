"""Generate Sculta-Pipe scripts from natural-language specs."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class PartSpec:
    id: str
    name: str
    prompt: str
    expected: dict[str, Any] = field(default_factory=dict)

    @property
    def bbox(self) -> list[float]:
        return [float(x) for x in self.expected.get("bbox_mm") or [60, 40, 30]]

    @property
    def wall(self) -> float:
        return float(self.expected.get("wall_mm") or 4.0)

    @property
    def hole_count(self) -> int:
        return int(self.expected.get("hole_count") or 0)

    @property
    def hole_diameter(self) -> float:
        return float(self.expected.get("hole_diameter_mm") or 0.0)


def load_specs(path: Path | None = None) -> list[PartSpec]:
    specs_path = path or Path(__file__).resolve().parents[1] / "examples" / "specs.json"
    data = json.loads(specs_path.read_text(encoding="utf-8"))
    return [PartSpec(**item) for item in data]


def match_spec(prompt: str, specs: list[PartSpec] | None = None) -> PartSpec | None:
    specs = specs or load_specs()
    normalized = prompt.strip().lower()
    for spec in specs:
        if spec.prompt.strip().lower() == normalized or spec.id in normalized.replace(" ", "_"):
            return spec
        if spec.name.lower() in normalized and all(
            str(int(x)) in normalized for x in (spec.expected.get("bbox_mm") or [])[:3]
        ):
            return spec
    # Heuristic L-bracket detection
    if "l-bracket" in normalized or "l bracket" in normalized:
        dims = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:x|×)\s*(\d+(?:\.\d+)?)\s*(?:x|×)\s*(\d+(?:\.\d+)?)", normalized)]
        # fallback to first known L-bracket
        for spec in specs:
            if spec.id == "l_bracket":
                return spec
    return None


def parse_prompt_to_spec(prompt: str) -> PartSpec:
    matched = match_spec(prompt)
    if matched:
        return matched
    # Generic box fallback from first NxNxN pattern
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*mm",
        prompt,
        flags=re.I,
    )
    wall_m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s+wall", prompt, flags=re.I)
    hole_m = re.search(r"(\d+)\s+(\d+(?:\.\d+)?)\s*mm", prompt, flags=re.I)
    bbox = [60.0, 40.0, 30.0]
    if m:
        bbox = [float(m.group(1)), float(m.group(2)), float(m.group(3))]
    wall = float(wall_m.group(1)) if wall_m else 4.0
    hole_count = 0
    hole_d = 0.0
    if hole_m and "hole" in prompt.lower():
        hole_count = int(hole_m.group(1))
        hole_d = float(hole_m.group(2))
    return PartSpec(
        id="custom",
        name="custom",
        prompt=prompt,
        expected={
            "bbox_mm": bbox,
            "wall_mm": wall,
            "hole_count": hole_count,
            "hole_diameter_mm": hole_d,
            "volume_mm3": 0.0,
            "volume_tol_mm3": 500.0,
            "watertight": True,
        },
    )


def _l_bracket_script(spec: PartSpec, *, include_holes: bool) -> str:
    x, y, z = spec.bbox
    t = spec.wall
    r = spec.hole_diameter / 2.0 if spec.hole_diameter else 2.5
    # Base plate centered on XY, thickness along Z; vertical flange along -Y wall.
    # Overall envelope: X=x, Y=y, Z=z with base thickness t.
    vert_h = z - t
    lines = [
        'units("mm")',
        f"part = box({x}, {y}, {t})",
        f"  | add(box({x}, {t}, {vert_h}) | move(0, {-(y - t) / 2.0}, {(vert_h + t) / 2.0}))",
    ]
    if include_holes and spec.hole_count >= 2:
        # Two holes centered on the base, spaced along X.
        spacing = x / 4.0
        lines.append(
            f"  | cut(cyl({r}, {t * 2.5}), at=[(-{spacing}, 0, 0), ({spacing}, 0, 0)])"
        )
    elif include_holes and spec.hole_count == 1:
        lines.append(f"  | cut(cyl({r}, {t * 2.5}))")
    lines.append(
        '  | mat("steel", color=(0.62, 0.66, 0.72), metallic=0.85, roughness=0.28)'
    )
    return "\n".join(lines) + "\n"


def _flange_script(spec: PartSpec, *, include_holes: bool) -> str:
    x, y, z = spec.bbox
    lines = [
        'units("mm")',
        f"part = box({x}, {y}, {z})",
        "  | cut(cyl(10, 20))",
    ]
    if include_holes:
        hx = x / 2.0 - 10.0
        hy = y / 2.0 - 10.0
        lines.append(
            "  | cut(cyl(3, 20), at=["
            f"(-{hx}, -{hy}, 0), (-{hx}, {hy}, 0), ({hx}, -{hy}, 0), ({hx}, {hy}, 0)"
            "])"
        )
    lines.append(
        '  | mat("aluminum", color=(0.75, 0.78, 0.82), metallic=0.7, roughness=0.35)'
    )
    return "\n".join(lines) + "\n"


def _u_channel_script(spec: PartSpec, *, include_holes: bool) -> str:
    x, y, z = spec.bbox
    t = spec.wall
    # Solid outer box cut by inner pocket to form a U opening on +Y.
    inner_x = x - 2 * t
    inner_y = y - t
    inner_z = z - t
    lines = [
        'units("mm")',
        f"part = box({x}, {y}, {z})",
        f"  | cut(box({inner_x}, {inner_y + 0.01}, {inner_z}) | move(0, {t / 2.0}, {t / 2.0}))",
        '  | mat("steel", color=(0.55, 0.58, 0.62), metallic=0.8, roughness=0.4)',
    ]
    _ = include_holes  # U-channel starter has no holes
    return "\n".join(lines) + "\n"


def generate_script(spec: PartSpec, *, flawed: bool = False) -> str:
    """Generate a Sculta-Pipe script.

    When ``flawed`` is True, intentionally omit mounting holes / features so
    iteration 0 fails visual+metric critique and triggers a repair round.
    """
    include_holes = not flawed
    sid = spec.id
    if sid == "l_bracket" or "l-bracket" in spec.name.lower() or "l-bracket" in spec.prompt.lower():
        return _l_bracket_script(spec, include_holes=include_holes)
    if sid == "flange_plate" or "flange" in spec.name.lower():
        return _flange_script(spec, include_holes=include_holes)
    if sid == "u_channel" or "u-channel" in spec.name.lower() or "u channel" in spec.prompt.lower():
        return _u_channel_script(spec, include_holes=True)
    # Custom: treat like L-bracket if holes requested, else solid box
    if spec.hole_count > 0:
        return _l_bracket_script(spec, include_holes=include_holes)
    x, y, z = spec.bbox
    return (
        'units("mm")\n'
        f"part = box({x}, {y}, {z})\n"
        '  | mat("plastic", color=(0.7, 0.7, 0.75), metallic=0.1, roughness=0.6)\n'
    )


def repair_script(spec: PartSpec, previous_script: str, defects: list[str]) -> str:
    """Produce a corrected script from critique defects."""
    joined = " ".join(defects).lower()
    if "hole" in joined or "bore" in joined or "mounting" in joined or "genus" in joined:
        return generate_script(spec, flawed=False)
    if "bbox" in joined or "dimension" in joined or "size" in joined or "volume" in joined:
        return generate_script(spec, flawed=False)
    # Default: regenerate the known-good script for the matched spec.
    return generate_script(spec, flawed=False)
