"""Adaptive readability core: Qt-free backdrop statistics and tone decisions (numpy only).

Glass can adapt to what sits behind it so its labels stay readable. This module holds the pure parts:

* `measure_levels` reads a small, deterministic grid of samples from a backdrop region and reports mean luma,
  contrast (twice the standard deviation), the share of bright samples and fine detail (luma steps between
  neighbouring samples).
* `resolve_tone` picks the label/glass tone from those levels with hysteresis bands, so glass does not flicker
  between light and dark around a threshold.
* `step_adapt` is the temporal state machine: readings ease in, a new tone must be called for for `TONE_HOLD_S`
  seconds before it is taken, and the glass cross-fades to it over `TONE_FADE_S` seconds. `adapt_look` turns the
  settled state into quantised dim, veil and shadow numbers.
* `group_rects` and `combine_levels` merge nearby panes (within `GROUP_GAP` logical pixels) into one area-weighted
  reading, so a row of small panes adapts as one.

Nothing here imports Qt. The widgets and style modules feed it numpy backdrop arrays and apply the result.

Tone names follow the labels they carry: ``'light'`` is light glass with dark labels, ``'dark'`` is dark glass with
light labels.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

import numpy as np

__all__ = (
	'BackdropLevels', 'AdaptInput', 'AdaptState', 'AdaptedLook', 'HYSTERESIS', 'TONE_HOLD_S', 'TONE_FADE_S',
	'SETTLE_S', 'CLEAR_SETTLE_S', 'GROUP_GAP', 'STRONG_TINT', 'CLEAR_DIM', 'CLEAR_BUSY_DIM',
	'CLEAR_DETAIL_FROST', 'SHADOW_OVER_TEXT', 'SHADOW_OVER_LIGHT', 'READING_DEAD_BAND', 'LUMA',
	'luma', 'measure_levels', 'smoothstep', 'quantise', 'tint_tone', 'is_small', 'initial_adapt',
	'resolve_tone', 'clear_look', 'meaningful_change', 'hear', 'settle', 'step_adapt', 'combine_levels',
	'group_rects', 'group_levels', 'adapt_look', 'look_from_state', 'adapt_glass', 'resolve_levels',
	'adapt_uniforms', 'levels_from_measure_bytes',
)

LUMA = (0.2126, 0.7152, 0.0722)

#: Mean-luma bands for flipping tone. Inside a band the glass keeps its previous tone.
HYSTERESIS = {
	'light': (0.34, 0.48),
	'dark': (0.46, 0.63),
}

#: Seconds a reading must call for a new tone before the glass takes it.
TONE_HOLD_S = 0.35
#: Seconds for the light/dark cross-fade.
TONE_FADE_S = 0.5
#: Exponential settle time constants for the measured levels.
SETTLE_S = 0.29
CLEAR_SETTLE_S = 0.55
#: Panes closer than this (logical pixels, on both axes) adapt as one group.
GROUP_GAP = 24.0

#: A tint at least this opaque decides its own label tone.
STRONG_TINT = 0.45
#: Clear glass dimming over bright content, and extra dimming over busy bright content.
CLEAR_DIM = 0.35
CLEAR_BUSY_DIM = 0.25
#: Clear glass frost (Gaussian sigma, logical px) over dense detail.
CLEAR_DETAIL_FROST = 3.0
#: Regular glass shadow strength multipliers over text and over flat light.
SHADOW_OVER_TEXT = 1.5
SHADOW_OVER_LIGHT = 0.5
#: Readings closer than this change the glass by less than a visible step.
READING_DEAD_BAND = 0.03

_SMALL_SIZE = 88.0
_CLEAR_DIM_STEP = 0.06
_CLEAR_FROST_STEP = 1.0
_CLEAR_READING_SHARE = 0.45
_LEVEL_KEYS = ('luma', 'contrast', 'bright', 'detail')


@dataclass(frozen=True)
class BackdropLevels:
	"""Backdrop statistics for one region, all in 0..1."""

	luma: float = 0.0
	contrast: float = 0.0
	bright: float = 0.0
	detail: float = 0.0

	def values(self) -> tuple[float, float, float, float]:
		return self.luma, self.contrast, self.bright, self.detail

	def get(self, key: str) -> float:
		return float(getattr(self, key))


@dataclass(frozen=True)
class AdaptInput:
	"""What kind of surface is adapting and what appearance it would have without adapting."""

	kind: str = 'regular'          # 'regular' or 'clear'
	appearance: str = 'light'      # 'light' or 'dark'
	flips: bool = True             # whether the glass may change tone with the backdrop
	tint_tone: str | None = None   # tone a strong tint calls for, which the backdrop cannot override


@dataclass(frozen=True)
class AdaptState:
	"""Pure state of one adapting surface; pass it in with the time step and take the next state out."""

	target: BackdropLevels | None = None
	heard: BackdropLevels | None = None
	shown: BackdropLevels | None = None
	tone: str = 'light'
	mix: float = 0.0          # 0 = light glass, 1 = dark glass
	labels: float = 0.0       # 0 = dark labels, 1 = light labels
	pending: str | None = None
	pending_for: float = 0.0


@dataclass(frozen=True)
class AdaptedLook:
	"""Quantised numbers a surface applies to its glass and ink for the current tone and backdrop."""

	tone: str = 'light'
	mix: float = 0.0
	labels: float = 0.0
	dim: float = 0.0          # clear glass black dim layer, 0..0.6
	veil: float = 0.0         # regular glass face veil over busy detail, 0..~0.19
	shadow_scale: float = 1.0 # regular glass shadow strength multiplier
	frost: float = 0.0        # clear glass frost sigma (logical px)


def smoothstep(edge0: float, edge1: float, x: float) -> float:
	"""Hermite step from 0 at `edge0` to 1 at `edge1` (clamped)."""
	if edge1 == edge0:
		return 0.0 if x < edge0 else 1.0
	t = (float(x) - edge0) / (edge1 - edge0)
	t = min(1.0, max(0.0, t))
	return t * t * (3.0 - 2.0 * t)


def quantise(value: float, step: float = 1.0 / 128.0) -> float:
	"""Round `value` to the nearest multiple of `step`."""
	if step <= 0.0:
		return float(value)
	return round(float(value) / step) * step


def luma(rgb) -> np.ndarray:
	"""Rec. 709 luma of an RGB array (H x W x 3 or H x W x 4), float32."""
	arr = np.asarray(rgb, dtype=np.float32)
	if arr.ndim == 2:
		return arr
	return arr[..., 0] * LUMA[0] + arr[..., 1] * LUMA[1] + arr[..., 2] * LUMA[2]


def _as_float_rgb(rgb) -> np.ndarray:
	arr = np.asarray(rgb)
	if arr.ndim != 3 or arr.shape[2] < 3:
		raise ValueError('backdrop must be an H x W x 3 (or x 4) array')
	if np.issubdtype(arr.dtype, np.integer):
		arr = arr.astype(np.float32) / 255.0
	else:
		arr = arr.astype(np.float32)
	if arr.shape[2] > 3:
		arr = arr[..., :3]
	return arr


def _hash_jitter(ix: np.ndarray, iy: np.ndarray, seed: int) -> np.ndarray:
	"""Deterministic 0..1 jitter for each grid cell (an integer mix, no global random state)."""
	h = (ix.astype(np.uint64) * np.uint64(374761393) + iy.astype(np.uint64) * np.uint64(668265263)
	     + np.uint64(seed & 0xFFFFFFFF) * np.uint64(2246822519)) & np.uint64(0xFFFFFFFF)
	h = ((h ^ (h >> np.uint64(13))) * np.uint64(1274126177)) & np.uint64(0xFFFFFFFF)
	h = h ^ (h >> np.uint64(16))
	return (h & np.uint64(0xFFFFFF)).astype(np.float64) / float(0x1000000)


def _sample_bilinear(lum: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
	h, w = lum.shape
	x = np.clip(x, 0.0, max(0.0, w - 1.0))
	y = np.clip(y, 0.0, max(0.0, h - 1.0))
	x0 = np.floor(x).astype(np.int64)
	y0 = np.floor(y).astype(np.int64)
	x1 = np.minimum(x0 + 1, w - 1)
	y1 = np.minimum(y0 + 1, h - 1)
	fx = x - x0
	fy = y - y0
	top = lum[y0, x0] * (1.0 - fx) + lum[y0, x1] * fx
	bottom = lum[y1, x0] * (1.0 - fx) + lum[y1, x1] * fx
	return top * (1.0 - fy) + bottom * fy


def measure_levels(rgb, *, grid: int = 16, detail_px: float = 1.5, seed: int = 0) -> BackdropLevels:
	"""Measure mean luma, contrast, bright share and detail of a backdrop region.

	`rgb` is an H x W x 3 float array in 0..1 (uint8 arrays are scaled). The region is sampled on a `grid` x
	`grid` grid, each cell jittered deterministically so regular patterns such as text lines do not lock onto the
	grid. Detail compares each sample with the luma `detail_px` pixels to its right and below, averaging
	``|dx| + |dy|`` and doubling it (clamped to 1).
	"""
	arr = _as_float_rgb(rgb)
	h, w = arr.shape[:2]
	if h < 1 or w < 1:
		return BackdropLevels()
	grid = max(1, int(grid))
	lum = luma(arr)
	xs = np.arange(grid, dtype=np.int64)
	ys = np.arange(grid, dtype=np.int64)
	ix, iy = np.meshgrid(xs, ys)
	jx = _hash_jitter(ix, iy, seed)
	jy = _hash_jitter(ix, iy, seed + 7919)
	sx = (ix + jx) / grid * w - 0.5
	sy = (iy + jy) / grid * h - 0.5
	sampled = _sample_bilinear(lum, sx, sy)
	step = max(0.5, float(detail_px))
	right = _sample_bilinear(lum, sx + step, sy)
	down = _sample_bilinear(lum, sx, sy + step)
	detail = np.abs(right - sampled) + np.abs(down - sampled)
	mean = float(sampled.mean())
	variance = max(float((sampled * sampled).mean()) - mean * mean, 0.0)
	contrast = min(2.0 * math.sqrt(variance), 1.0)
	bright = float((sampled >= 0.6).mean())
	detail_level = min(float(detail.mean()) * 2.0, 1.0)
	return BackdropLevels(luma=mean, contrast=contrast, bright=bright, detail=detail_level)


def tint_tone(tint, alpha: float | None = None) -> str | None:
	"""Tone a strong tint calls for: dark for a dark tint, light for a pale one, None otherwise."""
	if tint is None:
		return None
	if isinstance(tint, (tuple, list)) and len(tint) == 4 and alpha is None:
		alpha = float(tint[3])
		tint = tint[:3]
	if alpha is None or float(alpha) < STRONG_TINT:
		return None
	r, g, b = (float(c) for c in tint[:3])
	value = r * LUMA[0] + g * LUMA[1] + b * LUMA[2]
	if value < 0.52:
		return 'dark'
	if value > 0.78:
		return 'light'
	return None


def is_small(width: float, height: float, floating: bool = False, limit: float = _SMALL_SIZE) -> bool:
	"""Whether a surface is small enough to flip tone with its backdrop (controls, toolbars, small panes)."""
	if floating:
		return False
	return min(float(width), float(height)) <= float(limit)


def initial_adapt(appearance: str = 'light') -> AdaptState:
	"""Fresh state for a surface with the given starting appearance."""
	appearance = 'dark' if appearance == 'dark' else 'light'
	return AdaptState(tone=appearance, mix=1.0 if appearance == 'dark' else 0.0,
	                  labels=1.0 if appearance == 'dark' else 0.0)


def clear_look(levels: BackdropLevels | None) -> tuple[float, float]:
	"""Clear glass's (dim, frost) over these levels, before label fading and quantisation."""
	if levels is None:
		return 0.0, 0.0
	busy = smoothstep(0.1, 0.4, levels.detail)
	brightness = max(levels.luma, 2.0 * levels.bright)
	dim = (CLEAR_DIM * smoothstep(0.3, 0.75, brightness)
	       + CLEAR_BUSY_DIM * busy * smoothstep(0.03, 0.2, levels.bright))
	return dim, CLEAR_DETAIL_FROST * busy


def _clear_tone(previous: str, levels: BackdropLevels | None) -> str:
	if levels is None:
		return previous
	flat_light = levels.luma > 0.7 and levels.contrast < 0.22
	leave_flat_light = levels.luma < 0.6 or levels.contrast > 0.32
	if previous == 'light':
		return 'dark' if leave_flat_light else 'light'
	return 'light' if flat_light else 'dark'


def resolve_tone(inp: AdaptInput, levels: BackdropLevels | None, previous: str) -> str:
	"""The tone the labels on the glass should take for these levels, keeping `previous` inside hysteresis."""
	if inp.tint_tone:
		return inp.tint_tone
	if levels is None:
		return _clear_tone(inp.appearance, None) if inp.kind == 'clear' else inp.appearance
	if inp.kind == 'clear':
		return _clear_tone(previous, levels)
	if not inp.flips:
		return inp.appearance
	low, high = HYSTERESIS.get(inp.appearance, HYSTERESIS['light'])
	if levels.luma > high:
		return 'light'
	if levels.luma < low:
		return 'dark'
	return previous


def meaningful_change(inp: AdaptInput, tone: str, current: BackdropLevels | None, nxt: BackdropLevels) -> bool:
	"""Whether `nxt` differs enough from `current` to act on."""
	if current is None:
		return True
	if resolve_tone(inp, nxt, tone) != resolve_tone(inp, current, tone):
		return True
	if inp.kind == 'clear':
		now_dim, now_frost = clear_look(current)
		then_dim, then_frost = clear_look(nxt)
		return abs(then_dim - now_dim) >= _CLEAR_DIM_STEP or abs(then_frost - now_frost) >= _CLEAR_FROST_STEP
	return any(abs(nxt.get(key) - current.get(key)) > READING_DEAD_BAND for key in _LEVEL_KEYS)


def hear(state: AdaptState, inp: AdaptInput, levels: BackdropLevels) -> AdaptState:
	"""Take in one backdrop reading; clear glass averages successive readings to damp scrolling wobble."""
	share = _CLEAR_READING_SHARE if inp.kind == 'clear' else 1.0
	if state.heard is None or share >= 1.0:
		return replace(state, heard=levels)
	from_levels = state.heard
	values = {}
	for key in _LEVEL_KEYS:
		values[key] = from_levels.get(key) + (levels.get(key) - from_levels.get(key)) * share
	return replace(state, heard=BackdropLevels(**values))


def settle(state: AdaptState, inp: AdaptInput, levels: BackdropLevels | None) -> tuple[AdaptState, bool]:
	"""Act on what a surface hears, when it would visibly change the glass."""
	if levels is None:
		return state, False
	if not meaningful_change(inp, state.tone, state.target, levels):
		return state, False
	return replace(state, target=levels), True


def step_adapt(state: AdaptState, inp: AdaptInput, dt: float, reduced_motion: bool = False) -> tuple[AdaptState, bool]:
	"""Advance one frame of `dt` seconds. Returns the next state and whether it is still moving."""
	seconds = max(0.0, min(float(dt), 0.1))
	first = state.shown is None
	shown = state.shown
	moving = False
	if state.target is not None:
		if shown is None or reduced_motion:
			shown = state.target
		else:
			tau = CLEAR_SETTLE_S if inp.kind == 'clear' else SETTLE_S
			k = 1.0 - math.exp(-seconds / tau)
			values = {}
			for key in _LEVEL_KEYS:
				values[key] = shown.get(key) + (state.target.get(key) - shown.get(key)) * k
			nxt = BackdropLevels(**values)
			if any(abs(nxt.get(key) - state.target.get(key)) > 0.004 for key in _LEVEL_KEYS):
				shown = nxt
				moving = True
			else:
				shown = state.target
	wanted = resolve_tone(inp, state.target if state.target is not None else shown, state.tone)
	tone = state.tone
	pending: str | None = None
	pending_for = 0.0
	if wanted != state.tone:
		pending_for = (state.pending_for if state.pending == wanted else 0.0) + seconds
		if first or inp.tint_tone or pending_for >= TONE_HOLD_S:
			tone = wanted
			pending_for = 0.0
		else:
			pending = wanted
			moving = True
	glass_tone = inp.appearance if (inp.kind == 'clear' or not inp.flips) else tone
	want_mix = 1.0 if glass_tone == 'dark' else 0.0
	step = seconds / TONE_FADE_S if TONE_FADE_S > 0 else 1.0

	def toward(value: float, target: float) -> float:
		if target > value:
			return min(target, value + step)
		return max(target, value - step)

	mix = state.mix
	if reduced_motion or not inp.flips or first:
		mix = want_mix
	elif mix != want_mix:
		mix = toward(mix, want_mix)
		if mix != want_mix:
			moving = True
	want_labels = 1.0 if tone == 'dark' else 0.0
	labels = state.labels
	if reduced_motion or first:
		labels = want_labels
	elif labels != want_labels:
		labels = toward(labels, want_labels)
		if labels != want_labels:
			moving = True
	if (shown is state.shown and tone == state.tone and mix == state.mix and labels == state.labels
	        and pending == state.pending and pending_for == state.pending_for):
		return state, moving
	return replace(state, shown=shown, tone=tone, mix=mix, labels=labels, pending=pending,
	               pending_for=pending_for), moving


def combine_levels(parts: Iterable[tuple[BackdropLevels, float]]) -> BackdropLevels | None:
	"""Area-weighted mean of several readings; None when no part has positive weight."""
	total = 0.0
	sums = {key: 0.0 for key in _LEVEL_KEYS}
	for levels, weight in parts:
		weight = float(weight)
		if not (weight > 0.0) or levels is None:
			continue
		total += weight
		for key in _LEVEL_KEYS:
			sums[key] += levels.get(key) * weight
	if total <= 0.0:
		return None
	return BackdropLevels(**{key: sums[key] / total for key in _LEVEL_KEYS})


def _rect_bounds(rect) -> tuple[float, float, float, float]:
	if hasattr(rect, 'x') and callable(getattr(rect, 'x')):
		x, y = float(rect.x()), float(rect.y())
		return x, y, x + float(rect.width()), y + float(rect.height())
	if isinstance(rect, dict):
		x, y = float(rect.get('x', 0.0)), float(rect.get('y', 0.0))
		return x, y, x + float(rect.get('w', rect.get('width', 0.0))), y + float(rect.get('h', rect.get('height', 0.0)))
	values = list(rect)
	if len(values) == 4:
		x, y, w, h = (float(v) for v in values)
		return x, y, x + w, y + h
	raise ValueError('rect must be (x, y, width, height), a mapping or a QRectF-like object')


def _near(a: tuple[float, float, float, float], b: tuple[float, float, float, float], gap: float) -> bool:
	gap_x = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
	gap_y = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
	return gap_x <= gap and gap_y <= gap


def group_rects(rects: Sequence, gap: float = GROUP_GAP) -> list[list[int]]:
	"""Group rectangles whose Chebyshev gap is at most `gap` (logical px) into connected components."""
	bounds = [_rect_bounds(rect) for rect in rects]
	count = len(bounds)
	parent = list(range(count))

	def find(i: int) -> int:
		while parent[i] != i:
			parent[i] = parent[parent[i]]
			i = parent[i]
		return i

	def union(i: int, j: int) -> None:
		ri, rj = find(i), find(j)
		if ri != rj:
			parent[max(ri, rj)] = min(ri, rj)

	for i in range(count):
		for j in range(i + 1, count):
			if _near(bounds[i], bounds[j], gap):
				union(i, j)
	groups: dict[int, list[int]] = {}
	for index in range(count):
		groups.setdefault(find(index), []).append(index)
	return [groups[root] for root in sorted(groups)]


def group_levels(rects: Sequence, levels: Sequence[BackdropLevels | None],
                 gap: float = GROUP_GAP) -> list[tuple[list[int], BackdropLevels | None]]:
	"""Combine readings for nearby panes: each group's levels are area-weighted over its panes."""
	groups = group_rects(rects, gap)
	result: list[tuple[list[int], BackdropLevels | None]] = []
	for indices in groups:
		parts = []
		for index in indices:
			levels_i = levels[index] if index < len(levels) else None
			if levels_i is None:
				continue
			box = _rect_bounds(rects[index])
			area = max(0.0, (box[2] - box[0]) * (box[3] - box[1]))
			parts.append((levels_i, area))
		result.append((indices, combine_levels(parts)))
	return result


def adapt_look(levels: BackdropLevels | None, tone: str = 'light', mix: float = 0.0, labels: float | None = None,
               kind: str = 'regular') -> AdaptedLook:
	"""Quantised glass look for the current tone and backdrop levels."""
	if labels is None:
		labels = 1.0 if tone == 'dark' else 0.0
	mix = min(1.0, max(0.0, float(mix)))
	labels = min(1.0, max(0.0, float(labels)))
	if levels is None:
		return AdaptedLook(tone=tone, mix=mix, labels=labels)
	busy = smoothstep(0.1, 0.4, levels.detail)
	if kind == 'clear':
		dim, frost = clear_look(levels)
		fade = labels * labels * (3.0 - 2.0 * labels)
		return AdaptedLook(tone=tone, mix=mix, labels=labels, dim=quantise(dim * fade, 1.0 / 128.0),
		                   veil=0.0, shadow_scale=1.0, frost=quantise(frost, 1.5))
	veil = round(busy * 12.0) / 64.0
	flat_light = levels.luma * (1.0 - busy) * (1.0 - smoothstep(0.1, 0.4, levels.contrast))
	scale = (1.0 + SHADOW_OVER_TEXT * busy) * (1.0 - SHADOW_OVER_LIGHT * smoothstep(0.6, 0.95, flat_light))
	return AdaptedLook(tone=tone, mix=mix, labels=labels, dim=0.0, veil=quantise(veil, 1.0 / 128.0),
	                   shadow_scale=quantise(scale, 1.0 / 128.0), frost=0.0)


def look_from_state(state: AdaptState, levels: BackdropLevels | None, inp: AdaptInput) -> AdaptedLook:
	"""The look for a settled state and the levels it is showing."""
	return adapt_look(levels, state.tone, state.mix, state.labels, inp.kind)


def resolve_levels(state: AdaptState, inp: AdaptInput, levels: BackdropLevels,
                   steps: int = 4, dt: float = 0.1) -> AdaptState:
	"""Take in a static reading and settle immediately, honouring the tone hold without a frame loop.

	Used as the deterministic static-backdrop fallback (CPU/OpenGL panes, control faces and initial RHI looks),
	where there is no animation clock: the state machine still runs through `hear`, `settle` and `step_adapt`
	(reduced motion, so the fade jumps) for enough steps to pass `TONE_HOLD_S`.
	"""
	state = hear(state, inp, levels)
	state, _ = settle(state, inp, state.heard)
	for _ in range(max(1, int(steps))):
		state, _ = step_adapt(state, inp, dt, reduced_motion=True)
	return state


def adapt_uniforms(look: AdaptedLook | None, kind: str = 'regular', short_side: float = 0.0
                   ) -> tuple[tuple[float, float, float, float], tuple[float, float, float, float]]:
	"""Pack an `AdaptedLook` into the two GPU shader uniform vectors.

	`uAdapt` carries (mix, labels, veil, dim) and `uAdaptExtra` carries (active, clear kind, clear frost
	blur share, unused). The values mirror `adapt_glass` exactly so the shader path and the CPU path
	agree; a missing look packs zeros (the shader takes the unchanged path). Clear frost is converted
	from a Gaussian sigma in logical pixels to a share of the pane's shorter side, the unit the shaders'
	blur uses.
	"""
	if look is None:
		return (0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)
	clear = kind == 'clear'
	frost_share = 0.0
	if clear and look.frost > 0.0 and short_side > 0.0:
		frost_share = float(look.frost) / float(short_side)
	return ((float(look.mix), float(look.labels), float(look.veil), float(look.dim)),
	        (1.0, 1.0 if clear else 0.0, frost_share, 0.0))


def levels_from_measure_bytes(raw, count: int) -> list[BackdropLevels]:
	"""Decode `count` RGBA8 measurement texels (luma, contrast, bright, detail) into `BackdropLevels`."""
	count = max(0, int(count))
	if count == 0:
		return []
	data = np.frombuffer(bytes(raw), dtype=np.uint8, count=count * 4).reshape(count, 4)
	values = data.astype(np.float64) / 255.0
	return [BackdropLevels(luma=float(row[0]), contrast=float(row[1]), bright=float(row[2]),
	                       detail=float(row[3])) for row in values]


def adapt_glass(glass, look: AdaptedLook, kind: str = 'regular', short_side: float = 0.0):
	"""Apply a look's tone veil or dim to a frozen glass spec (a `Glass`-like dataclass).

	Returns `glass` unchanged for a falsy spec. Regular glass cross-fades its tint toward the tone and veils
	toward the opposite pole of the labels over busy detail; clear glass adds a black dim layer and, when
	`short_side` (logical px) is given, enough frost for the clear look's sigma.
	"""
	if glass is None or look is None:
		return glass
	tint = np.asarray(getattr(glass, 'tint', (1.0, 1.0, 1.0)), dtype=np.float64)
	amount = float(getattr(glass, 'tintAmount', 0.0))
	haze = float(getattr(glass, 'haze', 0.0))
	saturate = float(getattr(glass, 'saturate', 1.0))
	blur = float(getattr(glass, 'blur', 0.0))
	dark_tint = np.array([0.055, 0.055, 0.086], dtype=np.float64)
	light_tint = np.array([0.94, 0.95, 0.97], dtype=np.float64)
	if kind == 'clear':
		dim = min(1.0, max(0.0, float(look.dim)))
		if dim > 0.0:
			tint = tint * (1.0 - dim)
			amount = min(1.0, amount + dim)
		if look.frost > 0.0 and short_side > 0.0:
			blur = max(blur, float(look.frost) / float(short_side))
	else:
		mix = min(1.0, max(0.0, float(look.mix)))
		if mix > 0.0:
			tint = tint * (1.0 - mix) + dark_tint * mix
			amount = amount + mix * max(0.0, 0.30 - amount)
		veil = min(1.0, max(0.0, float(look.veil)))
		if veil > 0.0:
			pole = dark_tint if look.labels >= 0.5 else light_tint
			tint = tint * (1.0 - veil) + pole * veil
			amount = min(1.0, amount + 0.5 * veil)
			haze = min(1.0, haze + 0.5 * veil)
			saturate = saturate * (1.0 - veil)
	tint_tuple = tuple(float(c) for c in np.clip(tint, 0.0, 1.0))
	changes = {'tint': tint_tuple, 'tintAmount': float(min(1.0, max(0.0, amount))), 'haze': float(min(1.0, max(0.0, haze))),
	           'saturate': float(max(0.0, saturate)), 'blur': float(max(0.0, blur))}
	try:
		return replace(glass, **changes)
	except TypeError:
		return glass
