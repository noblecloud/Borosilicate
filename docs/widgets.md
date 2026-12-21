# Widgets: GlassView and GlassPane

```python
import borosilicate as pyrex   # pyrex.GlassView, pyrex.GlassPane
```

## GlassView

`GlassView(QWidget)` draws a backdrop and glass panes over it. It is self-contained: it owns the backdrop, the panes and
the renderer.

```python
GlassView(backdrop=None, parent=None, *, use_gpu=True, merge=False, merge_distance=80.0, interactive=True,
          gpu_tier=None)
```

| argument | meaning |
|---|---|
| `backdrop` | A `QImage`, a path (`str` or `Path`) or `None`. `None` uses the built-in grid. A null image or an unreadable path raises `ValueError`; another type raises `TypeError`. |
| `parent` | The parent widget. |
| `use_gpu` | Try a GPU tier. The QRhiWidget tier (`'rhi'`) is preferred on macOS, then the OpenGL 4.1 core tier (`'opengl'`); on Windows/Linux `auto` uses the OpenGL fallback until RHI is verified there. If neither can start, the CPU tier is used. `False` forces CPU. |
| `merge` | Merge nearby liquid panes (GPU tiers only). See [merging](merging.md). |
| `merge_distance` | The merge distance in logical pixels. |
| `interactive` | Allow dragging panes with the left mouse button. |
| `gpu_tier` | `'auto'` (default), `'rhi'` (QRhiWidget only), `'opengl'` (QOpenGLWidget only) or `'cpu'`. `None` reads `BOROSILICATE_GPU_TIER`. `BOROSILICATE_RHI_API` selects `metal`, `vulkan`, `opengl`, `d3d11`, `d3d12` or `null` for the RHI backend; an explicit value also opts `auto` into RHI. `'auto'` uses RHI on macOS; `gpu_tier='rhi'` forces it on any platform. |

The keyword arguments are keyword-only. Note the constructor spells it `merge_distance`, while the Qt property is
`mergeDistance`.

`GlassView` has a minimum size of 64 x 64 and an expanding size policy.

### Methods

| method | what it does |
|---|---|
| `addPane(rect, style='liquid', radius=40.0, squircle=True, name='')` | Adds a pane on top of the others and returns the `GlassPane`. `rect` is a `QRectF` in logical pixels. If `radius` is at least half the pane's short side the corners are a circle or capsule, whatever `squircle` says. |
| `removePane(pane)` | Removes a pane. Raises `ValueError` if it is not in the view. |
| `clearPanes()` | Removes all panes. |
| `refresh()` | Repaints after you changed a pane's attributes directly (`pane.rect = ...`, `pane.style = ...`). The setters on `GlassPane` call it already. |
| `setBackdrop(source)` | Sets the backdrop from a `QImage` or a path. |
| `setLight(light, *, smooth=False)` | Sets one light for every pane and hosted control face; see [moving light](#moving-light). Returns the view. |
| `light()` | The value passed to `setLight`. |
| `panes` (property) | A copy of the list of panes, bottom first. |
| `gpu_active` (property) | `True` when a GPU tier is drawing. |
| `gpu_tier` (property) | The tier in use: `'rhi'`, `'opengl'` or `'cpu'`. |
| `setOverlay(paint)` | Draws your own content on top of the panes: `paint(painter)` gets an antialiased `QPainter` in logical coordinates after the backdrop and every pane, on every tier. The overlay ignores the mouse. `None` removes it; call `update()` after your state changes. |
| `grabImage(scale=1.0)` | Renders backdrop, panes and overlay to a `QImage` at `scale` times the widget size. Works offscreen, for screenshots. |
| `gpuHostAvailable()` | `True` when the view can draw child widgets' glass faces on its GPU layer. |
| `syncGlassFace(widget, slot, rect, glass, radius=40.0, squircle=True, name='')` | Registers or updates a hosted face for a child widget (`rect` in the widget's coordinates); returns `False` when no GPU tier is active. `GlassStyle` calls this for you. |
| `removeGlassFace(widget, slot)` / `removeGlassFaces(widget)` | Removes one hosted face, or all of a widget's; the widget falls back to its CPU face. |

### Moving light

`setLight(light, *, smooth=False)` moves the rim light and face shading across every pane and hosted control in the
view. It never writes the light into `pane.style`; `pane.litStyle()` resolves the current light for a pane without
changing the style it was given, so `GlassSurface` can keep syncing hosted faces normally.

| `light` | meaning |
|---|---|
| `None` | Each pane keeps its own `Glass.light` (the default). |
| `(x, y)` | One direction toward the light for every pane. |
| a number | Degrees counter-clockwise from 3 o'clock with y up; `135` is upper left. |
| `QPointF` (or `QPoint`) | A lamp in view coordinates. Each pane, and each merged group, takes the direction from its centre to the lamp. |

`smooth=True` runs the light through `motion.Spring` so a fast move does not snap the highlight. With reduced motion
requested, or with `smooth=False`, the light jumps straight to the target. `advanceLight(milliseconds)` advances the
spring deterministically for tests.

The geometry cache is light-free: each pane shape builds its rim normals and rim mask once, stored as float16, and a
new light is a dot product over the cached map instead of a geometry rebuild. The default face is within 1/255 of the
previous float32 geometry (measured maximum difference 0.000532 on a 600 x 400 pane), not byte-identical because of the
float16 rounding. `GlassStyle` and `_ink.specularRim` use the view's light for CPU-drawn controls, and GPU faces
resolve the same light when their uniforms are packed; merged groups read one light for the whole group.

```python
view.setLight(QPointF(400, 80), smooth=True)   # a lamp in view coordinates
view.setLight(135)                         # upper-left direction
view.setLight(None)                        # back to each pane's own Glass.light
```

`examples/moving_light.py` shows panes over a busy backdrop with a Fixed/Scroll picker: in Scroll mode the lamp is
bound to the scroll area's bars.

### Qt properties

These are declared with `Property`, so Qt and QSS can set them.

| property | type | default |
|---|---|---|
| `merge` | `bool` | `False` |
| `mergeDistance` | `float` | `80.0` |
| `interactive` | `bool` | `True` |

`merge` is GPU-only (no GPU tier means no merging); setting it on a CPU-tier view warns once with `RuntimeWarning`
and the panes are drawn separately.

```python
view.merge = True
view.setProperty('mergeDistance', 100.0)
```

In a stylesheet, using `qproperty-`:

```css
GlassView {
	qproperty-merge: true;
	qproperty-mergeDistance: 100;
	qproperty-interactive: false;
}
```

A stylesheet that applies to the class sets these when the style is polished, so the widget must be created after the
sheet is set on the application or an ancestor.

### Signals

`paneMoved(object)` is emitted while the user drags a pane, with the `GlassPane` as its argument. It fires on every
mouse move, not once at the end.

```python
view.paneMoved.connect(lambda pane: print(pane.name, pane.rect))
```

### Coordinates and interaction

- Pane rectangles, radii and the merge distance are in logical (device-independent) pixels, with the origin at the top
  left of the view.
- The backdrop is stretched to the view's size times its device pixel ratio.
- Panes are stacked in the order they were added. A click picks the topmost pane under the cursor.
- With `interactive` on, press and drag with the left button moves a pane. The pane keeps its offset from the cursor.
  Panes can be dragged outside the view. Nothing clips or snaps them.
- A press on empty space and every other button go to the normal `QWidget` handlers.
- When a GPU tier is active, a transparent child widget fills the view and draws everything: a `QRhiWidget` on the
  `'rhi'` tier or a `QOpenGLWidget` on the `'opengl'` tier. It is transparent to the mouse, so the view receives the
  events.
- A GPU view also hosts `GlassStyle` child controls: their glass faces are registered as panes on the GPU layer,
  mapped to the widget and synced on move, resize, show/hide, stacking and destruction. `GlassSurface` is a
  `GlassView` subclass with `interactive=False` by default for this; see [Glass controls](controls.md).

### Using the CPU model on your own painter

You do not have to use `GlassView`. The model is Qt-free, so you can build a pane's face as an array and paint it
yourself:

```python
import borosilicate as pyrex

glass = pyrex.decode({'style': 'liquid', 'look': 'thin'})
ground = pyrex.widgets.imageToArray(backdrop_qimage)            # H x W x 3 float32, 0..1
face = pyrex.render(ground, x, y, w, h, radius, glass, squircle=True)   # H x W x 4 float32, straight RGBA
painter.drawImage(x, y, pyrex.widgets.arrayToImage(face))
```

`render(ground, x, y, w, h, radius, glass, squircle=False)` takes pixel units. The face is `h` by `w` and sits at
`(x, y)` on `ground`. The rim is mirrored where the pane is near the edge of the ground. The result is straight (not
premultiplied) RGBA, with the pane's rounded shape in the alpha channel. The ground should be the size of what you
draw into, in device pixels, and `radius` is in the same pixels.

`render` is a CPU call and a large pane can take tens of milliseconds, so cache the face and rebuild it only when the
size, position, style or the ground changes (`Glass.key()` is a hashable summary of the style). It uses the Rust, C or
numpy kernel, see [performance](performance.md). The GPU-only keys have no effect here.

### GPU context

The default GPU tier on macOS uses a `QRhiWidget` (`borosilicate.rhi`). `QRhiWidget` chooses Metal on macOS, Direct 3D
11 on Windows and OpenGL elsewhere; set `BOROSILICATE_RHI_API` to `metal`, `vulkan`, `opengl`, `d3d11`, `d3d12` or
`null` to choose the RHI backend, or `gpu_tier='rhi'` / `BOROSILICATE_GPU_TIER=rhi` to force RHI on Windows or Linux
(where `auto` keeps the OpenGL fallback until CI verifies those backends). Its shaders are precompiled shader packs in
`borosilicate/shaders/` (SPIR-V, MSL, HLSL and GLSL), rebuilt from the GLSL sources with
`python tools/build_rhi_shaders.py` when `qsb` is installed.

If the RHI tier cannot be chosen up front, `GlassView` falls back to the `QOpenGLWidget` tier (`borosilicate.gpu`).
If a QRhiWidget is created but fails at startup, the view falls back to the CPU tier instead of putting a
`QOpenGLWidget` in the same window, because macOS does not mix the Metal layer and a late OpenGL context. The
OpenGL widget does the same when it cannot initialize: `GlassView` logs the GL error and falls back to the CPU tier.
A macOS software OpenGL renderer is rejected up front because `QOpenGLWidget` is not supported there and never paints.
`borosilicate.gpu.useCoreProfile()` sets the default surface format to OpenGL 4.1 core. Call it before creating the
`QApplication` if your app has other `QOpenGLWidget`s, or to force the RHI OpenGL backend on macOS, where a 4.1 core
context must be asked for up front. The GPU widget asks for 4.1 core on its own format too. The offscreen Qt platform
does not support `QRhiWidget`, so use `gpu_tier='cpu'` or expect the automatic fallback there.

## GlassPane

`GlassPane(rect, style='liquid', radius=40.0, squircle=True, name='')` is one pane. `GlassView.addPane` creates it for
you, and you rarely need to build one yourself.

| attribute | meaning |
|---|---|
| `rect` | `QRectF`, logical pixels. Moved in place when the pane is dragged. |
| `style` | The decoded `Glass`. `style` may be a spec or a `Glass`; a spec that decodes to `None` (`'off'`, `None`...) raises `ValueError`. |
| `radius` | Corner radius in logical pixels, a float. Clamped to half the short side; at half the short side (or more) the pane is a circle or capsule, whatever `squircle` says. |
| `squircle` | `True` for continuous-curvature corners, `False` for circular arcs. Ignored when `radius` is half the short side or more. |
| `name` | A string you can use to tell panes apart. |
| `visible` | Default `True`; set `False` to skip drawing the pane while keeping its place in the stack. |

`pane.geometry()` returns a copy of `rect`.

To change a pane in place use `pane.setRect(rect)`, `pane.setStyle(style)`, `pane.setRadius(radius)`,
`pane.setSquircle(squircle)` (each returns the pane and repaints); direct writes to `pane.rect` and the others need
`view.refresh()`.

For glass on ordinary widgets and scene items, QML and style sheets, see [Effects, QML and styles](effects.md):
`GlassEffect`, the QML module and `GlassStyle`.

## Other module names

- `STYLES` is `('frost', 'liquid')`; `MATERIAL_NAMES` is `('regular', 'clear', 'field', 'dark')`.
- `SNELL_INDEX` is the refractive index the liquid lens uses (1.5).
- `roundedRectDistance(w, h, radius, squircle=False)` returns the signed distance field of a pane shape as a numpy
  array (cached per shape; read-only), the same outline the faces, rims and hairlines follow.
- `materialTokens(name='regular', radius=32.0, dark=None)` returns the size-scaled material values (see
  [Glass controls](controls.md)).
- `example_playground(argv=None)` runs the interactive playground, like `borosilicate-playground`.
