# Glass Playground

Interactive liquid-glass playground for Qt (PySide6) on macOS: drag glass cards over a detailed ground and tune
them live. It carries our own GPU shader (`glass_gpu.py`, GLSL 4.1 core), the CPU reference model (`glass.py` with
numpy/C/Rust kernels), an edge-shape editor, and the macOS native-glass comparison (`NSGlassEffectView` via PyObjC).

Extracted from LevityDash devtools (`src/LevityDash/devtools/glass_*.py` and `lib/ui/glass.py`) so it can grow as
its own project (see LevityDash task 23, publish liquid glass). Name and licence are still to be settled.

## Run

```sh
python3 -m venv .venv && .venv/bin/pip install PySide6 numpy Pillow   # PyObjC optional: native engine
.venv/bin/python glass_playground.py --engine gpu                     # or rust | c | numpy | native
.venv/bin/python glass_playground.py --shot /tmp/playground.png       # render to a PNG
```

The default layout includes a **metaball** cluster (three round liquid cards 8 px apart) and turns the merge checkbox
on so the smooth-min blob shows on launch. Add-menu look **metaball** spawns another trio. Merge is GPU-only and off
by default in the renderer (`glass_gpu.GpuGround.merge = False`); merge distance slider 0–160 px (default 80).

Engines: `gpu` (our GPU shader), `rust`/`c`/`numpy` (CPU face with kernels found by `native.backend()`), and
`native` (macOS 26+ `NSGlassEffectView`/`NSVisualEffectView`, demo only). "Open in…" starts a second window with the
same cards (`--state` JSON). The Rust extension is optional: `cd rust/liquidglass && maturin develop`.

## Tests

```sh
pip install pytest
python -m pytest tests
```

`test_glass_rust.py` skips unless the `liquidglass` Rust extension is built.

## Layout

- `glass_playground.py` — the app (engines, sliders, cards, native comparison)
- `glass_gpu.py` — GPU liquid/frost shaders; merged groups via pairwise polynomial smooth-min (`uK[64]`)
- `glass_checker.py` — standalone grid render (`--bench`), grid generator
- `glass_curve_editor.py` — bevel edge spline editor
- `glass.py` — Qt-free glass model: decode, edges/Snell tables, CPU render
- `native/` — C kernels + ctypes loader; `rust/liquidglass/` — Rust kernel crate
- `docs/glass-merge.md` — how macOS merges glass panes and our merge design (from LevityDash task 25)
