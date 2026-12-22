# Glass controls

`borosilicate.controls` is a reusable glass UI kit built on `GlassStyle`. Standard Qt controls keep their native text,
icons, focus, hover and pressed states and draw a glass face in place of their panel. Custom controls use the same
`PE_Widget` face, so they sit over a painted backdrop, a `GlassView` pane or another glass card. On a GPU surface
(`GlassSurface`, or any `GlassView` with an active GPU tier) the glass faces are hosted as panes on the GPU layer,
with the CPU tier kept as fallback.

```python
from PySide6.QtWidgets import QApplication
import borosilicate as pyrex

app = QApplication([])
button = pyrex.GlassPushButton('Open')
search = pyrex.GlassSearchField()
search.setPlaceholderText('Search')
toggle = pyrex.GlassSwitch(checked=True)
```

Every wrapper installs `GlassStyle` on itself when the application style is not already a `GlassStyle`. Install
`app.setStyle(GlassStyle())` for app-wide styling and style sheet selection; per-widget style under a parent style
sheet follows Qt's usual proxy style limits.

## Shared API

Every control accepts `glass=` (a spec or a `Glass`, default `DEFAULT_GLASS` which is `GLASS_REGULAR`, the measured
regular material), `radius=` (stored as `glassRadius`) and `squircle=` (stored as `glassSquircle`), and has
`setGlass(glass, radius=None, squircle=None)`. The dynamic properties `glass`, `glassRadius`, `glassSquircle` and
`glassBackdrop` work on any widget the style can see, so plain Qt widgets can opt in without a wrapper.

- `glass`: glass spec, `'off'` / `None` / `False` turns glass off.
- `glassRadius`: corner radius in logical pixels. Controls default to a capsule when the radius reaches half the
  short side; panels, menus and dialogs use the style's radius. Buttons with an explicit `shape` follow that
  shape instead (`buttonShape` on the widget).
- `glassSquircle`: continuous-curvature corners (default the style's `squircle`).
- `glassBackdrop`: a `QImage` or image path to use as the ground instead of capturing what is behind the widget.

## Motion and materials

`borosilicate.motion` is Qt-free: damped springs use the analytic solution with `dt` clamped to 0.1 s and settle at
value error 1e-4 and velocity 1e-3; `set(target, instant, velocity)` starts toward a target, and reduced motion snaps
`set()` values immediately. `PressPhysics` holds the press feel and pointer light:

- Mouse press grows the longer side by 6 px with press spring `[417.6, 29.2]` and release `[230, 23.7]`; touch grows
  15 px with `[515, 27.3]` and `[250, 11.8]`. Dragging stretches along the drag, squashes across, follows up to 8 px
  and rubber-bands; keyboard Enter/Space presses stay active at least 120 ms; disabled controls do not press.
- `SwitchPhysics`: position and colour springs `[1000, 80]`, lift `[2000, 80]`, drag threshold 4 px, vertical swipe
  (>10 px and past the horizontal movement by 4 px) cancels, thumb scale 0.65 to 0.9, face opacity 1 to 0.15, and
  overshoot beyond either end is divided by 22.
- `SliderPhysics`: lift `[2000, 80]`, thumb scale 0.6 to 1 and face opacity 1 to 0.05 while held.
- `SegmentPhysics`: rest selection `[1024, 58.9]` (position), `[676, 47.8]` (lift); drag `[2500, 94, 576, 44.2]`;
  drag threshold 6 px; selection lifts, grows and bends labels while held. Used by `GlassSegmentedControl` and
  `GlassTabBar`, with Left/Right/Home/End keyboard navigation.
- `MenuMorph`: open `[600, 46]`, close `[121, 15.4]`, with the 21-point fall, inset and tilt curves; `DialogMotion`
  swells from scale 0.92 to 1 with open `[520, 42]`, close `[900, 60]`, opacity ramping over the first 0.6 of the
  spring and scrim following it; `SheetPhysics` settles with `[380, 39]`, throws with `[380, 31]`, closes past 0.25
  of the way toward closed or on a flick above 0.4 px/ms, starts drags past 4 px and rubber-bands past either end.

Widgets run their springs through a small 60 fps timer and expose deterministic stepping helpers for tests:
`advancePress(ms)`, `advanceSwitch(ms)`, `advanceSlider(ms)`, `advanceSegments(ms)`, `advanceMenu(ms)`,
`advanceDialog(ms)`, `advanceSheet(ms)`, `advancePopover(ms)` and `advanceProgress(ms)`.

Reduced motion is off by default and does not read the operating system's setting:
`motion.set_reduced_motion(True)` turns it on for the whole application (springs then snap) and
`motion.prefers_reduced_motion()` reads it. Control sizes come from
`motion.sizeTokens(size)`: `'mini'`, `'sm'`, `'md'`, `'lg'` and `'xl'` (24/28/32/40/52 px; `motion.SIZES`) or a
numeric height, as (height, padding, font). `motion.SIZE_ALIASES` accepts `small`, `regular`, `large` and
`extra-large` too. Button shapes are the table `motion.BUTTON_SHAPES` (`automatic`, `capsule`, `rounded`,
`rounded-4`, `circle`) with `motion.resolveButtonShape(shape, size, height, symbol_only)`:
`automatic` resolves to a rounded rectangle through the regular size and a capsule from large (40 px), or a
circle for a chosen symbol-only button; `normalizeButtonShape` validates a name.

Neutral material tokens are `regular`, `clear`, `field` and `dark` (`borosilicate.materials`, `model.MATERIALS`,
`GLASS_REGULAR`, `GLASS_CLEAR`, `GLASS_FIELD`, `GLASS_DARK`). `materials.tokens(name, radius, dark=None)` (also exported as `materialTokens`) returns the
size-scaled values: refraction height `min(20, radius / 2)`, refraction amount `-min(60, radius)` regular (clear is
`-60`), bleed `0.7 * radius`, blur 5 px regular/field and 8.611111 px clear, blur opacity 0.4/0.55/0.8 by size, the face matrix and fill
alpha 0.109162 light (dark white 1.125, black 0.08, saturation 1.3, near-black fill), the face luminance cap
(`faceMaxLuminance`: 0.94 light regular/field, 0 clear, and 0.6 down to 0.35 for dark across 64..160 px corners), the highlight height, angle,
spread and amount (75 degrees and 0.4 for clear), and the shadow/ring-shadow values (`shadowSize` 62.5 and `shadowHeight`
40 for clear, `ringShadowWidth` 4, `ringShadowBlurRadius` 5, `ringShadowOffset` 8, ring mask 0 for clear and 1 otherwise).
The presets are model specs usable wherever a glass spec is accepted, including GPU panes; fields use `field`, while
buttons, switches, sliders and surfaces accept any preset. `materials.glass(name, radius=32.0, dark=None)` returns an
opt-in `Glass` preset seeded from those tokens, turning on the face transfer/fill/luminance cap, blur-fill,
directional highlight (including its explicit angle), drop shadow and ring shadow layers (see
[Glass styles](styles.md#spec-keys-and-glass-fields)); the plain material presets keep their existing look.

## Colour and appearance

Controls never paint raw hex values. `borosilicate.palette` holds semantic roles, each with a light and a dark value:
label levels (`label`, `secondaryLabel`, `tertiaryLabel`, `quaternaryLabel`), lines and fills (`separator`,
`controlFill`, `controlFillStrong`, `track`, `selection`, `knob`, `shadow`) and accent and status colours (`accent`,
`green`, `red`, `orange`, `yellow`, `purple`, `pink`, `teal`). `palette.role(name, dark)` returns a fresh `QColor`.

`palette.isDark(widget)` decides the appearance: the `dark` material is always dark; otherwise the window's text colour
decides (dark text means the light appearance, even on a dark system window), and only a mid-grey text falls back to
the window colour. `palette.accent(widget)` is the palette's `Highlight` when the application set one, else the
`accent` role. `palette.withAlpha(color, alpha)` returns a copy at a new alpha, and `palette.ROLES` holds the raw
(light, dark) pairs. A tint given to a control is kept in either appearance.

Rims, hairlines and focus rings are drawn along the same continuous-curvature outline as the glass face, so a squircle
face never shows a second, circular edge at its corners.

## Adaptive readability

Adaptive readability is opt-in and off by default, so existing dashboards and controls render unchanged. Turn it on
with `GlassView(adaptive=True)` / `GlassSurface(adaptive=True)`, `view.setAdaptive(True)`, `GlassStyle(adaptive=True)`,
a control's `setAdaptive(True)`, or the dynamic property `glassAdaptive` on any widget with a `glass` property.

```python
from PySide6.QtWidgets import QApplication
from borosilicate import GlassPushButton, GlassSurface

app = QApplication([])
surface = GlassSurface('backdrop.png', adaptive=True)
button = GlassPushButton('Open', surface)       # inherits the surface's adaptive flag
button.setGeometry(24, 24, 120, 36)
surface.resize(480, 240)
surface.show()
```

What it measures: `borosilicate.readability` samples a backdrop region on a deterministic jittered 16 x 16 grid and
reports mean luma, contrast (twice the standard deviation, clamped to 1), the share of bright samples (luma 0.6 or
more) and fine detail (luma steps 1.5 px apart, doubled and clamped to 1). The core is Qt-free (numpy only). Panes of
one view within 24 logical px adapt as a group, using an area-weighted mean of their readings.

How the tone is chosen: light glass carries dark labels and dark glass carries light labels. A surface that flips has
a hysteresis band on mean luma, `0.34..0.48` for a light surface and `0.46..0.63` for a dark one; inside the band it
keeps its previous tone. Small surfaces (shorter side at most 88 px) flip with the backdrop; larger panes keep their
appearance but still take the veil and shadow adaptation. The state machine eases readings with a 0.29 s time
constant (0.55 s for clear glass), holds a requested tone for 0.35 s before taking it, and cross-fades over 0.5 s.
The adapted look is quantised: dim and shadow in 1/128 steps, the veil in 1/64 steps, clear frost in 1.5 px steps.
By default the view and control faces use static backdrop statistics (the backdrop image or the captured parent
stack) and resolve the look on paint; the RHI tier additionally measures the current backdrop live (below) and
advances `readability.step_adapt` with elapsed time. The temporal hold and fade are available to any caller that
drives a live clock.

What it changes: a resolved tone updates the widget's ink palette and `palette.isDark(widget)` follows it (an explicit
`dark` material still wins). The glass face follows the tone by cross-fading its tint toward the dark tone, veiling
toward the opposite pole of the labels over busy detail, and, for `glassAdaptiveKind='clear'`, adding a black dim
layer over bright content plus frost over dense detail. Panes expose `pane.tone`, `pane.levels` and `pane.look`;
`view.adaptiveTone(rect)` and `view.adaptiveLevels(rect)` resolve a rectangle over the static backdrop.

GPU tiers consume the same resolved look. The glass, merged-group and frost shaders take two packed uniform vectors
(`uAdapt`: tone mix, labels, veil, clear dim; `uAdaptExtra`: active flag, clear kind, clear frost blur share) and apply
the same tint, veil, haze, saturation, dim and frost changes as `readability.adapt_glass`, so adapted panes match the
CPU tier on both the RHI and OpenGL tiers. Hosted control faces pass the resolved look and kind to their pane, and
their ink palette follows the resolved tone.

On the RHI tier the backdrop statistics can also be measured live from the current backdrop texture. A throttled
measurement pass samples each visible pane's rectangle on the same 16 x 16 jittered grid into one RGBA8 texel per
pane and reads that small fixed texture back asynchronously; at most one readback is in flight, requests are spaced by
`RhiGround.adaptiveInterval` (0.12 s), a pending readback is polled on a 16 ms timer without blocking the frame and is
dropped after 2 s if it stalls. Widget timers keep the next request and the completion poll running while the view is
otherwise idle; completion latency depends on the backend and event loop and is recorded in
`RhiGround.adaptiveStats['lastLatencyMs']`. Readings advance the same `hear`/`settle`/`step_adapt` state machine with
the elapsed time, so the tone hold and cross-fade progress in readback steps. The measurement reads the scene after
the backdrop pass: it follows changes to the backdrop image, but it does not measure panes stacked below a pane. The
CPU and OpenGL tiers keep the static backdrop path as the deterministic fallback, and static statistics remain the
fallback on the RHI tier until the first live reading arrives (or when `RhiGround.adaptiveLive` is off).

## Control behaviour

Aliases: `GlassToggle` is `GlassSwitch`, `GlassPill` is `GlassBadge` (`isCount()` is true for a numeric badge, drawn
as a count), `GlassContextMenu` is `GlassMenu` and `GlassModal` is `GlassDialog`. Sized controls (buttons, fields, combo
boxes, steppers) report their `size` with `controlSize()`. In a `GlassSettingsGroup`, rows are `setGrouped(True)`: they
drop their own face and the group draws one for all of them.

- `GlassPushButton` and `GlassToolButton` accept `size='mini'|'sm'|'md'|'lg'|'xl'` (24/28/32/40/52 px, padding
  10/12/14/16/22, font 12/13/13/14/16), `variant='glass'|'filled'` (`glassProminent` is accepted as a `filled`
  alias), `destructive=`, `tint=`, `loading=`, `shape=`, `tintProminence=` and `buttonStyle=`, with `setSize`,
  `setVariant`, `setDestructive`, `setTint`, `setLoading`, `setShape`, `setTintProminence`, `setButtonStyle`,
  `loadingProgress`, `pressProgress` and `advancePress`. Loading shows a spinner and blocks clicks and keys while
  keeping focus. The existing default look is unchanged: without `shape=` a button keeps its capsule face.
  - `shape`: `automatic`, `capsule`, `rounded`, `rounded-4` or `circle` (stored as `buttonShape`). `automatic`
    is opt-in and follows the size rule (rounded rectangle through `md`, capsule from `lg`; circle for a
    symbol-only button, with explicit `shape='circle'` for circular actions). Explicit `glassRadius` still wins.
  - `tintProminence`: `automatic`, `none`, `secondary` or `primary` (stored as `tintProminence`). `automatic`
    keeps the previous behaviour (`filled` is solid, plain glass is untinted, destructive glass draws red text).
    `secondary` applies a tinted wash plus strong tint-coloured label (red for destructive), `primary` fills the
    face solid with the tint/accent/red and a white label, and `none` leaves the glass untinted. `tint=` colours
    secondary and primary; `destructive=` turns either red.
  - `buttonStyle`: `glass`, `filled`, `borderless`, `plain`, `link`, `accessoryBar`, `accessoryBarAction` or
    `toolbar`. `glass`/`filled` mirror `variant`; `borderless`, `plain` and `link` draw no face (borderless uses
    the quiet secondary label with a hover wash, plain keeps the label role, link uses the accent colour with an
    underline and pointing-hand cursor); `accessoryBar` stays bare until hover, selection or checked;
    `accessoryBarAction` and `toolbar` keep the glass capsule/secondary styles.
- Special button controls reuse the same button behaviour and face primitives: `GlassHelpButton` (circular `?`),
  `GlassDisclosureButton` (bare chevron, checkable to point down), `GlassPushDisclosureButton` (rounded-square
  chevron on glass), `GlassCircularButton` (fixed square circular action for a symbol or short value),
  `GlassSmallSquarePair` (outlined `rounded-4` plus/minus square pair on a miniature grid; exposes
  `firstButton`/`secondButton` plus `plusButton`/`minusButton`) and `GlassFlexiblePushButton` (multi-line label
  with a centred two-line layout, height from `sizeHint` and text lines split on `\n`).
- `GlassButtonCluster` groups buttons on one shared glass capsule: `buttons=`, `addButton(text|widget, icon=,
  tooltip=, checkable=)`, `addWidget`, `buttons()`. Child buttons are marked `clusterItem` with `plain` chrome so
  they do not draw a second face; hover/selected/checked draws a subtle inset pill on the shared capsule. The
  cluster matches grouped toolbar capsules and floating action clusters (Delete/Pause/Stop) on the CPU tier;
  `GlassView`/`GlassView(merge=True)` remains the GPU-level merging mechanism for separate panes.
- `GlassSwitch` drags, taps, cancels a quick vertical swipe, suppresses the click after a drag, springs its thumb and
  colour, and toggles with Space/Enter.
- `GlassSlider` keeps native QSlider behaviour, lifts the thumb into a lens with a magnified, thicker track overlay
  and a fainter face while pressed, and supports arrow/Page/Home/End keys.
- `GlassSegmentedControl` and `GlassTabBar` share the selection engine; both drag with a threshold, spring and lift,
  and use Left/Right/Home/End. `GlassTabBar` adds `addTab`, `insertTab`, `removeTab`, `tabText` and `setTabText`.
- `GlassStepper` is a two-zone glass capsule with `value`, `setValue`, `minimum`, `maximum`, `singleStep`, `stepBy`,
  `increase`, `decrease`, `stepUp`, `stepDown`, `setStep`/`setSingleStep`, `setMinimum`, `setMaximum`, `valueChanged`, press-and-hold repeat after 450 ms and keyboard arrows/Home/End.
- `GlassLineEdit` and `GlassSearchField` draw focus rings for keyboard focus only, support `size`, `clearable`, a
  `trailing` widget or action via `setTrailingWidget` (read back with `trailingWidget()`), and keep the built-in clear button on search fields.
- `GlassCheckBox`, `GlassRadioButton`, `GlassColorSwatch` and `GlassListRow` grow on press; rows and swatches emit
  `clicked` on release and rows also respond to Enter/Space.
- `GlassProgressBar` determines from `minimum`/`maximum`/`value`; `setRange(0, 0)` or `setIndeterminate(True)` runs a
  travelling bar, with `progressPhase` and `advanceProgress`.
- `GlassSpinner` lights eight spokes in turn; `advance` rotates the phase.
- `GlassToolBar` adds `addTitle(title, subtitle='')`, `setTitle`, `titleWidget`, `addSpacer()`,
  `addButtonGroup(buttons=None, **kwargs)` (a `GlassButtonCluster` sharing one capsule inside the bar) and
  `addLabel(text, role_name='secondaryLabel')` (a plain, unglassed text label), and moves focus between its
  buttons with Left/Right/Home/End.
- `GlassSidebar` moves selection with Up/Down/Home/End, collapses rows with Left (or `setCollapsed(True)` /
  `toggleCollapsed`) and expands with Right, exposing `isCollapsed` and `collapsedChanged`; `setCollapsible(False)`
  turns collapsing off, and `setCurrentRow(i)` is an alias of `setCurrentIndex(i)`.
- `GlassDialog` swells from 0.92 to 1, scales and fades the whole dialog (face, children and text) through a
  graphics effect, shows a scrim widget behind its parent and asks
  to close on Escape, an outside press or scrim click when `dismissible=True` (default). `dismiss()`/`reject()` use
  the close spring; `close()` is immediate. `dialogProgress`, `dialogScale`, `scrimOpacity`, `advanceDialog` and
  `dialogPaintRect` expose the animation. A non-dismissible dialog ignores Escape and outside presses.
- `GlassMenu` morphs from its trigger box to the card on `popup()` when `setTrigger(widget)` is used (custom menu
  attributes `glassMenuAlign`), focuses the first enabled item, and has `closeAnimated()` / `advanceMenu()` for the
  release spring; Escape runs the close animation. `setInitialAction(action)` picks the row highlighted on open. Row highlight plates stay on the style.
- `GlassSheet` opens over its parent with `open()`, snaps between `snap_points` (fractions or px), drags with rubber
  banding, flicks, closes past the threshold, handles Escape/Up/Down and shows a scrim, and exposes `sheetPhysics`,
  `activeSnapPoint`, `setActiveSnapPoint`, `activeIndex`, `setActiveIndex`, `setSnapPoints`, `isOpen`, the
  `openChanged` and `snapChanged` signals and `advanceSheet`. `watchScrollAreas()` lets a scroll area inside hand a
  downward drag to the sheet while it sits at its top.
- `GlassPopover` keeps immediate `show()`; `showAnimated()` / `hideAnimated()` fade with the dialog timing.
- `GlassNotification` / `GlassToast` close buttons, `GlassMediaControls` buttons and sliders reuse the same press and
  lift controls.

## GPU surfaces

`GlassSurface` is a `GlassView` subclass set up to host controls on the GPU tier. Its `gpu_tier` defaults to
`'auto'`: the RHI tier (native GPU APIs where verified), the OpenGL 4.1 fallback, then the CPU
tier. Parent controls to it as usual:

```python
import borosilicate as pyrex

surface = pyrex.GlassSurface()
button = pyrex.GlassPushButton('Open', surface)
search = pyrex.GlassSearchField(surface)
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
| `GlassPushButton` | `QPushButton` | capsule/rounded/circle button panel (shape opt-in), native label and icon |
| `GlassToolButton` | `QToolButton` | capsule/rounded/circle panel, native icon and text |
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
| `GlassSettingsGroup` | grouped inset list: small header above one rounded container of settings rows with inset hairlines | `GlassSettingsGroup(parent, title)`, `addRow(title, detail, control)`, `add(row)`, `rows()`, `setTitle(text)` |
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
| `GlassButtonCluster` | buttons on one shared glass capsule | `addButton(...)`, `addWidget`, `buttons()`, `spacing=`, `padding=` |
| `GlassHelpButton` / `GlassCircularButton` | circular help or action buttons | `size=`, standard button API |
| `GlassDisclosureButton` / `GlassPushDisclosureButton` | bare or push disclosure chevron | `setChecked` flips right/down, `checkable` |
| `GlassSmallSquarePair` | outlined compact plus/minus pair | `firstButton`, `secondButton`, `plusButton`, `minusButton` |
| `GlassFlexiblePushButton` | multi-line rounded push button | newline text, `sizeHint` grows by line count |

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
menu, dialog and tooltip triggers, faithful button sizes/variants/loading, a stepper, tab bar, indeterminate progress
and a sheet, and prints the GPU tier in use. Run it directly or render a still with `--shot out.png` (offscreen, CPU
tier). To render the still on the GPU tier of a desktop window use `QT_QPA_PLATFORM=cocoa python
examples/glass_controls.py --shot out.png`; `--cpu` and `BOROSILICATE_GPU_TIER=cpu` force the CPU fallback.

## Verification

- Offscreen full suite: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m pytest -q -rs`.
- New tests: `tests/test_button_parity.py` (sizes/shapes/automatic rule, tint prominence, button styles,
  accessory bar hover pill, special bezel controls, flexible multiline push, cluster/toolbar grouping),
  `tests/test_glass_motion.py` (spring math, press feel/growth/stretch/keyboard hold, switch/slider/segment
  physics, menu curves, dialog swell, sheet snaps/flick, material tokens) and `tests/test_glass_controls_faithful.py`
  (widget interactions, deterministic stepping, pixels, overlays, focus, keyboard, collapse, progress and spinner).
- Real GPU on a desktop window: `QT_QPA_PLATFORM=cocoa ... pytest -q -rs tests/test_glass_controls_gpu.py
  tests/test_gpu_parity.py tests/test_rhi.py`; QML GPU parity: `QT_QPA_PLATFORM=cocoa QSG_RHI_BACKEND=opengl ...
  pytest -q tests/test_qml.py -k gpu`.

## Fidelity limits

- `GlassMenu` opens as the trigger's capsule growing into the card: the face is painted at the animated rectangle
  (trigger box to card, capsule radius to the card radius) inside a window that already has its final size, and rows are
  clipped to the growing card and fade in one after another. A popup window cannot paint outside itself, so when the
  menu sits below (or above) the trigger the capsule starts at the card's own top (or bottom) edge instead of on the
  trigger; only a trigger that overlaps the card (a combo box's field) is covered exactly. Rows do not scale or blur
  as in the reference morph, they fade and settle by a few pixels.
- Choosing an action (click, Return/Enter, Space or a `&` mnemonic) blinks the row off then on (60 ms each), then fires
  the action once through the normal `QMenu` path and fades the card out with the close spring. `QMenu` closes itself with
  `close()` after an action, so `GlassMenu` ignores that close request while choosing and runs the spring first; a click
  outside the popup still closes at once, Escape runs the spring without firing anything. Typeahead moves the highlight
  (a repeated letter steps to the next match). With reduced motion the native immediate path is used.
- `GlassComboBox` shows its list as a `GlassMenu` (`popupMenu()`): a check on the current row, the current row over the
  field's text (non-editable) or the list below the field (editable), keyboard navigation and typeahead, and
  `currentIndexChanged`, `activated` and `textActivated` on choosing. `maxVisibleItems` and `setView()` are ignored; a
  long list scrolls as a `QMenu` does.
- Loading morph: `loadingProgress` is a spring (0..1) that slides the spinner in at the leading side, dims the label and
  grows `sizeHint` by the spinner width (an icon-only button swaps its icon for the spinner at constant width). A button
  in a layout changes width through `updateGeometry`; a hand-placed one grows only when the label would not fit and gives
  the width back (a fixed-width button never grows). Loading is not pressable, shows no hover, keeps focus, and sets the
  accessible description to "... (loading)". Approximate: the spinner is a painted arc, not a shared-element morph.
- `GlassSheet` is an in-window overlay (not a separate native dialog). It reflows on every parent resize and keeps the
  active snap point; its scrim sits above the window's other children (it blocks them), Tab stays inside, focus returns on
  close, and a scroll area inside only hands a downward drag to the sheet while it is at its top.
- `GlassPopover.showAnimated()` presents it (default-button focus, Tab trap, Escape and outside click close it unless
  `setDismissible(False)`); a plain `show()` is a static card. A non-modal `GlassDialog` closes on a click outside, a
  modal one does not. The swell effect is removed at rest, so text is drawn directly and stays crisp; during the swell
  it is a scaled pixmap (slightly soft by design).
- Accessibility: unlabeled controls get an accessible name on first show (tool tip for icon-only buttons, a role word
  otherwise), fixed interactive controls are at least 24 px, list rows draw a focus ring. Not covered: the menu and combo
  boxes, and per-segment accessible children of the segmented control and tab bar.
- Checkbox/radio check marks and slider lens refraction use the CPU/GPU glass face plus painted highlights rather than
  a per-control refraction shader; the lens state, scale, track magnifier and face fade follow the reference constants.
