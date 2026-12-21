"""Shared filtered blur pyramid: six levels, built once per backdrop change, read by blur13/frost.

The GPU test slides a frost pane 1 px at a time over the checker backdrop and checks both that the pyramid is
not rebuilt while the backdrop is unchanged and that the pane-local frame-to-frame change is below the box-mip
level (measured ~3.4 mean / 18 max before the filtered pyramid, ~2.3 / 12 after, on 480x360).
"""
import statistics

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from borosilicate import GlassView, gpu, rhi  # noqa: E402
from borosilicate.widgets import imageToArray  # noqa: E402


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def test_pyramid_has_six_levels():
	assert rhi.PYRAMID_LEVELS == 6 and gpu.PYRAMID_LEVELS == 6
	assert rhi.pyramidDepth(480, 360) == 6 and rhi.pyramidDepth(64, 64) == 6
	assert rhi.pyramidDepth(16, 16) == 5 and rhi.pyramidDepth(1, 1) == 1
	assert [rhi.mipSize(QSize(480, 360), level) for level in range(6)] == [
		(480, 360), (240, 180), (120, 90), (60, 45), (30, 22), (15, 11)]


def test_pack_downsample():
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_downsample(buf, 0, 120, 90, 240, 180, 1.0, 0.0)
	import struct
	assert struct.unpack_from('<4f', buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((120.0, 90.0, 1.0, 0.0))
	assert struct.unpack_from('<4f', buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((240.0, 180.0, 0.0, 0.0))


def _slide(app, tier):
	if tier == 'rhi' and not rhi.RhiGround.available():
		pytest.skip('QRhiWidget is not supported on this platform')
	if tier == 'opengl' and not GlassView._glUsable():
		pytest.skip('OpenGL 4.1 core context is not usable here (software renderer or unsupported)')
	view = GlassView(gpu_tier=tier)
	view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
	view.setWindowFlags(view.windowFlags() | Qt.WindowType.WindowDoesNotAcceptFocus)
	try:
		view.resize(480, 360)
		x0, y0, pw, ph = 120, 90, 200, 150
		pane = view.addPane(QRectF(x0, y0, pw, ph), {'style': 'frost'}, radius=40)
		view.show()
		for _ in range(10):
			app.processEvents()
		if view.gpu_tier != tier:
			pytest.skip(f'{tier} tier could not start: {view._gpu_failure or "unavailable"}')
		gl = view._gl
		for _ in range(4):
			app.processEvents()
		assert gl._pyramid_depth == 6
		builds = gl._pyramid_builds
		assert builds == 1, 'the shared pyramid is built once for the initial backdrop'
		inset = 45
		py0, py1 = y0 + inset, y0 + ph - inset
		prev = None
		means, maxs = [], []
		for step in range(10):
			pane.setRect(QRectF(x0 + step, y0, pw, ph))
			for _ in range(4):
				app.processEvents()
			assert gl._pyramid_builds == builds, 'a moving pane over an unchanged backdrop must reuse the pyramid'
			img = imageToArray(view.grabImage())
			roi = img[py0:py1, x0 + step + inset:x0 + pw - inset + step]
			if prev is not None:
				diff = np.abs(roi - prev).max(axis=2) * 255.0
				means.append(float(diff.mean()))
				maxs.append(float(diff.max()))
			prev = roi
		mean, worst = statistics.mean(means), max(maxs)
		assert mean < 3.0, f'frame-to-frame pane change mean {mean:.2f}/255 (box-filtered mips were 3.4)'
		assert worst < 15.0, f'frame-to-frame pane change max {worst:.2f}/255 (box-filtered mips were 18)'
		# A new backdrop rebuilds the shared pyramid once.
		other = QImage(480, 360, QImage.Format.Format_RGBA8888)
		other.fill(QColor('#203040'))
		view.setBackdrop(other)
		for _ in range(4):
			app.processEvents()
		assert gl._pyramid_builds == builds + 1
	finally:
		view.close()
		view.deleteLater()
		app.processEvents()


@pytest.mark.parametrize('tier', ['rhi', 'opengl'])
def test_shared_pyramid_skips_unchanged_backdrop_and_slides_smoother(app, tier):
	_slide(app, tier)
