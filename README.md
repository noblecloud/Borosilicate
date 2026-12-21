# Borosilicate

*Oven-safe glass for PySide6.*

![Glass panes over a photo](https://borosilicate.xyz/assets/hero.png)

Borosilicate is a glass widget for Qt (PySide6). A pane's rounded bevel bends the picture behind it by Snell's law,
with per-channel dispersion, a lit rim, tint and blur. A GPU shader draws it in real time; when there is no GPU
context, Rust, C or numpy kernels build the same look on the CPU. Nearby panes can merge into one blob. The package
contains the `GlassView` widget, a Qt-free glass model, a playground and a checker renderer.

## Features

- Two styles: `liquid` (clear glass with a lens-like bevel) and `frost` (blurred, tinted, with a rim and a sheen).
- A `look: thin` preset for a thin, clear bevel.
- Bevel cross-sections: named shapes (`squircle`, `soft`, `circle`, `chamfer`, `ogee`, `lip`), a superellipse
  exponent, or your own points joined by a monotone cubic. Squeeze or scale any shape with `width` and `height`.
- Snell refraction from the bevel shape and a glass index of 1.5, with red, green and blue bent apart.
- Pane merging: nearby liquid panes of the same style join into one smooth shape (GPU tier).
- Panes refract the panes beneath them (GPU tier).
- Mouse dragging for panes, which you can turn off.
- A Qt-free model (`Glass`, `decode`, `render`) that returns a pane face as a numpy array for your own painter.
- `GlassEffect`, a `QGraphicsEffect` that turns any widget or `QGraphicsItem` into a glass pane (CPU face), over its
  own pixels, a picture, the parent/scene behind it, or both with its content on top.
- A QML module (`import Borosilicate 1.0`): the CPU `Glass` item (`QQuickPaintedItem`) and the GPU `GlassEffect`
  (`ShaderEffect` with checked-in `.qsb` shaders).
- `GlassStyle`, a `QProxyStyle` that paints glass behind widgets marked with a `glass` dynamic property, and behind
  the panels and indicators of standard Qt controls; selectable from style sheets. The `borosilicate.controls` kit
  adds ready-made wrappers for buttons, fields, pickers, tabs, sidebar, lists, settings rows, cards, tiles,
  sparkline, swatches, notifications, menus, dialogs and tooltips. `GlassSurface` (a `GlassView` subclass) hosts
  those controls as transparent widgets over glass faces drawn on the GPU tier (Metal via Qt RHI on macOS, OpenGL
  fallback), with the CPU faces kept as fallback.
- Four rendering tiers with automatic fallback, plus a playground for tuning every setting live.
- `GlassWindow`, a top-level window whose backdrop is the desktop blurred by the OS compositor (Windows 11 DWM,
  Wayland `ext-background-effect-v1`, KDE X11) with Borosilicate's tint, rim and sheen over it, and a painted opaque
  fallback everywhere else; controls inside use flat frosted faces over a compositor ground.

## Install

```sh
pip install borosilicate
```

The [getting started guide](docs/getting-started.md) covers virtual environments and platform notes.

Optional extras:

```sh
pip install 'borosilicate[native]'   # macOS only: the playground's native engine (PyObjC)
pip install 'borosilicate[test]'     # pytest
```

The optional Rust kernel speeds up the CPU tier:

```sh
pip install maturin
cd rust/borosilicate_kernel && maturin develop --release
```

See [docs/performance.md](https://borosilicate.xyz/docs/performance.html).

## Quick start

By convention the package is imported as `pyrex`.

```python
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication
import borosilicate as pyrex

app = QApplication([])
view = pyrex.GlassView(merge=True)          # optional: backdrop='photo.png'
view.resize(900, 600)
style = {'style': 'liquid', 'look': 'thin'}
view.addPane(QRectF(40, 40, 260, 200), style, radius=40)
view.addPane(QRectF(318, 40, 200, 200), style, radius=40)   # 18 px away: merges with the first
view.show()
app.exec()
```

With no backdrop, `GlassView` draws a built-in grid so you can see the refraction. Pass a path or a `QImage` to use a
picture.

## Website

The project website (features, examples, the docs as HTML) lives in [`site/`](https://github.com/noblecloud/Borosilicate/tree/main/site)
and is deployed to GitHub Pages by
[`.github/workflows/pages.yml`](https://github.com/noblecloud/Borosilicate/blob/main/.github/workflows/pages.yml).
`python tools/build_site.py` (needs `pip install -e '.[docs]'`)
regenerates `site/docs/` and `site/index.html` from `docs/*.md` and `tools/index.src.html`.

## Documentation

- [Getting started](https://borosilicate.xyz/docs/getting-started.html)
- [Glass styles and every setting](https://borosilicate.xyz/docs/styles.html)
- [Edges: the bevel cross-section](https://borosilicate.xyz/docs/edges.html)
- [Widgets: `GlassView` and `GlassPane`](https://borosilicate.xyz/docs/widgets.html)
- [Glass windows: `GlassWindow` and compositor backdrops](https://borosilicate.xyz/docs/window.html)
- [Glass controls: the UI kit](https://borosilicate.xyz/docs/controls.html)
- [Effects, QML and styles: `GlassEffect`, the QML module and `GlassStyle`](https://borosilicate.xyz/docs/effects.html)
- [Merging panes](https://borosilicate.xyz/docs/merging.html), and the research behind it in
  [docs/glass-merge.md](https://borosilicate.xyz/docs/glass-merge.html)
- [Performance and rendering tiers](https://borosilicate.xyz/docs/performance.html)
- [Tools: playground, curve editor, checker](https://borosilicate.xyz/docs/tools.html)
- [Examples](https://github.com/noblecloud/Borosilicate/tree/main/examples)

## Rendering tiers

`GlassView` picks the best tier it can:

1. **GPU**: a fragment shader on Qt's RHI (`borosilicate.rhi`, a `QRhiWidget`: Metal on macOS, Direct 3D 11 on
   Windows, OpenGL 3.3+/4.1 core elsewhere, Vulkan with `BOROSILICATE_RHI_API=vulkan`), with the OpenGL 4.1 core
   `QOpenGLWidget` shader (`borosilicate.gpu`) as fallback. Automatic selection uses RHI on macOS; Windows and Linux
   use the OpenGL fallback until their RHI backends are verified (set `BOROSILICATE_RHI_API` or `gpu_tier='rhi'` to
   opt in).
2. **CPU, Rust**: the optional `borosilicate_kernel` extension.
3. **CPU, C**: `native/kernels.c`, compiled on first use with the system C compiler.
4. **CPU, numpy**: always available.

Tiers 2 to 4 compute the same face; the test suite checks the Rust kernel against numpy to within 1/255. Two environment variables change the CPU
choice: `BOROSILICATE_NATIVE=0` turns off both Rust and C, and `BOROSILICATE_RUST=0` turns off only Rust. To force the
CPU tier in a widget, pass `use_gpu=False` or `gpu_tier='cpu'`. Pick a GPU tier with `gpu_tier='rhi'` / `'opengl'` or
`BOROSILICATE_GPU_TIER` (`auto`, `rhi`, `opengl`, `cpu`); `BOROSILICATE_RHI_API` selects an RHI backend (`metal`,
`vulkan`, `opengl`, `d3d11`, `d3d12`).

## Status and limits

- The GPU tier prefers `QRhiWidget` (Metal, Vulkan, Direct 3D or OpenGL via Qt's RHI) and falls back to
  `QOpenGLWidget` with GLSL 4.1 core when QRhiWidget is unavailable up front. Automatic selection uses RHI on macOS or
  when `BOROSILICATE_RHI_API` is set; Windows and Linux use the OpenGL fallback until their RHI backends pass CI.
  Force RHI with `gpu_tier='rhi'` or `BOROSILICATE_GPU_TIER=rhi`. If a QRhiWidget was created but fails
  to start, the view falls back to CPU rather than mixing two graphics backends in one window; reopen it with
  `gpu_tier='opengl'` for the OpenGL tier. The RHI OpenGL backend needs an OpenGL 3.3+ core context; on macOS call
  `borosilicate.gpu.useCoreProfile()` before creating the `QApplication` if you force `BOROSILICATE_RHI_API=opengl`.
  The offscreen Qt platform has no QRhiWidget support, so offscreen tests run on the CPU tier.
- The only `QProxyStyle` is the experimental `GlassStyle`; there is no C++ QML plugin or `QStylePlugin` (the QML
  module is registered from Python when `borosilicate.qml` is imported).
- `GlassEffect` uses the CPU tier and `backdrop='behind'` re-renders the parent or scene on every repaint. Its QML
  counterpart `GlassEffect` is a `ShaderEffect` (GPU only; Qt Quick's software backend does not render it) and bakes
  the squircle bevel.
- `GlassStyle` rebuilds a CPU face on each repaint from the nearest painted ancestor, including its own control
  hooks and glass ancestors. In a GPU `GlassSurface` or `GlassView` it registers each control's face as a pane on
  the GPU layer instead and keeps the control transparent over it; CPU faces are the fallback. Top-level menus,
  dialogs and tooltips are separate windows and keep CPU faces, grounded on the owner window or the view's backdrop
  under them (`glassBackdrop` otherwise). Install the style on the application when style sheets are used;
  per-widget style under a parent style sheet follows Qt's proxy style limits. Not wrapped yet: spin boxes, scroll
  bars and table or tree headers.
- The CPU tier ignores the GPU-only settings (`blur-rim`, `blur-falloff`, `fill`, `vibrancy`, `edge-bleed`).
- Merging works on the GPU tier only, for liquid panes of one style, up to 8 per pass (the CPU tier warns once when
  `merge=True`).
- A corner radius of at least half the pane's short side is always a circle or capsule, whatever `squircle` says.
- `GlassWindow` draws its level 1 compositor backdrop through public OS APIs: Windows 11 DWM system backdrop,
  Wayland `ext-background-effect-v1` (via the native shim built on first use) and KDE Plasma X11's blur property.
  Other platforms and window managers use its opaque painted backdrop and log one warning. Over a compositor
  backdrop controls use flat frosted CPU faces without refraction, and a nested `GlassSurface` keeps its own
  backdrop. Level 2 desktop capture is not implemented. Unit tests mock the platform calls; real compositor
  behaviour still needs verification on Windows 11, a Wayland compositor and KDE X11.
- Panes refract one backdrop image (the one you give `GlassView`), not other widgets or the desktop behind the window.

## Licence

GPL-3.0-or-later, see [LICENSE](https://github.com/noblecloud/Borosilicate/blob/main/LICENSE). Copyright (C) 2026
noblecloud <git@nble.cloud>. Contributions:
[CONTRIBUTING.md](https://github.com/noblecloud/Borosilicate/blob/main/CONTRIBUTING.md). Changes:
[CHANGELOG.md](https://github.com/noblecloud/Borosilicate/blob/main/CHANGELOG.md).

## Acknowledgments

Technique after Glisse and liquid-dom; see
[docs/acknowledgments.md](https://borosilicate.xyz/docs/acknowledgments.html) for the full list of
people, projects and tools this builds on.

Borosilicate is an independent project and is not affiliated with, endorsed by or sponsored by Apple Inc. or Corning
Inc.; all trademarks belong to their owners.
