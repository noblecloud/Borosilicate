# Tools

Borosilicate ships a demo app and four tools. The demo, playground and curve editor need a display; `--shot`, the
checker and the light-map exporter can run with `QT_QPA_PLATFORM=offscreen`.

## Demo app

A showcase window: a generated studio wallpaper (no image files) with a clean drafting grid, a few large arcs and a
quiet wordmark, a glass sidebar and four sections.

```sh
borosilicate-demo                             # the showcase app
borosilicate-demo --dark --section lab        # dark appearance, open the Glass lab
borosilicate-demo --style system              # native desktop system glass
borosilicate-demo --cpu --shot out.png        # render a 2x PNG offscreen and exit
python -m borosilicate.demo                   # the same, without the script
python examples/demo.py                       # from a checkout without installing
```

| option | meaning |
|---|---|
| `--dark` | Start in the dark appearance. The sidebar's Light/Dark control switches it live. |
| `--cpu` | Force the CPU tier. The lab's renderer control switches between GPU and CPU when a GPU tier is available. |
| `--section NAME` | Open one section: `controls`, `containers`, `displays` or `lab` (default `controls`). |
| `--style NAME` | Rendering style: `Borosilicate`, `System`, `LevityDash`, `Bilal`, `Unzoid`, `Prism` or `Frosted` (default `Borosilicate`; aliases such as `default`, `native`, `levity` are accepted). |
| `--shot PATH` | Render the window to a 2x PNG offscreen and exit; the window is never shown or activated. |

- **Controls**: buttons (sizes, variants, styles, shapes, special bezels and a cluster), search and text fields, a
  pop-up button, switches, checkboxes, radio buttons, a slider, a stepper, a segmented control and a tab bar.
- **Containers**: cards, list rows, a toolbar, a popover and a menu, a dialog and a sheet, progress bars, a spinner,
  badges, colour swatches and a notification with a toast.
- **Displays**: a weather tile, stat tiles with sparklines, a chart card with a shuffle button, and media controls.
- **Glass lab**: draggable glass panes over the wallpaper. Click a pane to select it, pick a look (`Thin`, `Liquid`,
  `Frost` or `Metaball`), tune blur, bevel and tint, toggle merging nearby panes (GPU tier) and switch between the GPU
  and CPU tiers when the GPU tier is available. Add, remove and reset panes; the panes and look survive a theme,
  style or renderer switch.
- **Rendering styles**: the sidebar Style picker (or `--style`) sets both the window material (sidebar, cards,
  buttons) and field material (inputs, segmented tracks) in light and dark variants:
  - **Borosilicate** (default): the current demo material — frosted light, dark lensed glass.
  - **System**: native desktop system glass, built from the measured regular, field and dark materials.
  - **LevityDash**: the liquid card look LevityDash draws over dashboards, with daylight and night values.
  - **Bilal**: a tinted hybrid look with a soft wash and restrained rim.
  - **Unzoid**: a clear, strongly lensed look with a wide bevel and lively colour split.
  - **Prism**: crystal clear with a pronounced prismatic fringe.
  - **Frosted**: a soft frosted pane with a light wash and no lens.
- **Tune…**: a sidebar popover with sliders for the active style's blur, bevel, bend, dispersion, middle dispersion,
  tint amount, haze, shine, saturation and rim frost. Sliders clamp to the model's valid ranges, update every glass
  control live, keep values per style across appearance and renderer switches, and Reset restores the style's
  defaults without touching the lab panes.

Every control is a live widget. The status line names the renderer tier in use, the appearance, the current style and
a hint for the current section. The app uses only the public `borosilicate` API and needs no extra dependencies.

## Playground

An interactive window to drag glass panes over a detailed black-and-white grid and tune every setting live.

```sh
borosilicate-playground                       # the best engine available
borosilicate-playground --engine gpu          # or rust | c | numpy | native
borosilicate-playground --shot out.png        # render the window to a PNG and exit
python -m borosilicate.playground             # the same, without the script
python examples/playground.py                 # from a checkout without installing
```

| option | meaning |
|---|---|
| `--engine {gpu,rust,c,numpy,native}` | The engine for this window. Default: the best that works (`gpu` when a GL layer can be made, else `rust`, `c`, `numpy`). `native` is only used on request. |
| `--state FILE` | A JSON file of panes from another window. This is how "Open in..." hands its panes over. |
| `--shot FILE` | Wait about 2.5 seconds, save a screenshot of the window to `FILE`, print the engine and kernel, and quit. |
| `--scale N` | The ground's pixel ratio, an integer. Default: the screen's. |

**One engine per window.** Every pane in a window is drawn by the same engine, so the window is a fair picture of that
engine. The title and the panel label name it, and each pane has a badge.

- `gpu`: the OpenGL 4.1 shader.
- `rust`, `c`, `numpy`: the CPU face with that kernel. The engine is chosen by setting `BOROSILICATE_RUST=0`
  (`c`) or `BOROSILICATE_NATIVE=0` (`numpy`) for that process. The window warns when it got a different kernel from the
  one asked for, for example when Rust is not built.
- `native`: a real macOS `NSGlassEffectView` laid over the window, for comparison. It needs macOS 26 or later and
  PyObjC (`pip install -e '.[native]'`). Our sliders do not apply to it. It is a demo only and is untested.

An engine that cannot run here is disabled with the reason in a tooltip. If you ask for `gpu` or `native` by name and
it cannot run, the program exits with status 2 instead of showing another engine.

The window has a slider for every glass setting, a list of edge shapes with width and height sliders (and angle for a
chamfer), and the curve editor below. "Open in..." starts a second window with the same panes on another engine, to
compare. The add menu offers looks: `thin`, `thin wide`, `thin teal`, `round`, `liquid default`, `frost` and
`metaball`. The default layout has three round panes close together and turns on the merge checkbox, so the merge shows
on launch. The panel also has `merge nearby panes` and `merge distance` (0 to 160 px). Click a pane to select it, drag
to move it. The metrics widget shows GPU frame time or CPU face time for the engine.

## Curve editor

`borosilicate.curve_editor.CurveEditor`, shown in the playground. It edits a custom bevel cross-section visually.

- The plot is `h(x)`: the bevel's height from the rim (left) to the flat (right), as `decodeEdge` reads it. The faint
  line is the Snell table that comes out of it, scaled to its peak, so you see where the light bends.
- Drag a point to move it. Its `x` stays between its neighbours and its height never falls.
- Double-click empty space to add a point. Double-click a point, or right-click it, to remove it.
- A named shape is shown as it is. Your first edit turns it into points.
- With `width` and `height` set, the shape is drawn squeezed into its place in the bevel. Points stay in the shape's own
  0 to 1 space.
- **Copy edge** puts `edge: [[x, h], ...]` on the clipboard, ready for a spec.

The widget emits `changed(edge, finished)`: the decoded edge, and whether the drag has ended (`False` while moving, so
a pane can rebuild cheaply).

## Checker renderer

Draws glass panes over a detailed test grid to a PNG, with no window, to judge a lens by eye or to time a face.

```sh
borosilicate-checker --out /tmp/glass-checker.png --scale 2 --bench
python examples/checker.py ...           # from a checkout without installing
```

| option | meaning |
|---|---|
| `--out FILE` | Where to write the PNG. Default `/tmp/glass-checker.png`. |
| `--scale N` | Pixel ratio; the grid and panes scale together. Default 2. |
| `--bench` | Also time five renders of one face and print milliseconds. |

It needs only numpy and Pillow, and uses the CPU tier (it does not start a `QApplication`). It writes a 1400 x 720
picture (times the scale) with eight panes: four `look: thin` on top, and below them a wider bevel, a tinted pane and a
frost pane. `BOROSILICATE_NATIVE=0` forces numpy.

The grid is available from Python: `borosilicate.checker.grid(w, h, step=40, major=5, line=2)` returns an H x W x 3
float array with rules, fine rules, circles, a ruler, a grey ramp, a checker patch and coordinates. `GlassView` uses it
as its default backdrop.

## Light-map exporter

Turns a website scene script into a base picture with the moving key rim off and a normal map that relights it.

```sh
python tools/export_lightmap.py examples/hero.py site/assets --scale 2
QT_QPA_PLATFORM=cocoa python tools/export_lightmap.py examples/hero.py site/assets --scale 2   # GPU merged groups
python tools/export_lightmap.py tools/site_controls.py site/assets/examples --scale 2 --name controls
```

| option | meaning |
|---|---|
| `--scale N` | Pixel ratio; default 2. |
| `--name NAME` | Output name; default is the script's stem. |
| `--mask` | Also write `NAME-mask.png`, an 8-bit coverage mask of every pane (merged bridges and frost panes included). |
| `--backdrop` | Also write `NAME-backdrop.webp` (quality 90; PNG if WebP is unavailable) from the view's `exportBackdrop` callable or backdrop image. |

The script is run in-process through `examples/_common.py`'s `run(view, ...)` hook, so both files come from the same
scene. `NAME.png` keeps the tint, bend, dispersion, hairline and GPU fill rim; the moving key rim is zeroed with
`model.RIM_GAIN`. `NAME-light.png` is RGBA: RG is the screen-space unit normal of the bevel (x and y mapped from -1..1
to 0..255), B is the rim strength at full facing, and A is the rim mask (zero outside the rims). Lone panes take their
normal from `model.rimNormalMap` (the geometry `model._geometry` uses); with a GPU tier and merging on, merged groups
take the group field's own normal, the one `group.frag` uses for its rim. The optional mask and backdrop layers let a
page composite the glass over a separate backdrop for scroll parallax; the website hero uses them.

The tool prints both file sizes. When the rim mask's bounding box is smaller than 92% of the picture, it crops the map
to that box and writes `NAME-light.json` with the offset and size beside it. The scene scripts draw their text with the
Inter font; if it is not installed, set `BOROSILICATE_FONT` to one or more font paths separated by the platform path
separator (for example the static Inter `.ttf` files). On macOS, `QT_QPA_PLATFORM=cocoa` enables the RHI tier so merged
panes appear; without a GPU tier the CPU panes are used.
