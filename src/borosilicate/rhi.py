"""QRhiWidget GPU tier: the same glass passes as `gpu.py`, on Qt's rendering hardware interface.

`QRhiWidget` picks a platform API (Metal on macOS and iOS, Direct 3D 11 on Windows, OpenGL
elsewhere; `setApi` can force Metal, Vulkan, Direct 3D, OpenGL or Null). The shaders are the
GLSL 4.1 ones from `gpu.py` compiled by qsb into `shaders/*.qsb` so every RHI backend has its
native form (SPIR-V, Metal, HLSL, GLSL).

The pass layout matches `GpuGround`: draw the backdrop into an off-screen scene texture, then
each card (copying the scene so far for a glass card to refract and blur), then present the
scene to the widget. Per-card settings live in one std140 uniform block; the frame puts every
draw's block in one dynamic uniform buffer and binds it with a dynamic offset, so one upload
covers the frame.
"""
from __future__ import annotations

import collections
import hashlib
import math
import os
import struct
import time
import warnings
from pathlib import Path

import numpy as np

from PySide6.QtCore import QRect, QSize, QTimer, Signal
from PySide6.QtGui import (QColor, QImage, QShader, QRhi, QRhiBuffer, QRhiDepthStencilClearValue,
                           QRhiGraphicsPipeline, QRhiReadbackDescription, QRhiReadbackResult, QRhiSampler,
                           QRhiScissor, QRhiShaderResourceBinding,
                           QRhiShaderStage, QRhiTexture, QRhiTextureCopyDescription,
                           QRhiTextureRenderTarget, QRhiTextureRenderTargetDescription,
                           QRhiVertexInputLayout, QRhiViewport)
from PySide6.QtWidgets import QRhiWidget

from . import capture, model, readability
from . import telemetry as _telemetry
from .gpu import mergeGroups, mergePairs

SHADER_DIR = Path(__file__).resolve().parent / 'shaders'

#: std140 layout of GlassUniforms, as compiled into the shaders (see the qsb reflection).
#: Scalars occupy one 16-byte slot each in arrays (std140 array stride rule).
UNIFORM_BLOCK_SIZE = 5664
UNIFORM_OFFSETS = {
	'uView': 0, 'uCard': 16, 'uShape': 32, 'uLens': 48, 'uSplit': 64, 'uTint': 80,
	'uLook': 96, 'uExtra': 112, 'uFill': 128, 'uFrost': 144, 'uFace': 160, 'uFaceFill': 176,
	'uBlurFill': 192, 'uHighlight': 208, 'uFlip': 224,
	'uShort': 228, 'uCount': 232, 'uSquircle': 236, 'uSnell': 240, 'uK': 4352,
	'uRects': 5376, 'uRadii': 5504, 'uAdapt': 5632, 'uAdaptExtra': 5648,
}
SCALAR_ARRAY_STRIDE = 16

#: QRhiWidget::Api names accepted by BOROSILICATE_RHI_API and RhiGround(..., api=...).
RHI_API_NAMES = {
	'metal': QRhiWidget.Api.Metal,
	'vulkan': QRhiWidget.Api.Vulkan,
	'vk': QRhiWidget.Api.Vulkan,
	'opengl': QRhiWidget.Api.OpenGL,
	'gl': QRhiWidget.Api.OpenGL,
	'd3d11': QRhiWidget.Api.Direct3D11,
	'direct3d11': QRhiWidget.Api.Direct3D11,
	'd3d12': QRhiWidget.Api.Direct3D12,
	'direct3d12': QRhiWidget.Api.Direct3D12,
	'null': QRhiWidget.Api.Null,
}


def _pack_vec4(buf, base, name, values):
	struct.pack_into('<4f', buf, base + UNIFORM_OFFSETS[name], *(float(v) for v in values))


def _pack_float(buf, base, name, value):
	struct.pack_into('<f', buf, base + UNIFORM_OFFSETS[name], float(value))


def _pack_int(buf, base, name, value):
	struct.pack_into('<i', buf, base + UNIFORM_OFFSETS[name], int(value))


def _pack_strided(buf, base, name, values):
	off = base + UNIFORM_OFFSETS[name]
	for i, value in enumerate(values):
		struct.pack_into('<f', buf, off + i * SCALAR_ARRAY_STRIDE, float(value))


def _adaptVectors(card, short_side=None):
	"""The two adaptive-look vectors for a card (zeros when the card has no look)."""
	look = getattr(card, 'look', None)
	kind = getattr(card, 'adaptiveKind', 'regular') or 'regular'
	if short_side is None:
		r = card.geometry()
		short_side = min(r.width(), r.height())
	return readability.adapt_uniforms(look, kind, short_side)


def _pack_adapt(buf, base, card, short_side=None):
	adapt, extra = _adaptVectors(card, short_side)
	_pack_vec4(buf, base, 'uAdapt', adapt)
	_pack_vec4(buf, base, 'uAdaptExtra', extra)


def _pack_common(buf, base, vw, vh, ydown, flip):
	_pack_vec4(buf, base, 'uView', (vw, vh, ydown, 0.0))
	_pack_float(buf, base, 'uFlip', flip)


def _snellTable(style):
	return np.asarray(model.edgeTable(style.edge), dtype=np.float32).reshape(-1)


def pack_ground(buf, base, vw, vh, ydown, flip):
	"""Backdrop pass (initial ground) and the final present pass."""
	_pack_common(buf, base, vw, vh, ydown, flip)


def pack_image(buf, base, x, y, w, h, vw, vh, ydown, flip):
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x, y, w, h))


def pack_glass(buf, base, card, dpr, vw, vh, ydown, flip):
	s = card.style
	r = card.geometry()
	x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x, y, w, h))
	_pack_vec4(buf, base, 'uShape', (card.radius * dpr, 1.0 if card.squircle else 0.0, 0.0, 0.0))
	_pack_vec4(buf, base, 'uLens', (s.depth, s.bend, s.zoom, 0.0))
	_pack_vec4(buf, base, 'uSplit', (s.dispersion, s.middleDispersion, s.saturate, s.blur))
	_pack_vec4(buf, base, 'uTint', (*s.tint, s.tintAmount))
	lx, ly = s.light
	_pack_vec4(buf, base, 'uLook', (s.haze, s.shine, lx, ly))
	_pack_vec4(buf, base, 'uExtra', (s.blurRim, s.blurFalloff, s.vibrancy, s.edgeBleed))
	_pack_vec4(buf, base, 'uFill', (*s.color, s.fill))
	_pack_vec4(buf, base, 'uFrost', (0.0, 0.0, float(model.RIM_GAIN), s.highlightBias))
	_pack_vec4(buf, base, 'uFace', (s.faceWhite, s.faceBlack, s.faceSaturation, s.faceFillAlpha))
	_pack_vec4(buf, base, 'uFaceFill', (*s.faceFill, s.faceMaxLuminance))
	_pack_vec4(buf, base, 'uBlurFill', (s.blurFill, s.blurFillLighten, s.blurFillDarken, s.blurFillNormal))
	_pack_vec4(buf, base, 'uHighlight', (s.highlightAmount, s.highlightSpread, s.highlightHeight, s.highlightOffset))
	_pack_adapt(buf, base, card, min(r.width(), r.height()))
	_pack_strided(buf, base, 'uSnell', _snellTable(s))


def pack_frost(buf, base, card, dpr, vw, vh, ydown, flip):
	s = card.style
	r = card.geometry()
	x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x, y, w, h))
	_pack_vec4(buf, base, 'uShape', (card.radius * dpr, 1.0 if card.squircle else 0.0, 0.0, 0.0))
	_pack_vec4(buf, base, 'uTint', (*s.tint, s.tintAmount))
	_pack_vec4(buf, base, 'uFrost', (s.blur, s.shine, float(model.RIM_GAIN), s.highlightBias))
	_pack_vec4(buf, base, 'uExtra', (s.blurRim, s.blurFalloff, s.vibrancy, 0.0))
	_pack_vec4(buf, base, 'uFace', (s.faceWhite, s.faceBlack, s.faceSaturation, s.faceFillAlpha))
	_pack_vec4(buf, base, 'uFaceFill', (*s.faceFill, s.faceMaxLuminance))
	_pack_adapt(buf, base, card, min(r.width(), r.height()))


def pack_group(buf, base, group, dpr, vw, vh, ydown, flip, capture=None):
	cards = group['members']
	rects = group['rects']
	x0 = min(r[0] for r in rects)
	y0 = min(r[1] for r in rects)
	x1 = max(r[0] + r[2] for r in rects)
	y1 = max(r[1] + r[3] for r in rects)
	s = cards[0].style
	short = float(min(min(r[2], r[3]) for r in rects))
	depth = max(2.0, s.depth * short)
	# The capture texture covers `rect` (device px) at `scale` texels per device px; a full-viewport
	# capture is the default, so a group drawn without one maps exactly as before.
	if capture is None:
		cap_x, cap_y, cap_w, cap_h, cap_scale = 0.0, 0.0, float(vw), float(vh), 1.0
	else:
		rect, cap_scale = capture
		cap_x, cap_y, cap_w, cap_h = (float(v) for v in rect)
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x0, y0, x1 - x0, y1 - y0))
	_pack_vec4(buf, base, 'uShape', (cap_x, cap_y, 1.0 / max(cap_w, 1.0), 1.0 / max(cap_h, 1.0)))
	_pack_float(buf, base, 'uShort', short)
	_pack_vec4(buf, base, 'uLens', (s.depth, s.bend, s.zoom, float(cap_scale)))
	_pack_vec4(buf, base, 'uSplit', (s.dispersion, s.middleDispersion, s.saturate, s.blur))
	_pack_vec4(buf, base, 'uTint', (*s.tint, s.tintAmount))
	lx, ly = s.light
	_pack_vec4(buf, base, 'uLook', (s.haze, s.shine, lx, ly))
	_pack_vec4(buf, base, 'uExtra', (s.blurRim, s.blurFalloff, s.vibrancy, s.edgeBleed))
	_pack_vec4(buf, base, 'uFill', (*s.color, s.fill))
	_pack_vec4(buf, base, 'uFrost', (0.0, 0.0, float(model.RIM_GAIN), s.highlightBias))
	_pack_vec4(buf, base, 'uFace', (s.faceWhite, s.faceBlack, s.faceSaturation, s.faceFillAlpha))
	_pack_vec4(buf, base, 'uFaceFill', (*s.faceFill, s.faceMaxLuminance))
	_pack_vec4(buf, base, 'uBlurFill', (s.blurFill, s.blurFillLighten, s.blurFillDarken, s.blurFillNormal))
	_pack_vec4(buf, base, 'uHighlight', (s.highlightAmount, s.highlightSpread, s.highlightHeight, s.highlightOffset))
	_pack_adapt(buf, base, cards[0], short / max(dpr, 1e-6))
	_pack_strided(buf, base, 'uSnell', _snellTable(s))
	_pack_int(buf, base, 'uCount', len(cards))
	k_arr = np.zeros(64, dtype=np.float32)
	for (a, b), kval in group.get('pairs', {}).items():
		k_arr[a * 8 + b] = kval
		k_arr[b * 8 + a] = kval
	_pack_strided(buf, base, 'uK', k_arr)
	rect_arr = np.zeros(32, dtype=np.float32)
	rad_arr = np.zeros(32, dtype=np.float32)
	any_sq = 0.0
	for i, (card, r) in enumerate(zip(cards, rects)):
		sq = 1.0 if card.squircle else 0.0
		any_sq = max(any_sq, sq)
		side = min(r[2], r[3])
		rad = min(card.radius * dpr, side * 0.5)
		sharp = min(rad * 1.25, side * 0.5) if sq > 0.5 else rad
		turn = min(max(rad, depth), side * 0.5)
		rect_arr[i * 4:i * 4 + 4] = r
		rad_arr[i * 4:i * 4 + 4] = (sharp, turn, sq, 0.0)
	_pack_float(buf, base, 'uSquircle', any_sq)
	struct.pack_into('<32f', buf, base + UNIFORM_OFFSETS['uRects'], *rect_arr)
	struct.pack_into('<32f', buf, base + UNIFORM_OFFSETS['uRadii'], *rad_arr)


def pack_capture(buf, base, x0, y0, w, h, cw, ch, vw, vh, ydown, flip, taps):
	"""Capture pass: copy the scene rect (x0, y0, w, h) device px into a cw x ch texture, box-filtered `taps` x `taps`."""
	_pack_common(buf, base, cw, ch, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x0, y0, w, h))
	_pack_vec4(buf, base, 'uShape', (vw, vh, float(taps), 0.0))


def pack_measure(buf, base, rect, vw, vh, ydown, flip, detail_px):
	"""Backdrop measurement pass: one texel for a pane rect (device px) over the current scene texture."""
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', rect)
	_pack_vec4(buf, base, 'uShape', (float(detail_px), 0.0, 0.0, 0.0))


def _card_scissor(rect, dpr, vh):
	x, y, w, h = rect.x() * dpr, rect.y() * dpr, rect.width() * dpr, rect.height() * dpr
	return (math.floor(x) - 2, math.floor(vh - (y + h)) - 2,
	        math.ceil(x + w) - math.floor(x) + 4, math.ceil(vh - y) - math.floor(vh - (y + h)) + 4)


def _group_scissor(rects, k, vh):
	x0 = min(r[0] for r in rects)
	y0 = min(r[1] for r in rects)
	x1 = max(r[0] + r[2] for r in rects)
	y1 = max(r[1] + r[3] for r in rects)
	margin = int(math.ceil(k * 0.25)) + 4  # pairwise smin never dips more than k/4 below the nearest member
	return (math.floor(x0) - margin, math.floor(vh - y1) - margin,
	        math.ceil(x1) - math.floor(x0) + 2 * margin,
	        math.ceil(vh - y0) - math.floor(vh - y1) + 2 * margin)


def _rectTuple(rect, dpr):
	return (rect.x() * dpr, rect.y() * dpr, rect.width() * dpr, rect.height() * dpr)


def _opDescriptor(op, dpr, group_scale=None):
	"""(descriptor bytes, footprint rect) for one draw op: what it draws and where it can land.

	The descriptor holds everything that changes the pixels (geometry, radius, corners, style or
	face image); the footprint is the rect the draw is scissored to. Equal descriptors for the
	ops below a capture mean the same scene pixels, so a retained capture stays valid.
	"""
	group, card = op
	if group is not None:
		rects = tuple(tuple(r) for r in group['rects'])
		members = tuple((round(c.radius * dpr, 6), bool(c.squircle)) for c in group['members'])
		pairs = tuple(sorted((a, b, round(k, 6)) for (a, b), k in group.get('pairs', {}).items()))
		style = group['members'][0].style
		desc = ('group', style.key(), getattr(group['members'][0], 'look', None),
		        getattr(group['members'][0], 'adaptiveKind', 'regular'), rects, members, round(group['k'], 6), pairs, group_scale)
		margin = math.ceil(group['k'] * 0.25) + 4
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
	return repr(desc).encode('utf-8'), (rect[0] - 3, rect[1] - 3, rect[2] + 6, rect[3] + 6)


class RhiGround(QRhiWidget):
	"""A `QRhiWidget` that composites the stage the way `GpuGround` does: backdrop, then each card in order.

	`items()` gives the cards bottom first (the same objects `GpuGround` takes); `setImage` replaces the
	backdrop. The public attributes (`merge`, `mergeDistance`, `captureScale`, `captureCacheSize`, `frames`,
	`continuous`, `ok`, `error`) and methods (`setImage`, `update`) mirror `GpuGround`, so `GlassView` can drive
	either GPU tier. Merged groups read a retained, region-limited backdrop capture (see `borosilicate.capture`);
	`frameCaptures` and `captureTotals` record captures, reuses and texels per frame.
	"""

	failed = Signal(str)
	adaptiveReadings = Signal(object)

	def __init__(self, image: QImage, items, scale, *, api: str | None = None):
		super().__init__()
		api_name = api
		if api_name is None:
			api_name = os.environ.get('BOROSILICATE_RHI_API', '').strip().lower() or None
		else:
			api_name = str(api_name).strip().lower() or None
		self.api_requested = api_name
		if api_name is not None:
			if api_name not in RHI_API_NAMES:
				raise ValueError(f'unknown RHI API {api_name!r}; use one of {", ".join(sorted(RHI_API_NAMES))}')
			self.setApi(RHI_API_NAMES[api_name])
		self._pendingImage = None
		self.image = image
		self.items = items
		self.scale = scale
		self._telemetry = _telemetry.resolve_telemetry(None)
		self.ok = False
		self.error = ''
		self.merge = False
		self.mergeDistance = 80.0
		self.frames = collections.deque(maxlen=240)
		self._clock = time.perf_counter
		self.continuous = False
		self._rhi = None
		self._owned = []
		self._shaders = {}
		self._pipelines = {}
		self._ubuf = None
		self._ubuf_capacity = 0
		self._slot_size = 0
		self._sampler = None
		self._sampler_mip = None
		self._dummy_tex = None
		self._template_srb = None
		self._ground_tex = None
		self._ground_srb = None
		self._scene_tex = None
		self._copy_tex = None
		self._scene_rt = None
		self._scene_rp = None
		self._scene_srb = None
		self._copy_srb = None
		self._size = None
		self._faces = {}
		self._ground_dirty = True
		self._failed_sent = False
		self._pass_open = False
		# Retained shared backdrop capture for merged groups: one capture per distinct input state,
		# kept across frames and reused by every group that reads the same state at the same scale.
		self._captureScale = 'full'
		self.captureCacheSize = 4
		self._captures = {}
		self._captureCache = capture.CaptureCache(self.captureCacheSize)
		self._capture_rp = None
		self.frameCaptures = collections.deque(maxlen=240)
		self.captureTotals = {'frames': 0, 'groups': 0, 'plans': 0, 'captures': 0, 'hits': 0,
		                      'capturedPixels': 0, 'reusedPixels': 0, 'fullPixels': 0}
		# Adaptive readability: shader-consumed looks per pane and a bounded live measurement pass.
		self.adaptive = False
		self.adaptiveLive = True
		self.adaptiveInterval = 0.12
		self._adaptiveLast = None
		self._adaptivePending = None
		self._adaptivePollScheduled = False
		self._adaptiveStatsTex = None
		self._adaptiveStatsRt = None
		self._adaptiveStatsRp = None
		self.adaptiveStats = {'requests': 0, 'completed': 0, 'dropped': 0, 'pending': 0, 'lastLatencyMs': 0.0}
		self._adaptivePollTimer = QTimer(self)
		self._adaptivePollTimer.setSingleShot(True)
		self._adaptivePollTimer.setInterval(16)
		self._adaptivePollTimer.timeout.connect(self._pollAdaptive)
		self._adaptiveNextTimer = QTimer(self)
		self._adaptiveNextTimer.setSingleShot(True)
		self._adaptiveNextTimer.timeout.connect(self.update)

	@staticmethod
	def available() -> bool:
		"""True when this platform's QPA plugin can give `QRhiWidget` a QRhi (the offscreen plugin cannot)."""
		try:
			from PySide6.QtGui import QGuiApplication
			app = QGuiApplication.instance()
			if app is None:
				return False
			name = app.platformName().lower()
			return bool(name) and name not in ('offscreen', 'minimal')
		except Exception:
			return False

	def setImage(self, image: QImage):
		"""Replace the ground image (in device pixels); uploaded on the next paint."""
		self.image = image
		self._pendingImage = image
		self._ground_dirty = True
		self._adaptivePending = None
		self.adaptiveStats['pending'] = 0
		self.update()

	@staticmethod
	def _normaliseCaptureScale(value):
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

	@property
	def captureScale(self):
		"""Merged-group capture resolution: `'full'` (default), `'auto'` or a fixed scale in (0, 1]."""
		return self._captureScale

	@captureScale.setter
	def captureScale(self, value):
		self._captureScale = self._normaliseCaptureScale(value)

	def resetCaptureStats(self):
		"""Clear the per-frame capture records and totals (for benchmarks and tests)."""
		self.frameCaptures.clear()
		for key in self.captureTotals:
			self.captureTotals[key] = 0

	# --- resource helpers ----------------------------------------------------------------------------------

	def _own(self, resource):
		self._owned.append(resource)
		return resource

	def _destroy(self, resource):
		if resource is None:
			return
		try:
			resource.destroy()
		except Exception:
			pass
		try:
			self._owned.remove(resource)
		except ValueError:
			pass

	def _releaseRhiResources(self):
		self._pass_open = False
		for resource in reversed(list(self._owned)):
			try:
				resource.destroy()
			except Exception:
				pass
		self._owned = []
		self._pipelines = {}
		self._shaders = {}
		self._ubuf = None
		self._ubuf_capacity = 0
		self._slot_size = 0
		self._sampler = None
		self._sampler_mip = None
		self._dummy_tex = None
		self._template_srb = None
		self._ground_tex = None
		self._ground_srb = None
		self._scene_tex = None
		self._copy_tex = None
		self._scene_rt = None
		self._scene_rp = None
		self._scene_srb = None
		self._copy_srb = None
		self._faces = {}
		self._captures = {}
		self._captureCache.clear()
		self._capture_rp = None
		self._adaptivePending = None
		self._adaptivePollScheduled = False
		self._adaptivePollTimer.stop()
		self._adaptiveNextTimer.stop()
		self._adaptiveStatsTex = None
		self._adaptiveStatsRt = None
		self._adaptiveStatsRp = None
		self._size = None
		self._ground_dirty = True
		self._rhi = None

	def releaseResources(self):
		"""Called by QRhiWidget when the RHI (or widget) goes away: drop every QRhi resource."""
		self._releaseRhiResources()
		self.ok = False

	def _fail(self, message=None):
		if message:
			self.error = str(message)
		self.ok = False
		if not self._failed_sent:
			self._failed_sent = True
			self.failed.emit(self.error)

	def _loadShaders(self):
		self._shaders = {}
		for name in ('glass.vert.qsb', 'ground.frag.qsb', 'glass.frag.qsb', 'group.frag.qsb',
		             'frost.frag.qsb', 'image.frag.qsb', 'capture.frag.qsb', 'measure.frag.qsb'):
			path = SHADER_DIR / name
			shader = QShader.fromSerialized(path.read_bytes())
			if not shader.isValid():
				raise RuntimeError(f'RHI shader asset is invalid: {path}')
			self._shaders[name] = shader

	def _newBuffer(self, size):
		buf = self._rhi.newBuffer(QRhiBuffer.Type.Dynamic, QRhiBuffer.UsageFlag.UniformBuffer, int(size))
		if not buf.create():
			raise RuntimeError('could not create RHI uniform buffer')
		return self._own(buf)

	def _newTexture(self, size, flags=0):
		qsize = QSize(int(size[0]), int(size[1])) if isinstance(size, (tuple, list)) else QSize(size)
		tex = self._rhi.newTexture(QRhiTexture.Format.RGBA8, qsize, 1, QRhiTexture.Flag(flags))
		if not tex.create():
			raise RuntimeError('could not create RHI texture')
		return self._own(tex)

	def _newSampler(self, mipmap):
		sampler = self._rhi.newSampler(QRhiSampler.Filter.Linear, QRhiSampler.Filter.Linear, mipmap,
		                               QRhiSampler.AddressMode.ClampToEdge, QRhiSampler.AddressMode.ClampToEdge,
		                               QRhiSampler.AddressMode.ClampToEdge)
		if not sampler.create():
			raise RuntimeError('could not create RHI sampler')
		return self._own(sampler)

	def _makeSrb(self, texture, sampler):
		srb = self._rhi.newShaderResourceBindings()
		srb.setBindings([
			QRhiShaderResourceBinding.uniformBufferWithDynamicOffset(
				0, QRhiShaderResourceBinding.StageFlag.VertexStage | QRhiShaderResourceBinding.StageFlag.FragmentStage,
				self._ubuf, UNIFORM_BLOCK_SIZE),
			QRhiShaderResourceBinding.sampledTexture(1, QRhiShaderResourceBinding.StageFlag.FragmentStage, texture, sampler),
		])
		if not srb.create():
			raise RuntimeError('could not create RHI shader resource bindings')
		return self._own(srb)

	def _makePipeline(self, name, fragment, render_pass_desc, *, blend=False, scissor=False):
		ps = self._rhi.newGraphicsPipeline()
		ps.setShaderStages([
			QRhiShaderStage(QRhiShaderStage.Type.Vertex, self._shaders['glass.vert.qsb']),
			QRhiShaderStage(QRhiShaderStage.Type.Fragment, self._shaders[fragment]),
		])
		ps.setVertexInputLayout(QRhiVertexInputLayout())
		ps.setShaderResourceBindings(self._template_srb)
		ps.setRenderPassDescriptor(render_pass_desc)
		if scissor:
			ps.setFlags(QRhiGraphicsPipeline.Flag.UsesScissor)
		if blend:
			tb = QRhiGraphicsPipeline.TargetBlend()
			tb.enable = True
			tb.srcColor = QRhiGraphicsPipeline.BlendFactor.SrcAlpha
			tb.dstColor = QRhiGraphicsPipeline.BlendFactor.OneMinusSrcAlpha
			tb.opColor = QRhiGraphicsPipeline.BlendOp.Add
			tb.srcAlpha = QRhiGraphicsPipeline.BlendFactor.SrcAlpha
			tb.dstAlpha = QRhiGraphicsPipeline.BlendFactor.OneMinusSrcAlpha
			tb.opAlpha = QRhiGraphicsPipeline.BlendOp.Add
			ps.setTargetBlends([tb])
		if not ps.create():
			raise RuntimeError(f'could not create RHI pipeline {name}')
		self._own(ps)
		self._pipelines[name] = ps
		return ps

	def _buildSceneResources(self, size):
		self._scene_tex = self._newTexture(size, QRhiTexture.Flag.RenderTarget | QRhiTexture.Flag.UsedAsTransferSource)
		self._copy_tex = self._newTexture(size, QRhiTexture.Flag.MipMapped | QRhiTexture.Flag.UsedWithGenerateMips)
		rt = self._rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(self._scene_tex),
		                                      QRhiTextureRenderTarget.Flag.PreserveColorContents)
		rp = rt.newCompatibleRenderPassDescriptor()
		rt.setRenderPassDescriptor(rp)
		if not rt.create():
			raise RuntimeError('could not create RHI scene render target')
		self._own(rt)
		self._own(rp)
		self._scene_rt = rt
		self._scene_rp = rp
		self._scene_srb = self._makeSrb(self._scene_tex, self._sampler)
		self._copy_srb = self._makeSrb(self._copy_tex, self._sampler_mip)

	def _buildAdaptiveResources(self):
		if self._adaptiveStatsTex is not None:
			return
		tex = self._newTexture(QSize(64, 1), QRhiTexture.Flag.RenderTarget | QRhiTexture.Flag.UsedAsTransferSource)
		rt = self._rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(tex))
		rp = rt.newCompatibleRenderPassDescriptor()
		rt.setRenderPassDescriptor(rp)
		if not rt.create():
			raise RuntimeError('could not create RHI adaptive measurement target')
		self._own(rt)
		self._own(rp)
		self._adaptiveStatsTex = tex
		self._adaptiveStatsRt = rt
		self._adaptiveStatsRp = rp

	def _measurePipeline(self):
		pipeline = self._pipelines.get('measure')
		if pipeline is None:
			pipeline = self._makePipeline('measure', 'measure.frag.qsb', self._adaptiveStatsRp)
		return pipeline

	def _pendingAdaptiveReadings(self):
		pending = self._adaptivePending
		if pending is None:
			return None
		result = pending['result']
		count = pending['count']
		try:
			raw = bytes(result.data)
			size = result.pixelSize
			ready = len(raw) >= count * 4 and size.width() >= count and size.height() >= 1
		except Exception:
			ready = False
			raw = b''
		if ready:
			levels = readability.levels_from_measure_bytes(raw, count)
			readings = [(pending['ids'][i], pending['rects'][i], levels[i]) for i in range(count)]
			latency = (self._clock() - pending['start']) * 1000.0
			self.adaptiveStats['completed'] += 1
			self.adaptiveStats['lastLatencyMs'] = latency
			self.adaptiveStats['pending'] = 0
			self._adaptivePending = None
			return readings
		if self._clock() - pending['start'] > 2.0:
			self.adaptiveStats['dropped'] += 1
			self.adaptiveStats['pending'] = 0
			self._adaptivePending = None
			return None
		if not self._adaptivePollScheduled:
			self._adaptivePollScheduled = True
			self._adaptivePollTimer.start()
		return None

	def _pollAdaptive(self):
		self._adaptivePollScheduled = False
		self.update()

	def resetAdaptiveStats(self):
		"""Clear the live readback counters (for tests and benchmarks)."""
		for key in self.adaptiveStats:
			self.adaptiveStats[key] = 0.0 if key == 'lastLatencyMs' else 0

	def _buildPipelines(self):
		self._pipelines = {}
		scene = self._scene_rp
		self._makePipeline('ground', 'ground.frag.qsb', scene)
		self._makePipeline('glass', 'glass.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('group', 'group.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('frost', 'frost.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('image', 'image.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('present', 'ground.frag.qsb', self.renderTarget().renderPassDescriptor())

	def _buildGroundTexture(self):
		image = self.image
		if image is None or image.isNull():
			raise RuntimeError('backdrop is a null QImage')
		size = image.size()
		if size.width() <= 0 or size.height() <= 0:
			raise RuntimeError('backdrop has an empty size')
		if self._ground_tex is not None and self._ground_tex.pixelSize() == size:
			return
		old_tex, old_srb = self._ground_tex, self._ground_srb
		self._ground_tex = self._newTexture(size, 0)
		self._ground_srb = self._makeSrb(self._ground_tex, self._sampler)
		if old_srb is not None:
			self._destroy(old_srb)
		if old_tex is not None:
			self._destroy(old_tex)
		self._ground_dirty = True

	def _buildRhi(self, size):
		rhi = self._rhi
		self._slot_size = rhi.ubufAligned(UNIFORM_BLOCK_SIZE)
		self._ubuf_capacity = 64
		self._ubuf = self._newBuffer(self._slot_size * self._ubuf_capacity)
		self._sampler = self._newSampler(QRhiSampler.Filter.None_)
		self._sampler_mip = self._newSampler(QRhiSampler.Filter.Linear)
		self._dummy_tex = self._newTexture(QSize(1, 1), 0)
		self._template_srb = self._makeSrb(self._dummy_tex, self._sampler)
		self._buildGroundTexture()
		self._buildSceneResources(size)
		self._buildAdaptiveResources()
		self._buildPipelines()
		self._size = QSize(size)

	def _rebuildForSize(self, size):
		for name in list(self._pipelines):
			self._destroy(self._pipelines.pop(name))
		self._clearCaptures()
		if self._capture_rp is not None:
			self._destroy(self._capture_rp)
			self._capture_rp = None
		for resource in (self._scene_srb, self._copy_srb, self._scene_rt, self._scene_rp,
		                 self._scene_tex, self._copy_tex):
			self._destroy(resource)
		self._scene_srb = self._copy_srb = self._scene_rt = self._scene_rp = None
		self._scene_tex = self._copy_tex = None
		self._buildSceneResources(size)
		self._buildPipelines()
		self._size = QSize(size)

	def _ensureCapacity(self, slots):
		if slots <= self._ubuf_capacity:
			return
		capacity = max(self._ubuf_capacity * 2, slots)
		old = self._ubuf
		self._ubuf = self._newBuffer(self._slot_size * capacity)
		self._ubuf_capacity = capacity
		# Rebind every live shader resource binding to the new buffer. Old bindings stay alive (and
		# referenced by pipelines for their layouts) until releaseResources.
		self._template_srb = self._makeSrb(self._dummy_tex, self._sampler)
		if self._ground_tex is not None:
			self._ground_srb = self._makeSrb(self._ground_tex, self._sampler)
		if self._scene_tex is not None:
			self._scene_srb = self._makeSrb(self._scene_tex, self._sampler)
		if self._copy_tex is not None:
			self._copy_srb = self._makeSrb(self._copy_tex, self._sampler_mip)
		for entry in self._faces.values():
			entry[2] = self._makeSrb(entry[1], self._sampler)
		for entry in self._captures.values():
			entry['srb'] = self._makeSrb(entry['tex'], self._sampler_mip)
		self._destroy(old)

	# --- retained shared backdrop capture (merged groups) ---------------------------------------------------

	def _clearCaptures(self):
		for entry in list(self._captures.values()):
			self._destroyCapture(entry)
		self._captures = {}
		self._captureCache.clear()

	def _destroyCapture(self, entry):
		self._destroy(entry['srb'])
		self._destroy(entry['rt'])
		self._destroy(entry['tex'])

	def _newCaptureEntry(self, size):
		tex = self._newTexture(size, QRhiTexture.Flag.RenderTarget | QRhiTexture.Flag.MipMapped
		                       | QRhiTexture.Flag.UsedWithGenerateMips)
		rt = self._rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(tex))
		if self._capture_rp is None:
			self._capture_rp = rt.newCompatibleRenderPassDescriptor()
			self._own(self._capture_rp)
		rt.setRenderPassDescriptor(self._capture_rp)
		if not rt.create():
			raise RuntimeError('could not create RHI capture render target')
		self._own(rt)
		srb = self._makeSrb(tex, self._sampler_mip)
		return {'tex': tex, 'rt': rt, 'srb': srb, 'size': (int(size[0]), int(size[1]))}

	def _capturePipeline(self, entry):
		pipeline = self._pipelines.get('capture')
		if pipeline is None:
			pipeline = self._makePipeline('capture', 'capture.frag.qsb', self._capture_rp)
		return pipeline

	def _baseDigest(self, vw, vh, dpr, ydown, flip_rt):
		"""Digest of everything outside the draw list that the scene texture depends on."""
		digest = hashlib.blake2b(digest_size=16)
		image = self.image
		valid = image is not None and not image.isNull()
		key = image.cacheKey() if valid else 0
		size = (image.width(), image.height()) if valid else (0, 0)
		digest.update(repr(('scene', vw, vh, dpr, ydown, flip_rt, key, size)).encode('utf-8'))
		return digest

	def _captureScaleFor(self, style, short, dpr):
		mode = self._captureScale
		if mode == 'auto':
			return capture.glassCaptureScale(style, short, dpr=dpr, allow_full=True)
		if mode == 'full':
			return 1.0
		return float(mode)

	def _capturePlan(self, ops, vw, vh, dpr, ydown, flip_rt):
		"""Capture requests for the merged groups, grouped into shared captures, and each op's plan."""
		if not self.merge:
			return [], {}
		base = self._baseDigest(vw, vh, dpr, ydown, flip_rt)
		seen = []
		requests = []
		for index, (group, card) in enumerate(ops):
			scale = None
			if group is not None:
				style = group['members'][0].style
				short = float(min(min(r[2], r[3]) for r in group['rects']))
				scale = self._captureScaleFor(style, short, dpr)
				rect = capture.groupCaptureRect(style, group['rects'], group['k'], vw, vh)
				if rect is not None:
					signature = capture.regionSignature(base, seen, rect)
					requests.append(capture.CaptureRequest(index, signature, rect, scale))
			descriptor, footprint = _opDescriptor((group, card), dpr, scale)
			seen.append((footprint, descriptor))
		return capture.planCaptures(requests)

	# --- Qt RHI lifecycle ----------------------------------------------------------------------------------

	def initialize(self, cb):
		self._failed_sent = False
		try:
			rhi = self.rhi()
			if rhi is None:
				raise RuntimeError('no QRhi')
			self._releaseRhiResources()
			self._rhi = rhi
			self._loadShaders()
			size = self.colorTexture().pixelSize()
			if size.width() <= 0 or size.height() <= 0:
				size = self.size() * self.devicePixelRatioF()
			if size.width() <= 0 or size.height() <= 0:
				size = QSize(1, 1)
			self._buildRhi(size)
			self.ok = True
		except Exception as error:
			self.error = str(error)
			self._releaseRhiResources()
			self._fail()

	def render(self, cb):
		start = self._clock()
		tel = self._telemetry
		active = tel is not None and tel.enabled
		try:
			if not self.ok:
				return
			if active:
				tel_start = tel.now()
				with tel.time('rhi.render'):
					gpu_cards = self._render(cb)
				ms = (tel.now() - tel_start) * 1000.0
			else:
				gpu_cards = self._render(cb)
			self.frames.append((start, (self._clock() - start) * 1000.0, gpu_cards))
			if active:
				tel.frame(tel_start, getattr(self, '_last_redrawn', ()) or (), ms=ms)
			if self.continuous:
				self.update()
		except Exception as error:
			if self._pass_open:
				try:
					cb.endPass()
				except Exception:
					pass
				self._pass_open = False
			self.error = str(error)
			self._fail()
		finally:
			self._pass_open = False

	def _render(self, cb):
		rhi = self._rhi
		self._last_redrawn = ()
		tel = self._telemetry
		active = tel is not None and tel.enabled
		size = self.colorTexture().pixelSize()
		if size.width() <= 0 or size.height() <= 0:
			return 0
		if self._size != size:
			self._rebuildForSize(size)
		vw, vh = size.width(), size.height()
		dpr = self.devicePixelRatioF()
		if dpr <= 0:
			dpr = 1.0
		ydown = 0.0 if rhi.isYUpInNDC() else 1.0
		# Uploaded QImages sample top-left in every RHI backend; render-target textures are stored
		# bottom-up on OpenGL only (isYUpInFramebuffer), so only those need the y flip.
		flip_img = 0.0
		flip_rt = 1.0 if rhi.isYUpInFramebuffer() else 0.0
		cards = list(self.items())
		if not self.adaptive:
			self._adaptivePending = None
			self.adaptiveStats['pending'] = 0
		readings = self._pendingAdaptiveReadings() if self.adaptive else None
		if readings:
			self.adaptiveReadings.emit(readings)
		if active:
			labels = {id(c): (getattr(c, 'name', '') or f'pane-{i}') for i, c in enumerate(cards)}
			redrawn = []
		else:
			labels = None
			redrawn = None
		ops = self._ops(cards, dpr) if self.merge else [(None, c) for c in cards]

		# Textures: ground upload and per-card faces.
		uploads = []
		self._buildGroundTexture()
		if self._ground_dirty or self._pendingImage is not None:
			uploads.append((self._ground_tex, self.image.convertToFormat(QImage.Format.Format_RGBA8888)))
			self._ground_dirty = False
			self._pendingImage = None

		# Merged groups read a captured backdrop: one capture per distinct input state, kept across
		# frames and shared by every group that reads the same state at the same scale.
		plans, by_index = self._capturePlan(ops, vw, vh, dpr, ydown, flip_rt)
		self._captureCache.capacity = max(1, int(self.captureCacheSize))
		self._captureCache.begin()
		capture_now = set()
		hits = 0
		captured_pixels = 0
		reused_pixels = 0
		for plan in plans:
			texels = plan.size[0] * plan.size[1]
			entry = self._captures.get(plan.key)
			if self._captureCache.lookup(plan.key) and entry is not None and entry['size'] == plan.size:
				hits += 1
				reused_pixels += texels
				continue
			if entry is not None:
				self._destroyCapture(entry)
			self._captures[plan.key] = self._newCaptureEntry(plan.size)
			self._captureCache.commit(plan.key)
			capture_now.add(plan.key)
			captured_pixels += texels
		for key in self._captureCache.evict():
			old = self._captures.pop(key, None)
			if old is not None:
				self._destroyCapture(old)

		measure_cards = []
		glass_cards = ([c for c in cards if hasattr(c, 'gl') and getattr(c, 'face', None) is None
		                and not getattr(c, 'hosted', False)]
		               if self.adaptive and self.adaptiveLive else [])
		if glass_cards and self._adaptivePending is None:
			now = self._clock()
			if self._adaptiveLast is None or now - self._adaptiveLast >= self.adaptiveInterval:
				measure_cards = glass_cards[:64]
				self._adaptiveNextTimer.stop()
			elif not self._adaptiveNextTimer.isActive():
				remaining = self.adaptiveInterval - (now - self._adaptiveLast)
				self._adaptiveNextTimer.start(max(1, int(remaining * 1000.0)))
		else:
			self._adaptiveNextTimer.stop()
		n_slots = 2 + len(ops) + len(capture_now) + len(measure_cards)
		self._ensureCapacity(n_slots)
		buf = bytearray(n_slots * self._slot_size)
		slot = 0
		pack_ground(buf, slot * self._slot_size, vw, vh, ydown, flip_img)
		slot += 1

		scene_jobs = []
		face_ids = set()
		emitted = set()
		for index, (group, card) in enumerate(ops):
			if group is not None:
				if active:
					tel.tick('rhi.merge_group')
					tel.tick('rhi.merge_member', count=len(group['members']))
					redrawn.extend(labels.get(id(m), f'member-{i}') for i, m in enumerate(group['members']))
				plan = by_index.get(index)
				if plan is None:
					continue
				if plan.key in capture_now and plan.key not in emitted:
					entry = self._captures[plan.key]
					x0, y0, w, h = plan.rect
					cw, ch = entry['size']
					pack_capture(buf, slot * self._slot_size, x0, y0, w, h, cw, ch, vw, vh, ydown, flip_rt,
					             plan.taps)
					scene_jobs.append({'kind': 'capture', 'slot': slot, 'key': plan.key})
					emitted.add(plan.key)
					slot += 1
				base = slot * self._slot_size
				pack_group(buf, base, group, dpr, vw, vh, ydown, flip_rt, capture=(plan.rect, plan.scale))
				scene_jobs.append({
					'kind': 'draw', 'pipeline': 'group', 'srb': self._captures[plan.key]['srb'],
					'scissor': _group_scissor(group['rects'], group['k'], vh), 'copy': False, 'slot': slot,
				})
				slot += 1
				continue
			if redrawn is not None:
				redrawn.append(labels.get(id(card), f'pane-{len(redrawn)}'))
			if getattr(card, 'face', None) is not None and not hasattr(card, 'gl'):
				entry = self._faceEntry(card, uploads)
				face_ids.add(id(card))
				r = card.geometry()
				x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
				pack_image(buf, slot * self._slot_size, x, y, w, h, vw, vh, ydown, flip_img)
				scene_jobs.append({
					'kind': 'draw', 'pipeline': 'image', 'srb': entry[2], 'scissor': _card_scissor(r, dpr, vh),
					'copy': False, 'slot': slot,
				})
				slot += 1
			elif hasattr(card, 'style') and hasattr(card, 'gl'):
				r = card.geometry()
				base = slot * self._slot_size
				kind = 'frost' if card.style.style == 'frost' else 'glass'
				if kind == 'frost':
					pack_frost(buf, base, card, dpr, vw, vh, ydown, flip_rt)
				else:
					pack_glass(buf, base, card, dpr, vw, vh, ydown, flip_rt)
				scene_jobs.append({
					'kind': 'draw', 'pipeline': kind, 'srb': self._copy_srb, 'scissor': _card_scissor(r, dpr, vh),
					'copy': True, 'slot': slot,
				})
				slot += 1
		# Drop face textures for panes that are gone.
		for fid in list(self._faces):
			if fid not in face_ids:
				_key, tex, srb, _uploaded = self._faces.pop(fid)
				self._destroy(srb)
				self._destroy(tex)
		present_slot = slot
		pack_ground(buf, present_slot * self._slot_size, vw, vh, ydown, flip_rt)
		slot += 1
		measure_jobs = []
		for card in measure_cards:
			r = card.geometry()
			rect = (r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr)
			pack_measure(buf, slot * self._slot_size, rect, vw, vh, ydown, flip_rt, 1.5 * dpr)
			measure_jobs.append((card, rect, slot))
			slot += 1

		batch = rhi.nextResourceUpdateBatch()
		batch.updateDynamicBuffer(self._ubuf, 0, bytes(buf[:slot * self._slot_size]))
		for tex, image in uploads:
			batch.uploadTexture(tex, image)

		# Backdrop into the scene.
		self._startPass(cb, self._scene_rt, batch)
		cb.setGraphicsPipeline(self._pipelines['ground'])
		cb.setViewport(QRhiViewport(0, 0, vw, vh))
		cb.setShaderResources(self._ground_srb, 1, (0, 0))
		cb.draw(3)
		cb.endPass()
		self._pass_open = False

		# Live adaptive measurement over the current scene, throttled and fenced by the readback.
		if measure_jobs:
			self._startPass(cb, self._adaptiveStatsRt)
			cb.setGraphicsPipeline(self._measurePipeline())
			for index, (card, rect, mslot) in enumerate(measure_jobs):
				cb.setViewport(QRhiViewport(index, 0, 1, 1))
				cb.setShaderResources(self._scene_srb, 1, (0, mslot * self._slot_size))
				cb.draw(3)
			cb.endPass()
			self._pass_open = False
			updates = rhi.nextResourceUpdateBatch()
			result = QRhiReadbackResult()
			desc = QRhiReadbackDescription(self._adaptiveStatsTex)
			desc.setRect(QRect(0, 0, len(measure_jobs), 1))
			updates.readBackTexture(desc, result)
			cb.resourceUpdate(updates)
			now = self._clock()
			self._adaptiveLast = now
			self._adaptivePending = {
				'result': result,
				'ids': [id(card) for card, _rect, _slot in measure_jobs],
				'rects': [(card.geometry().x(), card.geometry().y(), card.geometry().width(), card.geometry().height())
				          for card, _rect, _slot in measure_jobs],
				'count': len(measure_jobs),
				'start': now,
			}
			self.adaptiveStats['requests'] += 1
			self.adaptiveStats['pending'] = 1
			if not self._adaptivePollScheduled:
				self._adaptivePollScheduled = True
				self._adaptivePollTimer.start()


		# Captures and cards, bottom to top.
		for job in scene_jobs:
			if job['kind'] == 'capture':
				entry = self._captures[job['key']]
				cw, ch = entry['size']
				self._startPass(cb, entry['rt'])
				cb.setGraphicsPipeline(self._capturePipeline(entry))
				cb.setViewport(QRhiViewport(0, 0, cw, ch))
				cb.setShaderResources(self._scene_srb, 1, (0, job['slot'] * self._slot_size))
				cb.draw(3)
				cb.endPass()
				self._pass_open = False
				updates = rhi.nextResourceUpdateBatch()
				updates.generateMips(entry['tex'])
				cb.resourceUpdate(updates)
				continue
			if job['copy']:
				updates = rhi.nextResourceUpdateBatch()
				updates.copyTexture(self._copy_tex, self._scene_tex, QRhiTextureCopyDescription())
				updates.generateMips(self._copy_tex)
				cb.resourceUpdate(updates)
				if active:
					tel.tick('rhi.backdrop_copy')
			self._startPass(cb, self._scene_rt)
			cb.setGraphicsPipeline(self._pipelines[job['pipeline']])
			cb.setViewport(QRhiViewport(0, 0, vw, vh))
			cb.setScissor(QRhiScissor(*job['scissor']))
			cb.setShaderResources(job['srb'], 1, (0, job['slot'] * self._slot_size))
			cb.draw(3)
			cb.endPass()
			self._pass_open = False
			if active:
				tel.tick('rhi.draw')

		# Present the scene to the widget.
		self._startPass(cb, self.renderTarget())
		cb.setGraphicsPipeline(self._pipelines['present'])
		cb.setViewport(QRhiViewport(0, 0, vw, vh))
		cb.setShaderResources(self._scene_srb, 1, (0, present_slot * self._slot_size))
		cb.draw(3)
		cb.endPass()
		self._pass_open = False
		stats = {'groups': sum(1 for plan in plans for _ in plan.members), 'plans': len(plans),
		         'captures': len(capture_now), 'hits': hits,
		         'capturedPixels': captured_pixels, 'reusedPixels': reused_pixels,
		         'fullPixels': sum(len(plan.members) for plan in plans) * vw * vh}
		self.frameCaptures.append(stats)
		for name, value in stats.items():
			self.captureTotals[name] += value
		self.captureTotals['frames'] += 1
		if active:
			self._last_redrawn = tuple(redrawn or ())
		return sum(1 for c in cards if hasattr(c, 'gl'))

	def _startPass(self, cb, rt, updates=None):
		self._pass_open = True
		tel = self._telemetry
		if tel is not None and tel.enabled:
			tel.tick('rhi.pass')
		if updates is None:
			cb.beginPass(rt, QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0))
		else:
			cb.beginPass(rt, QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0), updates)

	def _faceEntry(self, card, uploads):
		image = card.face
		if image is None or image.isNull():
			raise RuntimeError('a face card has a null QImage')
		key = image.cacheKey()
		fid = id(card)
		entry = self._faces.get(fid)
		if entry is None or entry[0] != key or entry[1].pixelSize() != image.size():
			if entry is not None:
				self._destroy(entry[2])
				self._destroy(entry[1])
			tex = self._newTexture(image.size(), 0)
			srb = self._makeSrb(tex, self._sampler)
			entry = [key, tex, srb, None]
			self._faces[fid] = entry
		if entry[3] != key:
			uploads.append((entry[1], image.convertToFormat(QImage.Format.Format_RGBA8888)))
			entry[3] = key
		return entry

	# --- merge grouping (same rules as GpuGround) ----------------------------------------------------------

	def _mergeKey(self, card):
		if (self.merge and getattr(card, 'face', None) is None and hasattr(card, 'style')
		        and hasattr(card, 'gl') and card.style.style == 'liquid'):
			return (card.style.key(), getattr(card, 'look', None), getattr(card, 'adaptiveKind', 'regular'))
		return None

	def _ops(self, cards, dpr):
		merge_distance = self.mergeDistance * dpr
		ops = []
		run = []
		run_key = None

		def flush():
			nonlocal run_key
			if not run:
				return
			rects = []
			for c in run:
				r = c.geometry()
				rects.append((r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr))
			groups = mergeGroups(rects, merge_distance) if len(run) > 1 else [[0]]
			for g in groups:
				g.sort()
				if len(g) > 8:  # group shader holds up to eight members
					warnings.warn(f'glass merge: group of {len(g)} cards chunked into 8s; chunks may show a seam',
					              RuntimeWarning)
				for start in range(0, len(g), 8):
					chunk = g[start:start + 8]
					if len(chunk) == 1:
						ops.append((None, run[chunk[0]]))
					else:
						pairs = mergePairs(rects, chunk, merge_distance)
						ops.append(({'members': [run[i] for i in chunk], 'rects': [rects[i] for i in chunk],
						             'k': max(pairs.values(), default=0.0), 'pairs': pairs}, None))
			run.clear()
			run_key = None

		for c in cards:
			key = self._mergeKey(c)
			if key is not None and run and key != run_key:
				flush()
			if key is not None:
				if not run:
					run_key = key
				run.append(c)
			else:
				flush()
				ops.append((None, c))
		flush()
		return ops
