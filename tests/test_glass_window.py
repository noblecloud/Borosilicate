"""GlassWindow: compositor-backdrop selection, mocked platform calls and the painted fallback."""
import ctypes
import warnings

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget

import borosilicate as pyrex
import borosilicate.window as w


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _show(app, win):
	win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
	win.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
	win.show()
	app.processEvents()
	return win


def _close(app, win):
	win.close()
	win.deleteLater()
	app.processEvents()


class _FakeApp:
	def __init__(self, name):
		self._name = name

	def platformName(self):
		return self._name


class _FakeDwm:
	def __init__(self, fail_attribute=None, fail_frame=0):
		self.calls = []
		self.fail_attribute = fail_attribute
		self.fail_frame = fail_frame

	def setAttribute(self, hwnd, attribute, value):
		self.calls.append(('attribute', hwnd, attribute, value))
		if attribute == self.fail_attribute:
			return -2147467259
		return 0

	def extendFrame(self, hwnd):
		self.calls.append(('frame', hwnd))
		return self.fail_frame


def test_platform_kind_detection(monkeypatch):
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('offscreen'))}))
	monkeypatch.setattr(w.sys, 'platform', 'linux')
	assert w._platformKind() == 'other'
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('wayland'))}))
	assert w._platformKind() == 'wayland'
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('wayland-egl'))}))
	assert w._platformKind() == 'wayland'
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('xcb'))}))
	assert w._platformKind() == 'x11'
	monkeypatch.setattr(w.sys, 'platform', 'win32')
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('windows'))}))
	assert w._platformKind() == 'windows'
	monkeypatch.setattr(w, 'QGuiApplication', type('QGA', (), {'instance': staticmethod(lambda: _FakeApp('offscreen'))}))
	assert w._platformKind() == 'other'


def test_offscreen_falls_back_to_painted_with_one_log_line(app):
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted'
	assert 'offscreen' in win.backdropReason
	assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) is True
	assert win.autoFillBackground() is False
	messages = [str(item.message) for item in caught if issubclass(item.category, RuntimeWarning)]
	assert len(messages) == 1 and 'GlassWindow' in messages[0] and 'painted' in messages[0]
	# Hiding and showing again does not add another line.
	with warnings.catch_warnings(record=True) as again:
		warnings.simplefilter('always')
		win.hide()
		win.show()
		app.processEvents()
	assert not [item for item in again if issubclass(item.category, RuntimeWarning)]
	_close(app, win)


def test_material_validation_and_experiment_flag(app):
	with pytest.raises(ValueError):
		pyrex.GlassWindow(material='wood')
	with pytest.raises(NotImplementedError):
		pyrex.GlassWindow(refract=True)
	with pytest.raises(ValueError):
		pyrex.GlassWindow(tint='not-a-colour')
	win = pyrex.GlassWindow(material='none')
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted' and "material is 'none'" in win.backdropReason
	assert any('material is' in str(item.message) for item in caught)
	_close(app, win)


def test_painted_backdrop_is_opaque_and_frameless_option(app):
	source = QImage(32, 32, QImage.Format.Format_ARGB32)
	source.fill(QColor('#1040a0'))
	win = pyrex.GlassWindow(backdrop=source, tint=QColor(255, 255, 255, 0))
	win.resize(240, 160)
	with warnings.catch_warnings():
		warnings.simplefilter('ignore')
		_show(app, win)
	image = win.grabImage(1.0)
	assert (image.width(), image.height()) == (240, 160)
	assert image.pixelColor(1, 1).alpha() == 255
	assert image.pixelColor(120, 80).alpha() == 255
	# The custom backdrop still has its blue colour under the glass face.
	assert image.pixelColor(1, 1).blue() > image.pixelColor(1, 1).red()
	_close(app, win)

	frameless = pyrex.GlassWindow(frameless=True)
	assert bool(frameless.windowFlags() & Qt.WindowType.FramelessWindowHint)
	_close(app, frameless)


def test_make_glass_window_wraps_a_content_widget(app):
	content = QWidget()
	win = pyrex.makeGlassWindow(content, material='mica')
	assert isinstance(win, pyrex.GlassWindow)
	assert content.parentWidget() is win
	assert win.material == 'mica'
	assert win.property('material') == 'mica'
	_close(app, win)


def test_windows_dwm_calls_for_acrylic_and_mica():
	fake = _FakeDwm()
	ok, reason = w._applyWindowsBackdrop(0x1234, 'acrylic', True, api=fake, build=22621)
	assert ok and reason == ''
	attrs = {call[2]: call[3] for call in fake.calls if call[0] == 'attribute'}
	assert attrs[38] == 3 and attrs[20] == 1 and attrs[33] == 2
	assert ('frame', 0x1234) in fake.calls

	fake = _FakeDwm()
	ok, reason = w._applyWindowsBackdrop(99, 'mica', False, api=fake, build=26100)
	assert ok and reason == ''
	attrs = {call[2]: call[3] for call in fake.calls if call[0] == 'attribute'}
	assert attrs[38] == 2 and attrs[20] == 0 and attrs[33] == 2

	fake = _FakeDwm()
	ok, reason = w._applyWindowsBackdrop(99, 'acrylic', False, api=fake, build=22000)
	assert not ok and '22621' in reason and fake.calls == []

	fake = _FakeDwm(fail_attribute=38)
	ok, reason = w._applyWindowsBackdrop(99, 'acrylic', False, api=fake, build=22621)
	assert not ok and 'DwmSetWindowAttribute' in reason
	assert not any(call[0] == 'frame' for call in fake.calls)

	fake = _FakeDwm(fail_frame=1)
	ok, reason = w._applyWindowsBackdrop(99, 'acrylic', False, api=fake, build=22621)
	assert not ok and 'DwmExtendFrameIntoClientArea' in reason

	ok, reason = w._applyWindowsBackdrop(0, 'acrylic', False, api=_FakeDwm(), build=22621)
	assert not ok and 'handle' in reason
	ok, reason = w._applyWindowsBackdrop(7, 'none', False, api=_FakeDwm(), build=22621)
	assert not ok and 'no Windows system backdrop' in reason


def test_windows_glasswindow_success_and_fallback(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'windows')
	monkeypatch.setattr(w, '_applyWindowsBackdrop', lambda hwnd, material, dark, **kw: (True, ''))
	win = pyrex.GlassWindow(material='acrylic')
	_show(app, win)
	assert win.backdropMode == 'acrylic'
	assert win.property('backdropMode') == 'acrylic'
	_close(app, win)

	monkeypatch.setattr(w, '_applyWindowsBackdrop',
	                    lambda hwnd, material, dark, **kw: (False, 'Windows 11 build 22621+ is needed'))
	win = pyrex.GlassWindow(material='mica')
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted'
	assert '22621' in win.backdropReason
	assert sum(issubclass(item.category, RuntimeWarning) for item in caught) == 1
	_close(app, win)


class _FakeX11:
	def __init__(self, wm='KWin', owner=1, prop=True, display=7):
		self.wm = wm
		self.owner = owner
		self.prop = prop
		self.display = display
		self.property_calls = []
		self.closed = False

	def openDisplay(self):
		return self.display

	def closeDisplay(self, display):
		self.closed = True

	def defaultScreen(self, display):
		return 0

	def wmName(self, display):
		return self.wm

	def selectionOwner(self, display, name):
		return self.owner

	def setBlurProperty(self, display, window, name):
		self.property_calls.append((display, window, name))
		return self.prop

	def flush(self, display):
		pass


def test_kde_x11_property_and_fallbacks():
	api = _FakeX11()
	ok, reason = w._X11Blur(api=api).apply(0xabc)
	assert ok and reason == ''
	assert api.property_calls == [(7, 0xabc, '_KDE_NET_WM_BLUR_BEHIND_REGION')]
	assert api.closed is True

	assert w._X11Blur(api=_FakeX11(wm='Mutter')).apply(1) == (False, 'window manager is not KDE Plasma')
	assert w._X11Blur(api=_FakeX11(owner=0)).apply(1) == (False, 'no compositing window manager is running')
	ok, reason = w._X11Blur(api=_FakeX11(prop=False)).apply(1)
	assert not ok and '_KDE_NET_WM_BLUR_BEHIND_REGION' in reason
	ok, reason = w._X11Blur(api=_FakeX11(display=0)).apply(1)
	assert not ok and 'open the X display' in reason
	ok, reason = w._X11Blur(api=_FakeX11()).apply(0)
	assert not ok and 'window id' in reason


def test_is_kde_env_fallback(monkeypatch):
	class _NoName:
		def wmName(self, display):
			return ''

	monkeypatch.setenv('XDG_CURRENT_DESKTOP', 'KDE')
	assert w._X11Blur._isKde(_NoName(), 1) is True
	monkeypatch.setenv('XDG_CURRENT_DESKTOP', 'GNOME')
	monkeypatch.delenv('KDE_FULL_SESSION', raising=False)
	monkeypatch.delenv('DESKTOP_SESSION', raising=False)
	assert w._X11Blur._isKde(_NoName(), 1) is False


def test_x11_glasswindow_success_and_failure(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'x11')

	class _OkBlur:
		def __init__(self, api=None):
			pass

		def apply(self, window):
			return True, ''

	monkeypatch.setattr(w, '_X11Blur', _OkBlur)
	win = pyrex.GlassWindow()
	_show(app, win)
	assert win.backdropMode == 'kde-x11-blur'
	_close(app, win)

	class _FailBlur:
		def __init__(self, api=None):
			pass

		def apply(self, window):
			return False, 'window manager is not KDE Plasma'

	monkeypatch.setattr(w, '_X11Blur', _FailBlur)
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted' and 'not KDE' in win.backdropReason
	assert any('not KDE' in str(item.message) for item in caught)
	_close(app, win)


class _FakeWaylandLib:
	def __init__(self):
		self.display = None
		self.surface = None
		self.regions = []
		self.destroyed = False
		self.failed = 0
		self.error = b''

	def bsg_wl_create(self, display, surface, callback, user_data):
		self.display = display.value
		self.surface = surface.value
		return 0x1000

	def bsg_wl_failed(self, handle):
		return self.failed

	def bsg_wl_set_blur_region(self, handle, x, y, width, height):
		value = lambda item: item.value if hasattr(item, 'value') else item
		self.regions.append((value(x), value(y), value(width), value(height)))
		return 0

	def bsg_wl_last_error(self, handle):
		return self.error

	def bsg_wl_destroy(self, handle):
		self.destroyed = True


def test_wayland_missing_handles_and_missing_shim_fall_back(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'wayland')
	monkeypatch.setattr(w, '_waylandPointers',
	                    lambda win: (0, 0, 'Qt Wayland native interface (wl_display) is unavailable'))
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted' and 'wl_display' in win.backdropReason
	assert any('wl_display' in str(item.message) for item in caught)
	_close(app, win)

	monkeypatch.setattr(w, '_waylandPointers', lambda win: (11, 22, ''))
	monkeypatch.setattr(w, '_loadWaylandShim', lambda: (None, 'wayland-scanner not found'))
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted' and 'wayland-scanner' in win.backdropReason
	assert any('wayland-scanner' in str(item.message) for item in caught)
	_close(app, win)


def test_wayland_ready_resize_revoke_and_restore(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'wayland')
	monkeypatch.setattr(w, '_waylandPointers', lambda win: (111, 222, ''))
	fake = _FakeWaylandLib()
	monkeypatch.setattr(w, '_loadWaylandShim', lambda: (fake, ''))
	win = pyrex.GlassWindow()
	win.resize(300, 200)
	_show(app, win)
	assert (fake.display, fake.surface) == (111, 222)
	blur = win._wl
	assert blur is not None and fake.regions == [(0, 0, 300, 200)]
	callback = blur._callback
	callback(ctypes.c_void_p(blur._handle), w._WL_EVENT_READY, 1)
	app.processEvents()
	assert win.backdropMode == 'wayland-blur'
	assert fake.regions[-1] == (0, 0, 300, 200)
	win.resize(360, 240)
	app.processEvents()
	assert fake.regions[-1] == (0, 0, 360, 240)

	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		callback(ctypes.c_void_p(blur._handle), w._WL_EVENT_CAPABILITIES, 0)
	assert win.backdropMode == 'painted' and 'revoked' in win.backdropReason
	assert sum(issubclass(item.category, RuntimeWarning) for item in caught) == 1

	callback(ctypes.c_void_p(blur._handle), w._WL_EVENT_CAPABILITIES, w._WL_BLUR_CAPABILITY)
	assert win.backdropMode == 'wayland-blur'
	assert fake.regions[-1] == (0, 0, 360, 240)
	_close(app, win)
	assert fake.destroyed is True


def test_wayland_unavailable_event_falls_back(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'wayland')
	monkeypatch.setattr(w, '_waylandPointers', lambda win: (1, 2, ''))
	fake = _FakeWaylandLib()
	fake.error = b'compositor does not advertise ext-background-effect-v1'
	monkeypatch.setattr(w, '_loadWaylandShim', lambda: (fake, ''))
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
		blur = win._wl
		blur._callback(ctypes.c_void_p(blur._handle), w._WL_EVENT_UNAVAILABLE, 0)
	assert win.backdropMode == 'painted'
	assert 'ext-background-effect-v1' in win.backdropReason
	assert any('ext-background-effect-v1' in str(item.message) for item in caught)
	_close(app, win)
	assert fake.destroyed is True


def test_wayland_start_failure_is_reported(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'wayland')
	monkeypatch.setattr(w, '_waylandPointers', lambda win: (1, 2, ''))

	class _Failing:
		def bsg_wl_create(self, display, surface, callback, user_data):
			return 0x2000

		def bsg_wl_failed(self, handle):
			return 1

		def bsg_wl_last_error(self, handle):
			return b'missing Wayland display or surface'

		def bsg_wl_destroy(self, handle):
			pass

	monkeypatch.setattr(w, '_loadWaylandShim', lambda: (_Failing(), ''))
	win = pyrex.GlassWindow()
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		_show(app, win)
	assert win.backdropMode == 'painted' and 'missing Wayland' in win.backdropReason
	assert any('missing Wayland' in str(item.message) for item in caught)
	_close(app, win)


def test_compositor_ground_gives_controls_a_flat_face(app, monkeypatch):
	monkeypatch.setattr(w, '_platformKind', lambda: 'windows')
	monkeypatch.setattr(w, '_applyWindowsBackdrop', lambda hwnd, material, dark, **kw: (True, ''))
	win = pyrex.GlassWindow()
	win.resize(320, 240)
	_show(app, win)
	assert win.backdropMode == 'acrylic'
	button = pyrex.GlassPushButton('Open', win)
	button.resize(120, 32)
	button.show()
	app.processEvents()
	style = pyrex.GlassStyle()
	ground = style._ground(button, 1.0)
	assert ground.shape == (32, 120, 3)
	assert np.allclose(ground, ground[0, 0])
	_close(app, win)


def test_example_glass_window_renders_offscreen(tmp_path):
	import os
	import subprocess
	import sys
	from pathlib import Path

	root = Path(__file__).resolve().parents[1]
	out = tmp_path / 'glass_window.png'
	env = os.environ.copy()
	env['QT_QPA_PLATFORM'] = 'offscreen'
	env.pop('PYTHONPATH', None)
	result = subprocess.run([sys.executable, str(root / 'examples' / 'glass_window.py'), '--shot', str(out)],
	                        cwd=root, env=env, capture_output=True, text=True, timeout=90)
	assert result.returncode == 0, result.stderr
	assert out.exists() and out.stat().st_size > 10000
