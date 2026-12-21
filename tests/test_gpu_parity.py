"""GPU and CPU faces agree on a lone circle, rounded rect, capsule and a merged trio. Skips without a 4.1 GL context."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import QApplication

from borosilicate import GlassView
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


def _render(app, panes, gpu, merge=False, tier=None, light=None):
	view = GlassView(use_gpu=gpu, merge=merge if gpu else False, merge_distance=80, gpu_tier=tier)
	view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
	view.resize(W, H)
	for rect, radius in panes:
		view.addPane(rect, STYLE, radius=radius, squircle=True)
	if light is not None:
		view.setLight(light)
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


def _check(app, panes, merge=False, tier=None, label='auto', light=None):
	if tier == 'opengl' and not GlassView._glUsable():
		pytest.skip('OpenGL 4.1 core context is not usable here (software renderer or unsupported)')
	cpu, _, _ = _render(app, panes, gpu=False, light=light)
	gpu, used, failure = _render(app, panes, gpu=True, merge=merge, tier=tier, light=light)
	if used == 'cpu':
		pytest.skip(f'no {tier or "GPU"} tier could start here: {failure or "unknown"}')
	if tier is not None:
		assert used == tier, f'wanted {tier} tier, got {used}'
	diff = float(np.abs(cpu - gpu).mean())
	if diff >= 4.0:
		save_parity(f'gpu_cpu_{label}', cpu, rhi=gpu if used == 'rhi' else None, opengl=gpu if used == 'opengl' else None)
	assert diff < 4.0, f'{used}/CPU mean RGB difference {diff:.2f}/255 ({label})'


@pytest.mark.parametrize('label,panes,merge', CASES, ids=[case[0] for case in CASES])
def test_gpu_matches_cpu(app, label, panes, merge):
	_check(app, panes, merge=merge, label=label)


@pytest.mark.parametrize('label,panes,merge', CASES, ids=[case[0] for case in CASES])
def test_opengl_tier_matches_cpu(app, label, panes, merge):
	_check(app, panes, merge=merge, tier='opengl', label=f'opengl_{label}')



@pytest.mark.parametrize('angle', [0, 110, 245])
def test_moving_light_gpu_matches_cpu(app, angle):
	_check(app, [(QRectF(60, 40, 240, 160), 40)], label=f'moving_light_{angle}', light=angle)


@pytest.mark.parametrize('angle', [35, 200])
def test_moving_light_merged_group_gpu_matches_cpu(app, angle):
	panes = [(QRectF(60, 80, 110, 110), 55), (QRectF(176, 100, 90, 90), 45), (QRectF(100, 196, 80, 80), 40)]
	_check(app, panes, merge=True, label=f'moving_light_merge_{angle}', light=angle)
