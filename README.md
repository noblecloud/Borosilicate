# Borosilicate

![Glass panes over a photo](site/assets/hero.png)

Borosilicate draws refractive glass panes over a backdrop in Qt (PySide6). Each pane has a rounded bevel that bends
the picture behind it by Snell's law, with per-channel dispersion, a lit rim, tint and blur. A GPU shader (OpenGL 4.1
core) draws it in real time, and CPU kernels (Rust, C or numpy) draw the same look when there is no GPU context.
Nearby panes can merge into one blob. The package has a `GlassView` widget, a Qt-free glass model, a playground and a
checker renderer.

> The name is a placeholder and may change. `import borosilicate` will change with it.

## Features

- Two styles: `liquid` (clear glass with a lens-like bevel) and `frost` (blurred, tinted, with a rim and a sheen).
- A `look: thin` preset for a thin, clear bevel.
- Bevel cross-sections you can choose: named shapes (`squircle`, `soft`, `circle`, `chamfer`, `ogee`, `lip`), a
  superellipse exponent, or your own points joined by a monotone cubic. Any shape can be squeezed and scaled with
  `width` and `height`.
- Snell refraction computed from the bevel shape and a glass index of 1.5, with red, green and blue bent apart.
- Pane merging: nearby liquid panes of the same style join into one smooth shape (GPU tier).
- Panes refract the panes beneath them (GPU tier).
- Panes drag with the mouse, or you can turn that off.
- A Qt-free model (`Glass`, `decode`, `render`) that gives you a CPU face as a numpy array, to paint yourself.
- Four rendering tiers with automatic fallback, and a playground to tune every setting live.

## Install

There is no PyPI release yet. Install from a git checkout (or `pip install git+<repository URL>`):

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
```

Optional extras:

```sh
.venv/bin/pip install -e '.[native]'   # macOS only: the playground's native engine (PyObjC)
.venv/bin/pip install -e '.[test]'     # pytest
```

The optional Rust kernel speeds up the CPU tier:

```sh
pip install maturin
cd rust/borosilicate_kernel && maturin develop --release
```

See [docs/performance.md](docs/performance.md).

## Quick start

```python
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication
from borosilicate import GlassView

app = QApplication([])
view = GlassView(merge=True)          # optional: backdrop='photo.png'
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

The project website (features, examples, the docs as HTML) lives in [`site/`](site/) and is deployed to GitHub Pages by
[`.github/workflows/pages.yml`](.github/workflows/pages.yml). `python tools/build_site.py` (needs `pip install -e '.[docs]'`)
regenerates `site/docs/` and `site/index.html` from `docs/*.md` and `tools/index.src.html`.

## Documentation

- [Getting started](docs/getting-started.md)
- [Glass styles and every setting](docs/styles.md)
- [Edges: the bevel cross-section](docs/edges.md)
- [Widgets: `GlassView` and `GlassPane`](docs/widgets.md)
- [Merging panes](docs/merging.md), and the research behind it in [docs/glass-merge.md](docs/glass-merge.md)
- [Performance and rendering tiers](docs/performance.md)
- [Tools: playground, curve editor, checker](docs/tools.md)
- [Examples](examples/README.md)

## Rendering tiers

`GlassView` picks the best tier it can:

1. **GPU**: an OpenGL 4.1 core fragment shader (`borosilicate.gpu`). Used when a core context can be created.
2. **CPU, Rust**: the optional `borosilicate_kernel` extension.
3. **CPU, C**: `native/kernels.c`, compiled on first use with the system C compiler.
4. **CPU, numpy**: always available.

Tiers 2 to 4 compute the same face; the test suite checks the Rust kernel against numpy to within 1/255. Two environment variables change the CPU
choice: `BOROSILICATE_NATIVE=0` turns off both Rust and C, and `BOROSILICATE_RUST=0` turns off only Rust. To force the
CPU tier in a widget, pass `use_gpu=False`.

## Status and limits

- The GPU tier uses `QOpenGLWidget` with GLSL 4.1 core. On macOS Qt runs this on Metal underneath and it works on
  Apple silicon. A Qt RHI port (`QRhiWidget` for Metal, Vulkan and D3D) is planned so it is not tied to OpenGL.
- There is no `QGraphicsEffect`, QML module or `QProxyStyle` yet. `GlassView` and `GlassPane` are the supported widgets.
- The CPU tier ignores the GPU-only settings (`blur-rim`, `blur-falloff`, `fill`, `vibrancy`, `edge-bleed`).
- Merging works on the GPU tier only, for liquid panes of one style, up to 8 per pass (the CPU tier warns once when
  `merge=True`).
- A corner radius of at least half the pane's short side is always a circle or capsule, whatever `squircle` says.
- Panes refract one backdrop image (the one you give `GlassView`), not other widgets or the desktop behind the window.

## Licence

GPL-3.0-or-later, see [LICENSE](LICENSE). Copyright (C) 2026 noblecloud <git@nble.cloud>. Contributions: [CONTRIBUTING.md](CONTRIBUTING.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## Acknowledgments

Technique after Glisse and liquid-dom; see [docs/acknowledgments.md](docs/acknowledgments.md) for the full list of
people, projects and tools this builds on.

Borosilicate is an independent project and is not affiliated with, endorsed by or sponsored by Apple Inc. or Corning
Inc.; all trademarks belong to their owners.
