# Borosilicate

Liquid glass for Qt (PySide6): a glass pane that refracts the backdrop through a rounded bevel (Snell's law, per-channel
dispersion, rim light, tint, blur) with a **GPU shader** (OpenGL 4.1 core) and a **CPU fallback** (numpy, plus optional
C and Rust kernels). Ships a `GlassView` widget, an interactive playground, and the checker renderer.

Split out from LevityDash devtools so it can be installed and used on its own.

## Install

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
# optional native macOS glass engine in the playground:
.venv/bin/pip install -e '.[native]'
```

For a checkout without installing: run `python examples/playground.py --engine gpu`.

## Use from PySide6

```python
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication
from borosilicate import GlassView

app = QApplication([])
view = GlassView(merge=True)                         # optional backdrop=QImage('bg.png')
view.resize(900, 600)
style = {'style': 'liquid', 'look': 'thin'}         # or 'frost', a Glass, or a spec dict
view.addPane(QRectF(40, 40, 260, 200), style, radius=40)
view.addPane(QRectF(318, 40, 200, 200), style, radius=40)   # within 80 px -> merges with merge=True
view.show()
app.exec()
```

`GlassView` draws its own backdrop (a QImage/path, or the built-in checker grid when none is given) and the panes over
it: GPU when an OpenGL 4.1 core context can be created, CPU otherwise (`use_gpu=False` to force CPU). Panes are in
logical widget coordinates and can be dragged with the mouse (`interactive=False` to disable). Add panes with
`addPane(rect, style, radius, squircle, name)`; remove with `removePane(pane)` / `clearPanes()`.

Qt properties: `merge` (bool; smooth-min nearby liquid panes of the same style into one blob, off by default),
`mergeDistance` (float, logical px, default 80), `interactive` (bool). Access them from Python or QSS
(`qproperty-merge: true`).

Other API: `Glass`, `decode(spec)`, `render(ground, x, y, w, h, radius, glass, squircle)` (CPU face for your own
painting), `edgeTable(edge)`, `decodeEdge`, `GlassPane`. `GlassView.gpu_active` says which tier drew it. Qt widgets
share one `QApplication`; call `borosilicate.gpu.useCoreProfile()` before creating the app if you build other
QOpenGLWidgets that need 4.1.

## Playground

```sh
.venv/bin/python examples/playground.py --engine gpu      # or rust | c | numpy | native
.venv/bin/python examples/playground.py --shot out.png    # render to a PNG
```

One engine per window (`--engine`): GPU shader, CPU Rust/C/numpy kernels, and macOS native `NSGlassEffectView` (demo
only). "Open in…" starts a second window with the same cards (`--state` JSON). Live sliders cover every glass
parameter; the edge list and spline editor edit the bevel cross-section. The default layout includes a **metaball**
cluster (three round liquid cards 8 px apart) and turns the merge checkbox on; the add-menu look **metaball** spawns
another trio.

The optional Rust kernel crate is in `rust/borosilicate_kernel/` (`cd rust/borosilicate_kernel && maturin develop`); without it the C
kernel (a `cc` compiler, compiled on first use) or numpy is used.

## Tests

```sh
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests
```

`tests/test_glass_rust.py` is skipped unless the `borosilicate_kernel` Rust extension is importable.

## Layout

- `src/borosilicate/model.py` — Qt-free glass model: `Glass`, `decode`, edges/Snell tables, CPU `render`
- `src/borosilicate/native/` — C kernels + ctypes loader; `rust/borosilicate_kernel/` — Rust kernel crate
- `src/borosilicate/gpu.py` — GPU shaders; per-card pass and merged groups via pairwise polynomial smooth-min
  (`uK[64]`)
- `src/borosilicate/widgets.py` — `GlassView`, `GlassPane`, image helpers
- `src/borosilicate/checker.py` — detailed checker grid + standalone renderer (`examples/checker.py`)
- `src/borosilicate/playground.py` + `curve_editor.py` — the interactive playground
- `examples/` — playground and checker launchers
- `docs/glass-merge.md` — how macOS merges glass panes and our merge design (from LevityDash task 25)

## Status / limits

- GPU tier currently uses `QOpenGLWidget` GLSL 4.1 core (macOS Metal via Qt's GL, works on Apple silicon); a Qt RHI
  (`QRhiWidget` → Metal/Vulkan/D3D) renderer is the planned port so it is not tied to OpenGL.
- No `QGraphicsEffect`, QML module or `QProxyStyle` yet — `GlassView`/`GlassPane` are the supported widgets.
- CPU tier ignores GPU-only settings (`blur-rim`, `blur-falloff`, `fill`, `vibrancy`, `edge-bleed`).
- Name: Borosilicate (`import borosilicate`); licence not yet finalized.
