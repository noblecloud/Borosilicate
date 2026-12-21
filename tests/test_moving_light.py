"""Moving light: light-free geometry cache, per-pane light resolution, smoothing and CPU controls."""
import math
from dataclasses import replace

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtWidgets import QApplication

from borosilicate import model, motion
from borosilicate.controls import GlassPushButton
from borosilicate.widgets import (GlassView, effectiveGlassForWidget, effectiveLightAngleForWidget)


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _ground(w=240, h=160):
	y, x = np.mgrid[0:h, 0:w].astype(np.float32)
	return np.stack([x / w, y / h, 0.5 + 0.25 * np.sin(x / 24) * np.cos(y / 18)], -1).astype(np.float32)


def test_geometry_cache_is_light_free_and_normal_map_is_float16():
	model._GEOMETRY.clear()
	w, h = 240, 160
	ground = _ground(w, h)
	g1 = model.Glass(style='liquid', light=(-0.672, -0.740))
	g2 = replace(g1, light=(0.6, 0.8))
	model.render(ground, 0, 0, w, h, 30, g1, squircle=True)
	depth = max(2.0, g1.depth * min(w, h))
	first = model._geometry(w, h, 30, True, depth, min(w, h), model.roundedRectDistance(w, h, 30, True))
	model.render(ground, 0, 0, w, h, 30, g2, squircle=True)
	second = model._geometry(w, h, 30, True, depth, min(w, h), model.roundedRectDistance(w, h, 30, True))
	assert first is second
	assert len(model._GEOMETRY) == 1
	nx, ny, band = first[10], first[11], first[12]
	assert nx.dtype == np.float16 and ny.dtype == np.float16 and band.dtype == np.float16
	assert nx.shape == (h, w) and ny.shape == (h, w) and band.shape == (h, w)


def test_default_face_float16_rounding_is_within_one_255():
	w, h = 240, 160
	ground = _ground(w, h)
	glass = model.Glass(style='liquid')
	state = {}
	face = model.render(ground, 0, 0, w, h, 30, glass, squircle=True, collect=state)
	geometry = state['geometry']
	fx, fy, qx, qy, turn, x, ox, oy, into, hairline, nx, ny, band = geometry
	# The exact float32 normals and mask for the same shape, compared with the cached float16 copy.
	sdf = model.roundedRectDistance(w, h, 30, True)
	short = min(w, h)
	rad, depth = 30, max(2.0, .2 * short)
	rx, ry = np.abs(fx) - w / 2 + rad, np.abs(fy) - h / 2 + rad
	in_corner = (rx > 0) & (ry > 0)
	rl = np.maximum(np.hypot(rx, ry), 1e-4)
	nx32 = np.where(in_corner, np.sign(fx) * rx / rl, np.where(rx > ry, np.sign(fx), 0)).astype(np.float32)
	ny32 = np.where(in_corner, np.sign(fy) * ry / rl, np.where(rx > ry, 0, np.sign(fy))).astype(np.float32)
	band32 = np.exp(np.minimum(sdf, 0) / max(1.5, .014 * short)).astype(np.float32)
	exact = (fx, fy, qx, qy, turn, x, ox, oy, into, hairline, nx32, ny32, band32)
	reference_state = dict(state)
	reference_state['geometry'] = exact
	reference = model.relight_face(reference_state, glass, w, h)
	diff = float(np.abs(face - reference).max())
	assert diff < 1 / 255, f'float16 normals moved the default face by {diff:.6f}'


def test_relight_matches_full_render_and_reuses_base():
	w, h = 240, 160
	ground = _ground(w, h)
	glass = model.Glass(style='liquid')
	state = {}
	first = model.render(ground, 0, 0, w, h, 30, glass, squircle=True, collect=state)
	other = replace(glass, light=(0.45, -0.9))
	relit = model.relight_face(state, other, w, h)
	full_state = {}
	full = model.render(ground, 0, 0, w, h, 30, other, squircle=True, collect=full_state)
	assert np.abs(relit - full).max() < 1e-6
	assert np.abs(first - model.relight_face(state, glass, w, h)).max() < 1e-6


def test_set_light_forms_and_per_pane_direction(app):
	view = GlassView(use_gpu=False, gpu_tier='cpu')
	view.resize(400, 300)
	style = {'style': 'liquid', 'look': 'thin'}
	p1 = view.addPane(QRectF(20, 20, 160, 120), style, radius=30)
	p2 = view.addPane(QRectF(220, 140, 160, 120), style, radius=30)
	own1, own2 = p1.style.light, p2.style.light
	assert p1.litStyle().light == own1
	view.setLight(135)
	expected = (math.cos(math.radians(135)), -math.sin(math.radians(135)))
	assert p1.litStyle().light == pytest.approx(expected)
	assert p2.litStyle().light == pytest.approx(expected)
	assert p1.style.light == own1 and p2.style.light == own2   # never written into the pane
	view.setLight((0, 1))
	assert p1.litStyle().light == pytest.approx((0.0, 1.0))
	view.setLight(QPointF(400, 0))
	for pane in (p1, p2):
		c = pane.rect.center()
		v = (400 - c.x(), 0 - c.y())
		n = math.hypot(*v)
		assert pane.litStyle().light == pytest.approx((v[0] / n, v[1] / n))
	assert p1.litStyle().light != pytest.approx(p2.litStyle().light)
	assert p1.style.light == own1
	view.setLight(None)
	assert p1.litStyle().light == own1
	with pytest.raises(ValueError):
		view.setLight('pointer')


def test_smoothing_springs_and_reduced_motion_jumps(app, monkeypatch):
	view = GlassView(use_gpu=False, gpu_tier='cpu')
	view.resize(400, 300)
	monkeypatch.setattr(motion, 'prefers_reduced_motion', lambda: False)
	view.setLight(0, smooth=True)
	assert view._current_light_vector() == pytest.approx((1.0, 0.0))
	view.setLight(90, smooth=True)
	before = view._current_light_vector()
	assert before[0] > 0.99 and abs(before[1]) < 0.01   # still at the old target before advancing
	assert view.advanceLight(16.0) is True
	moved = view._current_light_vector()
	assert moved[1] < before[1]   # moved toward (0, -1)
	monkeypatch.setattr(motion, 'prefers_reduced_motion', lambda: True)
	view.setLight(180, smooth=True)
	assert view._current_light_vector() == pytest.approx((-1.0, 0.0), abs=1e-6)
	assert view.advanceLight(16.0) is False


def test_controls_follow_view_light(app):
	view = GlassView(use_gpu=False, gpu_tier='cpu')
	view.resize(400, 300)
	button = GlassPushButton('Open', view)
	button.setGeometry(40, 40, 140, 44)
	glass = model.decode('regular')
	assert effectiveGlassForWidget(button, glass).light == glass.light
	view.setLight(0)
	assert effectiveGlassForWidget(button, glass).light == pytest.approx((1.0, 0.0))
	assert effectiveLightAngleForWidget(button) == pytest.approx(0.0)
	view.setLight(90)
	assert effectiveGlassForWidget(button, glass).light == pytest.approx((0.0, -1.0), abs=1e-6)
	assert effectiveLightAngleForWidget(button) == pytest.approx(90.0)
	view.setLight(QPointF(400, 0))
	expected = effectiveGlassForWidget(button, glass).light
	assert expected != pytest.approx((0.0, -1.0))
	# A control outside the view (or with no view light) keeps the control's own default.
	other = GlassPushButton('Other')
	assert effectiveGlassForWidget(other, glass).light == glass.light
	assert effectiveLightAngleForWidget(other) == pytest.approx(135.0)
