# Glass windows: `GlassWindow`

```python
import borosilicate as pyrex   # pyrex.GlassWindow, pyrex.makeGlassWindow
```

`GlassWindow(QWidget)` is a top-level window whose backdrop is the desktop itself, blurred by the OS compositor. The
app cannot see the blurred pixels, so this is frost, not refraction: `GlassWindow` draws Borosilicate's tint wash,
rim light, sheen and hairline over the compositor's backdrop, and the controls inside draw their own faces as usual.

```python
from PySide6.QtWidgets import QApplication
import borosilicate as pyrex

app = QApplication([])
app.setStyle(pyrex.GlassStyle())
window = pyrex.GlassWindow(material='acrylic', radius=24)
window.resize(720, 440)
search = pyrex.GlassSearchField(window)
button = pyrex.GlassPushButton('Continue', window, variant='filled')
window.show()
app.exec()
```

## API

```python
GlassWindow(parent=None, *, material='acrylic', tint=None, rim=True, radius=16.0, squircle=True,
            frameless=False, backdrop=None, refract=False)
```

| argument | meaning |
|---|---|
| `parent` | Optional parent widget; a `GlassWindow` is normally a top-level window with no parent. |
| `material` | `'acrylic'` (default) asks for blurred desktop behind the window: DWM transient acrylic on Windows 11, blur on Wayland and KDE X11. `'mica'` asks for DWM's main window backdrop on Windows (wallpaper tint, not blur); on Wayland and KDE X11 it uses the same blur path. `'none'` makes no compositor request and uses the painted fallback. |
| `tint` | A `QColor` or colour string for the wash over the backdrop. If it has full alpha the wash uses 10% in a dark palette and 22% in a light one; an explicit alpha is kept. `None` picks a white wash of 22/255 in dark appearance and 70/255 in light. |
| `rim` | Draw the rim light, sheen and hairline along the rounded window edge (default `True`). |
| `radius` | Corner radius in logical pixels for the painted face and rim (default 16). |
| `squircle` | Continuous-curvature corners for the painted face (default `True`). |
| `frameless` | Add `Qt.FramelessWindowHint` (default `False`; the native window frame is kept otherwise). |
| `backdrop` | A `QImage`, image path or `None` for the opaque painted fallback. Ignored while a compositor path is active. A null image or unreadable path raises `ValueError`; another type raises `TypeError`. |
| `refract` | Level 2 opt-in experiment; not implemented in this change. `True` raises `NotImplementedError`. |

### Methods and properties

| member | what it does |
|---|---|
| `backdropMode` (property, Qt `str` property) | The active path: `'acrylic'`, `'mica'`, `'wayland-blur'`, `'kde-x11-blur'` or `'painted'`. |
| `backdropReason` (property, Qt `str` property) | One short phrase saying why that path was chosen. |
| `material` (property, Qt `str` property) | The requested material: `'acrylic'`, `'mica'` or `'none'`. Assigning it calls `setMaterial`. |
| `setMaterial(material)` | Change the material. Reapplies the compositor request while the window is visible; raises `ValueError` for an unknown name. |
| `setBackdrop(source)` | Change the painted fallback image (`QImage`, path or `None` for the built-in grid). |
| `grabImage(scale=1.0)` | Render the window to a `QImage` at `scale` times its logical size; works offscreen. |
| `backdropModeChanged(str)` (signal) | Emitted when the active backdrop path changes, for example when a compositor revokes blur at runtime. |

`makeGlassWindow(widget=None, *, material='acrylic', tint=None, rim=True, **kwargs)` is a convenience factory: it
creates a `GlassWindow` and, when `widget` is given, places it in the window's layout. A `GlassSurface` nested inside
a `GlassWindow` still draws its own opaque backdrop; put controls directly in the `GlassWindow`, or use a
`GlassSurface` over an explicit backdrop when you want refraction.

### Window attributes

- `WA_TranslucentBackground` is set on the window so a compositor backdrop can show through, with `autoFillBackground`
  off. The painted fallback fills the whole window opaquely, so nothing turns see-through when no compositor path is
  available.
- On Windows 11, `DWMWA_WINDOW_CORNER_PREFERENCE` asks DWM for rounded corners (`DWMWCP_ROUND`); the painted rim
  follows the same `radius`/`squircle` outline.
- A window created for a show-without-focus harness (examples, screenshots) should set `WA_ShowWithoutActivating` and
  `WindowDoesNotAcceptFocus` on the widget; the `examples/glass_window.py` window does.

## Compositor paths (level 1)

`GlassWindow` chooses a path when it is first shown (or when `setMaterial` changes while shown). It only calls public,
documented OS APIs and never private compositor hooks or undocumented DWM attributes.

### Windows 11 (build 22621+)

1. `DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE = 38, ...)` with `DWMSBT_TRANSIENTWINDOW = 3` for acrylic
   or `DWMSBT_MAINWINDOW = 2` for mica. `DWMSBT_AUTO` is never used.
2. Best effort: `DWMWA_USE_IMMERSIVE_DARK_MODE = 20` to match the palette's appearance and
   `DWMWA_WINDOW_CORNER_PREFERENCE = 33` with `DWMWCP_ROUND = 2`.
3. `DwmExtendFrameIntoClientArea(hwnd, MARGINS(-1, -1, -1, -1))` so the backdrop covers the client area.

Calls go through `ctypes.windll.dwmapi` with `hwnd = int(window.winId())`. On Windows 10 or an earlier Windows 11
build, or if a call fails, the window uses the painted fallback and records the reason. `backdropMode` is `'acrylic'`
or `'mica'` on success.

### Wayland (Linux)

The standard protocol is `ext-background-effect-v1` (wayland-protocols, testing phase), supported by KDE Plasma 6.7,
GNOME 51 (Mutter) and niri 26.04; a compositor advertises the blur capability and may revoke it at runtime.

Qt does not expose this protocol, so Borosilicate includes a small native shim in `src/borosilicate/native/`:

- `ext-background-effect-v1.xml` is the protocol XML (MIT licence, copyright notice included in the file).
- `wayland_background.c` binds `wl_compositor` and `ext_background_effect_manager_v1` on Qt's own Wayland display
  and listens for `capabilities`. When the blur capability is advertised it creates
  `ext_background_effect_surface_v1` for the window's `wl_surface` and sets the blur region to the whole window rect.
  It never reads the Wayland socket or blocks: callbacks run from Qt's normal event dispatch.
- On first use the shim is generated with `wayland-scanner client-header` and `wayland-scanner private-code`, compiled
  as a C99 shared library against `libwayland-client`, cached in the same user cache folder as the native CPU kernels,
  and loaded with `ctypes`. `BOROSILICATE_NATIVE=0` disables it. `WAYLAND_SCANNER` and `CC` override the tools found
  on `PATH`; `pkg-config` supplies `wayland-client` compiler and link flags when present. If `wayland-scanner`, a C
  compiler or the wayland-client headers are missing, the build fails and the window falls back to the painted
  backdrop with that reason.
- The Python side gets the display from `QGuiApplication.nativeInterface()` (the wayland application interface's
  `display()` method) and the window's `wl_surface` from `QWindow.winId()`, which is the surface pointer on the
  Wayland platform plugin.
- The blur region is set to `(0, 0, width, height)` in logical window coordinates and updated on every resize. The
  protocol applies the pending region on the next `wl_surface.commit`; Qt commits while painting.
- A `capabilities` event without the blur bit falls back to `'painted'` with a `RuntimeWarning`; a later event that
  advertises blur again restores `'wayland-blur'`. `backdropModeChanged` reports both transitions.

`backdropMode` is `'wayland-blur'` when the compositor advertises and accepts blur.

### KDE Plasma on X11

With Qt's `xcb` platform and KDE Plasma (`_NET_WM_NAME` on the `_NET_SUPPORTING_WM_CHECK` window names KWin or KDE;
if the WM name cannot be read, the desktop environment variables are checked as a fallback), `GlassWindow` checks that
a compositing manager owns the `_NET_WM_CM_S<n>` selection and sets `_KDE_NET_WM_BLUR_BEHIND_REGION` on the window:

- property type `CARDINAL`, format 32, zero elements, which KWin treats as "blur the whole window";
- set through `ctypes` calls into `libX11` on a short-lived connection, then flushed.

Other X11 window managers, a missing compositing manager or a failed property set use the painted fallback with the
reason. `backdropMode` is `'kde-x11-blur'`.

### Painted fallback

Where none of the paths applies (other platforms and window managers, offscreen Qt, a missing compiler or XML
scanner, a DWM failure, a revoked Wayland capability, `material='none'`), the window is opaque and paints its
`backdrop` image or a built-in grid with a soft gradient and concentric guides. Borosilicate draws the same tint,
rim, sheen and hairline over it. It logs one line as a `RuntimeWarning` naming the path and the reason; the line is
not repeated when the window is hidden and shown again.

```python
import borosilicate as pyrex

window = pyrex.GlassWindow(backdrop='paper.png')   # painted fallback backdrop
window.resize(720, 440)
window.show()
print(window.backdropMode, '//', window.backdropReason)
```

## Controls inside a glass window

Over a compositor backdrop there is no ground image for the glass model to refract. `GlassStyle` detects a
`GlassWindow` ancestor whose `backdropMode` is not `'painted'` and gives its controls a flat synthetic ground, so
their faces are frosted (tint, rim, sheen) without refraction. The faces are built on the CPU `GlassStyle` path;
a `GlassSurface` or `GlassView` nested in the window still paints its own opaque ground with refraction. For
refracting controls over a picture, use a `GlassSurface` / `GlassView` with a backdrop; for a native desktop glass
window, put the `Glass*` controls straight in `GlassWindow`.

## Limits

- Level 1 is frost, not refraction: the app never sees the pixels behind the window. The compositor chooses the blur
  shape and amount.
- macOS and other platforms without one of the supported compositor paths use the painted fallback (native desktop
  glass is out of scope there).
- The compositor may ignore or style the blur differently from a Borosilicate pane; the window's tint, rim and
  hairline are drawn by Borosilicate, not the OS.
- `GlassWindow` does not host `GlassView` panes on a GPU layer over the compositor ground.

## Verification

Unit tests in `tests/test_glass_window.py` mock the platform calls and run offscreen on any machine: DWM attribute
values and failure paths, Wayland pointer/shim/event handling (ready, resize region, capability revocation and
restore, unavailable), KDE X11 property and compositor checks, platform detection, the painted fallback and its
single warning, the flat control ground, and `examples/glass_window.py --shot`.

The real compositor calls cannot be verified in a unit test: showing the effect needs a Windows 11 machine or VM,
a Wayland compositor that implements `ext-background-effect-v1` (for example KDE Plasma 6.7, GNOME 51 or niri), and
KDE Plasma on X11. The implementation follows the public API documentation, but screenshots and confirmation of the
visual result on those desktops are still required; until then treat `'acrylic'`, `'mica'`, `'wayland-blur'` and
`'kde-x11-blur'` as implemented and mocked-tested, not visually verified.

## Level 2: desktop refraction (opt-in experiment)

Status: **not built and not measured**. No Windows, Wayland or X11 desktop was available to test the capture
assumption, and no results are claimed.

- Windows plan: `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` (Windows 10 2004+) to hide our own window,
  then Windows Graphics Capture (`Windows.Graphics.Capture`) of the monitor cropped to the window. The assumption
  that a monitor capture with our window excluded shows what is underneath is untested; it must be verified first.
  Borderless capture needs the user's consent (`GraphicsCaptureAccess.RequestAccessAsync(Borderless)` and the
  `graphicsCaptureWithoutBorder` capability); the `IGraphicsCaptureSession3` cast that skips consent must not be
  used.
- Linux X11 plan: capture the root window under ours with XComposite/XShm, excluding our window.
- Linux Wayland: only through the xdg-desktop-portal ScreenCast API (PipeWire), with a consent dialog and indicator;
  the window cannot exclude itself, so a feedback loop is likely. Document as unsupported unless a clean path exists.
- No capture latency, GPU time, CPU time or drag-lag numbers are reported here. `GlassWindow(refract=True)` raises
  `NotImplementedError` rather than falling back silently.
- Recommendation: before building capture, answer the Windows exclusion test on a real Windows 11 machine (does a
  monitor capture with `WDA_EXCLUDEFROMCAPTURE` on our own window show what is underneath, without a border?).
  Until that is answered, do not ship level 2.
