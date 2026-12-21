# How `NSGlassEffectContainerView` merges nearby glass panes

Research notes, 2026-12-18/19, on macOS 27.4 (Apple silicon). Everything here was learned by black-box observation of
a tiny Swift probe app we wrote (`mergetool`): N `NSGlassEffectView`s
in a non-activating, borderless `NSGlassEffectContainerView` window over `glass_checker`'s grid, rendered by the system
and captured with `screencapture -l` of our own window. No Apple framework was decompiled, disassembled or copied, and
no Apple shader code was inspected. Metal System Trace (Xcode 27.3, installed from the App Store on 12-19; the earlier
27.0 beta's `DTServiceHub` was killed by taskgated) adds pass-level counts; see "Metal System Trace".

Unmarked numbers below are from the **background/inactive** probe window (`--batch`, borderless, `orderBack`). The
same window made key/active draws a slightly different outline (see finding 5), so do not mix the two sets.

## Short version

- `spacing` is an **axis-aligned proximity window**, not a distance: two panes merge when their bounding boxes are
  closer than `spacing` along *both* x and y. A visible bridge needs the gap to be under about **`spacing / 2`**.
- The merged outline is a **polynomial smooth-min (`smin`) of the members' rounded-rect SDFs**. Exponential smin
  and blurred-coverage metaballs are clearly worse fits. The pane itself is a plain circular rounded rect.
- The fitted smooth-min width grows as the panes separate: measured `k ≈ min(M, M² / (2·(M − g)))` for spacing `M`
  and edge gap `g`, i.e. `k` runs from `M/2` at `g = 0` to `M` at `g = M/2`, then flat, and the bridge vanishes when
  `k < 2g`. That one formula matches the spacing-100, -150, -60 and -80 sweeps to within a few pixels.
- Only **similar styles** merge: `regular` + `clear` do not. Different tint and different corner radius do merge.
- Grouping is connected components: A-B near and B-C far gives one blob plus one singleton; A-B-C at gap 0.6 M gives
  three separate blobs (each pair within the proximity window, none bridged).
- The rim and the refracted backdrop run continuously across the neck: one shape field, one backdrop for the blob.
  Near the threshold the neck thins to a narrow column and then disappears abruptly (gap 50 → 55 at spacing 100).
- Metal System Trace: the app submits **no Metal work at all**. The glass is a CoreAnimation backdrop layer
  composited by WindowServer; blur dispatch count did not grow measurably with pane count in single runs (no 0-pane
  baseline yet), and alternating `regular`/`clear` styles cost ~2× same-style (finding 3).

## What we measured

### Probe

`mergetool` (Swift, AppKit) takes a config on stdin per line and keeps **one** background window: `--panes N`,
`--sizes`, `--radii`, `--styles`, `--tints`, `--pos`, `--gap`, `--spacing`, `--layout`, `--animate slide --seconds`.
Driver and analysis scripts live beside it: `batch.py`, `run_matrix.py`, `matrix.py` (silhouette IoU fit of a smooth
union model against the captured mask), `run_extra.py`, `perf_apple.py`; results in `bg_matrix.json`, `bg_extra.json`,
`perf_apple.json`.

The silhouette mask is `|capture − no-pane capture| > 0.06` on the 2× window image, closed/opened with small
morphology filters; a single pane measures 260×200 pt with its mask ~0.5-1 px proud of the geometric edge. The
fitter builds the SDF union of the known member rects on the same 2× grid and finds the `k` that maximises IoU.

### Finding 1: merge bound and grouping

Spacing sweep at fixed edge gap 40 pt (two 260×200 panes, r=40; area of the merged silhouette, baseline 101 611 px²):

| spacing | 0-40 | 50 | 60 | 70 | 80 | 100 |
|---|---|---|---|---|---|---|
| silhouette area | 101 611 (no change) | 101 719 (+107) | 102 278 (+667) | 103 513 (+1 901) | 106 283 (bridge forms) | 107 670 (bridge) |

Gap sweep at spacing 100 and 150 (visible bridge or not):

- spacing 100: bridged at gaps 0-50; **not** bridged at 55, 60, 70, 80, 90. One-pixel bridge check at 50, gone at 55.
- spacing 150: bridged at 20, 40, 60; not bridged at 80. Threshold between 60 and 80 (expected 75 = M/2).
- spacing 60: bridged at 0, 10, 20, 30; not at 40. Threshold 30 = M/2.
- spacing 80: bridged at 0, 10, 20, 30, 40 (40 = M/2, marginal).

So the influence window is `gap < spacing` (with any bulge at all, a few pixels), and a visible bridge requires
`gap < spacing / 2`.

The window is **per axis**, not Euclidean. Two panes whose rounded corners are far apart:

| axis gaps (dx, dy) | rect Euclidean gap | rounded-SDF gap | effect at spacing 100 |
|---|---|---|---|
| 20, 10 | 22.4 | ≈54 | bulge, no bridge (`k` fit 96) |
| 70, 70 | 99 | ≈132 | bulge, no bridge (`k` fit 144) |
| 90, 90 | 127 | ≈160 | **still bulge**, no bridge (`k` fit 176) |
| 0, 90 | 90 | 90 | bulge (`k` fit 100) |
| 0, 110 | 110 | 110 | none (`k` fit 0) |

`(90, 90)` has Euclidean rect distance 127 > 100 yet still shows a merged field, while `(0, 110)` does not: merging
is gated by **both** axis gaps being below `spacing` (a rectangle grown by `spacing` on each axis, i.e. Chebyshev).

Grouping and the "similar" condition:

- 3 panes, A-B gap 20, B-C gap 120, spacing 100 → one blob over A+B (x 129.5-670), C separate (789.5-1050).
- 3 panes, gaps 60 and 60, spacing 100 → **three** separate runs: within the proximity window but no pair bridges
  (60 > 50); each gets the unbridged bulge.
- Style `regular` + `clear` at gap 40, spacing 100 → **no merge at all** (two separate silhouettes, no bulge).
- Tint mismatch (red 0.4 vs blue 0.4) → merges (single connected run).
- Corner radius mismatch (40 vs 10) → merges.
- Pane size mismatch (260×120 vs 120×200, gap 40, spacing 100) → merges, fitted `k` 80 (same as equal sizes 82).

### Finding 2: smooth-min family and `k`

Single pane (260×200, radius 40): IoU 0.9965 against a plain rounded rect with circular corners; a squircle variant
fits worse. Pane corner radius is exact.

Pair silhouettes fitted with families (`fit_families.json`):

- **polynomial smin** `h = clamp(0.5 + 0.5(b−a)/k); mix(b,a,h) − k·h(1−h)`: IoU **0.994-0.997** for gap 0-40 at
  spacing 100 (0.981 at the marginal gap 50); 0.994-0.996 for spacing 60/80 cases.
- exponential smin `−k·log(e^{−a/k} + e^{−b/k})`: IoU 0.985 at best (gap 40, spacing 100), and it bulges the entire
  outline (predicts a bigger bounding box, which the captures do not show).
- blurred-coverage metaball (Gaussian blur of the union mask, threshold): IoU 0.85-0.94. Rejected.

Fitted polynomial `k` (pt) versus gap, background-window captures:

| spacing | gap 0 | 5 | 10 | 15 | 20 | 25 | 30 | 35 | 40 | 45 | 50 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 100 | 54 | 56 | 60 | 62 | 66 | 70 | 74 | 76 | 82 | 90 | 100 |
| 60 | 36 | | 42 | | 46 | | 60 | | none (no bridge) | | |
| 80 | 46 | | 52 | | 56 | | 64 | | 80 | | |
| 150 | | | | | 88 | | | | 102 | | 122 (g60) |

`k ≈ min(M, M² / (2·(M − g)))` reproduces these within a few pixels (spacing 100: 50, 52.6, 55.6, 58.8, 62.5,
66.7, 71.4, 76.9, 83.3, 90.9, 100; spacing 150: 86.5, 102.3, 125; spacing 80: 40, 45.7, 53.3, 64, 80). At `g = M/2`
it reaches `k = M = 2g`, which is exactly the polynomial bridging limit; for `g > M/2` the `min(M, …)` cap keeps
`k < 2g`, no bridge, and the remaining bulge fades out at `g = M` because `|a−b| ≥ k` there.

Two caveats: a 15-20 % increase of fitted `k` when the second pane is offset diagonally (rect gaps x=40 with y
offset 20 → 84, offset 60 → 92), and the diagonal corner fits (96, 144, 176 for SDF gaps 54, 132, 160) are not all
captured by the single `k(M, g)` formula. Treat it as an accurate axis-aligned fit, approximate off-axis.

Radius has no effect on `k`: radius 20 and radius 60 both fit `k = 82` at gap 40, spacing 100.

### Finding 3: what the trace shows: no measurable pane scaling; mixed styles cost ~2×

The public header states the container "merges descendants together if the views are sufficiently similar and within
the proximity specified in `spacing`" and "processes similar glass effect views as a batch to improve performance".
The style-mismatch result above is the observable form of "sufficiently similar".

Metal System Trace on the probe (3 s slide, 5 panes 180×130, spacing 100, background window) shows:

- **The app does no Metal work.** `mergetool` has zero Metal command buffers and encoders. The glass is a
  CoreAnimation backdrop layer: WindowServer (pid 673) composites the whole desktop in one command buffer per frame
  (164-177 frames over the 3 s slide, ~57 fps), reading our 2360×1640 window surface with one
  `coreanimation.offscreen-encoder` or `coreanimation.assembly-encoder` per frame (about 0.1 ms GPU each). Nothing in
  WindowServer writes that window surface with Metal; the app's own content is drawn by CoreGraphics.
- **Backdrop blur is compute on display-sized surfaces (for the surfaces the trace can see).** WindowServer contains
  `coreanimation.ImageCaptureBackdrop` / `coreanimation.ImageFilterBackdrop` layer objects and pairs of compute
  encoders `coreanimation.compute-downsample-blur-cdm-copy` / `...-no-base-mip` (294 + 292 encoder objects in a
  4.25 s trace). Every tracked IOSurface they access is display-sized (421 accesses on 6016×3384, 1 on 5120×2880).
  Cropped or memoryless render targets are invisible to `metal-io-surface-access`, so this does not establish where
  the capture is cropped from or rule out a smaller capture surface.
- **Blur dispatches did not grow measurably with pane count, in single runs.** Counting blur-copy compute encoders in
  the frames where our window was composited, then dividing by those frames: sweep series (spacing 0) 1 pane 3.5/
  frame (172 frames), 2 panes 1.6/frame (87 frames), 5 panes 2.7/frame (170), 10 panes 3.6/frame (161). Slide
  series: 5 panes spacing 0 4.5/frame (172), spacing 100 3.8/frame (169), spacing 300 3.5/frame (171); 10 panes
  spacing 0 3.3/frame (153), spacing 100 3.1/frame (172). Labels are system-wide per frame (Dock and menu-bar glass
  blurs included); there is no 0-pane or hidden-window control and no repeats yet (1 pane 3.5 vs 2 panes 1.6 shows
  noise larger than any sub-1/frame signal), so these absolute counts cannot show whether our panes add blur work;
  they only rule out a 5-10× growth.
- **Mixed styles cost ~2.3×.** 10 panes alternating `regular`/`clear` at spacing 100 gave 7.1 blur dispatches/frame
  (1222 in 172 frames) vs 3.1/frame for same-style 10 panes. That is the one real signal in the matrix. Whether that
  batching is per style group or per contiguous style run (5 regular then 5 clear, vs alternating) has not been
  tested.
- A static 10-pane window was recomposited only 62 times in 4.7 s and the blur work appeared only in those frames
  (3.6/frame), confirming the work follows redraws rather than display vsyncs.

These single-run counts are consistent with backdrop work shared across panes rather than one capture per pane, but
that is not proven without a 0-pane baseline, repeats and a grouped-vs-alternating pair; the solid measurement is the
mixed-style ~2.3× cost. Merging (spacing) shows no measurable change (within noise). This does **not** count the
shape draws per group: all encoders of a frame share one command buffer and labels do not expose per-window draw
counts. One quad per merged blob remains our design (a continuous field has one outline), not a measured Apple pass
count. Our prototype's own numbers show what one pass per group is worth on our shader (see "Frame times"): one
backdrop capture + mip chain + one draw per group instead of one per card.

### Finding 4: SDF caching

Metal System Trace shows the same backdrop/filter layer objects and blur encoders recurring every frame, and no
texture that looks like a baked SDF among the tracked IOSurfaces; but memoryless render targets and private CA
textures are invisible to the trace, so this is not proof either way. What the silhouettes show: the merge is a pure
function of the current layout (the shape at a given gap is identical across runs, with no hysteresis between
repeated captures), and every capture is stable ~0.5 s after a configuration change. Whether Apple bakes the group's
distance field to a texture per layout change or evaluates it per frame is still unknown. For us the analytic field is
cheap at dashboard card counts (≤ 10 panes); a baked field is the obvious next step if refraction needs many more
members.

### Finding 5: stability while morphing

- As panes separate at spacing 100 the neck thins: the top of the neck (lowest point of the valley at the gap
  centre line, y in pane coordinates, panes at y 310-510) moves from y = 340.2 at gap 40 to 348.8 at gap 45 and
  361.8 at gap 50 (in the background window); the bridge is gone at 55. At gap 50 the bridge is only a narrow
  column near the middle of the facing edges (96 pt tall, apex 361.5 to bottom 457, vs the full 200 pt pane). The bevel/rim is continuous around the neck in every
  capture: the dark rim hairline and bright bevel follow the merged contour with no seam or doubled rim, and the
  refracted backdrop bends continuously across the neck (no straight seam line between the panes). This is what a
  single SDF gradient gives for free.
- **The key window state changes the outline.** The same config (gap 40, spacing 100) in an active/key titled
  window fits `k = 80.6` with neck apex y = 345.5 and silhouette area 107 252 px²; in the background/non-activating
  window apex is 340.2 and area 107 670 px² (2× pixels: 429 010 vs 430 680). That is a ~5 px taller neck, ~0.4 %
  more area. Not investigated further (it could be an inactive-window appearance variant of the glass or the rim
  shading differently); keep the window state fixed when comparing runs.

### Finding 6: backdrop cost

At the sizes tested (180×130 panes, 1/2/5/10 panes, slide animation at 60 Hz) the probe's `CADisplayLink` stayed at
57-60 fps for every configuration and spacing (0, 100, 300) and for mixed styles; WindowServer CPU was ~1.2-1.5 s
per 2.3 s window both idle and animating, and machine-wide GPU utilisation was 66-83 % with a 74 % idle baseline
from other apps on this 5 K display. The compositor never showed a frame-rate cost above this machine's baseline.
The trace adds that the app process contributes no Metal commands, the whole per-frame composite work happens in
WindowServer, and single-run blur dispatches did not grow with pane count while mixed styles cost ~2.3× (finding 3;
no 0-pane baseline or repeats yet, so only the mixed-style difference is solid). The merged silhouette being a
single continuous refraction (no doubled image or seam in the neck) is consistent with one backdrop per blob; our
prototype takes that route (one copy + mip chain per group). Summed WindowServer GPU channel time varied 0.7-2.4 s
across 3.5-4.7 s traces with other desktop activity and is not a usable absolute cost.

## Metal System Trace (Xcode 27.3)

Instruments now runs with the App Store Xcode 27.3 (27C47), selected per command with
`DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`; `xctrace` comes from the old 27.0 beta, whose
`DTServiceHub` taskgated kills (`SIGKILL (Code Signature Invalid)`, `Taskgated Invalid Signature`) on macOS 27.4.
Reproduction:

```sh
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun xctrace record \
  --template 'Metal System Trace' --launch --output /tmp/mst.trace --time-limit 6s -- \
  ./mergetool --panes 5 --layout grid --sizes 180x130 --gap 20 --spacing 100 --animate slide --seconds 3
xcrun xctrace export --input /tmp/mst.trace --xpath \
  "/trace-toc/run[@number='1']/data/table[@schema='metal-gpu-intervals']"
```

Exported tables: `metal-gpu-intervals` (encoder/channel durations, surfaces accessed per encoder),
`metal-object-label` (encoder and layer names: `coreanimation.*`, blur/dispatch labels), `metal-io-surface-access`
(IOSurface sizes), `metal-command-buffer-frame-assignment` (frame numbers, compositor flag). The trace matrix used
1/2/5/10 panes sweep (spacing 0), 5 and 10 panes slide at spacing 0/100/300, 10 panes mixed `regular,clear` slide,
and a static 10-pane control; analysis scripts used for these counts are `run_traces.py`,
`summarize_trace.py`, `analyze2.py` and `xctrace_parse.py` (not part of this repository). Limits: the launched app's application-level tables are
empty (`target-pid SINGLE`), the TOC has no track list, `gpu-counter-value` and `display-compositor-interval` are
empty, and WindowServer cannot be frame-debugged for shader/asset inspection (and must not be per the brief).

## What we could not measure

- **Per-window draw counts and shader inspection**: Metal System Trace gives system-level encoder labels and
  surfaces, not a per-window frame debugger view; all encoders in a frame share one command buffer, so counts are
  system-wide per frame (the pane-count and mixed-style results in finding 3 are the usable differential signal).
  No Apple shader code, disassembly or assets were inspected (out of bounds per the brief).
- **In-process capture**: `CGWindowListCreateImage` is unavailable in the macOS 27 SDK (ScreenCaptureKit only, which
  needs Screen Recording TCC for a child binary); `NSView.cacheDisplay` does not include the system-rendered glass.
  `screencapture -l <windowNumber>` of our own window works and is what all silhouette analysis uses. The app must be
  on screen in full (a partially off-screen window captures wrong).
- **`MTLCaptureManager` / GPU frame debugger** was not usable on the compositor path: the glass is rendered by
  WindowServer, not by our process's Metal queue (our probe's main thread is idle during animation; the trace shows
  zero command buffers from the app).
- **Why the key window's silhouette differs** (finding 5) was not diagnosed; one candidate is shading (inactive glass
  has a dimmer rim/specular, which a low mask threshold picks up as a slightly larger outline) rather than geometry;
  untested.

## Merge design for our shader (implemented in `src/borosilicate/gpu.py`)

`GpuGround.merge` (default `False`) and `GpuGround.mergeDistance` (default `80.0`, logical px, scaled by the device
pixel ratio when used). Playground: checkbox **merge nearby panes** (default off, turned on automatically when the
layout/state has metaball cards) and slider **merge distance** (0-160 px). The default layout includes a **metaball**
cluster (three round liquid cards 8 px apart, add look `metaball` adds another trio) so the demo shows the merge on
launch.

- **Grouping (CPU, `mergeGroups`)**: only consecutive liquid GPU cards with the same whole style (`Glass.key()`:
  style, tint, lens, bevel, edge, …) group; a frost card, a CPU-face card or a differently-styled card breaks the
  run, keeping z-order safe. Two panes are linked when their real shape gap is below `M` (`shapeGap`: Euclidean
  distance between the rounded-rect / squircle SDFs; bounding-box axis gaps are only a cheap reject, since the
  shapes sit inside their rects). That bridges diagonal round panes at their true gap; of the measured
  axis-aligned window only the shape distance is used. The reference also merges differing tints (and our shader
  does not blend them yet, so we group only matching looks). A group larger than 8 is chunked with a `RuntimeWarning`
  (chunks may show a seam; see limits).
- **Kernel (`mergeK`, `mergePairs`)**: for each linked pair with shape gap `g`,
  `k = min(M, M² / (2·(M − g)))`. The shader evaluates `min_{i<j} smin(d_i, d_j, k_ij)` with a per-pair 8×8 kernel
  matrix (`uK[64]`), order-independent, matches the pair fits, and never dips more than `k_max/4` below the nearest
  member, so the bbox margin stays `ceil(k_max/4) + 4`. A bridge exists for `g < M/2`, matching Apple's threshold;
  `k` is capped at `M` for `g ≥ M/2` and falls to 0 at `g = M`. `k = 0` pairs are a plain `min`.
- **Neck motion (`MergeState`, `motion.MergeNeck`)**: both GPU tiers share one pair-keyed state. A bridged pair's
  margin above tangency (`k - 2g`, normalized to 0..1 by `M/2`) is the spring target; the spring value scales that
  margin and the shader uses `k = 2g + (M/2) * neck` while bridged or closing, so a neck grows from nothing as panes
  enter the bridge range and thins over the spring (`motion.MERGE_NECK = (700, 52)`) as they leave it. The pair stays
  in one pass (within the 8-member cap) until the neck reaches 0, then splits; within `mergeDistance` but beyond the
  bridge range the settled width is the nominal capped `k = M`. Reduced motion snaps
  (`motion.set_reduced_motion(True)`). First paint primes existing links at their target; a widget repaints on a
  16 ms timer while any neck is moving. This removes the old outline pop crossing `M`.
- **One pass per group (`_group`, `GLASS_GROUP`)**: the group's union bbox is scissored (grown by
  `ceil(k_max/4) + 4`). One framebuffer copy + one mip chain for the whole group, then one full-screen quad whose
  fragment shader evaluates the pairwise smooth-min over up to eight member rounded-rect SDFs (uniform
  `uRects[8]`, `uRadii[8]`, `uK[64]`, `uCount`). Silhouette, bevel field (`turn` radius per member), gradient,
  corner damping and rim normal read the merged field; the Snell table, lens, tint, rims, vibrancy and edge bleed
  come from the group's first member. The merged normal has a soft floor (`grad / max(|grad|, 0.2)`) and corner
  damping `into` comes from that merged normal, so member boundaries stay continuous. When the smooth-min field is
  shallow inside the union along a flat seam (touching or overlapping panes), a ball of `depth` probe around the
  pixel that is still all inside the shape flattens the bevel there, as if inside a single pane; this removes the
  faint interior member-boundary seam. Singleton groups and `merge == False` take the original per-card path
  unchanged; far-apart cards stay byte-identical with merge on vs off.
- **Panning apart**: with `M = 80`, a pair at gap 38 merges, at 42 does not; the neck narrows continuously to that
  parity limit, then the `k` cap holds a lean until `g` crosses `M`, where the spring now thins it away instead of
  popping. Dragging a card updates the group every frame (pure CPU grouping, one shared `MergeState`).
- **Limits**: 8 members per pass (larger groups chunk in stacking order and warn); frost cards and CPU faces never
  merge; a group uses the first member's lens/tint/Snell and the smallest member's short side for depth (a large
  card's bevel thins when a small card joins); the rim normal uses the merged field gradient rather than the
  single-card corner normal; no baked SDF cache; each group still copies/mips the whole viewport; the per-member
  squircle-normalisation branch runs for the whole group when any member is squircle.

## Frame times: ours vs Apple's (macOS, Apple silicon, 2026-12-18)

**Ours** (`bench_ours.py`, 1180×820 playground window, 180×130 panes in a 5-column grid, gap 20, merge distance
80 px, `--engine gpu`, 60 timed `grabFramebuffer` calls after warm-up, best median of 3 trials; `grabFramebuffer`
forces a synchronised readback so it is an upper bound on frame cost and includes the ~9 ms readback floor seen at
1 pane. `paint` is `paintGL`'s own wall time, i.e. CPU submit time, not GPU time; no GL timer query was used):

| panes | merge off: grab median / paint | merge on: grab median / paint |
|---|---|---|
| 1 | 9.46 ms / 0.54 ms | 9.11 ms / 0.54 ms (singleton path) |
| 2 | 11.30 ms / 0.85 ms | 9.53 ms / 0.74 ms |
| 5 | 16.02 ms / 1.13 ms | 8.43 ms / 0.52 ms |
| 10 | 16.39 ms / 1.53 ms | 13.00 ms / 0.72 ms |

One backdrop capture + mip chain + one pass per group instead of one per card cuts the CPU submit time at 5-10
panes (1.13 → 0.52 ms at 5, 1.53 → 0.72 ms at 10) and the readback-inclusive grab median (16.02 → 8.43 ms at 5,
16.39 → 13.00 ms at 10). The saving comes from fewer full-viewport blits and mip chains, not from the merge
itself; a renderer that crops the backdrop would see a smaller difference (the copy and mip of the whole viewport
is now the main per-group cost in our prototype, and the obvious next optimisation is to blit only the scissored
region into a small FBO before mipping).

**Apple** (`perf_apple.py`, same pane size and grid, `NSGlassEffectContainerView`, slide animation at 60 Hz):
`CADisplayLink` 57.3-60.1 fps for 1, 2, 5 and 10 panes at spacing 0/100/300 and with mixed `regular/clear` styles;
WindowServer CPU 1.21-1.54 s per ~2.3 s window (idle baseline 1.51 s per 2.5 s); machine-wide GPU utilisation 66-
83 % with a 74 % idle baseline. Metal System Trace on the same configs shows 164-177 composites in a 3 s slide
(~57 fps) with single-run blur counts flat across pane counts and the mixed-style ~2.3× cost in finding 3 (no 0-pane
baseline yet); the app process contributes no Metal commands. In short: at these sizes Apple sustains display cadence
with cost under this machine's noise
floor. The two sides are not like-for-like: ours is CPU submit time (0.5-0.8 ms paint) plus a readback-inclusive
grab (8-16 ms, readback-dominated), while Apple's is WindowServer's full composite, so no GPU-vs-GPU comparison is made
yet; that needs GL timer queries (`GL_TIME_ELAPSED`) on our side.