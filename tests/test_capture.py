"""Qt-free tests for the perceptual capture-scale chooser and retained-capture planning."""
import hashlib
import math

import pytest

from borosilicate import capture, model


# --- Gaussian attenuation and the chooser -----------------------------------------------------------------


def test_gaussian_attenuation_and_leak():
	assert capture.gaussianAttenuation(0.0, 0.25) == 1.0
	# exp(-pi^2 r^2 b^2 / 4)
	assert capture.gaussianAttenuation(4.0, 0.5) == pytest.approx(math.exp(-(math.pi * 4.0 * 0.5 / 2) ** 2))
	# a bigger blur or a finer bucket leaves less detail
	assert capture.gaussianAttenuation(6.0, 0.5) < capture.gaussianAttenuation(3.0, 0.5)
	assert capture.gaussianAttenuation(6.0, 0.5) < capture.gaussianAttenuation(6.0, 0.25)
	# the leak is the blur's residual detail unless a face fill covers it
	assert capture.gaussianLeak(4.0, 0.5) == pytest.approx(capture.gaussianAttenuation(4.0, 0.5))
	assert capture.gaussianLeak(4.0, 0.5, face_fill_opacity=0.75) == pytest.approx(0.25 * capture.gaussianAttenuation(4.0, 0.5))
	# a second, coarser blur sample blends in with its opacity
	fill = capture.gaussianLeak(1.0, 0.25, blur_fill_radius=8.0, blur_fill_opacity=0.6)
	want = 0.6 * capture.gaussianAttenuation(8.0, 0.25) + 0.4 * capture.gaussianAttenuation(1.0, 0.25)
	assert fill == pytest.approx(want)


def test_choose_capture_scale_picks_the_lowest_safe_bucket():
	# leak <= 0.05 needs r * b >= 2 * sqrt(-ln 0.05) / pi ~ 1.102
	assert capture.chooseCaptureScale(10.0) == 0.125
	assert capture.chooseCaptureScale(5.0) == 0.25
	assert capture.chooseCaptureScale(3.0) == 0.5
	# nothing in the set meets the threshold: the finest bucket is the fallback
	assert capture.chooseCaptureScale(2.0) == 0.5
	assert capture.chooseCaptureScale(0.0) == 0.5
	# exactly at the threshold counts as safe
	edge = 2.0 * math.sqrt(-math.log(0.05)) / math.pi / 0.125
	assert capture.chooseCaptureScale(edge) == 0.125
	assert capture.chooseCaptureScale(edge * 0.99) == 0.25


def test_choose_capture_scale_buckets_and_pixel_length():
	# r = 3.5 passes at a third (3.5 / 3 >= 1.102) but not at a quarter
	assert capture.chooseCaptureScale(3.5, pixel_length=0.5) == 0.5
	assert capture.chooseCaptureScale(3.5, pixel_length=1.0 / 3.0) == pytest.approx(1.0 / 3.0)
	# the third bucket only appears at a pixel length of a third or less
	assert capture.chooseCaptureScale(3.5, pixel_length=0.34) == 0.5
	assert capture.chooseCaptureScale(3.5, buckets=capture.CAPTURE_SCALE_BUCKETS) == 0.5
	# custom buckets must be ascending and in (0, 1]
	with pytest.raises(ValueError, match='ascending'):
		capture.chooseCaptureScale(4.0, buckets=(0.5, 0.25))
	with pytest.raises(ValueError, match='empty'):
		capture.chooseCaptureScale(4.0, buckets=())
	with pytest.raises(ValueError):
		capture.chooseCaptureScale(4.0, buckets=(0.0, 0.5))


def test_choose_capture_scale_full_resolution_candidate():
	# with device resolution as a candidate, a small blur stays at 1.0 instead of falling back to 0.5
	assert capture.chooseCaptureScale(2.0, buckets=capture.CAPTURE_SCALE_SAFE_BUCKETS) == 1.0
	assert capture.chooseCaptureScale(10.0, buckets=capture.CAPTURE_SCALE_SAFE_BUCKETS) == 0.125
	assert capture.chooseCaptureScale(3.5, pixel_length=1.0 / 3.0,
	                                  buckets=capture.CAPTURE_SCALE_SAFE_THIRD_BUCKETS) == pytest.approx(1.0 / 3.0)


def test_choose_capture_scale_opacities_and_validation():
	# a strong face fill hides the leakage, so a coarser capture is safe
	assert capture.chooseCaptureScale(1.0, face_fill_opacity=0.95) == 0.125
	assert capture.chooseCaptureScale(1.0, face_fill_opacity=0.0) == 0.5
	# a blur fill sample at a large radius does the same when fully opaque
	assert capture.chooseCaptureScale(1.0, blur_fill_radius=10.0, blur_fill_opacity=1.0) == 0.125
	assert capture.chooseCaptureScale(1.0, blur_fill_radius=10.0, blur_fill_opacity=0.0) == 0.5
	with pytest.raises(ValueError, match='threshold'):
		capture.chooseCaptureScale(4.0, threshold=0.0)
	with pytest.raises(ValueError, match='finite'):
		capture.chooseCaptureScale(float('nan'))
	with pytest.raises(ValueError, match='opacity'):
		capture.gaussianLeak(4.0, 0.5, face_fill_opacity=1.5)
	with pytest.raises(ValueError, match='bucket'):
		capture.gaussianAttenuation(4.0, 0.0)


def test_glass_capture_scale():
	thin = model.decode({'style': 'liquid', 'look': 'thin'})
	# the default bucket set tops out at 0.5 (no device-resolution candidate)
	assert capture.glassCaptureScale(thin, 120.0, dpr=2.0) == 0.5
	# the renderer's safe mode keeps a sharp-sampled bevel at device resolution
	assert capture.glassCaptureScale(thin, 120.0, dpr=2.0, allow_full=True) == 1.0
	# a pane whose whole face reads the blurred sample can be captured much coarser
	blurred = model.decode({'style': 'liquid', 'look': 'thin', 'blur': 0.08, 'blur-rim': 1.0})
	assert capture.glassCaptureScale(blurred, 120.0, dpr=2.0, allow_full=True) == 0.125
	assert capture.glassCaptureScale(blurred, 120.0, dpr=2.0, allow_full=False) == 0.125
	# a wider blur at a larger size picks a bucket from the same rule
	soft = model.decode({'style': 'liquid', 'look': 'thin', 'blur': 0.03, 'blur-rim': 1.0})
	assert capture.glassCaptureScale(soft, 120.0, dpr=2.0, allow_full=True) == 0.25
	with pytest.raises(ValueError, match='short side'):
		capture.glassCaptureScale(thin, 0.0)
	with pytest.raises(ValueError, match='device pixel ratio'):
		capture.glassCaptureScale(thin, 100.0, dpr=0.0)


# --- capture rects, signatures and plans ------------------------------------------------------------------


def test_align_capture_rect_clamps_and_rounds_out():
	assert capture.alignCaptureRect(10.0, 10.0, 90.0, 50.0, 400, 300) == (8, 8, 88, 48)
	assert capture.alignCaptureRect(-50.0, -50.0, 500.0, 500.0, 400, 300) == (0, 0, 400, 300)
	assert capture.alignCaptureRect(100.0, 100.0, 100.0, 200.0, 400, 300) is None
	assert capture.alignCaptureRect(500.0, 10.0, 600.0, 50.0, 400, 300) is None
	# a viewport that is not a multiple of the alignment still clamps to its edge
	assert capture.alignCaptureRect(380.0, 290.0, 401.0, 301.0, 401, 301) == (376, 288, 25, 13)
	assert capture.alignCaptureRect(0, 0, 10, 10, 0, 10) is None


def test_intersects():
	assert capture.intersects((0, 0, 10, 10), (9, 9, 10, 10))
	assert not capture.intersects((0, 0, 10, 10), (10, 0, 10, 10))
	assert not capture.intersects((0, 0, 10, 10), (0, 10, 10, 10))


def _base():
	digest = hashlib.blake2b(digest_size=16)
	digest.update(b'scene')
	return digest


def test_region_signature_only_folds_in_draws_that_reach_the_region():
	base = _base()
	rect = (100, 100, 200, 200)
	below = [((0, 0, 50, 50), b'far'), ((90, 90, 60, 60), b'near')]
	sig = capture.regionSignature(base, below, rect)
	# changing a draw that does not reach the region leaves the digest alone
	assert capture.regionSignature(base, [((0, 0, 50, 50), b'changed'), ((90, 90, 60, 60), b'near')], rect) == sig
	# changing one that does changes it
	assert capture.regionSignature(base, [((0, 0, 50, 50), b'far'), ((90, 90, 60, 60), b'other')], rect) != sig
	# order matters
	both = [((90, 90, 60, 60), b'near'), ((110, 110, 60, 60), b'near2')]
	assert capture.regionSignature(base, both, rect) != capture.regionSignature(base, list(reversed(both)), rect)
	# the base digest is copied, not consumed
	assert capture.regionSignature(base, below, rect) == sig
	# a different backdrop changes it
	assert capture.regionSignature(_base(), below, rect) == sig
	other = hashlib.blake2b(digest_size=16)
	other.update(b'another scene')
	assert capture.regionSignature(other, below, rect) != sig


def test_plan_captures_shares_requests_with_the_same_input_and_scale():
	requests = [
		capture.CaptureRequest(0, b'sig-a', (0, 0, 100, 100), 1.0),
		capture.CaptureRequest(2, b'sig-a', (200, 50, 100, 100), 1.0),
		capture.CaptureRequest(3, b'sig-b', (0, 0, 100, 100), 1.0),
		capture.CaptureRequest(4, b'sig-a', (200, 50, 100, 100), 0.5),
	]
	plans, by_index = capture.planCaptures(requests)
	assert [plan.first for plan in plans] == [0, 3, 4]
	shared = plans[0]
	assert shared.members == (0, 2)
	assert shared.rect == (0, 0, 300, 150)
	assert shared.signature == b'sig-a' and shared.scale == 1.0
	assert by_index[0] is shared and by_index[2] is shared
	assert by_index[3].members == (3,)
	# the same input at a different scale is a separate capture
	assert by_index[4].scale == 0.5 and by_index[4].rect == (200, 50, 100, 100)
	assert shared.size == (300, 150) and shared.taps == 1
	assert by_index[4].size == (50, 50) and by_index[4].taps == 2
	quarter = capture.CaptureRequest(5, b'sig-c', (0, 0, 100, 100), 0.25)
	plans, _ = capture.planCaptures([quarter])
	assert plans[0].taps == 4 and plans[0].size == (25, 25)
	third = capture.CaptureRequest(6, b'sig-d', (0, 0, 100, 100), 1.0 / 3.0)
	plans, _ = capture.planCaptures([third])
	assert plans[0].taps == 3 and plans[0].size == (34, 34)


def test_capture_cache_retains_reuses_and_evicts():
	cache = capture.CaptureCache(capacity=2)
	with pytest.raises(ValueError):
		capture.CaptureCache(0)
	cache.begin()
	assert cache.lookup('a') is False
	cache.commit('a')
	assert len(cache) == 1 and 'a' in cache
	# next frame: a is retained
	cache.begin()
	assert cache.lookup('a') is True
	cache.begin()
	assert cache.lookup('b') is False
	cache.commit('b')
	assert len(cache) == 2
	assert cache.evict() == []
	# a frame that reads a and captures c drops b, the oldest key not used this frame
	cache.begin()
	assert cache.lookup('a') is True
	assert cache.lookup('c') is False
	cache.commit('c')
	assert cache.evict() == ['b']
	assert len(cache) == 2 and 'b' not in cache and cache.keys() == ['a', 'c']
	# keys used this frame are never evicted, even when that leaves the cache over capacity
	cache.begin()
	assert cache.lookup('a') and cache.lookup('c')
	cache.commit('d')
	assert cache.evict() == []
	assert len(cache) == 3
	# the next frame has no use for a or c, so both go
	cache.begin()
	cache.commit('e')
	dropped = cache.evict()
	assert dropped == ['a', 'c'] and cache.keys() == ['d', 'e']
	cache.clear()
	assert len(cache) == 0


def test_group_capture_rect_grows_with_reach_and_clamps():
	style = model.decode({'style': 'liquid', 'look': 'thin'})
	rects = [(60.0, 60.0, 180.0, 140.0), (260.0, 80.0, 160.0, 140.0)]
	k = 90.0
	rect = capture.groupCaptureRect(style, rects, k, 1200, 800)
	x0, y0, w, h = rect
	# covers the group's box and an aligned margin around it
	assert x0 <= 60 and y0 <= 60 and x0 % 8 == 0 and y0 % 8 == 0
	assert x0 + w >= 420 and y0 + h >= 220 and w % 8 == 0 or x0 + w == 1200
	assert capture.groupCaptureReach(style, rects, k) > 0
	# a wider blur or an edge bleed reaches further
	blurred = model.decode({'style': 'liquid', 'look': 'thin', 'blur': 0.08, 'blur-rim': 1.0})
	assert capture.groupCaptureReach(blurred, rects, k) > capture.groupCaptureReach(style, rects, k)
	bleed = model.decode({'style': 'liquid', 'look': 'thin', 'edge-bleed': 0.5})
	assert capture.groupCaptureReach(bleed, rects, k) > capture.groupCaptureReach(style, rects, k)
	# a zoom below 1 reaches further out
	wide = model.decode({'style': 'liquid', 'look': 'thin', 'zoom': 0.5})
	assert capture.groupCaptureReach(wide, rects, k) > capture.groupCaptureReach(style, rects, k)
	# the rect never leaves the viewport
	tiny = capture.groupCaptureRect(style, [(0.0, 0.0, 10.0, 10.0)], 200.0, 200, 100)
	assert tiny[0] == 0 and tiny[1] == 0
	assert 10 < tiny[2] <= 200 and 10 < tiny[3] <= 100
	assert tiny[2] % 8 == 0 and tiny[3] % 8 == 0
	# a group wholly outside the viewport has no capture rect
	assert capture.groupCaptureRect(style, [(900.0, 900.0, 50.0, 50.0)], 10.0, 400, 300) is None
	assert capture.groupCaptureRect(style, [], 10.0, 400, 300) is None
