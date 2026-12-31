# Getting started

## Install

Python 3.10 or newer. Borosilicate needs PySide6 6.8+, numpy and Pillow, which `pip` installs for you.

```sh
pip install borosilicate
```

Install it into a virtual environment rather than the system Python. On macOS with Homebrew Python, and on recent
Debian, Ubuntu and Fedora, a plain `pip install` outside one is refused ("externally-managed-environment"):

```sh
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install borosilicate
```

Optional parts:

- `pip install 'borosilicate[fast]'` adds the prebuilt Rust CPU kernel (`borosilicate-kernel`); see [performance](performance.md).
- The C CPU kernel ships in the package and compiles on first use with a system C compiler (`cc`); without one it is
  skipped quietly and numpy is used.
- `pip install 'borosilicate[native]'` adds PyObjC for the playground's macOS `native` engine. It is not needed for the library.
- scipy is used if present for one blur; a numpy fallback is used without it.

## A first window

By convention the package is imported as `pyrex`, as numpy is imported as `np`.

```python
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication
import borosilicate as pyrex

app = QApplication([])
view = pyrex.GlassView()
view.resize(900, 600)
view.addPane(QRectF(60, 60, 300, 220), {'style': 'liquid', 'look': 'thin'}, radius=40)
view.show()
app.exec()
```

`GlassView` is a normal `QWidget`. Put it in a layout or make it your window. With no backdrop it draws a built-in
grid of lines, which makes the bending at the pane's rim easy to see. Drag a pane with the left mouse button.

## Adding panes

```python
pane = view.addPane(QRectF(x, y, w, h), style, radius=40.0, squircle=True, name='')
```

- The rectangle is in logical widget pixels (the same units as the rest of Qt), relative to the top left of the view.
- `style` is a spec (see [styles](styles.md)): `'liquid'`, `'frost'`, a dict such as `{'style': 'liquid', 'look': 'thin'}`
  or a `Glass` object.
- `radius` is the corner radius in logical pixels. It is clamped to half the pane's short side; at that size (or
  more) the pane is a circle or capsule, whatever `squircle` says.
- `squircle=True` uses continuous-curvature corners. `False` uses plain circular arcs.
- Panes are stacked in the order you add them, later ones on top.

To change a pane in place, use `pane.setRect(rect)`, `pane.setStyle(style)`, `pane.setRadius(radius)` and
`pane.setSquircle(squircle)`, which repaint. If you write `pane.rect` or `pane.style` directly, call `view.refresh()`.
`view.removePane(pane)` removes one and `view.clearPanes()` removes all of them.

## Choosing a backdrop

```python
view = GlassView(backdrop='photo.jpg')       # a path
view.setBackdrop(QImage('photo.jpg'))        # or a QImage, later
```

The picture is stretched to the widget's size in device pixels (the aspect ratio is not kept), and is rebuilt on every
resize. A path that cannot be read raises `ValueError`. If you want the picture cropped rather than stretched, crop it
before you pass it in.

The glass only refracts this one picture. It does not see other widgets, so draw everything you want refracted into
the backdrop image. To use it as a layer over live content, render that content to a `QImage` and call `setBackdrop`
when it changes.

## GPU or CPU

The GPU tier uses Qt's RHI (`QRhiWidget`: Metal, Vulkan, Direct 3D or OpenGL) and falls back to the OpenGL 4.1
`QOpenGLWidget` shader when QRhiWidget is unavailable. If a QRhiWidget was created but fails at startup, the view
falls back to the CPU tier rather than mixing backends in one window. The OpenGL tier does the same when its widget
cannot initialize (for example a driver without GLSL 4.10): `GlassView` logs the GL reason and falls back to the CPU
tier. On macOS a software OpenGL renderer is treated as unavailable because `QOpenGLWidget` is not supported there and
never paints. If no GPU tier can start (no GPU, an old driver, a headless box), it falls back to the CPU tier, which
builds each pane's face with numpy, C or Rust and draws it as an image. `GlassView` picks the tier automatically;
`gpu_tier=` or `BOROSILICATE_GPU_TIER` overrides it. Automatic selection uses RHI on macOS; Windows and Linux use the
OpenGL fallback until their RHI backends pass CI (set `BOROSILICATE_RHI_API` or `gpu_tier='rhi'` to opt in).

```python
view = GlassView(use_gpu=False)      # force the CPU tier
view.gpu_active                      # True when the GPU draws it
view.gpu_tier                        # 'rhi', 'opengl' or 'cpu'
```

Pick a tier explicitly with the `gpu_tier` argument (`'auto'`, `'rhi'`, `'opengl'`, `'cpu'`) or the
`BOROSILICATE_GPU_TIER` environment variable. `BOROSILICATE_RHI_API` chooses an RHI backend (`metal`, `vulkan`,
`opengl`, `d3d11`, `d3d12`).

Differences you will notice:

| | GPU | CPU |
|---|---|---|
| Dragging | per-pixel, no rebuild | a face is rebuilt for each new position |
| Panes refract panes below them | yes | no, only the backdrop |
| Merging | yes | no |
| `blur-rim`, `blur-falloff`, `fill`, `vibrancy`, `edge-bleed` | yes | ignored |

On macOS the OpenGL fallback widget needs a 4.1 core context; ask for one before the `QApplication` exists, or you
may get a legacy context. If your own app creates other `QOpenGLWidget`s, call this first:

```python
import borosilicate.gpu
pyrex.gpu.useCoreProfile()
app = QApplication([])
```

If you force the RHI tier on OpenGL (`gpu_tier='opengl'` is the OpenGL widget tier; `BOROSILICATE_RHI_API=opengl`
chooses OpenGL for the RHI backend), the RHI OpenGL backend also needs an OpenGL 3.3+ core context; on macOS the same
`useCoreProfile()` call provides it. The default Metal RHI backend does not need it.

## HiDPI

Pane rectangles and radii are in logical pixels. `GlassView` reads `devicePixelRatioF()` and builds the backdrop and the
faces at that many device pixels per logical pixel, so a bevel looks the same on a 1x and a 2x screen. The look is
defined in shares of the pane's short side (`depth`, `blur` and so on), so it also stays the same when a pane is
resized.

On a 2x screen a CPU face has four times the pixels, so it costs about four times as much to rebuild.

## Next

- [Styles](styles.md) for every setting.
- [Edges](edges.md) for the bevel shape.
- [Widgets](widgets.md) for the API.
- [Examples](../examples/README.md).
