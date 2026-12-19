"""GPU and CPU faces agree on a lone circle, rounded rect, capsule and a merged trio. Skips without a 4.1 GL context."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

from borosilicate import GlassView
from borosilicate.widgets import imageToArray

STYLE = {'style': 'liquid', 'look': 'thin'}
W, H = 480, 360


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _render(app, panes, gpu, merge=False):
	view = GlassView(use_gpu=gpu, merge=merge if gpu else False, merge_distance=80)
	view.resize(W, H)
	for rect, radius in panes:
		view.addPane(rect, STYLE, radius=radius, squircle=True)
	view.show()
	for _ in range(4):
		app.processEvents()
	image = view.grabImage()
	view.close()
	view.deleteLater()
	app.processEvents()
	return imageToArray(image) * 255.0, view.gpu_active


def _check(app, panes, merge=False):
	if not GlassView._glUsable():
		pytest.skip('no OpenGL 4.1 core context here')
	cpu, _ = _render(app, panes, gpu=False)
	gpu, active = _render(app, panes, gpu=True, merge=merge)
	if not active:
		pytest.skip('no OpenGL 4.1 core context here')
	diff = np.abs(cpu - gpu).mean()
	assert diff < 4.0, f'mean RGB difference {diff:.2f}/255'


def test_lone_circle(app):
	_check(app, [(QRectF(30, 30, 180, 180), 90)])


def test_rounded_rect(app):
	_check(app, [(QRectF(60, 40, 240, 160), 40)])


def test_capsule(app):
	_check(app, [(QRectF(40, 120, 260, 100), 50)])


def test_merged_trio(app):
	_check(app, [(QRectF(60, 80, 110, 110), 55), (QRectF(176, 100, 90, 90), 45), (QRectF(100, 196, 80, 80), 40)], merge=True)
