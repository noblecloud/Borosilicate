"""Offscreen integration tests for opt-in adaptive readability (GlassView panes and GlassStyle controls)."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

import time

from borosilicate import GlassPushButton, GlassStyle, GlassSurface, GlassView, model, readability
from borosilicate.palette import isDark
from borosilicate.widgets import imageToArray

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _solid(color: str, w: int = 240, h: int = 120) -> QImage:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	image.fill(QColor(color))
	return image


def _busy(w: int = 240, h: int = 120) -> QImage:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	for y in range(h):
		for x in range(w):
			value = 245 if (x + y) % 2 else 12
			image.setPixelColor(x, y, QColor(value, value, value))
	return image


def _split(w: int = 300, h: int = 100) -> QImage:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	image.fill(QColor('#141418'))
	painter = QPainter(image)
	painter.fillRect(w // 3, 0, w - w // 3, h, QColor('#f4f4f0'))
	painter.end()
	return image


def _ink_patch(widget: QWidget) -> np.ndarray:
	array = imageToArray(widget.grab().toImage())
	h, w = array.shape[:2]
	patch = array[int(h * 0.25):int(h * 0.75), int(w * 0.12):int(w * 0.88)]
	return patch @ LUMA


def _view_grab(app, backdrop, adaptive, panes):
	view = GlassView(backdrop, use_gpu=False, adaptive=adaptive)
	view.resize(backdrop.width(), backdrop.height())
	added = [view.addPane(rect, {'style': 'liquid', 'look': 'thin'}, radius=14) for rect in panes]
	view.show()
	app.processEvents()
	image = imageToArray(view.grab().toImage())
	app.processEvents()
	return view, added, image


def test_adaptive_is_off_by_default_and_pixel_identical(app):
	backdrop = _solid('#808890', 240, 140)
	rect = QRectF(40, 30, 80, 40)
	default_view, default_panes, default_image = _view_grab(app, backdrop, False, [rect])
	plain_view, plain_panes, plain_image = _view_grab(app, backdrop, False, [rect])
	try:
		assert default_view.adaptive is False
		assert default_panes[0].tone is None
		assert default_panes[0].look is None
		assert np.array_equal(default_image, plain_image)
	finally:
		default_view.close()
		plain_view.close()


def test_glass_view_pane_tone_flips_over_bright_and_dark(app):
	rect = QRectF(60, 40, 80, 40)
	bright_view, bright_panes, bright_image = _view_grab(app, _solid('#f4f4f0'), True, [rect])
	dark_view, dark_panes, dark_image = _view_grab(app, _solid('#141418'), True, [rect])
	plain_dark, _, plain_dark_image = _view_grab(app, _solid('#141418'), False, [rect])
	try:
		bright, dark = bright_panes[0], dark_panes[0]
		assert bright.tone == 'light' and bright.look.labels == 0.0
		assert dark.tone == 'dark' and dark.look.labels == 1.0
		assert bright_view.adaptiveTone(rect) == 'light'
		assert dark_view.adaptiveTone(rect) == 'dark'
		# the dark backdrop changes the pane glass, not only its tone label
		crop = (slice(40, 80), slice(60, 140))
		assert np.abs(dark_image[crop] - plain_dark_image[crop]).max() > 0.01
	finally:
		bright_view.close()
		dark_view.close()
		plain_dark.close()


def test_busy_bright_backdrop_gets_a_veil(app):
	rect = QRectF(60, 40, 80, 40)
	busy_view, busy_panes, busy_image = _view_grab(app, _busy(), True, [rect])
	plain_view, _, plain_image = _view_grab(app, _busy(), False, [rect])
	try:
		pane = busy_panes[0]
		assert pane.tone == 'light'
		assert pane.look.veil > 0.0
		assert pane.levels.detail > 0.3
		crop = (slice(40, 80), slice(60, 140))
		assert np.abs(busy_image[crop] - plain_image[crop]).max() > 0.005
	finally:
		busy_view.close()
		plain_view.close()


def test_near_panes_share_an_area_weighted_reading(app):
	backdrop = _split()
	panes = [QRectF(10, 20, 60, 40), QRectF(75, 20, 60, 40), QRectF(235, 20, 50, 40)]
	view, added, _ = _view_grab(app, backdrop, True, panes)
	try:
		left, near, far = added
		# left and near are 5 px apart, so they adapt as one group with the same combined levels
		assert left.levels.luma == pytest.approx(near.levels.luma, abs=1e-6)
		assert left.tone == near.tone
		assert left.levels.luma > 0.1 and left.levels.luma < 0.9
		# the far pane is over the bright half only
		assert far.levels.luma > left.levels.luma + 0.2
		assert far.tone == 'light'
	finally:
		view.close()


def test_controls_resolve_ink_tone_over_bright_and_dark(app):
	results = {}
	for name, color in (('bright', '#f4f4f0'), ('dark', '#141418')):
		surface = GlassSurface(_solid(color), adaptive=True, use_gpu=False)
		surface.resize(240, 120)
		button = GlassPushButton('Save', surface)
		button.setGeometry(40, 35, 140, 40)
		surface.show()
		app.processEvents()
		ink = _ink_patch(button)
		app.processEvents()
		results[name] = (button._adaptiveTone, isDark(button), ink.copy(), imageToArray(button.grab().toImage()))
		surface.close()
	bright_tone, bright_dark, bright_ink, bright_img = results['bright']
	dark_tone, dark_dark, dark_ink, dark_img = results['dark']
	assert bright_tone == 'light' and bright_dark is False
	assert dark_tone == 'dark' and dark_dark is True
	# dark ink over the bright backdrop, light ink over the dark backdrop
	assert float(bright_ink.min()) < 0.30
	assert float(dark_ink.max()) > 0.60
	assert float(bright_ink.mean()) > float(dark_ink.mean())
	assert np.abs(bright_img - dark_img).max() > 0.1


def test_adaptive_controls_off_by_default_keep_the_appearance(app):
	results = {}
	for name, color in (('bright', '#f4f4f0'), ('dark', '#141418')):
		surface = GlassSurface(_solid(color), use_gpu=False)
		surface.resize(240, 120)
		button = GlassPushButton('Save', surface)
		button.setGeometry(40, 35, 140, 40)
		surface.show()
		app.processEvents()
		ink = _ink_patch(button)
		app.processEvents()
		results[name] = (getattr(button, '_adaptiveTone', None), isDark(button), ink.copy())
		surface.close()
	assert results['bright'][0] is None and results['dark'][0] is None
	# default light window appearance: dark ink on both backdrops, so the images agree closely
	assert results['bright'][1] is False and results['dark'][1] is False
	assert float(results['bright'][2].min()) < 0.30
	assert float(results['dark'][2].min()) < 0.30


class _Backdrop(QWidget):
	def __init__(self, color, parent=None):
		super().__init__(parent)
		self.color = color

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.fillRect(self.rect(), QColor(self.color))
		painter.end()


def test_glass_style_adaptive_property_works_on_a_painted_parent(app):
	for name, color in (('bright', '#f4f4f0'), ('dark', '#141418')):
		parent = _Backdrop(color)
		parent.resize(240, 120)
		button = GlassPushButton('Save', parent)
		button.setGeometry(40, 35, 140, 40)
		button.setAdaptive(True)
		parent.show()
		app.processEvents()
		ink = _ink_patch(button)
		app.processEvents()
		if name == 'bright':
			assert button._adaptiveTone == 'light' and isDark(button) is False
			assert float(ink.min()) < 0.30
		else:
			assert button._adaptiveTone == 'dark' and isDark(button) is True
			assert float(ink.max()) > 0.60
		parent.close()


def test_style_adaptive_default_is_pixel_identical_and_plain_qt_controls_opt_in(app):
	parent = _Backdrop('#f4f4f0')
	parent.resize(240, 120)
	plain = QPushButton('Save', parent)
	plain.setGeometry(40, 35, 140, 40)
	plain.setProperty('glass', {'style': 'liquid', 'look': 'thin'})
	style_a = GlassStyle()
	style_b = GlassStyle(adaptive=False)
	plain.setStyle(style_a)
	parent.show()
	app.processEvents()
	off_image = imageToArray(plain.grab().toImage())
	app.processEvents()
	assert getattr(plain, '_adaptiveTone', None) is None
	plain.setStyle(style_b)
	style_b.unpolish(plain)
	style_b.polish(plain)
	plain.update()
	app.processEvents()
	assert np.array_equal(off_image, imageToArray(plain.grab().toImage()))
	# opt in with the dynamic property: the plain Qt button resolves dark ink over the bright parent
	plain.setProperty('glassAdaptive', True)
	style_b.unpolish(plain)
	style_b.polish(plain)
	plain.update()
	app.processEvents()
	ink = _ink_patch(plain)
	app.processEvents()
	assert plain._adaptiveTone == 'light'
	assert float(ink.min()) < 0.30
	# turning it off again clears the adaptive state
	plain.setProperty('glassAdaptive', False)
	style_b.unpolish(plain)
	style_b.polish(plain)
	plain.update()
	app.processEvents()
	assert getattr(plain, '_adaptiveTone', None) is None
	parent.close()


def test_view_adaptive_property_toggles_and_clears_panes(app):
	backdrop = _solid('#141418')
	view, panes, _ = _view_grab(app, backdrop, True, [QRectF(60, 40, 80, 40)])
	try:
		assert panes[0].tone == 'dark'
		view.adaptive = False
		assert panes[0].tone is None and panes[0].look is None
		view.setAdaptive(True)
		app.processEvents()
		view.grab()
		app.processEvents()
		assert panes[0].tone == 'dark'
	finally:
		view.close()


def test_live_readings_drive_tone_hold_and_crossfade(app):
	backdrop = _solid('#f4f4f0')
	view = GlassView(backdrop, use_gpu=False, adaptive=True)
	view.resize(240, 140)
	pane = view.addPane(QRectF(40, 30, 80, 40), {'style': 'liquid', 'look': 'thin'}, radius=14)
	try:
		key = (pane.rect.x(), pane.rect.y(), pane.rect.width(), pane.rect.height())
		bright = readability.BackdropLevels(luma=0.95, contrast=0.0, bright=1.0, detail=0.0)
		view._onLiveReadings([(id(pane), key, bright)])
		assert pane.tone == 'light' and pane.look.labels == 0.0
		dark = readability.BackdropLevels(luma=0.05, contrast=0.0, bright=0.0, detail=0.0)
		# the tone is held for TONE_HOLD_S before flipping, then cross-fades
		for _ in range(3):
			view._adaptClock[id(pane)] = time.perf_counter() - 0.1
			view._onLiveReadings([(id(pane), key, dark)])
			assert pane.tone == 'light'
		view._adaptClock[id(pane)] = time.perf_counter() - 0.1
		view._onLiveReadings([(id(pane), key, dark)])
		assert pane.tone == 'dark' and pane.look.labels == pytest.approx(0.2)
		# stale readings for a moved pane are ignored
		view._liveLevels.clear()
		view._onLiveReadings([(id(pane), (0.0, 0.0, 1.0, 1.0), bright)])
		assert id(pane) not in view._liveLevels
	finally:
		view.close()


def test_live_readings_group_near_panes_by_area(app):
	view = GlassView(_solid('#f4f4f0', 300, 120), use_gpu=False, adaptive=True)
	view.resize(300, 120)
	left = view.addPane(QRectF(10, 20, 60, 40), {'style': 'liquid', 'look': 'thin'}, radius=14)
	near = view.addPane(QRectF(75, 20, 60, 40), {'style': 'liquid', 'look': 'thin'}, radius=14)
	try:
		def key(pane):
			r = pane.rect
			return (r.x(), r.y(), r.width(), r.height())
		bright = readability.BackdropLevels(luma=0.9, contrast=0.0, bright=1.0, detail=0.0)
		dark = readability.BackdropLevels(luma=0.1, contrast=0.0, bright=0.0, detail=0.0)
		view._onLiveReadings([(id(left), key(left), bright), (id(near), key(near), dark)])
		assert left.levels.luma == pytest.approx(0.5)
		assert near.levels.luma == pytest.approx(0.5)
		assert left.tone == near.tone
	finally:
		view.close()


def test_sync_glass_face_carries_adaptive_look_and_kind(app):
	view = GlassView(_solid('#f4f4f0'), use_gpu=False, adaptive=True)
	view.resize(240, 140)
	child = QWidget(view)
	child.setGeometry(40, 30, 80, 40)

	class _FakeGl:
		def __init__(self):
			self.updates = 0

		def update(self):
			self.updates += 1

	try:
		view._gl = _FakeGl()
		look = readability.AdaptedLook(tone='dark', mix=1.0, labels=1.0, veil=0.25)
		glass = model.decode({'style': 'liquid', 'look': 'thin'})
		assert view.syncGlassFace(child, 'panel', QRectF(0, 0, 80, 40), glass, radius=14,
		                          adaptive=look, adaptive_kind='clear')
		pane = view._hostFaces[next(iter(view._hostFaces))]['pane']
		assert pane.look == look and pane.tone == 'dark' and pane.adaptiveKind == 'clear'
		# hosted control faces are left to the style, not overwritten by the view's pane pass
		view._resolvePaneAdaptation()
		assert pane.look == look and pane.adaptiveKind == 'clear'
		# updating the look reaches the pane and schedules a repaint
		look2 = readability.AdaptedLook(tone='light', mix=0.0, labels=0.0, veil=0.0)
		before = view._gl.updates
		assert view.syncGlassFace(child, 'panel', QRectF(0, 0, 80, 40), glass, radius=14,
		                          adaptive=look2, adaptive_kind='regular')
		assert pane.look == look2 and pane.adaptiveKind == 'regular'
		assert view._gl.updates > before
	finally:
		view._gl = None
		view._hostPruneTimer.stop()
		view.removeGlassFaces(child)
		view.close()
		child.setParent(None)
		child.deleteLater()
		view.deleteLater()
		app.processEvents()
