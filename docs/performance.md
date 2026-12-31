# Performance and rendering tiers

## The tiers

`GlassView` draws with the first of these that works.

| tier | what | used when |
|---|---|---|
| GPU | A fragment shader on Qt's RHI, one pass per pane (one per group when merging). `borosilicate.rhi` (`QRhiWidget`). | `use_gpu=True` (the default), `gpu_tier='auto'` or `'rhi'`, and `QRhiWidget` can start on the platform's API. `auto` uses RHI on macOS and when `BOROSILICATE_RHI_API` is set; Windows/Linux stay on the OpenGL fallback until their RHI backends pass CI. |
| GPU, OpenGL fallback | An OpenGL 4.1 core fragment shader, one pass per pane (one per group when merging). `borosilicate.gpu` (`QOpenGLWidget`). | RHI is unavailable/unverified up front, or `gpu_tier='opengl'`, and a 4.1 core context can be created and GLSL 4.10 compiles. A software renderer on macOS is rejected; an initialization failure logs its reason and falls back to CPU. |
| CPU, Rust | `borosilicate_kernel`, a PyO3 extension (the `borosilicate[fast]` extra, or `borosilicate-kernel`). Rows are spread over every core and the GIL is released. | The extension is installed, and `BOROSILICATE_NATIVE` and `BOROSILICATE_RUST` are not set to off. |
| CPU, C | `native/kernels.c`, built once with the system C compiler (`CC`, else `cc`, `clang` or `gcc`) into the user cache folder and loaded with `ctypes`. The call releases the GIL, and rows run on up to 4 threads. | No Rust extension, a C compiler is found, and `BOROSILICATE_NATIVE` is not off. |
| CPU, numpy | The reference implementation in `model.py`. | Always. |

All CPU tiers compute the same face: the Rust and C code are ports of the numpy `_liquid` function (`box blur`, the
Snell pull, dispersion, tint, haze, light). The tests check Rust against numpy to within 1/255 of a channel.

The C kernel source ships inside the package (`native/kernels.c`). It compiles on a background thread when the first
face is requested, so the first face can use numpy while the compiler runs. Without a system C compiler (`CC`, else
`cc`, `clang` or `gcc`) it is skipped quietly and numpy is used. On macOS the build is also skipped unless the command
line tools are installed (`xcode-select -p`), because `cc` would otherwise open an install dialog. The build uses
`-O3` and no fast-math, so the same source gives the same pixels on every machine. The compiled library is cached
under `~/.cache/borosilicate/native` (`$XDG_CACHE_HOME`) or `~/Library/Caches/borosilicate/native` on macOS.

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

The prebuilt kernel wheels are installed by the `fast` extra (`pip install 'borosilicate[fast]'`); the distribution
is `borosilicate-kernel` and its import name is `borosilicate_kernel`.

To build it from source you need a Rust toolchain (`rustup` is enough).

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

## Retained group capture (GPU tiers)

Merged groups on both GPU tiers (`borosilicate.rhi`'s `RhiGround` and `borosilicate.gpu`'s `GpuGround`) no longer
copy the whole viewport once per group every frame. Each merged group asks for a capture of the scene region it reads:
the group's bounding box grown by everything its shader can sample (the smooth-min scissor margin, the Snell pull with
dispersion, the zoom term, the blur disc with room for its coarse mip taps, and the edge bleed). Requests that read
the same scene state at the same capture scale are served by one capture covering the union of their regions. The
planning, region reach, signatures and cache bookkeeping live in the shared Qt-free `borosilicate.capture` module, so
both tiers make the same decisions from the same merge ops.

A capture is keyed by the state that feeds it: the viewport size, the backdrop image, the capture rect and scale,
and a digest of every draw below the capture point whose footprint overlaps the region (its geometry, radius,
corners and style, or its face image). The capture texture and its mip chain are kept in a small LRU cache
(`captureCacheSize`, default 4 entries) and reused while that key is unchanged:

- a static frame, or one where only the group's own panes move, recaptures nothing;
- a group above a draw that changed keeps its capture; a group whose region the draw reaches recaptures, and groups
  that no longer share state split into separate captures;
- a new backdrop, a changed style or geometry that changes the region, and a resize drop the old capture;
- the cache never evicts a capture the current frame is using, so it can briefly hold more than its capacity.

On the RHI tier (`borosilicate.rhi`), the capture pass (`shaders/capture.frag`) copies the rect into a render-target
texture with generated mipmaps, box filtered with 1, 2, 3 or 4 taps per axis. On the OpenGL fallback
(`borosilicate.gpu`), an inline `CAPTURE` GLSL 4.10 program copies the rect into a mipmapped
`QOpenGLFramebufferObject` texture; its mip chain is generated once when that capture is drawn, and retained for
reuse. Both group shaders map device pixels through the capture rect and shift the blur's (and edge bleed's) mip level
by the capture scale. `RhiGround` and `GpuGround` expose the same `captureScale`, `captureCacheSize`, `frameCaptures`
and `captureTotals` (captures, reuses, captured/reused/full texels per frame). The CPU tiers are unchanged.

### Capture scale

`borosilicate.capture` holds the Qt-free capture-scale chooser. `chooseCaptureScale(blur_radius, ...)` returns the
lowest scale in a fixed bucket set (0.125, 0.25, 0.5, or with 1/3 at a pixel length of a third or less) whose
Gaussian attenuation `exp(-pi^2 r^2 b^2 / 4)` keeps high-frequency leakage at or under 0.05, falling back to the
finest bucket. `gaussianLeak` also takes a second blur-fill sample and a face-fill opacity.

`GlassView(capture_scale=...)` (also `GlassSurface`, `RhiGround.captureScale`, `GpuGround.captureScale`) selects the
capture resolution on both GPU tiers:

- `'full'` (default): device resolution, unchanged look.
- `'auto'`: `glassCaptureScale` picks a bucket for the group's style. The renderer's safe mode adds device
  resolution as the last candidate and keeps a pane whose bevel still reads the backdrop sharply (`blur-rim` under
  1) at full resolution, because the leak bound only covers the sample the pane blurs. With the shipped materials
  (blur 0.008 to 0.014) auto therefore stays at full resolution; a liquid style with a wide blur and `blur-rim: 1`
  is captured coarser.
- a number in (0, 1]: a fixed capture scale for the merged groups.

### Measurements

Method: a `QRhiWidget` (`RhiGround`, Metal on an Apple silicon Mac, 2x) with a 600 x 400 logical viewport (1200 x
800 device pixels), four merged groups of three thin liquid panes each, one single liquid pane and one frost pane, a
high-frequency backdrop, rendered with `grabFramebuffer()` under `WA_DontShowOnScreen` (no window shown). Counts come
from `RhiGround.frameCaptures` and `captureTotals`, one entry per rendered frame; "before" is one full-viewport copy
and mip generation per group per frame, as the base commit did.

| case (per frame) | before: copies, texels, mip gens | after: captures (texels) | after: reused (texels) |
|---|---|---|---|
| static frame, 4 groups | 4, 3,840,000, 4 | 0 | 1 shared capture, 804,864 |
| a group's own pane moving | 4, 3,840,000, 4 | 0 | 804,864 |
| backdrop changing every frame | 4, 3,840,000, 4 | 1, 804,864 | 0 |
| first frame (cold cache) | 4, 3,840,000, 4 | 1, 804,864 | 0 |

- One shared capture serves all four groups: the union of their regions is 804,864 texels, 21% of the 3,840,000
  texels four full-viewport copies cost, and 84% of one viewport.
- With two groups and a card below one of them moving by 1 px each frame (1200 x 800): over 8 frames the affected
  group captured 8 times and the other group reused its capture 8 times, 979,968 texels captured against 15,360,000
  for per-group full-viewport copies.
- Capture scale `'auto'`: a thin liquid group chooses full resolution, recaptures nothing and renders pixel-identical
  output. A liquid style with `blur: 0.08, blur-rim: 1.0` chooses 0.125: 13,500 texels against 864,000 at full
  resolution (64x fewer), mean absolute pixel difference 0.67/255, maximum 22/255, 1.8% of pixels over 8/255. An
  explicit `capture_scale=0.5` on thin `liquid` panes softens the refracted bevel: mean difference 1.58/255, 13.7% of
  pixels over 8/255, which is why full resolution is the default and `'auto'` refuses to downscale sharp-sampled
  panes.
- Pixel parity: with full-resolution region capture the frame matches the previous per-group full-viewport copy to a
  mean absolute difference of 0.0002/255 (maximum 1/255) on the bench scene, and 0.0/255 (maximum 1/255) with a card
  below a group moving every frame. The CPU/RHI and RHI/OpenGL parity tests pass.
- Timing: `grabFramebuffer()` wall time was dominated by the readback and jittered by 1-2 ms between identical runs
  (three runs of 60 frames: before static median 4.43 to 8.27 ms, after 4.35 to 6.14 ms; moving-pane before 3.78 to
  4.87 ms, after 4.41 to 6.09 ms). No frame-time speedup is claimed from these runs; the capture and texel counts
  above are the measured saving.

OpenGL tier measurements: a `GpuGround` (`QOpenGLWidget`, 2x device pixels here) with a 600 x 400 logical viewport
(1200 x 800 device pixels), four merged groups of three thin liquid panes each (merge distance 40 logical px so the
four groups stay separate), one single liquid pane one frost pane and a high-frequency patterned backdrop, rendered
with `grabFramebuffer()` under `WA_DontShowOnScreen`. Counts come from `GpuGround.frameCaptures`.

| case (per frame) | before: copies, texels, mip gens | after: captures (texels) | after: reused (texels) |
|---|---|---|---|
| static frame, 4 groups | 4, 3,840,000, 4 | 0 | 1 shared capture, 711,680 |
| a group's own pane moving 1 px | 4, 3,840,000, 4 | 0 | 711,680 |
| backdrop changing every frame | 4, 3,840,000, 4 | 1, 711,680 | 0 |
| first frame (cold cache) | 4, 3,840,000, 4 | 1, 711,680 | 0 |

- One shared OpenGL capture serves all four groups: 711,680 texels is 18.5% of the 3,840,000 texels four
  full-viewport copies cost and 74% of one viewport. The static and own-pane-move frames recapture nothing and
  re-render identically (mean absolute difference 0.0/255).
- Capture scale `'auto'` on the same scene: thin liquid groups pick full resolution and reuse the capture untouched
  (0 recaptures, pixel-identical). A liquid style with `blur: 0.08, blur-rim: 1.0` picks 0.125 at 2x: 12,012 texels
  against 768,768 at full resolution (64x fewer), mean absolute difference 2.67/255, maximum 47/255, 16.8% of pixels
  over 8/255 on this patterned bench. An explicit `capture_scale=0.5` on thin liquid panes: 177,920 texels against
  711,680 (4x fewer), mean difference 0.75/255, maximum 13/255, 0.04% of pixels over 8/255. The OpenGL tier's
  merged-group output on the shared test scene stays within 0.26/255 mean of the RHI tier's with matching capture
  counts.
- Pixel parity: the existing CPU/OpenGL merged-trio parity test passes with default `'full'` capture; resizing drops
  retained captures and recaptures at the new size (all exercised by the non-activating OpenGL capture tests).
- No OpenGL frame-time speedup is claimed from these runs; the measured saving is the capture and texel counts.

## Adaptive readability on the GPU tiers

Adaptive readability is opt-in (`adaptive=True`, off by default) and default rendering is unchanged: with no look
packed, the two adaptive uniform vectors are zero and the shaders take the unchanged path. When enabled, the RHI
and OpenGL glass/group/frost shaders apply the resolved tone mix, veil, clear dim and clear frost from the packed
uniform block (`UNIFORM_BLOCK_SIZE` 5792 with the material layers; `uAdapt` at 5760, `uAdaptExtra` at 5776), matching
`readability.adapt_glass`. Merged panes only group when their adaptive look and kind also match, so a group has one
look.

Live backdrop statistics are RHI-only and bounded. `RhiGround` renders one texel per visible pane into a fixed
64 x 1 RGBA8 texture with `shaders/measure.frag` (16 x 16 jittered samples of the current backdrop texture, writing
mean luma, contrast, bright share and detail), then schedules a readback of just the used texels. Only one readback
is in flight, requests are spaced by `adaptiveInterval` (0.12 s), pending readbacks are polled on a 16 ms timer and
are dropped after 2 s; nothing waits on the GPU on the UI thread. Widget timers keep the request cadence and poll
running while the view is otherwise idle. Completion latency is backend- and event-loop-dependent;
`RhiGround.adaptiveStats` records requests, completed, dropped, pending and the last latency in milliseconds.
Because the measurement pass runs after the ground pass and before panes are drawn, it
measures the current backdrop image, not panes stacked below a pane. The CPU tier and the OpenGL fallback keep the
static backdrop statistics path, which is also the RHI fallback before the first live reading arrives or when
`RhiGround.adaptiveLive` is false. Hosted control ink still resolves from the static backdrop statistics on both
tiers.

## Numbers from the research notes

[glass-merge.md](glass-merge.md) records frame times for the GPU tier, with their context: a 1180 x 820 playground
window on an Apple silicon Mac (macOS), 180 x 130 panes in a 5-column grid, gap 20, merge distance 80 px, 60 timed
`grabFramebuffer` calls (so a readback is included, about 9 ms at one pane). With merging off the grab median was
9.46 ms at 1 pane, 11.30 ms at 2, 16.02 ms at 5 and 16.39 ms at 10; with merging on 9.11, 9.53, 8.43 and 13.00 ms.
`paintGL`'s own CPU submit time was 0.5 to 1.5 ms across those. These numbers are for that machine and test only; they
are not a guarantee, and no CPU benchmarks are published here. Run the playground to see the numbers on your machine
(its metrics widget shows frame time or face time for the engine you pick).
