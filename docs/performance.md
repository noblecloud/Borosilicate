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
`.qsb` packs when `qsb` is on `PATH`. The shared blur pyramid's 13-tap down pass is `downsample.frag` (compiled to
`downsample.frag.qsb`); the OpenGL fallback carries the same pass inline in `gpu.py`.

## Blur pyramid

Both GPU tiers keep a shared six-level pyramid of the backdrop: level 0 is the ground and levels 1-5 are built by a
13-tap dual-filter down pass (weights sum to one, thirteen bilinear taps per level). `blur13` and frost read
this pyramid instead of the driver's `generateMipmaps` box levels, with the lookup clamped at level 5; the shader
uniforms and `Glass` styles are unchanged.

The pyramid is built once per backdrop change and reused while the backdrop is unchanged, including while a pane
slides over it. A pane (or merged group) whose sampling footprint overlaps an earlier pane copies the scene so far
and filters that copy (six levels as well) so panes still refract the panes beneath them; non-overlapping panes share
the ground pyramid, so per-frame blur work does not grow with the number of panes.

Checked on 480 x 360 with a 200 x 150 frost pane sliding 1 px at a time over the checker backdrop, comparing the
pane-local interior between frames (`mean` / `max` change out of 255):

| tier | before | after |
|---|---|---|
| RHI (Metal) | 3.44 / 18 | 2.31 / 12 |
| OpenGL 4.1 | 3.44 / 18 | 2.31 / 12 |

The RHI tier's shared pyramid was built once for the whole slide (1 build, no rebuilds). Frame times on the same
RHI Metal tier, 1180 x 820, 180 x 130 panes in a 5-column grid with a 20 px gap, merge off, 60 timed
`grabFramebuffer` calls after warm-up, best median of 3 trials (grab includes readback; paint is the RHI submit time
from `frames`):

| panes | grab before | grab after | paint before | paint after |
|---|---|---|---|---|
| 1 | 9.37 ms | 9.27 ms | 0.31 ms | 0.22 ms |
| 10 | 11.98 ms | 11.18 ms | 1.20 ms | 0.80 ms |
| 40 | 23.59 ms | 13.24 ms | 4.42 ms | 2.92 ms |

These are measurements on one machine at one time, not guarantees; run the playground or the tests to measure on
your own hardware. GPU-vs-CPU parity stays within the usual 4/255 mean threshold on both tiers.

## Building the Rust kernel

You need a Rust toolchain (`rustup` is enough).

```sh
pip install maturin
cd rust/borosilicate_kernel
maturin develop --release     # installs into the active virtualenv
```

`maturin build --release` writes a wheel to `target/wheels`. More targets and wheels are in
[the crate's README](../rust/borosilicate_kernel/README.md).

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
