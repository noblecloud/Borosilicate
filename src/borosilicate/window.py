"""A top-level glass window: the OS compositor blurs what is behind it (level 1).

`GlassWindow` asks the desktop compositor for a blurred backdrop behind the window and draws Borosilicate's tint
wash, rim light, sheen and hairline over it. The compositor blurs the desktop and other windows; the app never sees
those pixels, so this is frost, not refraction.

Supported compositor paths, all through public, documented APIs:

* Windows 11 build 22621+: DWM system backdrop (`DWMWA_SYSTEMBACKDROP_TYPE`, transient acrylic or mica), dark mode,
  rounded corners and an extended client frame.
* Linux Wayland: `ext-background-effect-v1` through a small native shim built from the bundled protocol XML with
  `wayland-scanner`, listening for the blur capability and falling back if the compositor revokes it.
* KDE Plasma on X11: the `_KDE_NET_WM_BLUR_BEHIND_REGION` window property with a compositing window manager.

Where none applies the window is opaque and paints its backdrop (a QImage/path or a built-in grid), so nothing
breaks; one line says which path was taken and why. `backdropMode` reports `'acrylic'`, `'mica'`, `'wayland-blur'`,
`'kde-x11-blur'` or `'painted'`.

Controls inside a compositor-backed `GlassWindow` have no ground image to refract: `GlassStyle` gives them flat
frosted CPU faces instead. Use `GlassView` / `GlassSurface` over an explicit backdrop for refraction.

macOS is out of scope for this feature (level 1 falls back to the painted backdrop there). Level 2 (capturing the
screen behind the window to refract it) is an opt-in experiment and is not implemented in this change.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import sys
import warnings

from PySide6.QtCore import Property, QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ._ink import roundedPath, specularRim
from .palette import isDark, role, withAlpha
from .widgets import _loadImage

__all__ = ('GlassWindow', 'makeGlassWindow', 'WINDOW_MATERIALS', 'BACKDROP_MODES')

_log = logging.getLogger(__name__)

#: Material names accepted by `GlassWindow(material=...)`.
WINDOW_MATERIALS = ('acrylic', 'mica', 'none')
#: Values reported by `backdropMode`.
BACKDROP_MODES = ('acrylic', 'mica', 'wayland-blur', 'kde-x11-blur', 'painted')

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMSBT_MAINWINDOW = 2
_DWMSBT_TRANSIENTWINDOW = 3
_DWMWCP_ROUND = 2
_WINDOWS_MIN_BUILD = 22621

_WL_EVENT_READY = 1
_WL_EVENT_UNAVAILABLE = 2
_WL_EVENT_CAPABILITIES = 3
_WL_BLUR_CAPABILITY = 1
_WL_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32)

_KDE_BLUR_PROPERTY = '_KDE_NET_WM_BLUR_BEHIND_REGION'


def _platformKind() -> str:
	"""Which supported compositor family this process is running on: windows, wayland, x11 or other."""
	app = QGuiApplication.instance()
	name = app.platformName().lower() if app is not None else ''
	if name in ('offscreen', 'minimal'):
		return 'other'
	if sys.platform == 'win32':
		return 'windows'
	if sys.platform.startswith('linux'):
		if name.startswith('wayland'):
			return 'wayland'
		if name.startswith('xcb'):
			return 'x11'
	return 'other'


def _platformName() -> str:
	app = QGuiApplication.instance()
	try:
		return app.platformName() if app is not None else 'none'
	except Exception:  # noqa: BLE001
		return 'unknown'


# --- Windows 11 DWM ---------------------------------------------------------------------------------------------

class _Margins(ctypes.Structure):
	_fields_ = [('cxLeftWidth', ctypes.c_int), ('cxRightWidth', ctypes.c_int),
	            ('cyTopHeight', ctypes.c_int), ('cyBottomHeight', ctypes.c_int)]


class _WindowsDwm:
	"""Thin ctypes wrapper around the documented dwmapi calls used for a system backdrop."""

	def __init__(self):
		try:
			dwm = ctypes.windll.dwmapi  # type: ignore[attr-defined]
		except AttributeError as error:
			raise OSError('dwmapi is not available') from error
		dwm.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
		dwm.DwmSetWindowAttribute.restype = ctypes.c_long
		dwm.DwmExtendFrameIntoClientArea.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Margins)]
		dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
		self._dwm = dwm

	def setAttribute(self, hwnd: int, attribute: int, value: int) -> int:
		data = ctypes.c_int(int(value))
		result = self._dwm.DwmSetWindowAttribute(ctypes.c_void_p(int(hwnd)), int(attribute),
		                                         ctypes.byref(data), ctypes.sizeof(data))
		return int(result)

	def extendFrame(self, hwnd: int) -> int:
		margins = _Margins(-1, -1, -1, -1)
		result = self._dwm.DwmExtendFrameIntoClientArea(ctypes.c_void_p(int(hwnd)), ctypes.byref(margins))
		return int(result)


def _windowsBuild() -> int:
	try:
		version = sys.getwindowsversion()  # type: ignore[attr-defined]
		return int(version.build)
	except Exception:  # noqa: BLE001
		return 0


def _applyWindowsBackdrop(hwnd: int, material: str = 'acrylic', dark: bool = False, *, api=None,
                          build: int | None = None) -> tuple[bool, str]:
	"""Apply the Windows 11 DWM system backdrop to `hwnd`; returns (ok, reason)."""
	hwnd = int(hwnd or 0)
	if not hwnd:
		return False, 'native window handle unavailable'
	if material not in ('acrylic', 'mica'):
		return False, f'material {material!r} has no Windows system backdrop'
	if build is None:
		build = _windowsBuild()
	if build < _WINDOWS_MIN_BUILD:
		return False, f'Windows 11 build {_WINDOWS_MIN_BUILD}+ is needed for a system backdrop (build {build or "unknown"})'
	if api is None:
		try:
			api = _WindowsDwm()
		except Exception as error:  # noqa: BLE001
			return False, f'DWM is unavailable ({error})'
	try:
		backdrop = _DWMSBT_TRANSIENTWINDOW if material == 'acrylic' else _DWMSBT_MAINWINDOW
		result = api.setAttribute(hwnd, _DWMWA_SYSTEMBACKDROP_TYPE, backdrop)
		if result != 0:
			return False, f'DwmSetWindowAttribute(system backdrop) failed (HRESULT {result:#x})'
		# Best effort: match the appearance and ask for rounded corners; the backdrop works without these.
		api.setAttribute(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
		api.setAttribute(hwnd, _DWMWA_WINDOW_CORNER_PREFERENCE, _DWMWCP_ROUND)
		result = api.extendFrame(hwnd)
		if result != 0:
			return False, f'DwmExtendFrameIntoClientArea failed (HRESULT {result:#x})'
	except Exception as error:  # noqa: BLE001
		return False, f'DWM call failed ({error})'
	return True, ''


# --- Linux X11 (KDE Plasma) -------------------------------------------------------------------------------------

class _X11Api:
	"""ctypes wrapper around the small libX11 surface needed for the KDE blur property."""

	def __init__(self, library):
		self._lib = library

	@classmethod
	def load(cls):
		name = ctypes.util.find_library('X11') or 'libX11.so.6'
		try:
			library = ctypes.CDLL(name)
		except OSError as error:
			raise OSError(f'libX11 is unavailable ({error})') from error
		c_void, c_ulong, c_int, c_long = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long
		library.XOpenDisplay.argtypes = [ctypes.c_char_p]
		library.XOpenDisplay.restype = c_void
		library.XCloseDisplay.argtypes = [c_void]
		library.XCloseDisplay.restype = c_int
		library.XDefaultRootWindow.argtypes = [c_void]
		library.XDefaultRootWindow.restype = c_ulong
		library.XDefaultScreen.argtypes = [c_void]
		library.XDefaultScreen.restype = c_int
		library.XInternAtom.argtypes = [c_void, ctypes.c_char_p, c_int]
		library.XInternAtom.restype = c_ulong
		library.XGetSelectionOwner.argtypes = [c_void, c_ulong]
		library.XGetSelectionOwner.restype = c_ulong
		library.XChangeProperty.argtypes = [c_void, c_ulong, c_ulong, c_ulong, c_int, c_int, c_void, c_int]
		library.XChangeProperty.restype = c_int
		library.XFlush.argtypes = [c_void]
		library.XFlush.restype = c_int
		library.XGetWindowProperty.argtypes = [c_void, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong,
		                                       ctypes.POINTER(c_ulong), ctypes.POINTER(c_int),
		                                       ctypes.POINTER(c_ulong), ctypes.POINTER(c_ulong),
		                                       ctypes.POINTER(c_void)]
		library.XGetWindowProperty.restype = c_int
		library.XFree.argtypes = [c_void]
		library.XFree.restype = c_int
		return cls(library)

	def openDisplay(self) -> int:
		pointer = self._lib.XOpenDisplay(None)
		return int(pointer) if pointer else 0

	def closeDisplay(self, display: int) -> None:
		self._lib.XCloseDisplay(ctypes.c_void_p(int(display)))

	def defaultScreen(self, display: int) -> int:
		return int(self._lib.XDefaultScreen(ctypes.c_void_p(int(display))))

	def rootWindow(self, display: int) -> int:
		return int(self._lib.XDefaultRootWindow(ctypes.c_void_p(int(display))))

	def atom(self, display: int, name: str) -> int:
		return int(self._lib.XInternAtom(ctypes.c_void_p(int(display)), name.encode('utf-8'), 0))

	def selectionOwner(self, display: int, name: str) -> int:
		atom = self.atom(display, name)
		return int(self._lib.XGetSelectionOwner(ctypes.c_void_p(int(display)), ctypes.c_ulong(atom)))

	def _property(self, display: int, window: int, name: str, length: int = 64):
		atom = self.atom(display, name)
		actual_type = ctypes.c_ulong()
		actual_format = ctypes.c_int()
		nitems = ctypes.c_ulong()
		bytes_after = ctypes.c_ulong()
		data = ctypes.c_void_p()
		status = self._lib.XGetWindowProperty(ctypes.c_void_p(int(display)), ctypes.c_ulong(int(window)),
		                                      ctypes.c_ulong(atom), 0, length, 0, 0,
		                                      ctypes.byref(actual_type), ctypes.byref(actual_format),
		                                      ctypes.byref(nitems), ctypes.byref(bytes_after),
		                                      ctypes.byref(data))
		if status != 0 or not data.value or not nitems.value:
			if data.value:
				self._lib.XFree(data)
			return None
		try:
			count = int(nitems.value)
			if actual_format.value == 8:
				return bytes(ctypes.string_at(data, count))
			if actual_format.value == 32:
				values = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
				return [int(values[i]) for i in range(count)]
			return None
		finally:
			self._lib.XFree(data)

	def wmName(self, display: int) -> str:
		root = self.rootWindow(display)
		support = self._property(display, root, '_NET_SUPPORTING_WM_CHECK')
		if not isinstance(support, list) or not support:
			return ''
		value = self._property(display, int(support[0]), '_NET_WM_NAME')
		if isinstance(value, bytes):
			return value.decode('utf-8', 'replace')
		return ''

	def setBlurProperty(self, display: int, window: int, name: str = _KDE_BLUR_PROPERTY) -> bool:
		atom = self.atom(display, name)
		cardinal = self.atom(display, 'CARDINAL')
		empty = ctypes.c_ulong(0)
		# An empty CARDINAL array means the whole window.
		status = self._lib.XChangeProperty(ctypes.c_void_p(int(display)), ctypes.c_ulong(int(window)),
		                                   ctypes.c_ulong(atom), ctypes.c_ulong(cardinal), 32, 0,
		                                   ctypes.byref(empty), 0)
		return status != 0

	def flush(self, display: int) -> None:
		self._lib.XFlush(ctypes.c_void_p(int(display)))


class _X11Blur:
	"""KDE Plasma on X11: set `_KDE_NET_WM_BLUR_BEHIND_REGION` when a compositing manager is running."""

	def __init__(self, api=None):
		self._api = api

	def _load(self):
		if self._api is None:
			self._api = _X11Api.load()
		return self._api

	@staticmethod
	def _isKde(api, display: int) -> bool:
		try:
			name = (api.wmName(display) or '').lower()
		except Exception:  # noqa: BLE001
			name = ''
		if name:
			return 'kwin' in name or 'kde' in name
		env = ' '.join(os.environ.get(key, '') for key in ('XDG_CURRENT_DESKTOP', 'KDE_FULL_SESSION', 'DESKTOP_SESSION'))
		env = env.lower()
		return 'kde' in env or 'plasma' in env

	def apply(self, window) -> tuple[bool, str]:
		hwnd = int(window or 0)
		if not hwnd:
			return False, 'X11 window id unavailable'
		try:
			api = self._load()
		except Exception as error:  # noqa: BLE001
			return False, str(error)
		display = 0
		try:
			display = api.openDisplay()
			if not display:
				return False, 'could not open the X display'
			if not self._isKde(api, display):
				return False, 'window manager is not KDE Plasma'
			screen = api.defaultScreen(display)
			if not api.selectionOwner(display, f'_NET_WM_CM_S{screen}'):
				return False, 'no compositing window manager is running'
			if not api.setBlurProperty(display, hwnd, _KDE_BLUR_PROPERTY):
				return False, f'could not set {_KDE_BLUR_PROPERTY}'
			api.flush(display)
			return True, ''
		except Exception as error:  # noqa: BLE001
			return False, f'X11 call failed ({error})'
		finally:
			if display:
				try:
					api.closeDisplay(display)
				except Exception:  # noqa: BLE001
					pass


# --- Linux Wayland (ext-background-effect-v1) ------------------------------------------------------------------

def _waylandPointers(window) -> tuple[int, int, str]:
	"""The application's wl_display and the window's wl_surface, or zeros with a reason."""
	app = QGuiApplication.instance()
	if app is None:
		return 0, 0, 'no QGuiApplication'
	interface = None
	try:
		native = getattr(app, 'nativeInterface', None)
		interface = native() if callable(native) else None
	except Exception as error:  # noqa: BLE001
		return 0, 0, f'Qt Wayland native interface is unavailable ({error})'
	display = 0
	try:
		if interface is not None and hasattr(interface, 'display'):
			display = int(interface.display() or 0)
	except Exception:  # noqa: BLE001
		display = 0
	if not display:
		return 0, 0, 'Qt Wayland native interface (wl_display) is unavailable'
	surface = 0
	try:
		# On Wayland QWindow::winId() is the wl_surface pointer for the platform window.
		surface = int(window.winId() or 0)
	except Exception:  # noqa: BLE001
		surface = 0
	if not surface:
		return 0, 0, 'Wayland wl_surface is unavailable'
	return display, surface, ''


def _loadWaylandShim():
	try:
		from .native import wayland as wayland_native
	except Exception as error:  # noqa: BLE001
		return None, f'Wayland shim module is unavailable ({error})'
	library = wayland_native.shim()
	if library is None:
		return None, wayland_native.shimError() or 'Wayland shim is unavailable'
	return library, ''


class _WaylandBlur:
	"""One ext-background-effect-v1 session on Qt's Wayland display and window surface."""

	def __init__(self, window, onEvent):
		self._window = window
		self._onEvent = onEvent
		self._lib = None
		self._handle = 0
		self._callback = None
		self._closed = False

	def start(self) -> tuple[bool, str]:
		display, surface, error = _waylandPointers(self._window)
		if error:
			return False, error
		library, error = _loadWaylandShim()
		if library is None:
			return False, error
		self._lib = library
		callback = _WL_CALLBACK(self._dispatch)
		self._callback = callback   # keep the ctypes callback alive for the session
		try:
			handle = library.bsg_wl_create(ctypes.c_void_p(display), ctypes.c_void_p(surface),
			                               ctypes.cast(callback, ctypes.c_void_p), None)
		except Exception as error:  # noqa: BLE001
			return False, f'Wayland shim call failed ({error})'
		if not handle:
			self._lib = None
			self._callback = None
			return False, 'could not create the Wayland background effect handle'
		self._handle = int(handle)
		try:
			failed = int(library.bsg_wl_failed(ctypes.c_void_p(self._handle)) or 0)
		except Exception:  # noqa: BLE001
			failed = 1
		if failed:
			reason = self.error() or 'Wayland background effect failed to start'
			self.close()
			return False, reason
		return True, ''

	def _dispatch(self, handle, event, flags):
		if self._closed:
			return
		try:
			self._onEvent(int(event), int(flags), self.error())
		except Exception:  # noqa: BLE001 - never let an exception cross back into C
			_log.exception('GlassWindow: Wayland capability callback failed')

	def error(self) -> str:
		if not self._lib or not self._handle:
			return ''
		try:
			value = self._lib.bsg_wl_last_error(ctypes.c_void_p(self._handle))
			if isinstance(value, bytes):
				return value.decode('utf-8', 'replace')
			return str(value or '')
		except Exception:  # noqa: BLE001
			return ''

	def setRegion(self, x: int, y: int, width: int, height: int) -> bool:
		if self._closed or not self._lib or not self._handle:
			return False
		try:
			result = self._lib.bsg_wl_set_blur_region(ctypes.c_void_p(self._handle), int(x), int(y),
			                                         int(width), int(height))
			return int(result) == 0
		except Exception:  # noqa: BLE001
			return False

	def close(self) -> None:
		self._closed = True
		library, handle = self._lib, self._handle
		self._handle = 0
		self._lib = None
		if library and handle:
			try:
				library.bsg_wl_destroy(ctypes.c_void_p(handle))
			except Exception:  # noqa: BLE001
				pass
		self._callback = None


# --- GlassWindow ------------------------------------------------------------------------------------------------

def compositorGround(widget) -> bool:
	"""True when `widget` sits in a `GlassWindow` whose ground is the compositor's blurred backdrop."""
	try:
		window = widget.window() if widget is not None else None
		return isinstance(window, GlassWindow) and window.backdropMode != 'painted'
	except Exception:  # noqa: BLE001
		return False


class GlassWindow(QWidget):
	"""A top-level window with a compositor-blurred backdrop and Borosilicate's glass face over it.

	Args:
		parent: optional parent widget.
		material: `'acrylic'` (default; DWM transient blur on Windows, blur on Wayland/KDE X11), `'mica'` (wallpaper
			tint on Windows) or `'none'` (no compositor request; uses the painted fallback).
		tint: optional `QColor` or colour string for the wash over the backdrop. `None` picks a light wash for a
			light palette and a faint white one for a dark palette.
		rim: draw the rim light, sheen and hairline along the window edge (default True).
		radius: corner radius in logical pixels for the painted face and rounded outline (default 16).
		squircle: continuous-curvature corners for the painted face (default True).
		frameless: use a frameless window (default False; the native frame is kept otherwise).
		backdrop: `QImage`, image path or `None` for the painted fallback backdrop (ignored on a compositor path).
		refract: level 2 opt-in experiment; not implemented in this change, so `True` raises `NotImplementedError`.
	"""

	backdropModeChanged = Signal(str)

	def __init__(self, parent=None, *, material: str = 'acrylic', tint=None, rim: bool = True,
	             radius: float = 16.0, squircle: bool = True, frameless: bool = False, backdrop=None,
	             refract: bool = False):
		if refract:
			raise NotImplementedError('GlassWindow(refract=True): level 2 desktop capture is not implemented')
		key = str(material).strip().casefold()
		if key not in WINDOW_MATERIALS:
			raise ValueError(f'unknown material {material!r}; use acrylic, mica or none')
		if tint is not None:
			color = QColor(tint)
			if not color.isValid():
				raise ValueError(f'invalid tint colour {tint!r}')
		super().__init__(parent)
		self._material = key
		self._tint = QColor(tint) if tint is not None else None
		self._rim = bool(rim)
		self._radius = max(0.0, float(radius))
		self._squircle = bool(squircle)
		self._mode = 'painted'
		self._reason = 'the window has not been shown yet'
		self._source = None
		self._paintedImage = None
		self._paintedKey = None
		self._wl: _WaylandBlur | None = None
		self._wlFailed = False
		self._fallbackLogged = False
		self._closed = False
		self._refract = bool(refract)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
		self.setAutoFillBackground(False)
		if frameless:
			self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
		if backdrop is not None:
			self.setBackdrop(backdrop)

	# --- public API --------------------------------------------------------------------------------------------

	@property
	def backdropMode(self) -> str:
		"""The active backdrop path: `'acrylic'`, `'mica'`, `'wayland-blur'`, `'kde-x11-blur'` or `'painted'`."""
		return self._mode

	@property
	def backdropReason(self) -> str:
		"""A short explanation of why the current backdrop path was chosen."""
		return self._reason

	@property
	def material(self) -> str:
		return self._material

	def setMaterial(self, material: str):
		key = str(material).strip().casefold()
		if key not in WINDOW_MATERIALS:
			raise ValueError(f'unknown material {material!r}; use acrylic, mica or none')
		if key == self._material:
			return
		self._material = key
		self._cleanupWayland()
		if self.isVisible():
			self._applyBackdrop()

	def setBackdrop(self, source):
		"""Set the image painted in the opaque fallback from a `QImage`, path or `None` (the built-in grid)."""
		self._source = None if source is None else _loadImage(source)
		self._invalidatePainted()
		self.update()

	def grabImage(self, scale: float = 1.0) -> QImage:
		"""Render the whole window to a `QImage`, `scale` times its logical size. Works offscreen."""
		if not self.isVisible():
			self.show()
		app = QGuiApplication.instance()
		for _ in range(4):
			if app is not None:
				app.processEvents()
		image = self.grab().toImage()
		want = (round(self.width() * scale), round(self.height() * scale))
		if (image.width(), image.height()) != want:
			image = image.scaled(*want, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		image.setDevicePixelRatio(1.0)
		return image

	# --- backdrop selection ------------------------------------------------------------------------------------

	def _setMode(self, mode: str, reason: str):
		changed = mode != self._mode
		self._mode = mode
		self._reason = reason
		if mode != 'painted':
			self._fallbackLogged = False
		if changed:
			self.backdropModeChanged.emit(mode)
			self._refreshChildren()
		self.update()

	def _fallback(self, reason: str):
		changed = self._mode != 'painted'
		self._mode = 'painted'
		self._reason = reason
		if not self._fallbackLogged:
			self._fallbackLogged = True
			warnings.warn(f'GlassWindow: using the painted backdrop ({reason})', RuntimeWarning, stacklevel=3)
		if changed:
			self.backdropModeChanged.emit(self._mode)
			self._refreshChildren()
		self.update()

	def _refreshChildren(self):
		"""Repaint child glass faces when the ground changes between compositor and painted."""
		try:
			for child in self.findChildren(QWidget):
				child.update()
		except RuntimeError:
			pass

	def _cleanupWayland(self):
		if self._wl is not None:
			self._wl.close()
			self._wl = None

	def _onWaylandEvent(self, event: int, flags: int, error: str):
		if self._closed:
			return
		if event == _WL_EVENT_READY:
			self._setMode('wayland-blur', 'Wayland ext-background-effect-v1 blur')
			self._updateWaylandRegion()
			_log.info('GlassWindow: backdrop mode wayland-blur (Wayland ext-background-effect-v1)')
		elif event == _WL_EVENT_UNAVAILABLE:
			self._fallback(error or 'Wayland compositor does not support background blur')
		elif event == _WL_EVENT_CAPABILITIES:
			if flags & _WL_BLUR_CAPABILITY:
				if self._mode != 'wayland-blur' and self._material != 'none':
					self._setMode('wayland-blur', 'Wayland compositor advertised blur')
					self._updateWaylandRegion()
			elif self._mode == 'wayland-blur':
				self._fallback('Wayland compositor revoked the blur capability')

	def _updateWaylandRegion(self):
		if self._wl is None:
			return
		self._wl.setRegion(0, 0, max(0, self.width()), max(0, self.height()))

	def _applyBackdrop(self):
		if self._closed:
			return
		if self._material == 'none':
			self._fallback("material is 'none'")
			return
		kind = _platformKind()
		if kind == 'windows':
			ok, reason = _applyWindowsBackdrop(int(self.winId() or 0), self._material, isDark(self))
			if ok:
				mode = 'mica' if self._material == 'mica' else 'acrylic'
				self._setMode(mode, 'Windows 11 DWM system backdrop')
				_log.info('GlassWindow: backdrop mode %s (Windows 11 DWM system backdrop)', mode)
			else:
				self._fallback(reason)
			return
		if kind == 'wayland':
			if self._wl is None and not self._wlFailed:
				wl = _WaylandBlur(self, self._onWaylandEvent)
				ok, reason = wl.start()
				if not ok:
					self._wlFailed = True
					self._fallback(reason)
					return
				self._wl = wl
				self._updateWaylandRegion()
			if self._wl is not None and self._mode == 'wayland-blur':
				self._updateWaylandRegion()
			return
		if kind == 'x11':
			ok, reason = _X11Blur().apply(int(self.winId() or 0))
			if ok:
				self._setMode('kde-x11-blur', 'KDE Plasma X11 _KDE_NET_WM_BLUR_BEHIND_REGION')
				_log.info('GlassWindow: backdrop mode kde-x11-blur (KDE Plasma X11 blur property)')
			else:
				self._fallback(reason)
			return
		self._fallback(f'platform {_platformName()!r} has no compositor backdrop for native desktop glass')

	# --- painting ----------------------------------------------------------------------------------------------

	def _invalidatePainted(self):
		self._paintedImage = None
		self._paintedKey = None

	def _tintColor(self) -> QColor:
		dark = isDark(self)
		if self._tint is not None:
			color = QColor(self._tint)
			if color.alpha() == 255:
				color.setAlphaF(0.10 if dark else 0.22)
			return color
		return QColor(255, 255, 255, 22 if dark else 70)

	def _paintedBackdrop(self) -> QImage:
		dpr = float(self.devicePixelRatioF() or 1.0)
		w = max(1, int(round(self.width() * dpr)))
		h = max(1, int(round(self.height() * dpr)))
		key = (w, h, dpr, id(self._source))
		if self._paintedImage is not None and self._paintedKey == key:
			return self._paintedImage
		image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
		image.fill(QColor('#0a0c10'))
		painter = QPainter(image)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
		painter.scale(dpr, dpr)
		lw, lh = max(1.0, self.width()), max(1.0, self.height())
		if self._source is not None:
			painter.drawImage(QRectF(0, 0, lw, lh), self._source, QRectF(self._source.rect()))
		else:
			gradient = QLinearGradient(0, 0, lw, lh)
			gradient.setColorAt(0.0, QColor('#0c1220'))
			gradient.setColorAt(0.5, QColor('#121a2b'))
			gradient.setColorAt(1.0, QColor('#070a12'))
			painter.fillRect(QRectF(0, 0, lw, lh), gradient)
			step = 40.0
			major = 5
			painter.setPen(QPen(QColor(255, 255, 255, 38), 1.0))
			x = 0.0
			i = 0
			while x <= lw + 0.5:
				if i % major == 0:
					painter.setPen(QPen(QColor(255, 255, 255, 150), 1.5))
				else:
					painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
				painter.drawLine(int(round(x)), 0, int(round(x)), int(round(lh)))
				x += step
				i += 1
			y = 0.0
			i = 0
			while y <= lh + 0.5:
				if i % major == 0:
					painter.setPen(QPen(QColor(255, 255, 255, 150), 1.5))
				else:
					painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
				painter.drawLine(0, int(round(y)), int(round(lw)), int(round(y)))
				y += step
				i += 1
			# concentric guides, like the GlassView grid, give the fallback some structure to read
			cx, cy = lw / 2.0, lh / 2.0
			painter.setPen(QPen(QColor(120, 170, 255, 90), 1.0))
			for r in range(1, 6):
				rr = r * 70.0
				painter.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
		painter.end()
		self._paintedImage = image
		self._paintedKey = key
		return image

	def _paintGlass(self, painter: QPainter):
		rect = QRectF(self.rect())
		if rect.width() < 1 or rect.height() < 1:
			return
		radius = min(self._radius, min(rect.width(), rect.height()) / 2.0)
		path = roundedPath(rect, radius, self._squircle)
		dark = isDark(self)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		# Tint wash over the blurred desktop, clipped to the rounded pane.
		painter.save()
		painter.setClipPath(path)
		tint = self._tintColor()
		gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
		top = QColor(tint)
		top.setAlphaF(min(1.0, top.alphaF() * 1.15))
		bottom = QColor(tint)
		bottom.setAlphaF(bottom.alphaF() * 0.8)
		gradient.setColorAt(0.0, top)
		gradient.setColorAt(1.0, bottom)
		painter.fillRect(rect, gradient)
		if self._rim:
			# Sheen: a soft diagonal highlight across the upper part of the pane.
			sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left() + rect.width() * 0.55,
			                                                rect.top() + rect.height() * 0.55))
			sheen.setColorAt(0.0, QColor(255, 255, 255, 46 if dark else 70))
			sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
			painter.fillRect(rect, sheen)
		painter.restore()
		if self._rim:
			if dark:
				hairline = QColor(255, 255, 255, 34)
			else:
				hairline = QColor(0, 0, 0, 26)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QColor(hairline))
			painter.drawPath(path)
			specularRim(painter, rect, radius, strength=0.9, squircle=self._squircle)
		painter.restore()

	def paintEvent(self, event):
		if self._mode == 'painted':
			painter = QPainter(self)
			image = self._paintedBackdrop()
			painter.drawImage(QRectF(self.rect()), image)
			painter.end()
		painter = QPainter(self)
		self._paintGlass(painter)
		painter.end()

	# --- Qt events ---------------------------------------------------------------------------------------------

	def showEvent(self, event):
		super().showEvent(event)
		self._applyBackdrop()

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self._invalidatePainted()
		if self._wl is not None:
			self._updateWaylandRegion()
		self.update()

	def closeEvent(self, event):
		self._closed = True
		self._cleanupWayland()
		super().closeEvent(event)

	def event(self, event):
		if event.type() == QEvent.Type.Destroy and not self._closed:
			self._closed = True
			self._cleanupWayland()
		return super().event(event)

	# Qt properties ---------------------------------------------------------------------------------------------

	def _getBackdropModeProperty(self) -> str:
		return self._mode

	backdropMode = Property(str, _getBackdropModeProperty)

	def _getBackdropReasonProperty(self) -> str:
		return self._reason

	backdropReason = Property(str, _getBackdropReasonProperty)

	def _getMaterialProperty(self) -> str:
		return self._material

	def _setMaterialProperty(self, value: str):
		self.setMaterial(value)

	material = Property(str, _getMaterialProperty, _setMaterialProperty)


def makeGlassWindow(widget: QWidget | None = None, *, material: str = 'acrylic', tint=None, rim: bool = True,
                    **kwargs) -> GlassWindow:
	"""Create a `GlassWindow`, optionally placing `widget` as its content.

	For a new window this is a convenience factory; for a `GlassSurface` top level use `GlassWindow` directly and
	put the controls in it (a nested `GlassSurface` still paints its own opaque backdrop), or call `setMaterial`
	/ `show()` on the returned window.
	"""
	window = GlassWindow(material=material, tint=tint, rim=rim, **kwargs)
	if widget is not None:
		layout = QVBoxLayout(window)
		layout.setContentsMargins(0, 0, 0, 0)
		layout.addWidget(widget)
	return window
