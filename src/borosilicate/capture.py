"""Perceptual capture scale and retained-capture bookkeeping (Qt-free).

A GPU glass pane reads a captured copy of what is behind it. The capture does not need the
backdrop's full resolution when the pane blurs what it reads: a Gaussian blur of radius `r`
already removes the detail a coarser capture grid would alias, so `chooseCaptureScale` picks
the cheapest (lowest) capture scale in a fixed bucket set whose residual high-frequency
leakage stays at or under 0.05, falling back to the finest bucket.

The other half is bookkeeping for the retained capture cache: a capture is only valid while
the scene state that fed it (the backdrop and every draw below it that reaches its region)
is unchanged. `regionSignature` digests that state and `CaptureCache` tracks which captures
can be kept across frames.
"""
from __future__ import annotations

import collections
import hashlib
import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np

__all__ = (
	'CAPTURE_SCALE_BUCKETS', 'CAPTURE_SCALE_THIRD_BUCKETS', 'CAPTURE_SCALE_SAFE_BUCKETS',
	'CAPTURE_SCALE_SAFE_THIRD_BUCKETS', 'CAPTURE_LEAK_THRESHOLD',
	'gaussianAttenuation', 'gaussianLeak', 'chooseCaptureScale', 'glassCaptureScale',
	'CaptureRequest', 'CapturePlan', 'CaptureCache', 'alignCaptureRect', 'intersects',
	'regionSignature', 'planCaptures', 'groupCaptureReach', 'groupCaptureRect',
	'normaliseCaptureScale', 'captureScaleFor', 'sceneDigest', 'opDescriptor', 'planGroupCaptures',
)

#: Capture scales (capture texels per device pixel) the chooser may pick, coarsest first.
CAPTURE_SCALE_BUCKETS = (0.125, 0.25, 0.5)
#: The same, with a third included, for a pixel length at or under 1/3 (a 3x display).
CAPTURE_SCALE_THIRD_BUCKETS = (0.125, 0.25, 1.0 / 3.0, 0.5)
#: Device resolution as the final candidate: for a renderer that must not downscale when the blur cannot hide it.
CAPTURE_SCALE_SAFE_BUCKETS = CAPTURE_SCALE_BUCKETS + (1.0,)
CAPTURE_SCALE_SAFE_THIRD_BUCKETS = CAPTURE_SCALE_THIRD_BUCKETS + (1.0,)
#: Highest share of high-frequency detail a capture may let through.
CAPTURE_LEAK_THRESHOLD = 0.05


def _finite(value, label: str) -> float:
	number = float(value)
	if not math.isfinite(number):
		raise ValueError(f'capture {label} must be a finite number, not {value!r}')
	return number


def _share(value, label: str) -> float:
	number = _finite(value, label)
	if not 0.0 <= number <= 1.0:
		raise ValueError(f'capture {label} must be between 0 and 1, not {value!r}')
	return number


def _validateBucket(bucket) -> float:
	number = _finite(bucket, 'bucket')
	if not 0.0 < number <= 1.0:
		raise ValueError(f'capture bucket must be above 0 and at most 1, not {bucket!r}')
	return number


def gaussianAttenuation(radius: float, bucket: float) -> float:
	"""How much of the detail a Gaussian blur of `radius` leaves at capture scale `bucket`.

	The blur's residual response at the capture grid is `exp(-pi^2 r^2 b^2 / 4)`: 1 when the
	blur is zero (nothing removed), falling toward 0 as the blur covers more capture texels.
	"""
	r = max(0.0, _finite(radius, 'blur radius'))
	b = _validateBucket(bucket)
	if r == 0.0:
		return 1.0
	x = math.pi * r * b * 0.5
	return math.exp(-x * x)


def gaussianLeak(blur_radius: float, bucket: float, *, blur_fill_radius: float = 0.0,
                 blur_fill_opacity: float = 0.0, face_fill_opacity: float = 0.0) -> float:
	"""Share of high-frequency detail that leaks through a capture at `bucket`.

	`blur_radius` is the main blur (device pixels); `blur_fill_radius` an optional second,
	coarser sample blended in with `blur_fill_opacity`; `face_fill_opacity` is how much of the
	face is covered by a solid fill over the backdrop, which hides leakage too. The leak is
	`(1 - face_fill_opacity) * (blur_fill_opacity * A(blur_fill_radius) + (1 - blur_fill_opacity) * A(blur_radius))`.
	"""
	r = max(0.0, _finite(blur_radius, 'blur radius'))
	r_fill = max(0.0, _finite(blur_fill_radius, 'blur fill radius'))
	fill = _share(blur_fill_opacity, 'blur fill opacity')
	face = _share(face_fill_opacity, 'face fill opacity')
	attenuation = (fill * gaussianAttenuation(r_fill, bucket)
	               + (1.0 - fill) * gaussianAttenuation(r, bucket))
	return (1.0 - face) * attenuation


def chooseCaptureScale(blur_radius: float, *, blur_fill_radius: float = 0.0,
                       blur_fill_opacity: float = 0.0, face_fill_opacity: float = 0.0,
                       pixel_length: float = 1.0, threshold: float = CAPTURE_LEAK_THRESHOLD,
                       buckets: Iterable[float] | None = None) -> float:
	"""Lowest capture scale whose blur keeps high-frequency leakage at or under `threshold`.

	`pixel_length` is one device pixel as a share of a logical pixel (`1 / devicePixelRatio`):
	at or under a third, the bucket set includes a third. Returns the last (finest) bucket
	when none meets the threshold, so the result is always a member of the bucket set.
	"""
	_finite(blur_radius, 'blur radius')
	limit = _finite(threshold, 'leak threshold')
	if not 0.0 < limit <= 1.0:
		raise ValueError(f'capture leak threshold must be above 0 and at most 1, not {threshold!r}')
	length = _finite(pixel_length, 'pixel length')
	if buckets is None:
		candidates = CAPTURE_SCALE_BUCKETS if length > 1.0 / 3.0 + 1e-6 else CAPTURE_SCALE_THIRD_BUCKETS
	else:
		candidates = tuple(buckets)
		if not candidates:
			raise ValueError('capture bucket set is empty')
		for bucket in candidates:
			_validateBucket(bucket)
		if list(candidates) != sorted(candidates):
			raise ValueError('capture buckets must be in ascending order')
	for bucket in candidates:
		if gaussianLeak(blur_radius, bucket, blur_fill_radius=blur_fill_radius,
		                blur_fill_opacity=blur_fill_opacity, face_fill_opacity=face_fill_opacity) <= limit:
			return float(bucket)
	return float(candidates[-1])


def glassCaptureScale(glass, short_side: float, *, dpr: float = 1.0,
                      threshold: float = CAPTURE_LEAK_THRESHOLD,
                      buckets: Iterable[float] | None = None,
                      allow_full: bool = False) -> float:
	"""`chooseCaptureScale` for a `model.Glass` and its short side in device pixels.

	The blur radius is the one the group shader's blur disc uses: a box of radius
	`max(1, floor(blur * short / 2))` smoothed to `sqrt(2) * sqrt(r (r + 1))`, plus the
	extra `blur-rim` width at the rim (`0.025 * blur-rim * short`).

	With `allow_full`, the chooser adds device resolution as its last candidate and a pane
	whose bevel still reads the backdrop sharply (`blur-rim` under 1, so the rim's soft mix is
	not the blurred sample) stays at full resolution: the blur-based leak bound only covers
	what the pane blurs.
	"""
	short = _finite(short_side, 'short side')
	if short <= 0.0:
		raise ValueError(f'capture short side must be above 0, not {short_side!r}')
	ratio = _finite(dpr, 'device pixel ratio')
	if ratio <= 0.0:
		raise ValueError(f'capture device pixel ratio must be above 0, not {dpr!r}')
	if allow_full and float(glass.blurRim) < 1.0:
		return 1.0
	if buckets is None and allow_full:
		third = 1.0 / ratio <= 1.0 / 3.0 + 1e-6
		buckets = CAPTURE_SCALE_SAFE_THIRD_BUCKETS if third else CAPTURE_SCALE_SAFE_BUCKETS
	box = max(1.0, math.floor(glass.blur * short * 0.5))
	radius = 1.4142135623730951 * math.sqrt(box * (box + 1.0)) + 0.025 * max(0.0, glass.blurRim) * short
	return chooseCaptureScale(radius, pixel_length=1.0 / ratio, threshold=threshold, buckets=buckets)


# --- capture regions, signatures and plans ---------------------------------------------------------------

CaptureRect = tuple  # (x, y, width, height) in device pixels


def groupCaptureReach(style, rects, k: float) -> float:
	"""Device pixels beyond a merged group's bounding box the group shader may read the backdrop from.

	The bound covers the scissor's smooth-min dip, the Snell pull (with dispersion), the zoom
	term, the blur disc (with room for its coarse mip taps) and the edge-bleed reach. `rects`
	are the members' (x, y, width, height) in device px; `k` is the group's largest smooth-min
	width.
	"""
	short = float(min(min(r[2], r[3]) for r in rects))
	longest = float(max(min(r[2], r[3]) for r in rects))
	scissor = math.ceil(k * 0.25) + 4.0
	depth = max(2.0, style.depth * short)
	bend = min(style.bend, 1.0)
	from . import model  # local import: the model is Qt-free and the only dependency needed here
	snell = float(np.max(model.edgeTable(style.edge)))
	pull = bend * depth * snell * (1.0 + 0.08 * style.dispersion)
	width = max(r[0] + r[2] for r in rects) - min(r[0] for r in rects)
	height = max(r[1] + r[3] for r in rects) - min(r[1] for r in rects)
	zoom = max(0.25, style.zoom)
	zoom_reach = max(0.0, 1.0 / zoom - 1.0) * (math.hypot(width, height) + scissor)
	box = max(1.0, math.floor(style.blur * short * 0.5))
	blur = 1.4142135623730951 * math.sqrt(box * (box + 1.0)) + 0.025 * max(0.0, style.blurRim) * short
	bleed = 0.0
	if style.edgeBleed > 0.0:
		out = 0.03 * short + 3.0
		# the bleed sample is pushed out by the field depth too, which reaches the largest member's half short side
		bleed = 2.0 * out + 0.5 * longest + 0.25 * k
	return scissor + pull + zoom_reach + 1.5 * blur + bleed + 2.0


def groupCaptureRect(style, rects, k: float, vw: int, vh: int, align: int = 8):
	"""The region of the viewport a merged group needs captured: its box plus `groupCaptureReach`."""
	if not rects:
		return None
	margin = groupCaptureReach(style, rects, k)
	x0 = min(r[0] for r in rects) - margin
	y0 = min(r[1] for r in rects) - margin
	x1 = max(r[0] + r[2] for r in rects) + margin
	y1 = max(r[1] + r[3] for r in rects) + margin
	return alignCaptureRect(x0, y0, x1, y1, vw, vh, align)


def intersects(a, b) -> bool:
	"""True when two (x, y, width, height) rects overlap with positive area."""
	return (a[0] < b[0] + b[2] and b[0] < a[0] + a[2]
	        and a[1] < b[1] + b[3] and b[1] < a[1] + a[3])


def alignCaptureRect(x0: float, y0: float, x1: float, y1: float, vw: int, vh: int,
                     align: int = 8) -> CaptureRect | None:
	"""Clamp a capture rect to the viewport and round it out to `align` pixels; None when empty.

	Rounding the origin down and the far edges up keeps the capture's mip chain aligned with the
	full-viewport one, so blurred samples agree with a full capture.
	"""
	if vw <= 0 or vh <= 0:
		return None
	x0 = max(0, min(vw, math.floor(x0)))
	y0 = max(0, min(vh, math.floor(y0)))
	x1 = max(0, min(vw, math.ceil(x1)))
	y1 = max(0, min(vh, math.ceil(y1)))
	if x1 <= x0 or y1 <= y0:
		return None
	a = max(1, int(align))
	ax0 = (x0 // a) * a
	ay0 = (y0 // a) * a
	ax1 = min(vw, ((x1 + a - 1) // a) * a)
	ay1 = min(vh, ((y1 + a - 1) // a) * a)
	if ax1 <= ax0:
		ax1 = min(vw, ax0 + 1)
	if ay1 <= ay0:
		ay1 = min(vh, ay0 + 1)
	return (ax0, ay0, ax1 - ax0, ay1 - ay0)


def regionSignature(base, seen: Iterable[tuple], rect) -> bytes:
	"""Digest the scene state that feeds a capture over `rect`.

	`base` is a hashlib object already fed the viewport and backdrop state (copied, not
	consumed). `seen` is the ordered list of `(footprint, descriptor)` for the draws below the
	capture point, where `footprint` is the (x, y, width, height) rect a draw can touch and
	`descriptor` its bytes. Only draws whose footprint overlaps `rect` are folded in, so a draw
	that changes elsewhere does not invalidate this capture.
	"""
	digest = base.copy()
	for footprint, descriptor in seen:
		if intersects(footprint, rect):
			digest.update(descriptor)
	return digest.digest()


@dataclass(frozen=True)
class CaptureRequest:
	"""One merged group asking for a capture: its op index, input digest, rect and scale."""
	index: int
	signature: bytes
	rect: CaptureRect
	scale: float


@dataclass(frozen=True)
class CapturePlan:
	"""A capture shared by every request that reads the same input at the same scale."""
	signature: bytes
	rect: CaptureRect
	scale: float
	first: int
	members: tuple

	@property
	def key(self) -> tuple:
		return (self.signature, self.rect, self.scale)

	@property
	def size(self) -> tuple:
		"""Capture texture size in texels: the rect scaled and rounded up, at least 1."""
		return (max(1, math.ceil(self.rect[2] * self.scale)),
		        max(1, math.ceil(self.rect[3] * self.scale)))

	@property
	def taps(self) -> int:
		"""Box-filter taps per axis for the capture draw (1 at full scale, up to 4)."""
		return max(1, min(4, math.ceil(1.0 / max(self.scale, 1e-6) - 1e-6)))


def planCaptures(requests: Iterable[CaptureRequest]) -> tuple[list[CapturePlan], dict]:
	"""Group requests by (input digest, scale) into shared captures.

	Requests that read the same scene state at the same scale share one capture whose rect is
	the union of theirs, taken at the earliest of them: nothing between them touches any of
	their regions (or the digest would differ), so the shared capture holds the same pixels in
	every member's region. Returns `(plans in first-use order, {index: plan})`.
	"""
	grouped: dict = {}
	for request in requests:
		key = (request.signature, request.scale)
		grouped.setdefault(key, []).append(request)
	plans = []
	by_index = {}
	for (signature, scale), reqs in grouped.items():
		x0 = min(r.rect[0] for r in reqs)
		y0 = min(r.rect[1] for r in reqs)
		x1 = max(r.rect[0] + r.rect[2] for r in reqs)
		y1 = max(r.rect[1] + r.rect[3] for r in reqs)
		plan = CapturePlan(signature=signature, rect=(x0, y0, x1 - x0, y1 - y0), scale=float(scale),
		                   first=min(r.index for r in reqs),
		                   members=tuple(sorted(r.index for r in reqs)))
		plans.append(plan)
		for index in plan.members:
			by_index[index] = plan
	plans.sort(key=lambda plan: plan.first)
	return plans, by_index


def normaliseCaptureScale(value):
	"""`'full'` (device resolution, the default), `'auto'` (perceptual chooser) or a scale in (0, 1]."""
	if isinstance(value, str):
		text = value.strip().lower()
		if text in ('', 'full', 'off', 'none', '1', '1.0'):
			return 'full'
		if text in ('auto', 'perceptual', 'chooser'):
			return 'auto'
		try:
			number = float(text)
		except ValueError:
			raise ValueError(f'unknown capture_scale {value!r}; use "full", "auto" or a number in (0, 1]') from None
	else:
		try:
			number = float(value)
		except (TypeError, ValueError):
			raise ValueError(f'unknown capture_scale {value!r}; use "full", "auto" or a number in (0, 1]') from None
	if not math.isfinite(number) or not 0.0 < number <= 1.0:
		raise ValueError(f'capture_scale must be above 0 and at most 1, not {value!r}')
	return 1.0 if number == 1.0 else number


def captureScaleFor(style, short: float, dpr: float, mode='full') -> float:
	"""Capture scale for one merged group on a renderer with the given capture-scale mode."""
	mode = normaliseCaptureScale(mode)
	if mode == 'auto':
		return glassCaptureScale(style, short, dpr=dpr, allow_full=True)
	if mode == 'full':
		return 1.0
	return float(mode)


def sceneDigest(vw: int, vh: int, dpr: float, ydown: float, flip: float,
                image_key: int, image_size) -> hashlib.blake2b:
	"""Digest of everything outside the draw list that a capture depends on (viewport and backdrop)."""
	digest = hashlib.blake2b(digest_size=16)
	digest.update(repr(('scene', vw, vh, dpr, ydown, flip, image_key, image_size)).encode('utf-8'))
	return digest


def _rectTuple(rect, dpr):
	return (rect.x() * dpr, rect.y() * dpr, rect.width() * dpr, rect.height() * dpr)


def opDescriptor(op, dpr, group_scale=None):
	"""(descriptor bytes, footprint rect) for one draw op: what it draws and where it can land.

	The descriptor holds everything that changes the pixels (geometry, radius, corners, style or
	face image); the footprint is the rect the draw is scissored to. Equal descriptors for the
	ops below a capture mean the same scene pixels, so a retained capture stays valid.
	"""
	from . import model
	group, card = op
	if group is not None:
		rects = tuple(tuple(r) for r in group['rects'])
		members = tuple((round(c.radius * dpr, 6), bool(c.squircle)) for c in group['members'])
		pairs = tuple(sorted((a, b, round(k, 6)) for (a, b), k in group.get('pairs', {}).items()))
		style = group['members'][0].style
		desc = ('group', style.key(), getattr(group['members'][0], 'look', None),
		        getattr(group['members'][0], 'adaptiveKind', 'regular'), rects, members, round(group['k'], 6), pairs, group_scale)
		short = float(min(min(r[2], r[3]) for r in rects))
		margin = math.ceil(group['k'] * 0.25) + 4 + model.shadowPad(style, short)
		x0 = min(r[0] for r in rects) - margin
		y0 = min(r[1] for r in rects) - margin
		x1 = max(r[0] + r[2] for r in rects) + margin
		y1 = max(r[1] + r[3] for r in rects) + margin
		return repr(desc).encode('utf-8'), (x0, y0, x1 - x0, y1 - y0)
	rect = _rectTuple(card.geometry(), dpr)
	face = getattr(card, 'face', None)
	if face is not None and not hasattr(card, 'gl'):
		desc = ('image', rect, face.cacheKey(), face.width(), face.height())
	else:
		desc = ('glass', rect, round(card.radius * dpr, 6), bool(card.squircle), card.style.key(),
		        getattr(card, 'look', None), getattr(card, 'adaptiveKind', 'regular'))
	pad = float(model.shadowPad(card.style, min(rect[2], rect[3]))) if face is None or hasattr(card, 'gl') else 0.0
	return repr(desc).encode('utf-8'), (rect[0] - 3 - pad, rect[1] - 3 - pad, rect[2] + 6 + 2 * pad, rect[3] + 6 + 2 * pad)


def planGroupCaptures(ops, base, vw: int, vh: int, dpr: float, *, capture_scale='full'):
	"""Capture requests for the merged groups in `ops`, grouped into shared captures and plans.

	`base` is the scene digest from `sceneDigest` (viewport and backdrop); `seen` accumulates the
	descriptor and footprint of every draw below each group so a capture depends only on the
	draws that can reach its region. Shared by the RHI and OpenGL tiers.
	"""
	seen = []
	requests = []
	mode = normaliseCaptureScale(capture_scale)
	for index, (group, card) in enumerate(ops):
		scale = None
		if group is not None:
			style = group['members'][0].style
			short = float(min(min(r[2], r[3]) for r in group['rects']))
			scale = captureScaleFor(style, short, dpr, mode)
			rect = groupCaptureRect(style, group['rects'], group['k'], vw, vh)
			if rect is not None:
				signature = regionSignature(base, seen, rect)
				requests.append(CaptureRequest(index, signature, rect, scale))
		descriptor, footprint = opDescriptor((group, card), dpr, scale)
		seen.append((footprint, descriptor))
	return planCaptures(requests)


class CaptureCache:
	"""Least-recently-used keys for retained captures; one key per distinct capture.

	`begin()` starts a frame, `lookup(key)` marks a key used and reports whether it was
	already retained, `commit(key)` adds a fresh capture, and `evict()` drops the oldest keys
	that were not used this frame until the cache is back within capacity.
	"""

	def __init__(self, capacity: int = 4):
		if int(capacity) < 1:
			raise ValueError(f'capture cache capacity must be at least 1, not {capacity!r}')
		self.capacity = int(capacity)
		self._keys: collections.OrderedDict = collections.OrderedDict()
		self._used: set = set()

	def __len__(self) -> int:
		return len(self._keys)

	def __contains__(self, key) -> bool:
		return key in self._keys

	def keys(self) -> list:
		return list(self._keys)

	def begin(self) -> None:
		self._used = set()

	def lookup(self, key) -> bool:
		self._used.add(key)
		if key in self._keys:
			self._keys.move_to_end(key)
			return True
		return False

	def commit(self, key) -> None:
		self._keys[key] = True
		self._used.add(key)
		self._keys.move_to_end(key)

	def drop(self, key) -> None:
		self._keys.pop(key, None)

	def evict(self) -> list:
		dropped = []
		for key in list(self._keys):
			if len(self._keys) <= self.capacity:
				break
			if key in self._used:
				continue
			del self._keys[key]
			dropped.append(key)
		return dropped

	def clear(self) -> None:
		self._keys.clear()
		self._used = set()
