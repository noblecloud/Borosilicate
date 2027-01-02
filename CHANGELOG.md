# Changelog

## Unreleased

- Per-shape tint in merged liquid groups: each merged member now keeps its own `tint`/`tintAmount` instead of the
  group using its first member's tint, blending per member over that member's own outline and fading linearly to
  zero over `MERGE_TINT_FADE` (10 logical px, scaled by dpr) beyond it. `Glass.mergeKey()` drops tint and tint
  amount from the merge style key on both the RHI and OpenGL tiers (lens, blur, bevel, edge, look, adaptive kind
  and the rest still must match; radius and squircle stay per member). Add `vec4 uTints[8]` to the end of the
  `GlassUniforms` std140 block in every RHI shader source (used or not) and pack it in `rhi.pack_group` and the
  OpenGL group draw; the fade distance rides in `uAdaptExtra.w`. `UNIFORM_BLOCK_SIZE` grows 5792 -> 5920 with
  `uTints` at offset 5792; all `.qsb` packs rebuilt. Adaptive-look tint transforms apply per member in both group
  shaders; single-pane paths are unchanged. Added packing/layout assertions, merge-key tests for both tiers, and
  RHI/OpenGL rendering tests with two differently tinted panes melting while keeping their own tints and fading at
  their own edges; docs updated (`docs/merging.md`, `docs/glass-merge.md`, `docs/performance.md`).
- Facing-aware melt in merged liquid groups: the merged-group field (RHI `group.frag` and the OpenGL `GLASS_GROUP`)
  now scales each pair's smooth-union width by how much the two member outlines face each other, using an analytic
  outward normal per member: full width across opposed edges, zero when edges face the same way. Overlapping or
  contained panes keep their own outline instead of swelling by up to `k/4`, while adjacent panes still bridge and
  keep the measured pair-width fit. Rebuilt `group.frag.qsb`; added shader-source and RHI/OpenGL pixel tests and a
  design note for per-shape tint in `docs/merging.md`.
- GPU shadow and rim tuning: the merged-group shader now discards shadow-only pixels before the member-centroid
  and weight loop, so large shadow pads do not pay for eight member fields and exponentials per discarded pixel.
  Edge bleed now gathers a five-tap tangential fan around the rim instead of a single ray, spreading narrow
  background strokes smoothly instead of banding across the bleed. Shader packs rebuilt; add source assertions
  in `tests/test_rhi.py`.
- Button parity pass (backwards compatible; the default capsule look and existing variants are unchanged):
  sizes `mini`/`xl` added to `sm`/`md`/`lg` in `motion.SIZES`/`sizeTokens` (24/28/32/40/52 px, aliases for
  small/regular/large/extra-large); opt-in `shape='automatic'|'capsule'|'rounded'|'rounded-4'|'circle'`
  (`buttonShape`), where `automatic` follows the size rule (rounded through regular, capsule from large, circle
  for a symbol-only button), with `motion.normalizeButtonShape`/`resolveButtonShape` driving the tokens;
  `tintProminence='automatic'|'none'|'secondary'|'primary'` on glass and filled buttons (secondary tinted wash
  + strong tint/red label, primary solid fill, legacy automatic behaviour preserved; `glassProminent` accepted
  as a `filled` alias); `buttonStyle='glass'|'filled'|'borderless'|'plain'|'link'|'accessoryBar'|
  'accessoryBarAction'|'toolbar'` with native labels/icons, face suppression for borderless/plain/link,
  hover/selection pill for accessoryBar; special controls `GlassHelpButton`, `GlassDisclosureButton`,
  `GlassPushDisclosureButton`, `GlassCircularButton`, `GlassSmallSquarePair` and `GlassFlexiblePushButton`;
  and grouping via `GlassButtonCluster` (one shared glass capsule, child faces suppressed with hover/selection
  pills) plus `GlassToolBar.addButtonGroup()` and unglassed `GlassToolBar.addLabel()`. Add
  `tests/test_button_parity.py` and update `docs/controls.md`.
- Material layers remaining (opt-in, default output unchanged): wire the shadow tokens into `Glass` and glass specs
  (`shadow-offset`, `shadow-size`, `shadow-height`, `shadow-alpha`, `ring-shadow-width`, `ring-shadow-blur`,
  `ring-shadow-offset`, `ring-shadow-alpha`, `ring-shadow-mask`) with analytic Gaussian drop/ring shadow on CPU and GPU
  (expanded CPU face, OpenGL/RHI scissor and draw footprint) and ring-shadow tokens in
  `materialTokens()`. Add four-knot depth-dependent blur (`depth-blur`, `depth-blur-knots`, `depth-blur-widths`) on
  CPU and GPU, rim-only 7-tap dispersion (`rim-dispersion`, `rim-dispersion-width`), and an explicit directional
  highlight angle (`highlight-angle`, seeded from `keyFillHighlightAngle` by `materials.glass()`). `rhi.py` packs
  eight new `std140` vec4s (block size 5632 -> 5760) and all `.qsb` shader packs are rebuilt; tests cover fields,
  packing, scissor/footprint expansion, default byte-identical renders and CPU pixel/parameter sweeps. Documented in
  `docs/styles.md` and `docs/controls.md`.
- Adaptive readability on the GPU tiers: glass, merged-group and frost shaders now consume the resolved adapted
  look from two new packed uniform vectors (`uAdapt`, `uAdaptExtra`; block size 5760 -> 5792 with the material layers,
  all shader UBO blocks and `.qsb` packs updated) on both the RHI and OpenGL tiers, matching the CPU `adapt_glass`
  path including clear dim and frost; hosted control faces pass their resolved look/kind and keep the resolved ink
  palette. Add a bounded RHI live backdrop measurement pass (`shaders/measure.frag`, 16 x 16 jittered grid into a
  fixed 64 x 1 RGBA8 stats texture) with asynchronous readback, one request in flight, 0.12 s throttle, 16 ms poll
  and 2 s drop; readings feed the existing state machine with elapsed time while the static backdrop path stays the
  CPU/OpenGL and initial RHI fallback. Merged panes only group when their adaptive look matches. Tests cover packing,
  UBO block parity, decode and state paths, and non-activating RHI parity/live readback; docs updated.
- Adaptive readability (opt-in, off by default): add Qt-free `borosilicate.readability` (numpy only) with backdrop
  statistics on a deterministic 16 x 16 grid (mean luma, contrast, bright share, detail), a tone state machine with
  hysteresis bands, 0.35 s tone hold and 0.5 s cross-fade, quantised adapted looks and 24 px area-weighted pane
  grouping. Wire it into `GlassView`/`GlassSurface(adaptive=True)`, `GlassStyle(adaptive=True)`, `glassAdaptive`
  and control `setAdaptive()` so control ink and glass faces adapt over bright or busy backdrops while default
  rendering stays pixel-identical. Static backdrop statistics are the deterministic fallback; GPU shader consumption
  and live RHI backdrop readback are covered in the entry above. Add `tests/test_readability.py`,
  `tests/test_adaptive_readability.py` and docs.
- Add opt-in, Qt-free `borosilicate.telemetry`: named count/ms counters, `time()` context manager,
  one-off boot marks, recent frame timestamps with redrawn panes, and per-pane redraw counters/timestamps.
  Off by default with a fast disabled path; expose it module-wide or per `GlassView`/`GlassSurface`
  (`telemetry=True`, `Telemetry(...)`, `setTelemetry()`), with counters at CPU face/pane draws, widget
  faces, and the OpenGL/RHI paint, pass, draw, backdrop-copy and merge points. Documented in
  `docs/performance.md` and covered by `tests/test_telemetry.py`.
- Add closed-form spring conformance tests (`tests/test_glass_motion_conformance.py`): independent
  damped-oscillator reference and stored samples at sparse timesteps and 0/60/120/165 Hz, retargeting
  with velocity, settle thresholds, instant/snap behavior and reduced-motion snapping.
- Add deterministic pass-count, uniform-packing and CPU pixel/parameter-sweep tests
  (`tests/render_pass_harness.py`, `tests/test_render_pass_and_pixels.py`): merged-pane draw/pass/copy
  counts against both merge planners, chunking, single-pass shadow ink draw count, RHI std140 packing
  across styles/radii/member counts, alpha/parameter sweeps and stored pixel samples. Real-GPU parity
  cases stay in the existing windowed tests and skip on offscreen.
- Material parity layers (opt-in, default output unchanged): `Glass` and glass specs gain face colour transfer
  (`face-white`, `face-black`, `face-saturation`), face fill (`face-fill`, `face-fill-alpha`), a face luminance cap
  (`face-max-luminance`), blur fill (`blur-fill`, `blur-fill-lighten`, `blur-fill-darken`, `blur-fill-normal`) and a
  directional key/fill rim (`highlight-amount`, `highlight-spread`, `highlight-height`, `highlight-offset`,
  `highlight-bias`). Wired on the CPU renderer (liquid and frost face layers; numpy path when active) and GPU shaders
  (`glass.frag`, `group.frag`, `frost.frag` and the OpenGL 4.1 inline programs), with `rhi.py` packing four new
  `std140` vec4s (block size 5568 -> 5632) and rebuilt `.qsb` packs. `materialTokens()` now also reports
  `faceMaxLuminance` (existing values unchanged) and `materials.glass(name, radius, dark=None)` builds an opt-in
  preset seeded from the tokens. Documented in `docs/styles.md` and `docs/controls.md`.
- Merged-group capture on the RHI tier: each merged group now reads a retained capture of the scene region its
  shader samples instead of copying the whole viewport once per group every frame. Groups that read the same scene
  state at the same scale share one capture; the capture texture and mip chain stay cached (`RhiGround.captureCacheSize`)
  and are invalidated only when the backdrop, the region or a draw below the group that reaches the region changes
  (a group's own panes moving or a draw above it does not). Add Qt-free `borosilicate.capture` with the perceptual
  capture-scale chooser (`chooseCaptureScale`, `gaussianLeak`, `glassCaptureScale`), region/signature planning and the
  capture cache bookkeeping, plus `shaders/capture.frag` and a capture-rect mapping in `group.frag`. Add opt-in
  `capture_scale` on `GlassView`/`GlassSurface` (`'full'` default, `'auto'`, or a fixed scale) and per-frame
  `RhiGround.frameCaptures`/`captureTotals` stats. The CPU tiers are unchanged. Measured on a
  1200 x 800 viewport with four merged groups: 3,840,000 copied texels and four mip generations per frame before,
  one shared 804,864-texel capture on the first frame and none on unchanged frames after; pixel parity 0.0002/255.
  Tests in `tests/test_capture.py` and `tests/test_rhi.py`; docs in `docs/performance.md` and `docs/merging.md`.
- Merged-group capture on the OpenGL tier: `GpuGround` now mirrors the RHI capture path with the shared
  `borosilicate.capture` planning/cache helpers: each merged group reads a retained region capture (a mipmapped
  `QOpenGLFramebufferObject` filled by the inline `CAPTURE` program, shared by groups with the same input state and
  scale, reused across frames and invalidated on backdrop/draw reach/resize changes). Add `captureScale`,
  `captureCacheSize`, `frameCaptures` and `captureTotals` to `GpuGround`, propagate `GlassView`/`GlassSurface`
  `capture_scale` to both GPU tiers, map group ground sampling through the capture rect and shift the inline group
  shader's blur and bleed mip levels by the capture scale. Default `'full'` keeps previous output (CPU parity and
  reuse checks pass); measured on a 1200 x 800 viewport with four merged groups, one shared capture of 711,680
  texels replaces 3,840,000 texels of per-group full-viewport copies and unchanged frames recapture nothing. Add
  OpenGL capture tests (Qt-free planning/cache tests in `tests/test_capture.py` and non-activating GPU tests in
  `tests/test_gpu_parity.py`) and update `docs/performance.md` and `docs/merging.md`.
- Controls: small custom glass widgets under 56 px tall now use a capsule glass face (pill radius, non-squircle),
  matching the capsule their track draws. Fixes the dark crescent and doubled rim at the rounded end of
  `GlassSegmentedControl`, `GlassTabBar` and other small custom controls. Added a regression test.
- Example apps: add `examples/calculator.py` (working keypad and keyboard input), `examples/todo.py` (add, tick,
  filter and clear tasks) and `examples/music.py` (album art, transport, seek/volume sliders, shuffle/repeat and a
  playlist) on `GlassSurface` with `--shot`/`--cpu`; add `tests/test_example_apps.py` and list them in
  `examples/README.md`.
- Faithful glass motion, materials and controls: add Qt-free `borosilicate.motion` with analytic damped springs, press
  physics (6 px mouse / 15 px touch growth, drag stretch and rubber follow, 120 ms keyboard hold, reduced motion,
  disabled guard), switch/slider lift springs, shared segmented/tab-bar selection engine, 21-point menu morph curves,
  dialog swell and sheet snap/flick/rubber physics. Add neutral `regular`, `clear`, `field` and `dark` material tokens
  and presets in `borosilicate.materials`/`model.materialTokens` (size-scaled refraction, bleed, blur, face fill,
  highlight and dark values) and use `field` on inputs. Extend controls: button sizes/variants/loading/icon-only,
  drag-capable switch, slider lens lift, animated segmented control plus `GlassTabBar` and `GlassStepper`, keyboard-only
  focus rings/clearable/trailing inputs, indeterminate `GlassProgressBar`, spoke `GlassSpinner`, grouped `GlassToolBar`
  titles/spacers/keyboard focus, keyboard/collapse `GlassSidebar`, animated `GlassMenu`, `GlassDialog` scrim/dismiss,
  `GlassSheet`, animated `GlassPopover`, and press feedback on swatches/rows/checks. Add deterministic stepping helpers,
  `tests/test_glass_motion.py`, `tests/test_glass_controls_faithful.py`, update `examples/glass_controls.py` and docs.
  Follow-up fidelity fixes: default controls use the regular material, clear material tokens report the measured -60
  refraction amount and size thresholds, destructive buttons honour the constructor flag, the switch off-track and
  slider thumb/track have readable light/dark contrast, and dialog/popover animations scale and fade the whole
  overlay rather than only its glass face.
- Glass controls on the GPU tier: add `GlassSurface` (a `GlassView` subclass, `interactive=False` by default) and
  host `GlassStyle` child faces on any `GlassView` whose GPU tier is active. Each control's face is registered as a
  `GlassPane` mapped to view coordinates and kept in sync on move, resize, show/hide, stacking and destruction;
  hover, press, checked and focus states update the pane style, sliders, progress bars, tabs and list rows own
  multiple panes, and custom controls using `PE_Widget` or `paintWidgetGlass` are hosted the same way. Controls
  stay transparent and keep painting their text, icons, indicators and focus rings over the GPU layer. The CPU
  fallback is unchanged; top-level menus, dialogs and tooltips keep CPU faces grounded on the view's backdrop.
  `QPushButton` and `QToolButton` now get glass faces on the macOS base style too, where the button bevel and
  label hooks differ from Fusion. `examples/glass_controls.py` uses `GlassSurface` and prints the tier. Add
  `tests/test_glass_controls_gpu.py` and update the docs.
- CI: the Windows Direct3D 11 and macOS Metal steps now run each pytest command as its own step, so a failure in
  the first command cannot hide behind the next one, and every GPU command passes `-rs` to print skip reasons.
  Failed parity tests write full-colour CPU, RHI and OpenGL PNGs plus difference maps to
  `BOROSILICATE_TEST_ARTIFACTS`; CI uploads them as an artifact on failure.
- OpenGL tier: `GpuGround` now reports initialization failures (`failed` signal) and `GlassView` logs the reason and
  falls back to the CPU tier instead of reporting `gpu_tier='opengl'` with a blank or clear-colour frame. Tests cover
  both a fake widget failure and a shader initialization failure. Added explicit OpenGL-against-CPU parity tests for
  the same shapes as the auto-tier tests, and `test_rhi_and_opengl_tiers_agree` now asserts RHI/CPU, OpenGL/CPU and
  RHI/OpenGL separately.
- CI findings: the Windows runner's OpenGL context supports only GLSL 1.10/1.20/1.30 (the shader needs 4.10), so the
  OpenGL tier fails there with `GLSL 4.10 is not supported` and now falls back to CPU; the macOS runner has a software
  OpenGL backend where `QOpenGLWidget` is not supported and never paints (the grab returns white). `_glUsable()` now
  rejects the macOS software renderer up front, and the OpenGL parity tests skip with that reason. RHI (Metal and
  Direct3D 11) matches CPU on both runners; the QML GPU tests pass on both.
- Native C kernel: the build temp folder is cleaned with `ignore_errors`, a concurrent install is reused when
  `os.replace` fails because another process already installed the DLL, and stale temp folders older than an hour are
  removed on the next build. Fixes the Windows offscreen `PermissionError: [WinError 32]` when a loaded DLL's temp
  folder was removed at exit.
- Added a `QRhiWidget` GPU tier (`borosilicate.rhi`): the same glass passes on Qt's RHI (Metal on macOS, Direct 3D 11
  on Windows, Vulkan or OpenGL via `BOROSILICATE_RHI_API`), compiled from GLSL to SPIR-V, MSL, HLSL and GLSL shader
  packs in `shaders/`. `GlassView` now tries this tier first and keeps the `QOpenGLWidget` OpenGL 4.1 tier as fallback.
  Pick a tier with `gpu_tier=` or `BOROSILICATE_GPU_TIER` (`auto`, `rhi`, `opengl`, `cpu`). Automatic selection uses
  RHI on macOS (Metal) and when `BOROSILICATE_RHI_API` is set; Windows/Linux stay on the OpenGL fallback until their
  RHI backends pass CI.
- Added shader packs, layout tests, parity tests and docs for the RHI tier.
- `GlassEffect`: a `QGraphicsEffect` (CPU face) for any widget or `QGraphicsItem`. Backdrops: `'self'` (its own
  pixels), `'behind'` (the parent widget or scene captured with the item hidden), a `QImage` or an image path; optional
  `content=True` draws the item's own pixels on top. `attach(target)` / `target=` installs it and keeps it alive.
- QML module `Borosilicate 1.0` (`import borosilicate.qml` in Python registers it):
  - `Glass`, a CPU `QQuickPaintedItem` with `style` (string or JS object spec), `radius`, `squircle`, `backdrop` (URL;
    relative URLs resolve against the QML file), `backdropItem` (a snapshot cropped to the region behind it) and
    `refresh()`.
  - `GlassEffect`, a `ShaderEffect` (GPU) with `backdropItem` and the `Glass` fields as QML properties, using checked-in
    `.qsb` shaders built from `src/borosilicate/qml/shaders/*.frag` by `tools/build_qml_shaders.py`.
- `GlassStyle` paints standard controls too when they carry the `glass` property, and top-level windows capture
  their owner window or `glassBackdrop`. Add the `borosilicate.controls` glass UI kit: wrappers for `QPushButton`,
  `QToolButton`, `QLineEdit`, `GlassSearchField`, `QComboBox`, `QCheckBox`, `QRadioButton`, `QSlider`,
  `QProgressBar`, `QTabWidget`, `QMenu`, `QToolBar`, `QGroupBox` and `QListWidget`, plus `GlassCard`, `GlassPopover`,
  `GlassDialog`, `GlassSidebar`, `GlassListRow`, `GlassSettingsRow`, `GlassSwitch`/`GlassToggle`,
  `GlassSegmentedControl`, `GlassSpinner`/`GlassActivityIndicator`, `GlassBadge`/`GlassPill`,
  `GlassNotification`, `GlassToast`, `GlassMediaControls`, `GlassColorSwatch`, `GlassSparkline`/`GlassChart`,
  `GlassStatTile`, `GlassWeatherTile` and `GlassTooltip`. Add `examples/glass_controls.py`, `docs/controls.md` and
  `tests/test_glass_controls.py`; the existing test suite still passes.
- `GlassStyle`, an experimental `QProxyStyle` painting glass behind widgets whose `glass` dynamic property holds a
  spec; QSS can select on `[glass="..."]`, and `glassRadius` / `glassSquircle` tune one widget.
- New docs page `Effects, QML and styles`, examples `examples/effect.py` and `examples/qml_glass.py`, and tests for
  `GlassEffect`, the QML module (with an optional GPU parity test) and `GlassStyle`.

## 0.1.1

- Absolute links in the README so images and docs work on PyPI.
- Added project URLs and classifiers to the package metadata.

## 0.1.0

Initial release.

- Split out of the LevityDash devtools so it can be installed and used on its own.
- Renamed from QtLiquidGlass.
- `GlassView` and `GlassPane` widgets for PySide6, drawn on the GPU (OpenGL 4.1 core) with a CPU fallback.
- Two styles, `liquid` and `frost`, and the `look: thin` preset.
- Bevel cross-sections: named edges, superellipse exponents, custom PCHIP points, `width` and `height` on every shape,
  chamfer width and angle.
- Merging of nearby liquid panes on the GPU tier.
- CPU kernels: Rust (optional crate), C (compiled on first use) and numpy.
- Playground, curve editor and checker renderer.
- `--engine numpy` launched as `python -m borosilicate.playground` no longer picks the C kernel: the C build no longer
  starts at package import, before the engine env is set.
- `GlassPane.setRect/setStyle/setRadius/setSquircle` and `GlassView.refresh()` repaint after edits.
- `merge=True` on a CPU-tier view warns once; the CPU tier does not merge.
- A `radius` of half the short side (or more) is a circle or capsule on both tiers, whatever `squircle` says.
- `decode` warns on unknown keys and unknown `look` values, accepts `light` and `color`, and deprecates `refraction`.
- Removed the unused `rain` field and the goo text-effect kernels; dropped personal/date notes from comments.
- GPU/CPU parity test for a circle, rounded rect, capsule and merged trio; GPU textures are released in `closeEvent`
  (and the about-to-be-destroyed hook is guarded).
- Licence: GPL-3.0-or-later.
