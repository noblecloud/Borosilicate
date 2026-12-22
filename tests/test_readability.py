"""Qt-free adaptive readability core: backdrop statistics, tone state machine, grouping and look quantisation."""
import numpy as np
import pytest

from borosilicate import model, readability as r


def _solid(value, size=48):
	return np.full((size, size, 3), value, np.float32)


def _checker(size=48):
	yy, xx = np.indices((size, size))
	pattern = ((xx + yy) % 2).astype(np.float32)
	return np.repeat(pattern[..., None], 3, axis=2)


@pytest.fixture(scope='module')
def fixtures():
	return {
		'bright': _solid(0.96),
		'dark': _solid(0.04),
		'flat': _solid(0.50),
		'busy': _checker(),
	}


def test_measure_levels_separates_bright_dark_flat_and_busy(fixtures):
	bright = r.measure_levels(fixtures['bright'])
	dark = r.measure_levels(fixtures['dark'])
	flat = r.measure_levels(fixtures['flat'])
	busy = r.measure_levels(fixtures['busy'])
	assert bright.luma > 0.9 and bright.bright == pytest.approx(1.0)
	assert bright.contrast < 0.05 and bright.detail < 0.05
	assert dark.luma < 0.1 and dark.bright == 0.0
	assert dark.contrast < 0.05 and dark.detail < 0.05
	assert flat.luma == pytest.approx(0.5, abs=0.02)
	assert flat.contrast < 0.05 and flat.detail < 0.05
	# a one-pixel checkerboard has high variation, bright and dark samples, and fine detail
	assert busy.detail > 0.5
	assert busy.contrast > 0.25
	assert 0.1 < busy.bright < 0.9


def test_measure_levels_is_deterministic_and_accepts_uint8(fixtures):
	a = r.measure_levels(fixtures['busy'])
	b = r.measure_levels(fixtures['busy'])
	assert a == b
	uint8 = (fixtures['bright'] * 255.0 + 0.5).astype(np.uint8)
	from_uint8 = r.measure_levels(uint8)
	assert from_uint8.luma == pytest.approx(0.96, abs=0.02)
	assert from_uint8.bright == pytest.approx(1.0)
	with pytest.raises(ValueError):
		r.measure_levels(np.zeros((4, 4), np.float32))


def test_hysteresis_bands_keep_previous_tone():
	light = r.AdaptInput(kind='regular', appearance='light', flips=True)
	dark = r.AdaptInput(kind='regular', appearance='dark', flips=True)
	levels = lambda luma: r.BackdropLevels(luma=luma)
	# light appearance: below 0.34 dark, above 0.48 light, inside keeps previous
	assert r.resolve_tone(light, levels(0.2), 'light') == 'dark'
	assert r.resolve_tone(light, levels(0.7), 'dark') == 'light'
	assert r.resolve_tone(light, levels(0.40), 'light') == 'light'
	assert r.resolve_tone(light, levels(0.40), 'dark') == 'dark'
	assert r.resolve_tone(light, levels(0.50), 'dark') == 'light'
	# dark appearance: band 0.46..0.63
	assert r.resolve_tone(dark, levels(0.7), 'dark') == 'light'
	assert r.resolve_tone(dark, levels(0.3), 'light') == 'dark'
	assert r.resolve_tone(dark, levels(0.55), 'light') == 'light'
	assert r.resolve_tone(dark, levels(0.55), 'dark') == 'dark'
	assert r.resolve_tone(dark, levels(0.45), 'light') == 'dark'
	assert r.resolve_tone(dark, levels(0.64), 'dark') == 'light'
	# a surface that does not flip keeps its appearance
	pinned = r.AdaptInput(kind='regular', appearance='light', flips=False)
	assert r.resolve_tone(pinned, levels(0.05), 'light') == 'light'


def test_tint_tone_decides_strong_tints():
	assert r.tint_tone((0.05, 0.05, 0.08), 0.5) == 'dark'
	assert r.tint_tone((0.95, 0.95, 0.95), 0.5) == 'light'
	assert r.tint_tone((0.65, 0.65, 0.65), 0.5) is None
	assert r.tint_tone((0.05, 0.05, 0.08), 0.2) is None
	assert r.tint_tone((0.05, 0.05, 0.08, 0.8)) == 'dark'
	# tintTone overrides what the backdrop would say
	inp = r.AdaptInput(kind='regular', appearance='light', flips=True, tint_tone='dark')
	assert r.resolve_tone(inp, r.BackdropLevels(luma=0.95), 'light') == 'dark'


def test_first_reading_decides_immediately():
	inp = r.AdaptInput(kind='regular', appearance='light', flips=True)
	state = r.initial_adapt('light')
	state = r.hear(state, inp, r.BackdropLevels(luma=0.05))
	state, changed = r.settle(state, inp, state.heard)
	assert changed
	state, moving = r.step_adapt(state, inp, 0.016)
	assert state.tone == 'dark'
	assert state.mix == pytest.approx(1.0)
	assert state.labels == pytest.approx(1.0)
	assert moving is False


def test_tone_hold_and_crossfade():
	inp = r.AdaptInput(kind='regular', appearance='light', flips=True)
	state = r.initial_adapt('light')
	# settle on a bright reading first, so the surface has shown something
	state = r.hear(state, inp, r.BackdropLevels(luma=0.9))
	state, _ = r.settle(state, inp, state.heard)
	state, _ = r.step_adapt(state, inp, 0.016)
	assert state.tone == 'light' and state.shown is not None
	# now the content turns dark: the tone must be held for TONE_HOLD_S before flipping
	state = r.hear(state, inp, r.BackdropLevels(luma=0.05))
	state, changed = r.settle(state, inp, state.heard)
	assert changed
	state, moving = r.step_adapt(state, inp, 0.05)
	assert state.tone == 'light' and state.pending == 'dark'
	assert state.pending_for == pytest.approx(0.05)
	assert state.mix == pytest.approx(0.0)
	assert moving is True
	for _ in range(2):
		state, _ = r.step_adapt(state, inp, 0.1)
	assert state.tone == 'light' and state.pending == 'dark'
	assert state.pending_for == pytest.approx(0.25)
	state, _ = r.step_adapt(state, inp, 0.1)
	assert state.tone == 'dark' and state.pending is None and state.pending_for == 0.0
	# cross-fade takes TONE_FADE_S: one 0.1 s step moves 0.1 / 0.5 of the way
	assert state.mix == pytest.approx(0.2)
	assert state.labels == pytest.approx(0.2)
	for _ in range(5):
		state, _ = r.step_adapt(state, inp, 0.1)
	assert state.mix == pytest.approx(1.0)
	assert state.labels == pytest.approx(1.0)
	# a reversing call clears the pending tone
	state = r.hear(state, inp, r.BackdropLevels(luma=0.95))
	state, _ = r.settle(state, inp, state.heard)
	state, _ = r.step_adapt(state, inp, 0.1)
	assert state.pending == 'light'
	state = r.hear(state, inp, r.BackdropLevels(luma=0.05))
	state, _ = r.settle(state, inp, state.heard)
	state, _ = r.step_adapt(state, inp, 0.1)
	assert state.tone == 'dark' and state.pending is None


def test_reduced_motion_jumps_to_the_new_tone():
	inp = r.AdaptInput(kind='regular', appearance='light', flips=True)
	state = r.initial_adapt('light')
	state = r.hear(state, inp, r.BackdropLevels(luma=0.9))
	state, _ = r.settle(state, inp, state.heard)
	state, _ = r.step_adapt(state, inp, 0.016)
	state = r.hear(state, inp, r.BackdropLevels(luma=0.05))
	state, _ = r.settle(state, inp, state.heard)
	for _ in range(4):
		state, _ = r.step_adapt(state, inp, 0.1, reduced_motion=True)
	assert state.tone == 'dark' and state.mix == 1.0 and state.labels == 1.0


def test_meaningful_change_dead_band_and_clear_steps():
	inp = r.AdaptInput(kind='regular', appearance='light', flips=True)
	current = r.BackdropLevels(luma=0.5, contrast=0.2, bright=0.1, detail=0.1)
	close = r.BackdropLevels(luma=0.51, contrast=0.21, bright=0.1, detail=0.1)
	assert r.meaningful_change(inp, 'light', current, close) is False
	far = r.BackdropLevels(luma=0.56, contrast=0.2, bright=0.1, detail=0.1)
	assert r.meaningful_change(inp, 'light', current, far) is True
	clear = r.AdaptInput(kind='clear', appearance='light', flips=True)
	bright_flat = r.BackdropLevels(luma=0.85, contrast=0.05, bright=0.8, detail=0.0)
	busy_bright = r.BackdropLevels(luma=0.85, contrast=0.5, bright=0.8, detail=0.9)
	assert r.meaningful_change(clear, 'light', bright_flat, busy_bright) is True


def test_clear_glass_tone_dim_and_frost():
	clear = r.AdaptInput(kind='clear', appearance='dark', flips=True)
	flat_light = r.BackdropLevels(luma=0.9, contrast=0.05, bright=1.0, detail=0.0)
	assert r.resolve_tone(clear, flat_light, 'dark') == 'light'
	# leaving flat light: darker or busier content returns to light labels
	assert r.resolve_tone(clear, r.BackdropLevels(luma=0.5, contrast=0.1), 'light') == 'dark'
	assert r.resolve_tone(clear, r.BackdropLevels(luma=0.9, contrast=0.5), 'light') == 'dark'
	# inside the flat-light region it keeps its tone
	assert r.resolve_tone(clear, flat_light, 'light') == 'light'
	dim, frost = r.clear_look(r.BackdropLevels(luma=0.9, contrast=0.05, bright=1.0, detail=0.0))
	assert dim > 0.3 and frost == 0.0
	dim_busy, frost_busy = r.clear_look(r.BackdropLevels(luma=0.5, contrast=0.9, bright=0.6, detail=0.9))
	assert dim_busy > dim and frost_busy > 0.0
	# dark labels over flat light content need no dim layer
	look_light = r.adapt_look(flat_light, tone='light', mix=0.0, labels=0.0, kind='clear')
	assert look_light.dim == 0.0
	look_dark = r.adapt_look(r.BackdropLevels(luma=0.9, contrast=0.05, bright=1.0, detail=0.5),
	                         tone='dark', mix=1.0, labels=1.0, kind='clear')
	assert look_dark.dim > 0.0 and look_dark.frost > 0.0
	# quantised output: dim in 1/128 steps, frost in 1.5 px steps
	assert look_dark.dim == pytest.approx(round(look_dark.dim * 128.0) / 128.0)
	assert look_dark.frost == pytest.approx(round(look_dark.frost / 1.5) * 1.5)


def test_adapted_look_is_quantised():
	busy = r.BackdropLevels(luma=0.6, contrast=0.8, bright=0.5, detail=0.9)
	look = r.adapt_look(busy, tone='dark', mix=1.0, labels=1.0)
	assert look.veil > 0.0 and look.veil == pytest.approx(round(look.veil * 128.0) / 128.0)
	assert look.shadow_scale > 1.0
	assert look.shadow_scale == pytest.approx(round(look.shadow_scale * 128.0) / 128.0)
	flat_light = r.BackdropLevels(luma=0.95, contrast=0.0, bright=1.0, detail=0.0)
	flat_look = r.adapt_look(flat_light, tone='light', mix=0.0, labels=0.0)
	assert flat_look.veil == 0.0
	assert flat_look.shadow_scale < 1.0
	assert r.adapt_look(None, tone='light').veil == 0.0


def test_grouping_merges_near_panes_and_combines_by_area():
	rects = [(0, 0, 100, 100), (110, 10, 50, 50), (300, 0, 50, 50)]
	groups = r.group_rects(rects, gap=24.0)
	assert groups == [[0, 1], [2]]
	# exactly 24 px apart counts as near; 24.5 px apart does not
	assert r.group_rects([(0, 0, 50, 50), (74, 0, 50, 50)], gap=24.0) == [[0, 1]]
	assert r.group_rects([(0, 0, 50, 50), (74.5, 0, 50, 50)], gap=24.0) == [[0], [1]]
	# diagonal separation uses the Chebyshev gap
	assert r.group_rects([(0, 0, 50, 50), (70, 70, 50, 50)], gap=24.0) == [[0, 1]]
	# area weighting: 100x100 at luma 0.9 and 50x50 at luma 0.1 -> 0.74
	levels = [r.BackdropLevels(luma=0.9, bright=1.0), r.BackdropLevels(luma=0.1, bright=0.0),
	          r.BackdropLevels(luma=0.5, bright=0.0)]
	grouped = r.group_levels(rects, levels, gap=24.0)
	assert grouped[0][0] == [0, 1]
	combined = grouped[0][1]
	assert combined is not None
	assert combined.luma == pytest.approx((0.9 * 10000 + 0.1 * 2500) / 12500)
	assert grouped[1][0] == [2]
	assert grouped[1][1].luma == pytest.approx(0.5)
	assert r.combine_levels([]) is None
	assert r.combine_levels([(levels[0], 0.0)]) is None


def test_adapt_glass_applies_tone_veil_and_dim():
	glass = model.decode({'style': 'liquid', 'look': 'thin'})
	dark_look = r.AdaptedLook(tone='dark', mix=1.0, labels=1.0, veil=0.0, shadow_scale=1.0)
	adapted = r.adapt_glass(glass, dark_look)
	assert adapted is not glass
	assert adapted.tintAmount > glass.tintAmount
	assert sum(adapted.tint) < sum(glass.tint)
	veiled = r.adapt_glass(glass, r.AdaptedLook(tone='light', mix=0.0, labels=0.0, veil=0.15, shadow_scale=1.0))
	assert veiled.tintAmount > glass.tintAmount
	assert veiled.haze > glass.haze
	assert veiled.saturate < glass.saturate
	dimmed = r.adapt_glass(glass, r.AdaptedLook(tone='dark', mix=1.0, labels=1.0, dim=0.25), kind='clear')
	assert dimmed.tintAmount > glass.tintAmount
	assert sum(dimmed.tint) < sum(glass.tint)
	assert r.adapt_glass(None, dark_look) is None


def test_adapt_uniforms_pack_regular_and_clear_looks():
	regular = r.AdaptedLook(tone='dark', mix=0.75, labels=1.0, veil=0.25, shadow_scale=1.5)
	adapt, extra = r.adapt_uniforms(regular, 'regular', 40.0)
	assert adapt == pytest.approx((0.75, 1.0, 0.25, 0.0))
	assert extra == pytest.approx((1.0, 0.0, 0.0, 0.0))
	clear = r.AdaptedLook(tone='dark', mix=1.0, labels=1.0, dim=0.375, frost=3.0)
	adapt, extra = r.adapt_uniforms(clear, 'clear', 40.0)
	assert adapt == pytest.approx((1.0, 1.0, 0.0, 0.375))
	assert extra == pytest.approx((1.0, 1.0, 3.0 / 40.0, 0.0))
	# frost is only converted for clear glass and when a short side is known
	assert r.adapt_uniforms(clear, 'clear', 0.0)[1][2] == 0.0
	assert r.adapt_uniforms(clear, 'regular', 40.0)[1][2] == 0.0
	assert r.adapt_uniforms(None) == ((0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0))


def test_adapt_glass_clear_frost_and_short_side():
	glass = model.decode({'style': 'liquid', 'look': 'thin'})
	look = r.AdaptedLook(tone='dark', mix=1.0, labels=1.0, dim=0.25, frost=3.0)
	with_side = r.adapt_glass(glass, look, 'clear', short_side=40.0)
	assert with_side.blur == pytest.approx(max(glass.blur, 3.0 / 40.0))
	assert with_side.tintAmount > glass.tintAmount
	without_side = r.adapt_glass(glass, look, 'clear')
	assert without_side.blur == pytest.approx(glass.blur)
	assert without_side.tintAmount == pytest.approx(with_side.tintAmount)


def test_levels_from_measure_bytes_decodes_rgba8_texels():
	raw = bytes([255, 128, 64, 32, 0, 0, 0, 0])
	levels = r.levels_from_measure_bytes(raw, 2)
	assert len(levels) == 2
	assert levels[0].luma == pytest.approx(1.0)
	assert levels[0].contrast == pytest.approx(128 / 255.0)
	assert levels[0].bright == pytest.approx(64 / 255.0)
	assert levels[0].detail == pytest.approx(32 / 255.0)
	assert levels[1] == r.BackdropLevels()
	assert r.levels_from_measure_bytes(b'', 0) == []
