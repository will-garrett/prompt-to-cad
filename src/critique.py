"""Visual + geometric critique: live Qwen3-VL or offline deterministic fallback."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image

from .script_gen import PartSpec


@dataclass
class CritiqueResult:
    mode: str  # "qwen3-vl" | "offline_fallback"
    passed: bool
    defects: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "passed": self.passed,
            "defects": self.defects,
            "notes": self.notes,
            "metrics": self.metrics,
        }


def _rel_err(actual: float, expected: float) -> float:
    if expected == 0:
        return abs(actual)
    return abs(actual - expected) / abs(expected)


def _dark_blob_count(png_path: Path, *, threshold: int = 90) -> int:
    """Count roughly circular dark openings in a rendered view (hole proxy)."""
    img = Image.open(png_path).convert("L")
    arr = np.asarray(img)
    # Ignore near-white background; look for dark interior pixels.
    mask = arr < threshold
    if mask.sum() < 20:
        return 0
    # Connected-component-ish via simple flood on a downsampled grid.
    h, w = mask.shape
    step = max(1, min(h, w) // 64)
    visited = np.zeros_like(mask, dtype=bool)
    blobs = 0
    for y in range(0, h, step):
        for x in range(0, w, step):
            if not mask[y, x] or visited[y, x]:
                continue
            # BFS
            stack = [(y, x)]
            visited[y, x] = True
            count = 0
            minx = maxx = x
            miny = maxy = y
            while stack:
                cy, cx = stack.pop()
                count += 1
                minx, maxx = min(minx, cx), max(maxx, cx)
                miny, maxy = min(miny, cy), max(maxy, cy)
                for ny, nx in (
                    (cy - step, cx),
                    (cy + step, cx),
                    (cy, cx - step),
                    (cy, cx + step),
                ):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
            bw = maxx - minx + 1
            bh = maxy - miny + 1
            # Filter out huge silhouette bodies; keep compact hole-like blobs.
            if 8 <= count <= 400 and bw < w * 0.35 and bh < h * 0.35 and bw > 2 and bh > 2:
                blobs += 1
    return blobs


def offline_critique(
    *,
    spec: PartSpec,
    inspection: dict[str, Any],
    observation_summary: dict[str, Any],
    render_paths: dict[str, str],
) -> CritiqueResult:
    """Deterministic offline critique using real geometry + PNG metrics.

    Explicitly labeled as offline_fallback so CI / reviewers never confuse it
    with live Qwen3-VL.
    """
    defects: list[str] = []
    notes: list[str] = [
        "critique_mode=offline_fallback (deterministic geometric + PNG silhouette checks; not live Qwen3-VL)"
    ]
    expected_bbox = [float(x) for x in spec.expected.get("bbox_mm") or []]
    actual_size = [float(x) for x in (inspection.get("size_mm") or observation_summary.get("size_mm") or [])]
    if expected_bbox and actual_size:
        for axis, (a, e) in enumerate(zip(actual_size, expected_bbox)):
            if abs(a - e) > 0.75:
                defects.append(
                    f"bbox axis {axis} mismatch: actual={a:.3f}mm expected={e:.3f}mm"
                )

    expected_vol = float(spec.expected.get("volume_mm3") or 0.0)
    tol = float(spec.expected.get("volume_tol_mm3") or 50.0)
    actual_vol = float(
        inspection.get("volume_mm3") or observation_summary.get("volume_mm3") or 0.0
    )
    if expected_vol > 0 and abs(actual_vol - expected_vol) > tol:
        defects.append(
            f"volume mismatch: actual={actual_vol:.2f}mm³ expected={expected_vol:.2f}±{tol}mm³"
        )

    if spec.expected.get("watertight", True) and not bool(
        inspection.get("watertight", observation_summary.get("watertight", True))
    ):
        defects.append("mesh is not watertight")

    expected_holes = int(spec.expected.get("hole_count") or 0)
    bore_count = int(inspection.get("bore_count") or 0)
    genus = int(observation_summary.get("genus") or 0)
    if expected_holes > 0:
        if bore_count < expected_holes and genus < expected_holes:
            defects.append(
                f"missing mounting holes/bores: detected_bores={bore_count} genus={genus} expected={expected_holes}"
            )
        expected_d = float(spec.expected.get("hole_diameter_mm") or 0.0)
        diameters = [float(d) for d in inspection.get("bore_diameters_mm") or []]
        if diameters and expected_d > 0:
            for d in diameters:
                if abs(d - expected_d) > 0.6:
                    defects.append(
                        f"bore diameter mismatch: actual={d:.3f}mm expected={expected_d:.3f}mm"
                    )

    # Pixel-level hole opening check on top/front/side views when available.
    pixel_holes = {}
    for view in ("top", "front", "right", "quad"):
        path = render_paths.get(view)
        if path and Path(path).is_file():
            pixel_holes[view] = _dark_blob_count(Path(path))
    if expected_holes > 0 and "top" in pixel_holes:
        # Soft signal: if geometry already reported missing holes, reinforce;
        # if geometry says holes exist, do not fail solely on noisy pixels.
        if bore_count < expected_holes and pixel_holes["top"] < expected_holes:
            notes.append(
                f"top-view dark openings≈{pixel_holes['top']} (supports missing-hole finding)"
            )

    metrics = {
        "actual_size_mm": actual_size,
        "expected_bbox_mm": expected_bbox,
        "actual_volume_mm3": actual_vol,
        "expected_volume_mm3": expected_vol,
        "bore_count": bore_count,
        "genus": genus,
        "pixel_hole_estimates": pixel_holes,
    }
    return CritiqueResult(
        mode="offline_fallback",
        passed=len(defects) == 0,
        defects=defects,
        notes=notes,
        metrics=metrics,
    )


def _encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def live_qwen_critique(
    *,
    spec: PartSpec,
    inspection: dict[str, Any],
    observation_summary: dict[str, Any],
    render_paths: dict[str, str],
) -> CritiqueResult:
    """Call an OpenAI-compatible Qwen3-VL endpoint for visual defect detection."""
    base_url = os.environ.get("QWEN_VL_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("QWEN_VL_API_KEY", "")
    model = os.environ.get("QWEN_VL_MODEL", "qwen3-vl")
    if not base_url:
        raise RuntimeError("QWEN_VL_BASE_URL is not set")

    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                "You are a CAD visual inspector. Given multi-angle PNG renders and "
                "geometric metrics for a mechanical part, list missing features or "
                "obvious defects versus the spec. Reply JSON only: "
                '{"passed": bool, "defects": [str], "notes": [str]}.\n'
                f"SPEC PROMPT: {spec.prompt}\n"
                f"EXPECTED: {json.dumps(spec.expected)}\n"
                f"INSPECTION: {json.dumps(inspection)}\n"
                f"OBS: {json.dumps(observation_summary)}\n"
            ),
        }
    ]
    for view, path in sorted(render_paths.items()):
        p = Path(path)
        if not p.is_file():
            continue
        mime = "image/png"
        content.append({"type": "text", "text": f"View: {view}"})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{_encode_image(p)}"},
            }
        )

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0,
    }
    url = f"{base_url}/chat/completions"
    with httpx.Client(timeout=120.0) as client:
        resp = client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = data["choices"][0]["message"]["content"]
    start = text.find("{")
    end = text.rfind("}")
    parsed = json.loads(text[start : end + 1]) if start >= 0 and end > start else {
        "passed": False,
        "defects": [f"unparseable Qwen3-VL response: {text[:200]}"],
        "notes": [],
    }
    return CritiqueResult(
        mode="qwen3-vl",
        passed=bool(parsed.get("passed")),
        defects=[str(x) for x in parsed.get("defects") or []],
        notes=[str(x) for x in parsed.get("notes") or []]
        + ["critique_mode=qwen3-vl (live vision model)"],
        metrics={"raw": parsed},
    )


def critique_part(
    *,
    spec: PartSpec,
    inspection: dict[str, Any],
    observation_summary: dict[str, Any],
    render_paths: dict[str, str],
    force_offline: bool | None = None,
) -> CritiqueResult:
    """Prefer live Qwen3-VL when configured; otherwise use offline fallback."""
    offline_flag = (
        force_offline
        if force_offline is not None
        else os.environ.get("CADGEN_CRITIQUE_MODE", "").lower() in {"offline", "fallback"}
    )
    if offline_flag or not os.environ.get("QWEN_VL_BASE_URL"):
        return offline_critique(
            spec=spec,
            inspection=inspection,
            observation_summary=observation_summary,
            render_paths=render_paths,
        )
    try:
        return live_qwen_critique(
            spec=spec,
            inspection=inspection,
            observation_summary=observation_summary,
            render_paths=render_paths,
        )
    except Exception as exc:  # noqa: BLE001 — fall back for demo robustness
        offline = offline_critique(
            spec=spec,
            inspection=inspection,
            observation_summary=observation_summary,
            render_paths=render_paths,
        )
        offline.notes.append(f"live Qwen3-VL failed ({exc}); used offline_fallback")
        return offline
