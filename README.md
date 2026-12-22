# prompt-to-cad

**Prompt → Sculta CAD → multi-angle renders → Qwen3-VL / offline critique → repair loop (max 3).**

MVP agent that turns a natural-language mechanical part description into a parametric 3D model using [Sculta](https://github.com/wrong-nebula/sculta), exposes Sculta through an MCP stdio server, and self-checks renders before exporting the final CAD/mesh.

![L-bracket before/after](output/samples/l_bracket_before_after.png)

## 60-second demo

```bash
make install          # installs pinned Sculta + Python deps
make demo             # or: cadgen --prompt "..." --out output/part1
```

Equivalent single command:

```bash
cadgen --prompt "L-bracket, 60x40x30mm, 4mm wall thickness, two 5mm mounting holes centered on the base" \
  --out output/part1 --critique offline
```

Outputs under `output/part1/`:

| Artifact | Description |
|---|---|
| `final.glb` / `final.stl` / `final.step` | Final Sculta exports |
| `dimensional_summary.json` | Actual vs expected bbox / volume / holes |
| `iter_0/contact_sheet.png` | Initial flawed draft (missing holes) |
| `iter_1/contact_sheet.png` | Repaired model |
| `before_after.png` | Side-by-side visual strip |
| `result.json` | Full loop trace including critique mode |

### Verified L-bracket measurements (offline critique)

| Metric | Iteration 0 (naive) | Iteration 1 (final) | Expected |
|---|---:|---:|---:|
| Size (mm) | 60 × 40 × 30 | 60 × 40 × 30 | 60 × 40 × 30 |
| Volume (mm³) | **15840.00** | **15683.93** | 15683.93 ± 50 |
| Bores / genus | **0 / 0** | **2 / 2** | 2 × Ø5 mm |
| Watertight | yes | yes | yes |
| Critique | fail (missing holes + volume) | pass | — |

Critique backend used in CI/demo: **`offline_fallback`** (deterministic). Live **Qwen3-VL** is supported when `QWEN_VL_BASE_URL` is set.

## Architecture

```mermaid
flowchart LR
  P[Natural-language prompt] --> S[Script generator<br/>Sculta-Pipe]
  S --> M[MCP stdio server<br/>mcp_server/sculta_mcp.py]
  M --> B[build = sculta eval]
  M --> I[inspect = sculta inspect]
  M --> R[render = sculta render PNG]
  M --> E[export = glb/stl/step]
  B --> R
  R --> C{Critique}
  I --> C
  C -->|live| Q[Qwen3-VL<br/>OpenAI-compatible API]
  C -->|CI / default| O[offline_fallback<br/>bbox + volume + bores + PNG]
  Q -->|defects| F[Repair script]
  O -->|defects| F
  F -->|max 3 rounds| S
  C -->|pass| X[Final CAD + before/after PNG]
```

## Sculta integration (pinned)

| Field | Value |
|---|---|
| Upstream | https://github.com/wrong-nebula/sculta |
| Release | **v0.4.7** |
| Commit | **`72f85d57e766fcaab7cf7d23e638c77cd653566a`** |
| Install | `bash scripts/install_sculta.sh` → `.tools/sculta/bin/sculta` |
| Pin file | [`third_party/SCULTA_VERSION`](third_party/SCULTA_VERSION) |

### CLI findings used by this repo

| Subcommand | Role in MVP |
|---|---|
| `sculta eval --strict --unit mm --json --out …` | Build + export mesh/CAD |
| `sculta inspect --unit mm --json` | BBox, volume, watertightness, bore cylinders, wall thickness |
| `sculta render --view front\|right\|top\|iso\|quad --out …png` | Native zero-GPU multi-angle PNG studio renders |
| Formats | `.glb`, `.stl`, `.obj`, `.step`, `.3mf`, `.png`, … |

**Rendering note:** Sculta **does** ship a built-in headless PNG studio rasterizer (`--render` / `sculta render`). This MVP uses that native path directly — no matplotlib/trimesh fallback is required. Documented in MCP `render` tool output as `renderer: sculta-native-png`.

## MCP tool contract

Stdio server: `python mcp_server/sculta_mcp.py` (MCP Python SDK FastMCP).

| Tool | Input (key fields) | Structured output |
|---|---|---|
| `build` | `script`, `workdir`, optional `out_mesh`, `unit` | `size_mm`, `volume_mm3`, `bbox_*`, `watertight`, `genus`, `mesh_path`, full observation |
| `inspect` | `mesh_path`, `unit` | `size_mm`, `volume_mm3`, `bore_count`, `bore_diameters_mm`, `wall_thickness_mm`, features/invariants |
| `render` | `script`, `workdir`, `views[]`, `size` | `image_paths` map + `renderer=sculta-native-png` |
| `export` | `script`, `workdir`, `formats[]` | `exports` paths + dimensional summary |

The agent loop calls **only** these MCP tools (verified in pytest via a real stdio client).

## Live Qwen3-VL vs offline fallback

| Mode | When | What it does | Label in JSON |
|---|---|---|---|
| **Live Qwen3-VL** | `QWEN_VL_BASE_URL` set and `--critique qwen\|auto` | Sends multi-angle PNGs + metrics to an OpenAI-compatible vision endpoint (vLLM / DashScope / Ollama / …) | `"mode": "qwen3-vl"` |
| **Offline fallback** | Default in CI / `make demo` / `--critique offline` / no API URL | Deterministic checks on real inspect metrics (bbox, volume, bore count/diameter, watertight) + PNG dark-opening estimates | `"mode": "offline_fallback"` |

Env vars (see `.env.example`):

```bash
QWEN_VL_BASE_URL=https://your-endpoint/v1
QWEN_VL_API_KEY=...
QWEN_VL_MODEL=qwen3-vl
CADGEN_CRITIQUE_MODE=offline   # force offline
```

CLI/JSON always print the active critique mode so reviewers never confuse live vision with the offline path.

## Quickstart

Requirements: Python **3.11+**, `curl`, Linux/macOS x86_64 or arm64 (for Sculta musl/native binaries).

```bash
git clone https://github.com/will-garrett/prompt-to-cad.git
cd prompt-to-cad
make install
make demo
# or
python -m pip install -e ".[dev]"
bash scripts/install_sculta.sh
export PATH="$PWD/.tools/sculta/bin:$PATH"
cadgen --prompt "L-bracket, 60x40x30mm, 4mm wall thickness, two 5mm mounting holes centered on the base" \
  --out output/part1 --critique offline
```

### CLI flags (`cadgen`)

| Flag | Default | Meaning |
|---|---|---|
| `--prompt` | required | Natural-language part description |
| `--out` | required | Output directory |
| `--max-iters` | `3` | Max repair rounds after the initial draft |
| `--critique` | `auto` | `offline` \| `qwen` \| `auto` |
| `--no-initial-flaw` | off | Skip the intentional iter-0 missing-feature draft |

### MCP server

```bash
python mcp_server/sculta_mcp.py
# or configure in an MCP host:
#   command: python
#   args: [ ".../mcp_server/sculta_mcp.py" ]
```

## Layout

```
mcp_server/sculta_mcp.py   # MCP stdio: build / inspect / render / export
src/agent_loop.py          # critique-and-repair loop (max 3)
src/critique.py            # Qwen3-VL + offline_fallback
src/script_gen.py          # prompt → Sculta-Pipe (+ intentional flawed draft)
src/mcp_client.py          # real MCP stdio client
cli.py                     # cadgen console script
examples/specs.json        # L-bracket, flange plate, U-channel
scripts/install_sculta.sh  # reproducible Sculta v0.4.7 install
third_party/SCULTA_VERSION # pin metadata
output/                    # versioned iteration artifacts (gitignored bulky files)
tests/                     # MCP, geometry, critique loop, CLI demo
.github/workflows/ci.yml   # cache Sculta, pytest, demo verification
```

## Tests & CI

```bash
make test    # pytest (MCP stdio + Sculta geometry + repair loop + CLI)
make demo    # single-command L-bracket vertical slice
make ci      # test + demo
```

GitHub Actions builds/caches Sculta **v0.4.7**, installs Python deps, runs `pytest`, executes the L-bracket `cadgen` demo, and asserts exports + dimensional summary + PNGs.

## License

MIT for this repository’s code. Sculta itself is **GPL-3.0-or-later** — see the [Sculta license](https://github.com/wrong-nebula/sculta/blob/main/LICENSE).
