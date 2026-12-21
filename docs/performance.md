# Performance and rendering tiers

## The tiers

`GlassView` draws with the first of these that works.

| tier | what | used when |
|---|---|---|
| GPU | A fragment shader on Qt's RHI, one pass per pane (one per group when merging). `borosilicate.rhi` (`QRhiWidget`). | `use_gpu=True` (the default), `gpu_tier='auto'` or `'rhi'`, and `QRhiWidget` can start on the platform's API. `auto` uses RHI on macOS and when `BOROSILICATE_RHI_API` is set; Windows/Linux stay on the OpenGL fallback until their RHI backends pass CI. |
| GPU, OpenGL fallback | An OpenGL 4.1 core fragment shader, one pass per pane (one per group when merging). `borosilicate.gpu` (`QOpenGLWidget`). | RHI is unavailable/unverified up front, or `gpu_tier='opengl'`, and a 4.1 core context can be created and GLSL 4.10 compiles. A software renderer on macOS is rejected; an initialization failure logs its reason and falls back to CPU. |
| CPU, Rust | `borosilicate_kernel`, a PyO3 extension. Rows are spread over every core and the GIL is released. | The extension is installed, and `BOROSILICATE_NATIVE` and `BOROSILICATE_RUST` are not set to off. |
| CPU, C | `native/kernels.c`, built once with the system C compiler (`CC`, else `cc`, `clang` or `gcc`) into the user cache folder and loaded with `ctypes`. The call releases the GIL, and rows run on up to 4 threads. | No Rust extension, a C compiler is found, and `BOROSILICATE_NATIVE` is not off. |
| CPU, numpy | The reference implementation in `model.py`. | Always. |

All CPU tiers compute the same face: the Rust and C code are ports of the numpy `_liquid` function (`box blur`, the
Snell pull, dispersion, tint, haze, light). The tests check Rust against numpy to within 1/255 of a channel.

The C kernel compiles on a background thread when the first face is requested, so the first face can use numpy
while the compiler runs. On macOS the build is skipped unless the command line tools are installed
(`xcode-select -p`), because `cc` would otherwise open an install dialog. The build uses `-O3` and no fast-math, so the
same source gives the same pixels on every machine. The compiled library is cached under
`~/.cache/borosilicate/native` (`$XDG_CACHE_HOME`) or `~/Library/Caches/borosilicate/native` on macOS.

To see which kernel is in use:

```python
import borosilicate as pyrex
print(pyrex.native.backend())           # 'rust', 'c' or 'numpy'
```

## Environment variables

| variable | effect |
|---|---|
| `BOROSILICATE_GPU_TIER` | `auto` (default: RHI on macOS or with `BOROSILICATE_RHI_API`, then OpenGL fallback, then CPU), `rhi`, `opengl` or `cpu`. A constructor `gpu_tier=` takes precedence. |
| `BOROSILICATE_RHI_API` | RHI backend for the `QRhiWidget` tier: `metal`, `vulkan`, `opengl`, `d3d11`, `d3d12` or `null`. Default is the platform's choice (Metal on macOS, Direct 3D 11 on Windows, OpenGL elsewhere). An explicit value also opts `auto` into RHI on Windows/Linux for testing. The RHI OpenGL backend needs an OpenGL 3.3+ core context. |
| `BOROSILICATE_NATIVE=0` | Turns off every native CPU kernel, Rust and C. numpy is used. Also `false`, `off`, `no`. |
| `BOROSILICATE_RUST=0` | Turns off only the Rust kernel. C is used if available. |
| `CC` | The C compiler for the C kernel. |

Set the native-kernel variables before `borosilicate` is first imported, because that choice is made once. They only
choose among the CPU kernels. To force the CPU tier instead of a GPU tier, pass `use_gpu=False` or `gpu_tier='cpu'`
to `GlassView`. The RHI shaders live in `src/borosilicate/shaders/`; `python tools/build_rhi_shaders.py` rebuilds the
`.qsb` packs when `qsb` is on `PATH`.

## Building the Rust kernel

You need a Rust toolchain (`rustup` is enough).

```sh
pip install maturin
cd rust/borosilicate_kernel
maturin develop --release     # installs into the active virtualenv
```

`maturin build --release` writes a wheel to `target/wheels`. More targets and wheels are in
[the crate's README](../rust/borosilicate_kernel/README.md).

## How close is each tier

`python tools/parity_report.py out/` renders a fixed set of scenes with every tier that can start on the host
(numpy, C, Rust CPU faces; OpenGL and RHI GPU tiers), compares each against the numpy CPU face, and writes
`out/report.md`, `out/report.json` and 4x difference heatmaps under `out/heatmaps/`. Tiers that cannot start are
listed with the reason instead of a score. Run `--check tests/parity_scores.json` to fail only when a score for the
current platform regresses past the stored score (plus the tolerance in that file). The scenes are the checker grid,
a procedural photo, large type, each material (`regular`, `clear`, `field`, `dark`), frost, tinted glass, a merged
group (GPU tiers only), three edge shapes and three pane sizes.

Latest numbers from a macOS arm64 host with PySide6 6.12.1 and Qt 6.12.1 (Metal RHI, OpenGL 4.1 fallback core
profile). Mean is the mean absolute RGB channel difference out of 255; p99 is the 99th percentile of the per-pixel
maximum RGB channel difference; `over16` is the share of pixels whose maximum channel difference is over 16/255.

| tier | mean across scenes | worst scene mean | worst p99 | worst share over 16/255 |
|---|---|---|---|---|
| numpy (reference) | 0 | 0 | 0 | 0% |
| C | 0.0000 | 0.0001 (`tinted`) | 0/255 | 0% |
| Rust | not measured (Rust extension not installed) | | | |
| OpenGL | 2.028 | 4.375 (`size_large`) | 104/255 (`tinted`) | 16.32% (`size_large`) |
| RHI (Metal) | 1.793 | 3.732 (`size_large`) | 102/255 (`tinted`) | 11.34% (`size_large`) |

Per-scene mean difference out of 255 (the same run; `merged` is GPU-only):

| scene | C | OpenGL | RHI (Metal) |
|---|---|---|---|
| checker | 0.000 | 2.804 | 2.405 |
| photo | 0.000 | 0.703 | 0.655 |
| hero | 0.000 | 0.746 | 0.674 |
| frost | 0.000 | 1.151 | 1.151 |
| tinted | 0.000 | 3.927 | 3.485 |
| merged | — | 2.167 | 2.151 |
| edge_squircle | 0.000 | 3.692 | 3.189 |
| edge_chamfer | 0.000 | 3.080 | 2.560 |
| edge_circle | 0.000 | 3.519 | 3.033 |
| size_small | 0.000 | 0.619 | 0.500 |
| size_medium | 0.000 | 2.184 | 1.825 |
| size_large | 0.000 | 4.375 | 3.732 |
| material_regular | 0.000 | 0.837 | 0.783 |
| material_clear | 0.000 | 0.941 | 0.931 |
| material_field | 0.000 | 0.957 | 0.893 |
| material_dark | 0.000 | 0.738 | 0.726 |

The CPU C kernel matches the numpy face to rounding (at most 1/255 on one channel in a few scenes). The GPU shaders
are close but not identical: their bevel height is analytic, their blur uses a fixed 13-tap disc rather than the CPU
box passes, and their frost is mip-based. Rust and the Linux llvmpipe OpenGL path were not measured on this host;
the report lists them as unavailable with the reason, and CI stores per-platform scores so a regression on another
platform is caught once its baseline is recorded.

## Guidance

- Use the GPU tier when you can. Dragging a pane there changes a uniform and draws once, with no face to rebuild.
- On the CPU tier a face is rebuilt whenever the pane's size, position, style or radius changes, or the backdrop does.
  While dragging, that is every mouse move. If drags feel slow on the CPU tier, use smaller panes or turn `interactive` off.
- Cost on the CPU grows with the pane's area in device pixels, so a 2x screen costs about four times as much as 1x.
- The Rust and C kernels exist because the numpy face needs many passes over the pixels. Both spread the work over
  cores. To time your own machine, run `borosilicate-checker --bench`, which prints milliseconds per face for the
  kernel in use, and compare with `BOROSILICATE_NATIVE=0`.
- Merging draws a group of panes in one pass, which does less work than one pass per pane when several panes sit close
  together.

## Numbers from the research notes

[glass-merge.md](glass-merge.md) records frame times for the GPU tier, with their context: a 1180 x 820 playground
window on an Apple silicon Mac (macOS), 180 x 130 panes in a 5-column grid, gap 20, merge distance 80 px, 60 timed
`grabFramebuffer` calls (so a readback is included, about 9 ms at one pane). With merging off the grab median was
9.46 ms at 1 pane, 11.30 ms at 2, 16.02 ms at 5 and 16.39 ms at 10; with merging on 9.11, 9.53, 8.43 and 13.00 ms.
`paintGL`'s own CPU submit time was 0.5 to 1.5 ms across those. These numbers are for that machine and test only; they
are not a guarantee, and no CPU benchmarks are published here. Run the playground to see the numbers on your machine
(its metrics widget shows frame time or face time for the engine you pick).
