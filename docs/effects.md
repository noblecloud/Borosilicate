# Effects, QML and styles

Three optional ways to put glass on things that are not a `GlassView`: `GlassEffect` (a `QGraphicsEffect` for any
widget or graphics item), the QML module (`borosilicate.qml`), and `GlassStyle` (an experimental `QProxyStyle`). They all
take the same glass specs as `GlassView` and use the CPU model, so the Qt-free core is unchanged; `GlassStyle`
additionally hosts faces on the GPU layer when its widget sits inside a GPU `GlassView` or `GlassSurface`.

## GlassEffect (any widget or graphics item)

`GlassEffect` is a `QGraphicsEffect` that renders a widget or a `QGraphicsItem` as a glass pane on the CPU tier.

```python
from PySide6.QtWidgets import QWidget
from borosilicate import GlassEffect

card = MyCard(parent)               # any QWidget, or a QGraphicsItem in a scene
effect = GlassEffect('liquid', radius=24, backdrop='behind', content=True)
effect.attach(card)                 # same as GlassEffect(..., target=card)
```

```python
GlassEffect(style='liquid', radius=20.0, squircle=True, backdrop='self', content=False, target=None)
```

| argument | meaning |
|---|---|
| `style` | A glass spec: a string, a mapping or a `Glass`, as `decode` takes. `None` / `off` raises `ValueError`. |
| `radius` | Corner radius in logical pixels. At or above half the short side the pane is a circle or capsule. |
| `squircle` | Continuous-curvature corners; ignored for a circle or capsule. |
| `backdrop` | `'self'`, `'behind'`, a `QImage`, or a path to an image (see below). |
| `content` | Draw the item's own pixels over the glass when the ground is not the item itself. |
| `target` | A `QWidget` or `QGraphicsItem` to install the effect on now (same as `attach`). |

### Backdrops

| value | the ground |
|---|---|
| `'self'` (default) | The item's own pixels: the item becomes a glass rendition of itself (blurred, bent, tinted). |
| `'behind'` | What is behind the item: for a widget with a parent, the parent's rendering (including its other children); for a scene item, the scene. The item is hidden while the ground is captured, so its own pixels are not part of it. Set `content=True` to draw them on top. |
| `QImage` or path | That picture, stretched to the item's size. `content=True` draws the item's own pixels on top. |

`content=True` is meant for content widgets that paint on a transparent background (text, icons, controls): the glass
is drawn first, then the widget's own pixels.

### Properties and methods

`style`, `radius`, `squircle`, `backdrop` and `content` are Python properties; setting one repaints. `style` returns
the decoded `Glass` and its setter accepts a spec. `refresh()` drops the cached face and repaints.

`attach(target)` installs the effect (`target.setGraphicsEffect(self)`), remembers the target for `backdrop='behind'`,
and keeps the effect alive on it. Plain `widget.setGraphicsEffect(GlassEffect(...))` drops the Python object straight
away (PySide does not transfer ownership there), so either keep the effect in a variable or install it with `attach` /
`target=`.

### Cost and limits

- For `'self'` and a fixed image, the face is cached while the source pixmap or image key, style, size and radius stay
  the same.
- `'behind'` re-renders the parent or scene and rebuilds the face on every repaint of the item. It is for static
  backdrops and cards that rarely move; for animation use a fixed backdrop image, or `GlassView` / the GPU tier.
- A top-level widget has nothing behind it that Qt can grab, and a scene item is captured as its scene bounding
  rectangle (item and view transforms are not inverted). Both fall back to `'self'` with a `RuntimeWarning`.

## QML module

Importing `borosilicate.qml` registers the QML module `Borosilicate 1.0`. Nothing else in the package imports Qt QML,
so `import borosilicate` still works without Qt Quick installed.

```python
import borosilicate.qml        # registers the types
```

```qml
import QtQuick
import Borosilicate 1.0

Item {
    width: 640; height: 360

    Image { id: sky; anchors.fill: parent; source: "sky.png" }

    Glass {                                 // CPU face: works on every Qt Quick backend
        x: 30; y: 30; width: 270; height: 190; radius: 24
        style: ({style: "liquid", look: "thin"})
        backdropItem: sky
        Text { anchors.centerIn: parent; text: "Glass" }
    }

    GlassEffect {                           // GPU path: a ShaderEffect over the live item
        x: 340; y: 30; width: 270; height: 190; radius: 24
        style: "liquid"; tint: "#102030"; tintAmount: 0.25
        backdropItem: sky
        Text { anchors.centerIn: parent; color: "white"; text: "GlassEffect" }
    }
}
```

A JavaScript object given to a `var` property needs parentheses in QML, as in `style: ({...})`.

### `Glass` (CPU, `QQuickPaintedItem`)

| property | meaning |
|---|---|
| `style` | A glass spec: a string or a JS object, as `decode` takes. Default `'liquid'`. |
| `radius` | Corner radius in logical pixels. Default `20`. |
| `squircle` | Continuous-curvature corners. Default `true`. |
| `backdrop` | URL of an image file used as the ground. Relative URLs resolve against the QML file. Empty uses the built-in checker grid. |
| `backdropItem` | An `Item` behind this one. A snapshot of that item (taken with `grabToImage`, cropped to the region behind the `Glass`) is the ground. |
| `refresh()` | Re-grab `backdropItem` if set, drop the cached face and repaint. |

Child items draw on top of the glass. The snapshot is taken when the item is completed, when its size changes, and on
`refresh()`; it is a snapshot, not live. Use `GlassEffect` for live refraction on the GPU.

### `GlassEffect` (GPU, `ShaderEffect`)

`GlassEffect` is a `ShaderEffect` (defined in `GlassEffect.qml` using `shaders/glass.frag.qsb` and
`shaders/frost.frag.qsb`). Give it the item drawn behind with `backdropItem`; an internal `ShaderEffectSource` follows
that item's live pixels.

| property | default | notes |
|---|---|---|
| `style` | `"liquid"` | `"liquid"` or `"frost"`. `"frost"` also switches the default `tint`, `tintAmount` and `blur` to the frost values. |
| `radius` | `20` | |
| `squircle` | `true` | |
| `tint`, `tintAmount` | `#ffffff`, `0.22` (`#0a1221`, `0.20` for frost) | |
| `blur` | `0.003` (`0.045` for frost) | |
| `depth`, `bend`, `dispersion`, `middleDispersion`, `saturate`, `zoom`, `haze`, `shine` | `0.35`, `1.0`, `0.6`, `1.0`, `1.5`, `1.06`, `0.5`, `1.0` | The fields of `Glass` (`decode('liquid')` values). |
| `light` | `Qt.vector2d(-0.672, -0.740)` | Screen direction toward the light. |
| `color` | `#ffffff` | |
| `fill`, `vibrancy`, `edgeBleed`, `blurRim`, `blurFalloff` | `0.35`, `0`, `0`, `0`, `0.15` | GPU-only fields, as on `Glass`. |
| `backdropItem` | `null` | The item behind (do not use an ancestor that contains this `GlassEffect`). |

Notes:

- A `ShaderEffect` needs a GPU scene graph backend (Metal, Vulkan, Direct3D or OpenGL). Qt Quick's `software` backend,
  which the offscreen platform uses, does not render it; use the `Glass` item there.
- The shader computes the `squircle` Snell table analytically. Other `edge` shapes are available in the CPU model,
  `GlassView` and the CPU `Glass` item.
- The blur is a 25-tap disc blur instead of mip-mapped taps, and the GPU face is close to the CPU face, not identical.
- The compiled `*.qsb` shaders are checked into `src/borosilicate/qml/shaders/`. After editing a `.frag` source, rebuild
  them with `python tools/build_qml_shaders.py` (needs `qsb` from Qt Shader Tools on `PATH` or set `QSB`).

## GlassStyle (experimental)

`GlassStyle` is a `QProxyStyle` that paints a glass face behind any widget whose dynamic property `glass` holds a glass
spec. Widgets draw their content and children on top as usual.

```python
from borosilicate import GlassStyle

app.setStyle(GlassStyle(radius=18))
panel.setProperty('glass', 'liquid')          # a child widget of a painted parent
```

When Qt asks the style to paint a widget's background through `QStyle.PE_Widget`, `GlassStyle` renders the nearest
painted ancestor behind it, builds a glass face with the CPU tier and draws it in place of the base style's
background. The style's `polish` sets `WA_StyledBackground` on widgets that already have the property; set the
property before the widget is shown.

Inside a `GlassSurface` (a `GlassView` subclass) or any `GlassView` with an active GPU tier, `GlassStyle` instead
registers each widget's face as a `GlassPane` on the view and draws only the widget's own content on top. The pane is
mapped into view coordinates and follows the widget on move, resize, show, hide, stacking and destruction; hover,
press, checked, focus and disabled states update the pane's style. Separately owned top-level windows (menus,
dialogs, tooltips) stay on the CPU tier and crop the view's backdrop under the window as their ground.

The same property on a standard control replaces its panel or indicator with glass: `QPushButton`, `QToolButton`,
`QLineEdit`, `QComboBox`, `QCheckBox`, `QRadioButton`, `QSlider`, `QProgressBar`, `QTabBar`, `QTabWidget`, `QMenu`,
`QListWidget`, `QListView`, `QGroupBox` and `QToolBar`. Their labels, icons, focus, hover and pressed states still
come from the base style. See [Glass controls](controls.md) for the ready-made wrappers and the full UI kit.

Three optional dynamic properties tune one widget: `glassRadius` (float, default the style's `radius`, or a capsule
for pill controls), `glassSquircle` (bool, default the style's `squircle`) and `glassBackdrop` (a `QImage` or image
path to use as the ground).

Style sheets can then select those widgets on the property, for example:

```css
*[glass="liquid"] QLabel { color: white; font-weight: 600; }
```

The glass background itself comes from the dynamic property and the style, because Qt style sheets cannot add an effect
or run a shader.

Limits (the stage is experimental):

- A top-level widget (a menu, popup, tooltip or dialog) captures the owner window's background when it has one.
  Otherwise set `glassBackdrop`. Over a GPU `GlassView` or `GlassSurface` the owner's backdrop under the window is
  used, because `QWidget.render` does not capture the GPU canvas; the window itself keeps a CPU face.
- Install the style on the application when style sheets are in use. Setting the style per widget under a parent
  style sheet is not supported (Qt's style proxy stacking).
- On the CPU tier the nearest painted ancestor is rendered and the face rebuilt on every repaint of the widget, so
  this is for static panels and controls, not per-frame animation. Use a GPU `GlassSurface`/`GlassView`, or
  `GlassEffect` with a fixed backdrop image, instead.

## Examples

| example | what it shows |
|---|---|
| `examples/effect.py` | `GlassEffect` on ordinary widgets: `backdrop='behind'`, a fixed image, and `'self'`. |
| `examples/qml_glass.py` | The QML module, `Glass` on the CPU and (with `--gpu`) `GlassEffect` as a ShaderEffect. |
| `examples/glass_controls.py` | The glass controls kit on a `GlassSurface` (GPU tier when available): buttons, inputs, pickers, tabs, sidebar, rows, tiles, cards, sparkline, notifications, popover, menu and dialog over a colourful backdrop. |
