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

## Telemetry

`borosilicate.telemetry` is an opt-in, Qt-free timing layer. It is off by default and costs one boolean
check per hook while off; with counting on it keeps named counters (a call count and summed
milliseconds), named boot marks, recent frame timestamps with the panes redrawn in each frame, and
per-pane redraw timestamps and counts.

```python
from borosilicate import GlassView, telemetry

telemetry.set_enabled(True)              # process-wide default
view = GlassView(telemetry=True)         # or opt one widget in explicitly
view.addPane(rect, style, name='left')
...
print(telemetry.snapshot())              # {'frame': {'count': 12, 'ms': 14.2}, ...}
print(view.telemetry.pane_redraws['left'].count)
telemetry.set_enabled(False)             # no counting or timing while off
```

Use a dedicated instance for tests or one widget: `Telemetry(enabled=True, clock=fake_clock)`.
`view.setTelemetry(False)` detaches the view from all counting. Boot marks are the exception to the
disabled fast path: `mark(name)` records each name once regardless of the enabled state, so startup
phases stay available if counters are switched on later.

The built-in counter names:

| tier | counters |
|---|---|
| common | `frame` (ms duration, count), `pane.redraw` (per redrawn pane) |
| CPU panes | `cpu.paint` (ms), `cpu.face` (face build count and ms) |
| CPU controls | `cpu.face`, `cpu.control` |
| OpenGL GPU | `gpu.paint` (ms), `gpu.draw`, `gpu.backdrop_copy`, `gpu.merge_group`, `gpu.merge_member` |
| RHI GPU | `rhi.render` (ms), `rhi.pass`, `rhi.draw`, `rhi.backdrop_copy`, `rhi.merge_group`, `rhi.merge_member` |

`time(name)` is a context manager for timing your own blocks, `tick(name, ms, count=)` records a
counter directly, `mark(name)` stores a one-off timestamp, `frame(at, redrawn, ms=)` and
`redraw(name, at)` feed the frame and per-pane histories, and `snapshot()` returns a plain copy of
the counters. Histories are bounded (`max_samples`, default 240).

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
