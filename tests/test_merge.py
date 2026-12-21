"""Merging on the real shape distance: SDF gaps, the spring-driven neck, and GPU bridge/seam checks."""
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from borosilicate import GlassView, motion  # noqa: E402
from borosilicate.gpu import (MergeState, mergeGroups, mergeK, mergeOps, mergePairs,  # noqa: E402
                              shapeGap)
from borosilicate.widgets import imageToArray  # noqa: E402

STYLE = {'style': 'liquid', 'look': 'thin'}
W, H = 480, 360


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


# --- pure geometry and grouping --------------------------------------------------------------------------------


def test_shape_gap_matches_round_pane_geometry():
	# Two 90 px circles, centres 80 px apart on both axes: the bounding boxes overlap, but the circles are apart.
	diag = shapeGap((80, 50, 90, 90), 45, False, (160, 130, 90, 90), 45, False)
	assert diag == pytest.approx(np.hypot(80.0, 80.0) - 90.0, abs=0.05)
	assert diag == pytest.approx(23.137, abs=0.05)
	# Axis-aligned circles, sides 10 px apart, and touching/overlapping shapes.
	assert shapeGap((80, 50, 90, 90), 45, False, (180, 50, 90, 90), 45, False) == pytest.approx(10.0, abs=0.05)
	assert shapeGap((0, 0, 100, 100), 50, False, (100, 0, 100, 100), 50, False) == pytest.approx(0.0, abs=0.05)
	assert shapeGap((0, 0, 100, 100), 50, False, (60, 0, 100, 100), 50, False) == 0.0
	# Rounded rectangles and squircles follow their own corner shape, never less than zero.
	assert shapeGap((0, 0, 100, 100), 20, True, (110, 0, 100, 100), 20, True) == pytest.approx(10.0, abs=0.05)
	assert shapeGap((0, 0, 100, 100), 20, True, (100, 100, 100, 100), 20, True) > 0.0


def test_merge_groups_uses_shape_distance_not_rect_gaps():
	# Diagonal circles whose bounding boxes are 40 px apart on each axis: rect clamping would group them, the real
	# circle gap is 93.8 px, beyond the 80 px merge distance.
	rects = [(0, 0, 90, 90), (130, 130, 90, 90)]
	shapes = [(45.0, False), (45.0, False)]
	gap = shapeGap(rects[0], 45, False, rects[1], 45, False)
	assert gap > 80.0
	assert mergeGroups(rects, 80.0) == [[0, 1]]   # rect-only proximity (old behaviour)
	assert sorted(sorted(g) for g in mergeGroups(rects, 80.0, shapes)) == [[0], [1]]
	# Diagonal circles whose bounding boxes overlap by 10 px on both axes are really 23.1 px apart, so they merge.
	linked = [(80, 50, 90, 90), (160, 130, 90, 90)]
	assert sorted(sorted(g) for g in mergeGroups(linked, 80.0, shapes)) == [[0, 1]]


def test_merge_pairs_kernel_uses_shape_gap():
	# Side-by-side 90 px circles with a 30 px real gap: k = min(80, 80^2 / (2 * 50)) = 64.
	rects = [(0, 0, 90, 90), (120, 0, 90, 90)]
	shapes = [(45.0, False), (45.0, False)]
	assert mergeK(80.0, 30.0) == pytest.approx(64.0)
	assert mergePairs(rects, [0, 1], 80.0, shapes) == {(0, 1): pytest.approx(64.0)}
	# Diagonal circles with bbox overlap 10 px (real gap 23.14): k = min(80, 3200 / (80 - 23.137)) = 56.30.
	diag = [(80, 50, 90, 90), (160, 130, 90, 90)]
	assert mergePairs(diag, [0, 1], 80.0, shapes) == {(0, 1): pytest.approx(56.30, abs=0.1)}


# --- spring-driven neck ----------------------------------------------------------------------------------------


class _Card:
	def __init__(self, rect, radius=50.0, squircle=False, style='liquid'):
		self.rect = QRectF(*rect)
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self.style = SimpleNamespace(style=style, key=lambda: ('style', style))
		self.gl = None

	def geometry(self):
		return QRectF(self.rect)


def _key(card):
	return card.style.key() if card.style.style == 'liquid' else None


def test_merge_neck_spring_grows_and_thins():
	neck = motion.MergeNeck(0.0)
	assert neck.value == 0.0 and neck.settled
	neck.set(True)
	values = []
	for _ in range(90):
		values.append(neck.advance(1.0 / 60.0))
	assert values[0] > 0.0 and all(b >= a - 1e-6 for a, b in zip(values, values[1:]))
	assert neck.settled and neck.value == pytest.approx(1.0)
	neck.set(False)
	values = []
	for _ in range(90):
		values.append(neck.advance(1.0 / 60.0))
	assert values[0] < 1.0 and all(b <= a + 1e-6 for a, b in zip(values, values[1:]))
	assert neck.settled and neck.value == 0.0
	# A middle-of-spring transition is continuous, not a jump.
	neck2 = motion.MergeNeck(0.0)
	neck2.set(True)
	neck2.advance(0.05)
	mid = neck2.value
	assert 0.0 < mid < 1.0
	neck2.set(False)
	after = [neck2.advance(1.0 / 60.0) for _ in range(90)]
	assert min(after) < mid and neck2.value == 0.0 and neck2.settled


def test_merge_ops_springs_neck_and_breaks_group():
	a = _Card((0, 0, 100, 100))
	b = _Card((120, 0, 100, 100))
	state = MergeState()
	# First frame primes existing links at full width (no growth animation on first layout).
	ops = mergeOps([a, b], 1.0, 80.0, state, _key, 0.0)
	group = ops[0][0]
	assert group is not None and group['k'] == pytest.approx(mergeK(80.0, 20.0))
	# Move apart beyond mergeDistance: the pair stays in one pass while its neck thins over the spring.
	b.rect = QRectF(200, 0, 100, 100)
	key = next(iter(state.necks))
	before = state.necks[key]['neck'].value
	ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
	assert ops[0][0] is not None and ops[0][0]['k'] > 0.0
	after = state.necks[key]['neck'].value
	assert 0.0 < after < before
	previous = after
	for _ in range(45):
		ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
		if state.necks:
			value = state.necks[key]['neck'].value
			assert value <= previous + 1e-6
			previous = value
	assert [g for g, _ in ops] == [None, None] and [c for _, c in ops] == [a, b]
	assert not state.necks and not state.animating
	# Bring them back: the neck grows from zero rather than popping in at full width.
	b.rect = QRectF(120, 0, 100, 100)
	ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
	assert ops[0][0] is not None
	values = [ops[0][0]['k']]
	for _ in range(60):
		ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
		values.append(ops[0][0]['k'])
	assert values[0] < values[10] < values[-1]
	assert values[-1] == pytest.approx(mergeK(80.0, 20.0), abs=0.05)
	assert not state.animating


def test_merge_ops_reduced_motion_snaps():
	previous = motion.prefers_reduced_motion()
	motion.set_reduced_motion(True)
	try:
		a = _Card((0, 0, 100, 100))
		b = _Card((120, 0, 100, 100))
		state = MergeState()
		full = mergeOps([a, b], 1.0, 80.0, state, _key, 0.0)[0][0]['k']
		b.rect = QRectF(200, 0, 100, 100)
		ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
		assert [g for g, _ in ops] == [None, None] and not state.necks
		b.rect = QRectF(120, 0, 100, 100)
		ops = mergeOps([a, b], 1.0, 80.0, state, _key, 1.0 / 60.0)
		assert ops[0][0]['k'] == pytest.approx(full)
		assert not state.animating
	finally:
		motion.set_reduced_motion(previous)


def test_merge_ops_keeps_stack_order_and_style_runs():
	liquid_a = _Card((0, 0, 100, 100))
	frost_b = _Card((50, 0, 100, 100), style='frost')
	liquid_c = _Card((120, 0, 100, 100))
	state = MergeState()
	ops = mergeOps([liquid_a, frost_b, liquid_c], 1.0, 80.0, state, _key, 0.0)
	assert [(g is not None, c) for g, c in ops] == [(False, liquid_a), (False, frost_b), (False, liquid_c)]
	assert not state.necks


# --- GPU bridge and seam checks --------------------------------------------------------------------------------


def _render(app, panes, *, merge=True, tier=None, backdrop=None):
	if tier == 'opengl':
		if not GlassView._glUsable():
			pytest.skip('OpenGL 4.1 core context is not usable here')
	elif not GlassView._rhiUsable() and not GlassView._glUsable():
		pytest.skip('no GPU tier could start here')
	view = GlassView(use_gpu=True, merge=merge, merge_distance=80, gpu_tier=tier)
	view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
	view.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
	view.resize(W, H)
	if backdrop is not None:
		view.setBackdrop(backdrop)
	for rect, radius, squircle in panes:
		view.addPane(QRectF(*rect), STYLE, radius=radius, squircle=squircle)
	view.show()
	for _ in range(6):
		app.processEvents()
	image = view.grabImage()
	used = view.gpu_tier
	failure = view._gpu_failure
	view.close()
	view.deleteLater()
	app.processEvents()
	if used == 'cpu':
		pytest.skip(f'no {tier or "GPU"} tier could start here: {failure or "unknown"}')
	return imageToArray(image) * 255.0, used


def _solid_backdrop():
	image = QImage(W, H, QImage.Format.Format_RGBA8888)
	image.fill(QColor('#1c6e8c'))
	return image


def _gradient_backdrop():
	image = QImage(W, H, QImage.Format.Format_RGBA8888)
	painter = QPainter(image)
	gradient = QLinearGradient(0, 0, W, 0)
	gradient.setColorAt(0.0, QColor('#10223f'))
	gradient.setColorAt(0.5, QColor('#1c6e8c'))
	gradient.setColorAt(1.0, QColor('#f4b860'))
	painter.fillRect(0, 0, W, H, gradient)
	painter.end()
	return image


@pytest.mark.parametrize('tier', [None, 'opengl'], ids=['auto', 'opengl'])
def test_gpu_diagonal_circles_bridge(app, tier):
	# Circles with bbox overlap 10 px on both axes (real shape gap 23.14 px): rect-based merging gave k = 40 and no
	# bridge; the shape distance gives k ~ 56 and a solid neck at the midpoint between the two circles.
	panes = [((80, 50, 90, 90), 45.0, False), ((160, 130, 90, 90), 45.0, False)]
	merged, used = _render(app, panes, merge=True, tier=tier, backdrop=_solid_backdrop())
	plain, _ = _render(app, panes, merge=False, tier=tier, backdrop=_solid_backdrop())
	scale_x, scale_y = merged.shape[1] / W, merged.shape[0] / H
	x, y = int(round(165 * scale_x)), int(round(135 * scale_y))
	patch_merged = merged[y - 2:y + 3, x - 2:x + 3].mean(axis=(0, 1))
	patch_plain = plain[y - 2:y + 3, x - 2:x + 3].mean(axis=(0, 1))
	assert np.abs(patch_merged - patch_plain).mean() > 8.0, (used, patch_merged, patch_plain)


@pytest.mark.parametrize('tier', [None, 'opengl'], ids=['auto', 'opengl'])
def test_gpu_merged_member_boundary_has_no_seam(app, tier):
	# Two rounded panes 10 px apart merge into one pass; the vertical member boundary at x = 200 must not leave a
	# column seam: every column there differs from its neighbours by no more than the interior noise.
	panes = [((80, 80, 115, 140), 24.0, True), ((205, 80, 115, 140), 24.0, True)]
	image, used = _render(app, panes, merge=True, tier=tier, backdrop=_gradient_backdrop())
	scale_x, scale_y = image.shape[1] / W, image.shape[0] / H
	band = image[int(110 * scale_y):int(190 * scale_y)].mean(axis=0)
	deviation = np.abs(band[1:-1] - (band[:-2] + band[2:]) / 2.0).mean(axis=1)
	control = np.concatenate([
		deviation[int(120 * scale_x) - 1:int(170 * scale_x) - 1],
		deviation[int(230 * scale_x) - 1:int(280 * scale_x) - 1],
	])
	boundary = int(round(200 * scale_x))
	seam = deviation[boundary - 3:boundary + 2]
	noise = max(float(control.max()), 0.3)
	assert float(seam.max()) <= noise, (used, seam.tolist(), noise)
