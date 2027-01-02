# Examples

Each script is a short, runnable app using the public API. Run it for a window, or add `--shot out.png` to write a 2x PNG
and exit (offscreen). Content on the glass (text, icons, controls) is drawn with `GlassView.setOverlay(paint)`;
backdrops are generated with QPainter in `_common.py`, so there are no image files.

| Example | What it shows |
| --- | --- |
| `demo.py` | The showcase app: glass sidebar, Controls, Containers, Displays and an interactive Glass lab over a generated wallpaper, with light/dark, rendering-style and GPU/CPU switches plus a live style Tune panel. |
| `calculator.py` | A simple working calculator: glass display and 4x5 keypad, keyboard input and button press physics. |
| `todo.py` | A simple to-do app: add tasks, tick them off, filter All/Open/Done and clear finished items. |
| `music.py` | A small music player: album art, transport buttons, seek and volume sliders, shuffle/repeat and a playlist. |
| `media_player.py` | Now-playing card, round transport buttons and an up-next pill in liquid and frost glass over generated album art. |
| `weather.py` | A weather widget: big temperature, hourly strip and a 6-day outlook over an evening sky. |
| `settings.py` | A frosted sidebar beside a liquid-glass preferences sheet (slider, appearance picker, toggles). |
| `toolbar_merge.py` | Round liquid buttons 10 px apart that melt into one blob with `merge=True` (GPU tier; drag them apart). |
| `photo_viewer.py` | A landscape with a glass caption card, round action buttons and a thumbnail strip. |
| `hero.py` | The website hero: giant type bent by glass lenses (CPU tier). |
| `effect.py` | `GlassEffect` (a `QGraphicsEffect`) on ordinary widgets: `backdrop="behind"`, a fixed image, and `"self"`. |
| `qml_glass.py` | The QML module: the CPU `Glass` item and, with `--gpu`, the `GlassEffect` ShaderEffect (`qml_glass.qml`). |
| `playground.py`, `checker.py` | The developer playground and the checker-grid renderer. |

```sh
python examples/media_player.py
python examples/toolbar_merge.py --shot toolbar.png   # merging needs an OpenGL 4.1 context
python examples/demo.py                               # the full showcase app
python examples/demo.py --dark --section lab          # dark appearance, open the Glass lab
python examples/demo.py --cpu --shot demo.png         # 2x PNG, no window raised
```

`demo.py` is the showcase app: a generated wallpaper, a glass sidebar and four sections (Controls, Containers, Displays
and an interactive Glass lab), a light/dark toggle, a rendering-style picker and `Tune…` panel for the active style,
a status line with the renderer tier and style, and `--dark`, `--cpu`, `--style NAME`, `--section NAME` and
`--shot PATH`. See [Tools](../docs/tools.md#demo-app) for the options.

`media_player`, `weather`, `settings` and `photo_viewer` use the CPU tier (`use_gpu=False`) so their screenshots match
anywhere; drop that argument to draw them on the GPU. `calculator`, `todo` and `music` use `GlassSurface` and run on
the GPU tier when available, with `--cpu` to force the CPU fallback. Screenshots are 2x because `--shot` sets
`QT_SCALE_FACTOR=2`.
`qml_glass.py --gpu` needs a GPU Qt Quick backend (on macOS run with `QT_QPA_PLATFORM=cocoa`, and `QSG_RENDER_LOOP=basic`
for `--shot`, since `grabWindow` hangs in the threaded render loop).
