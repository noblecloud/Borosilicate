"""Small controls follow the appearance: dark faces in a dark window or with the `dark` material, a strong prominent button."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from borosilicate import GlassStyle
from borosilicate.controls import GlassComboBox, GlassPushButton, GlassSegmentedControl, GlassStepper
from borosilicate.widgets import imageToArray


@pytest.fixture(scope='module')
def app():
	qapp = QApplication.instance() or QApplication([])
	qapp.setStyle(GlassStyle())
	return qapp


def _window(dark: bool, build):
	"""A window with a translucent white wash group inside it (the case that used to read as an opaque white ground)."""
	win = QWidget()
	win.resize(360, 120)
	pal = win.palette()
	pal.setColor(QPalette.ColorRole.Window, QColor(28, 28, 34) if dark else QColor(244, 244, 247))
	win.setPalette(pal)
	win.setAutoFillBackground(True)
	group = QFrame(win)
	group.setGeometry(0, 0, 360, 120)
	group.setStyleSheet('QFrame { background: rgba(255, 255, 255, 8%); }')
	control = build(group)
	control.move(20, 20)
	win.show()
	QApplication.processEvents()
	return win, control


def _luma(control) -> float:
	image = control.grab().toImage()
	array = imageToArray(image)
	h, w = array.shape[:2]
	patch = array[int(h * 0.25):int(h * 0.75), int(w * 0.08):int(w * 0.3)]
	return float((patch @ np.array([.2126, .7152, .0722], np.float32)).mean())


@pytest.mark.parametrize('build', [
	lambda p: GlassStepper(3, 0, 9, 1, p),
	lambda p: GlassComboBox(p),
	lambda p: GlassSegmentedControl(['A', 'B', 'C'], 1, p),
], ids=['stepper', 'combo', 'segmented'])
def test_control_in_dark_window_is_dark(app, build):
	win, control = _window(True, build)
	assert _luma(control) < 0.42
	win.close()


def test_explicit_dark_material_is_dark_in_any_window(app):
	win, control = _window(True, lambda p: GlassStepper(3, 0, 9, 1, p, glass='dark'))
	assert _luma(control) < 0.42
	win.close()


@pytest.mark.parametrize('dark', [False, True])
def test_prominent_button_is_high_contrast(app, dark):
	win, button = _window(dark, lambda p: GlassPushButton('Save', p, variant='filled'))
	image = imageToArray(button.grab().toImage())
	h, w = image.shape[:2]
	fill = image[int(h * 0.5), int(w * 0.5):int(w * 0.92)][-1]
	luma = float(fill @ np.array([.2126, .7152, .0722], np.float32))
	# White text on the face needs a contrast ratio of 3 or better: relative luminance of the face under 0.30.
	lin = np.where(fill <= 0.04045, fill / 12.92, ((fill + 0.055) / 1.055) ** 2.4)
	relative = float(lin @ np.array([.2126, .7152, .0722], np.float32))
	assert 1.05 / (relative + 0.05) >= 3.0, (luma, relative)
	win.close()


def test_chosen_text_colour_outranks_a_dark_system_window(app):
	from PySide6.QtGui import QColor, QPalette
	from PySide6.QtWidgets import QWidget
	from borosilicate.palette import isDark
	widget = QWidget()
	palette = widget.palette()
	palette.setColor(QPalette.ColorRole.Window, QColor('#1e1e1e'))
	palette.setColor(QPalette.ColorRole.WindowText, QColor('#f5f5f7'))
	widget.setPalette(palette)
	assert isDark(widget)
	palette.setColor(QPalette.ColorRole.WindowText, QColor('#10233a'))
	widget.setPalette(palette)
	assert not isDark(widget)
	palette.setColor(QPalette.ColorRole.WindowText, QColor('#f5f5f7'))
	widget.setPalette(palette)
	assert isDark(widget)


def test_small_custom_glass_widget_face_is_a_capsule(app):
	"""A custom widget under 56 px tall gets the pill face its capsule track draws, not the panel radius."""
	from PySide6.QtGui import QImage, QPainter
	from borosilicate import GlassStyle
	for width, height, radius, squircle in ((200, 40, 20.0, False), (200, 100, 16.0, True)):
		widget = QWidget()
		widget.resize(width, height)
		widget.setProperty('glass', 'liquid')
		style = GlassStyle()
		seen = {}
		style._ground = lambda *args, **kwargs: np.zeros((height, width, 3), np.float32)
		def fake_draw(w, painter, rect, glass, r, sq, ground=None, dpr=None):
			seen['radius'], seen['squircle'] = r, sq
			return True
		style._drawFace = fake_draw
		image = QImage(width, height, QImage.Format.Format_ARGB32)
		painter = QPainter(image)
		try:
			assert style.paintWidgetGlass(widget, painter)
		finally:
			painter.end()
		assert seen['radius'] == pytest.approx(radius)
		assert seen['squircle'] is squircle
