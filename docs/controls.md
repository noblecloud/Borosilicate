# Glass controls

`borosilicate.controls` is a reusable glass UI kit built on `GlassStyle`. Standard Qt controls keep their native text,
icons, focus, hover and pressed states and draw a glass face in place of their panel. Custom controls use the same
`PE_Widget` face, so they sit over a painted backdrop, a `GlassView` pane or another glass card. On a GPU surface
(`GlassSurface`, or any `GlassView` with an active GPU tier) the glass faces are hosted as panes on the GPU layer,
with the CPU tier kept as fallback.

```python
from PySide6.QtWidgets import QApplication
from borosilicate.controls import GlassPushButton, GlassSearchField, GlassSwitch

app = QApplication([])
button = GlassPushButton('Open')
search = GlassSearchField(placeholder='Search')
toggle = GlassSwitch(checked=True)
```

Every wrapper installs `GlassStyle` on itself when the application style is not already a `GlassStyle`. Install
`app.setStyle(GlassStyle())` for app-wide styling and style sheet selection; per-widget style under a parent style
sheet follows Qt's usual proxy style limits.

## Shared API

Every control accepts `glass=` (a spec or a `Glass`, default `DEFAULT_GLASS` which is `{'style': 'liquid', 'look':
'thin'}`), `radius=` (stored as `glassRadius`) and `squircle=` (stored as `glassSquircle`), and has
`setGlass(glass, radius=None, squircle=None)`. The dynamic properties `glass`, `glassRadius`, `glassSquircle` and
`glassBackdrop` work on any widget the style can see, so plain Qt widgets can opt in without a wrapper.

- `glass`: glass spec, `'off'` / `None` / `False` turns glass off.
- `glassRadius`: corner radius in logical pixels. Controls default to a capsule when the radius reaches half the
  short side; panels, menus and dialogs use the style's radius.
- `glassSquircle`: continuous-curvature corners (default the style's `squircle`).
- `glassBackdrop`: a `QImage` or image path to use as the ground instead of capturing what is behind the widget.

## GPU surfaces

`GlassSurface` is a `GlassView` subclass set up to host controls on the GPU tier. Its `gpu_tier` defaults to
`'auto'`: the RHI tier (Metal on macOS, Direct 3D or Vulkan where verified), the OpenGL 4.1 fallback, then the CPU
tier. Parent controls to it as usual:

```python
from borosilicate import GlassSurface
from borosilicate.controls import GlassPushButton, GlassSearchField

surface = GlassSurface()
button = GlassPushButton('Open', surface)
search = GlassSearchField(surface)
```

When a GPU tier is active, `GlassStyle` detects the surface above a control and registers the control's glass face as
a `GlassPane` on the view instead of building it with the CPU model. The control stays transparent and paints only
its native text, icons, check marks, slider fill, thumb and focus ring over the GPU layer; the pane follows the widget
on move, resize, show/hide, stacking changes and destruction. Hover, press, checked, focus and disabled states update
the pane's style. A slider owns separate groove, fill and handle panes, a tab bar one pane per tab, and a list view
one pill per selected or hovered row. Custom controls that use `PE_Widget` or call `GlassStyle.paintWidgetGlass`
directly are hosted the same way. Any `GlassView` with an active GPU tier hosts its child controls; `GlassSurface`
only sets the defaults (in particular `interactive=False`, so dragging a pane does not steal control clicks).

When no GPU tier can start (the offscreen Qt platform, `use_gpu=False`, `gpu_tier='cpu'`), the same controls fall
back to the CPU `GlassStyle` faces. Top-level windows (`GlassMenu`, `GlassDialog`, `GlassTooltip`) are separate
windows and keep their CPU faces; over a GPU surface their ground is the view's backdrop under the window. Grabbing
a single hosted control shows only its foreground over transparency; grab the surface to see the glass.

## Standard controls

These wrappers subclass their Qt counterparts and set the glass property on creation.

| class | Qt base | what gets glass |
|---|---|---|
| `GlassPushButton` | `QPushButton` | capsule button panel, native label and icon |
| `GlassToolButton` | `QToolButton` | capsule panel, native icon and text |
| `GlassLineEdit` | `QLineEdit` | field panel, native text, cursor and selection |
| `GlassSearchField` | `QLineEdit` | glass field with a drawn magnifier, search placeholder and clear button |
| `GlassComboBox` | `QComboBox` | glass field with a drawn chevron; the popup list stays native |
| `GlassCheckBox` | `QCheckBox` | glass square indicator, check mark in the text colour |
| `GlassRadioButton` | `QRadioButton` | glass disc indicator, dot in the text colour |
| `GlassSlider` | `QSlider` | glass groove, accent fill and glass handle, horizontal or vertical |
| `GlassProgressBar` | `QProgressBar` | glass track, glass fill with accent wash and a dark centred label |
| `GlassTabWidget` | `QTabWidget` | glass tabs and a glass tab pane, including the tab bar setup |
| `GlassMenu` | `QMenu` | glass panel and glass highlight pill for the active item, native item text and checks |
| `GlassToolBar` | `QToolBar` | glass toolbar panel and glass faces on its tool buttons |
| `GlassGroupBox` | `QGroupBox` | glass group panel behind the title and content |
| `GlassListWidget` | `QListWidget` | glass pill on the selected or hovered row, transparent viewport |

`GlassStyle` hooks the same primitives directly. A plain `QPushButton`, `QToolButton`, `QLineEdit`, `QComboBox`,
`QCheckBox`, `QRadioButton`, `QSlider`, `QProgressBar`, `QTabBar` or `QTabWidget`, `QMenu`, `QListWidget` or
`QListView`, `QGroupBox` or `QToolBar` with a `glass` property gets the same treatment when the style is installed.
Editable combo boxes keep their child line edit transparent over the combo face.

## Custom controls

The custom controls paint their content in `paintEvent` or a layout on top of the glass face.

| class | purpose | useful API |
|---|---|---|
| `GlassPopover` | in-window glass panel for popovers and small modal cards | `glass`, `radius`, layout methods |
| `GlassDialog` | frameless translucent glass dialog | `parent`, `title`, `radius`, `frameless`; standard `QDialog` API |
| `GlassCard` | padded glass card container with optional title | `body()`, `add(widget)`, `setTitle(text)`, `titleLabel` |
| `GlassSidebar` | glass sidebar of selectable glass rows with subtitles and badges | `addRow(text, subtitle='', badge=None, selected=False)`, `setCurrentIndex(i)`, `currentIndex()`, `currentChanged(int)` |
| `GlassListRow` | selectable glass pill row used by sidebars and custom lists | `setSelected(bool)`, `isSelected()`, `clicked` signal |
| `GlassSettingsRow` | settings row with title, detail and trailing control | `setDetail(text)`, `setControl(widget)`, `control`, `titleLabel`, `detailLabel` |
| `GlassSwitch` / `GlassToggle` | checkable glass track with sliding knob | `checked=`, standard `clicked` and `toggled(bool)` |
| `GlassSegmentedControl` | glass capsule with equal-width segments and a raised selected pill | `segments()`, `currentIndex()`, `setCurrentIndex(i)`, `currentChanged(int)`, arrow keys and click |
| `GlassSpinner` / `GlassActivityIndicator` | glass disc with rotating accent arc | `start(interval=None)`, `stop()`, `isRunning()`, `advance()` |
| `GlassBadge` / `GlassPill` | compact glass capsule for counts and short labels | `text()`, `setText(text)`, automatic size |
| `GlassNotification` | glass notification card with title, message and close button | `titleLabel`, `messageLabel`, `closeButton`, `dismiss()`, `dismissed` signal |
| `GlassToast` | single-line toast with an optional auto-dismiss timer | `duration=ms` (0 stays until dismissed), `setDuration(ms)` |
| `GlassMediaControls` | transport strip with previous, play/pause, next and a glass slider | `playButton`, `previousButton`, `nextButton`, `slider`, `playToggled(bool)`, `previousClicked`, `nextClicked`, `positionChanged(int)` |
| `GlassColorSwatch` | checkable circular colour swatch over glass | `color()`, `setColor(colour)`, `colorChanged(QColor)`, `selected=` |
| `GlassSparkline` / `GlassChart` | glass card with an area sparkline and end markers | `values()`, `setValues(sequence)`, `setLineColor(colour)`, `fill=`, `dots=` |
| `GlassStatTile` | glass tile with label, value, unit, optional note and sparkline | `setValue(value, unit=None)`, `setSubtitle(text)`, `setValues(sequence)`, `titleLabel`, `valueLabel`, `unitLabel`, `sparkline` |
| `GlassWeatherTile` | stat tile shaped for place, temperature and condition | `GlassWeatherTile(place, temperature, condition='', values=None, ...)` |
| `GlassTooltip` | glass tooltip window | `setText(text)`, `showAt(global_pos)`, `showFor(anchor, text=None, below=True)` |

## States and focus

- Buttons, fields and sliders modulate the face on hover, press and disabled states.
- Focus rings use the palette highlight colour. Check boxes and radio buttons draw a ring around the indicator;
  unchecked indicators draw a darker outline so the empty state stays visible on a bright backdrop.
- Menus draw the hovered item as a glass pill and then let the base style draw text, icons, check marks and shortcuts.
- List rows draw glass only for selected and hovered rows; selected text uses the normal text colour for contrast.

## Composition and limits

- Without a GPU host the kit uses the CPU glass face from `GlassStyle`. The ground is captured from the nearest
  ancestor that paints something, climbing past plain layout pages, and glass ancestors render their own face first.
  A control inside a `GlassPopover`, `GlassDialog` or `GlassCard` therefore sits on that panel's glass.
- Inside a GPU `GlassSurface` or `GlassView`, faces are panes on the GPU layer beneath the controls. They refract the
  view's backdrop and the panes below them, not the widgets between them; a control's face pane is ordered above its
  parent's face and user panes.
- A top-level window such as a `GlassMenu`, `GlassDialog` or `GlassTooltip` is a separate window and keeps a CPU
  face. It uses the owner window behind it; over a GPU view the view's backdrop under the window is the ground. If it
  has no owner window, set `glassBackdrop`; otherwise it falls back to a flat palette ground.
- On the CPU tier the face is rebuilt on every repaint. Use it for panels and controls, not per-frame animation. For
  animated glass use `GlassView` or a fixed backdrop through `glassBackdrop`. On a GPU surface the pane style updates
  per state change and the GPU layer redraws; the CPU model is not called for hosted controls.
- `GlassComboBox` popup lists stay native; use `GlassMenu` or a `GlassPopover` with `GlassListWidget` for glass lists.
- Not wrapped yet: spin boxes, scroll bars, table and tree headers, dock panels. The underlying `GlassStyle` hooks
  still cover plain widgets with the `glass` property.

## Example

`examples/glass_controls.py` lays out the full kit over a colourful `GlassSurface` backdrop, including a popover,
menu, dialog and tooltip triggers, and prints the GPU tier in use. Run it directly or render a still with
`--shot out.png` (offscreen, CPU tier). To render the still on the GPU tier of a macOS desktop use
`QT_QPA_PLATFORM=cocoa python examples/glass_controls.py --shot out.png`; `--cpu` and
`BOROSILICATE_GPU_TIER=cpu` force the CPU fallback.
