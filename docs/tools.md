# Tools

Borosilicate ships four tools. All of them need a display, or `QT_QPA_PLATFORM=offscreen` for `--shot` and the
checker. `borosilicate-snapshot` picks a headless surface for you.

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

## Snapshot and inspect

Runs an example or app script, waits for its windows, springs and GPU faces to settle, and saves the view to a PNG. It
is meant for agents and scripts checking their own layout work without a person looking at a window.

```sh
borosilicate-snapshot examples/glass_controls.py out.png
borosilicate-snapshot examples/glass_controls.py out.png --scale 2 --tier cpu --size 1440x900
borosilicate-snapshot examples/glass_controls.py out.png --inspect --crop "Manage Account…"
borosilicate-snapshot examples/hero.py hero.png --tier rhi --inspect
python -m borosilicate.snapshot examples/todo.py todo.png --inspect   # from a checkout
```

| option | meaning |
|---|---|
| `SCRIPT.py`, `OUT.png` | The script to run and the PNG to write. The script is started in a child process with its window shown and its normal event loop hooked; it does not need its own `--shot` flag. Extra arguments after the two paths are passed to the script (use `--` before them). |
| `--scale N` | Output scale, default `2`. The image is the view size times `N`; `QT_SCALE_FACTOR` is set for a crisp GPU/CPU face. |
| `--tier cpu\|opengl\|rhi` | Tier to request, default `auto`. An unsupported tier falls back instead of crashing; the tier that actually drew the image and the fallback reason are printed and recorded. `cpu` uses the offscreen platform. |
| `--size WxH` | Resize the captured window to `W` x `H` logical pixels before the capture. |
| `--inspect` | Write JSON beside the PNG, with the same stem (`out.png` -> `out.json`). |
| `--crop NAME` | Write a 4x nearest-neighbour crop around a named widget or pane beside the PNG (`out-crop-<NAME>.png`). The target is matched by pane name, widget object name, accessible name, visible text or widget class; repeat `--crop` for several. |

The tool waits until the view has settled: GPU initialization and at least one rendered face, then control springs at
rest (with a short safety timeout). Windows are shown without activating or taking focus, and closed right after the
capture. On Linux with no display it runs the capture under `xvfb-run` when that is installed (so the OpenGL fallback
can be selected), otherwise it uses the offscreen platform and reports the CPU fallback. A real GPU capture on a desktop
session uses the host platform (`cocoa` on macOS); `QT_QPA_PLATFORM` from the environment is respected.

### Inspect JSON

`--inspect` records enough to check a layout without looking: the actual tier (`rhi`, `opengl` or `cpu`), the requested
tier, `fallback_reason` (or `null`), platform, scale, logical `size`, pixel `image` size, merge settings, `panes`,
`merged_groups` and every visible control.

- **panes**: every `GlassPane`, in stacking order, with `rect` (`x`, `y`, `width`, `height` in logical view pixels),
  `style` (`liquid` or `frost`), `radius`, `squircle`, `name`, `visible`, `hosted` (true for a control face hosted on
  the GPU layer), and `merged_group` (a group id when the pane is merged on the GPU tier, else `null`).
- **merged_groups**: one entry per merged group with its `id`, member pane `panes` indexes and bounding `rect`.
- **controls**: every visible control widget, with `class` (and alias `widget`), `object_name`, `accessible_name`,
  `text`, `placeholder`, `tooltip`, `rect` in logical view pixels, `material` (the glass material preset such as
  `regular`, `field`, `off`, or `custom`), `material_spec`, decoded `style`, `hosted`, `faces` (one entry per hosted
  face with `slot`, `rect`, `style`, `radius`, `material` and `pane` index; empty on the CPU tier), and
  `state` with `checked`, `pressed`, `focused`, `value`, `enabled` and `hovered`. `value` is the slider, progress,
  stepper or spin-box value, line-edit text, combo text or current index where those apply.

Panes can be named so `--crop` can target them:

```python
from PySide6.QtCore import QRectF
import borosilicate as pyrex

view = pyrex.GlassView()
card = view.addPane(QRectF(40, 40, 320, 200), {'style': 'liquid', 'look': 'thin'}, radius=28, name='card')
```

`--crop card` then writes a crop around that pane's rectangle; `--crop "Save"` or `--crop saveButton` matches a
button's text or object name. Crops are cut from the saved image at the requested scale and enlarged 4x, so edges and
rims can be examined pixel by pixel. A missing or ambiguous name is reported on stderr after the PNG is still written
and the command exits with status 2.
