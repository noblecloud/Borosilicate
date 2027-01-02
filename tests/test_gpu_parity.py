"""GPU and CPU faces agree on a lone circle, rounded rect, capsule and a merged trio. Skips without a 4.1 GL context."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from borosilicate import GlassView, model
from borosilicate.gpu import GpuGround
from borosilicate.widgets import imageToArray
from gpu_artifacts import save_parity

STYLE = {'style': 'liquid', 'look': 'thin'}
W, H = 480, 360

CASES = [
	('lone_circle', [(QRectF(30, 30, 180, 180), 90)], False),
	('rounded_rect', [(QRectF(60, 40, 240, 160), 40)], False),
	('capsule', [(QRectF(40, 120, 260, 100), 50)], False),
	('merged_trio', [(QRectF(60, 80, 110, 110), 55), (QRectF(176, 100, 90, 90), 45),
	                 (QRectF(100, 196, 80, 80), 40)], True),
]


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _render(app, panes, gpu, merge=False, tier=None):
	view = GlassView(use_gpu=gpu, merge=merge if gpu else False, merge_distance=80, gpu_tier=tier)
	view.resize(W, H)
	for rect, radius in panes:
		view.addPane(rect, STYLE, radius=radius, squircle=True)
	view.show()
	for _ in range(4):
		app.processEvents()
	image = view.grabImage()
	used = view.gpu_tier
	failure = view._gpu_failure
	view.close()
	view.deleteLater()
	app.processEvents()
	return imageToArray(image) * 255.0, used, failure


def _check(app, panes, merge=False, tier=None, label='auto'):
	if tier == 'opengl' and not GlassView._glUsable():
		pytest.skip('OpenGL 4.1 core context is not usable here (software renderer or unsupported)')
	cpu, _, _ = _render(app, panes, gpu=False)
	gpu, used, failure = _render(app, panes, gpu=True, merge=merge, tier=tier)
	if used == 'cpu':
		pytest.skip(f'no {tier or "GPU"} tier could start here: {failure or "unknown"}')
	if tier is not None:
		assert used == tier, f'wanted {tier} tier, got {used}'
	diff = float(np.abs(cpu - gpu).mean())
	if diff >= 4.0:
		save_parity(f'gpu_cpu_{label}', cpu, rhi=gpu if used == 'rhi' else None, opengl=gpu if used == 'opengl' else None)
	assert diff < 4.0, f'{used}/CPU mean RGB difference {diff:.2f}/255 ({label})'


def test_opengl_facing_melt_keeps_overlap_outline_and_bridges_gap(app):
	_need_gl()
	background = np.array((30.0, 40.0, 50.0), np.float32)

	def render(panes):
		backdrop = QImage(W, H, QImage.Format.Format_RGBA8888)
		backdrop.fill(QColor(30, 40, 50, 255))
		view = GlassView(backdrop, use_gpu=True, merge=True, merge_distance=80, gpu_tier='opengl')
		view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
		if view._gl is not None:
			view._gl.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
		view.resize(W, H)
		for rect, radius in panes:
			view.addPane(QRectF(*rect), STYLE, radius=radius, squircle=True)
		view.show()
		for _ in range(6):
			app.processEvents()
		used, failure = view.gpu_tier, view._gpu_failure
		image = view.grabImage()
		image.setDevicePixelRatio(1.0)
		array = imageToArray(image) * 255.0
		view.close()
		view.deleteLater()
		app.processEvents()
		if used != 'opengl':
			pytest.skip(f'OpenGL tier could not start: {failure or "unknown"}')
		return array

	array = render([((140, 100, 200, 140), 30), ((200, 110, 80, 80), 20)])
	assert np.abs(array[96, 240] - background).max() < 1.0
	assert np.abs(array[170, 240] - background).max() > 5.0
	array = render([((100, 120, 120, 100), 30), ((240, 120, 120, 100), 30)])
	assert np.abs(array[170, 230] - background).max() > 5.0


@pytest.mark.parametrize('label,panes,merge', CASES, ids=[case[0] for case in CASES])
def test_gpu_matches_cpu(app, label, panes, merge):
	_check(app, panes, merge=merge, label=label)


@pytest.mark.parametrize('label,panes,merge', CASES, ids=[case[0] for case in CASES])
def test_opengl_tier_matches_cpu(app, label, panes, merge):
	_check(app, panes, merge=merge, tier='opengl', label=f'opengl_{label}')


# --- retained group capture on the OpenGL tier (non-activating; skipped without GL) -------------------------


class _Card:
	"""Minimal card for GpuGround capture tests (same surface as GlassPane)."""

	def __init__(self, rect, radius=20.0, style=STYLE):
		self.rect = QRectF(*rect)
		self.radius = float(radius)
		self.squircle = True
		self.style = style if isinstance(style, model.Glass) else model.decode(style)
		self.gl = None
		self.name = 'card'

	def geometry(self):
		return QRectF(self.rect)


def _need_gl():
	if not GlassView._glUsable():
		pytest.skip('OpenGL 4.1 core context is not usable here (software renderer or unsupported)')


def _pattern_backdrop(w, h, phase=0.0):
	ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
	r = 0.5 + 0.5 * np.sin(xs * 0.41 + ys * 0.23 + phase)
	g = 0.5 + 0.5 * np.sin(xs * 0.17 - ys * 0.37 + 1.0 + phase)
	b = 0.5 + 0.5 * np.sin(xs * 0.29 + ys * 0.31 + 2.0 + phase)
	rgba = np.clip(np.stack([r, g, b, np.ones_like(r)], -1) * 255.0, 0, 255).astype(np.uint8)
	return QImage(rgba.tobytes(), w, h, QImage.Format.Format_RGBA8888).copy()


def _gl_capture_widget(app, panes, size=(W, H), style=STYLE, textured=False):
	_need_gl()
	if textured:
		image = _pattern_backdrop(size[0], size[1])
	else:
		image = QImage(size[0], size[1], QImage.Format.Format_RGBA8888)
		image.fill(QColor(40, 70, 100, 255))
	cards = [_Card(rect, radius=radius, style=style) for rect, radius in panes]
	widget = GpuGround(image, lambda: cards, 1.0)
	widget.merge = True
	widget.mergeDistance = 80.0
	widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	widget.resize(*size)
	widget.show()
	for _ in range(6):
		app.processEvents()
	if not widget.ok:
		reason = widget.error or 'OpenGL tier could not start'
		widget.close()
		widget.deleteLater()
		app.processEvents()
		pytest.skip(f'OpenGL tier could not start here: {reason}')
	return widget, cards


def _mean_diff(a, b):
	return float(np.abs(imageToArray(a) - imageToArray(b)).mean()) * 255.0


def test_opengl_group_capture_retained_shared_and_invalidated(app):
	panes = [((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20),
	         ((300, 20, 80, 60), 20), ((390, 30, 70, 60), 20),
	         ((40, 240, 80, 60), 20), ((130, 250, 70, 60), 20)]
	widget, cards = _gl_capture_widget(app, panes)
	try:
		widget._clearCaptures()
		widget.resetCaptureStats()
		first = widget.grabFramebuffer()
		s1 = dict(widget.frameCaptures[-1])
		# three merged groups read the same untouched backdrop: one shared region capture
		assert s1['groups'] == 3 and s1['plans'] == 1 and s1['captures'] == 1 and s1['hits'] == 0
		assert s1['capturedPixels'] < s1['fullPixels']
		second = widget.grabFramebuffer()
		s2 = dict(widget.frameCaptures[-1])
		assert s2['captures'] == 0 and s2['hits'] == 1
		assert s2['reusedPixels'] == s1['capturedPixels']
		assert _mean_diff(first, second) == 0.0
		# a new backdrop invalidates the capture and changes the picture
		other = QImage(W, H, QImage.Format.Format_RGBA8888)
		other.fill(QColor(200, 60, 30, 255))
		widget.setImage(other)
		third = widget.grabFramebuffer()
		s3 = dict(widget.frameCaptures[-1])
		assert s3['captures'] == 1 and s3['hits'] == 0
		assert _mean_diff(second, third) > 1.0
		# resizing drops the retained captures and recaptures at the new size
		dpr = widget.devicePixelRatioF()
		widget.resetCaptureStats()
		widget.resize(W + 80, H + 40)
		for _ in range(4):
			app.processEvents()
		fourth = widget.grabFramebuffer()
		assert widget.captureTotals['captures'] >= 1 and widget.captureTotals['capturedPixels'] > 0
		assert (fourth.width(), fourth.height()) == (round((W + 80) * dpr), round((H + 40) * dpr))
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()


def test_opengl_group_capture_scale_auto_and_fixed(app):
	panes = [((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20),
	         ((300, 20, 80, 60), 20), ((390, 30, 70, 60), 20)]
	widget, cards = _gl_capture_widget(app, panes, textured=True)
	try:
		widget._clearCaptures()
		widget.resetCaptureStats()
		full = widget.grabFramebuffer()
		s_full = dict(widget.frameCaptures[-1])
		assert s_full['captures'] == 1
		# sharp glass: auto chooses device resolution, so the retained capture is reused untouched
		widget.captureScale = 'auto'
		auto = widget.grabFramebuffer()
		s_auto = dict(widget.frameCaptures[-1])
		assert s_auto['captures'] == 0 and s_auto['reusedPixels'] == s_full['capturedPixels']
		assert _mean_diff(full, auto) == 0.0
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()
	# a fully blurred pane: auto picks a coarser bucket and captures far fewer texels
	blurred = {'style': 'liquid', 'look': 'thin', 'blur': 0.08, 'blur-rim': 1.0}
	widget, cards = _gl_capture_widget(app, panes, style=blurred, textured=True)
	try:
		widget._clearCaptures()
		widget.resetCaptureStats()
		full = widget.grabFramebuffer()
		s_full = dict(widget.frameCaptures[-1])
		widget.captureScale = 'auto'
		auto = widget.grabFramebuffer()
		s_auto = dict(widget.frameCaptures[-1])
		assert s_auto['captures'] == 1
		# the chosen bucket depends on the device pixel ratio, but auto always captures far fewer texels
		assert s_auto['capturedPixels'] * 2 <= s_full['capturedPixels']
		assert _mean_diff(full, auto) < 4.0
		# an explicit scale is also honoured and stays within tolerance of full resolution
		widget.captureScale = 0.5
		half = widget.grabFramebuffer()
		s_half = dict(widget.frameCaptures[-1])
		assert s_half['captures'] == 1
		assert s_half['capturedPixels'] < s_full['capturedPixels']
		assert _mean_diff(full, half) < 4.0
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()


def test_opengl_capture_scale_propagates_from_view(app):
	_need_gl()
	view = GlassView(merge=True, gpu_tier='opengl', capture_scale='auto')
	view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	view.resize(240, 180)
	assert view.captureScale == 'auto'
	assert view._gl is not None and view._gl.captureScale == 'auto'
	view.captureScale = 0.5
	assert view._gl.captureScale == 0.5
	with pytest.raises(ValueError):
		view.captureScale = 'bogus'
	view.close()
	view.deleteLater()
	app.processEvents()
