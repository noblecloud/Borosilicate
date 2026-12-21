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
import math
import os
import struct
import time
import warnings
from pathlib import Path

import numpy as np

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import (QColor, QImage, QShader, QRhi, QRhiBuffer, QRhiDepthStencilClearValue,
                           QRhiGraphicsPipeline, QRhiSampler, QRhiScissor, QRhiShaderResourceBinding,
                           QRhiShaderStage, QRhiTexture, QRhiTextureCopyDescription,
                           QRhiTextureRenderTarget, QRhiTextureRenderTargetDescription,
                           QRhiVertexInputLayout, QRhiViewport)
from PySide6.QtWidgets import QRhiWidget

from . import model
from .gpu import mergeGroups, mergePairs, needsSceneBackdrop

SHADER_DIR = Path(__file__).resolve().parent / 'shaders'

#: Filtered blur pyramid: base level (the backdrop) plus five downsampled, Gaussian-like levels.
PYRAMID_LEVELS = 6


def mipSize(size, level):
	"""Dimensions of mip `level` for `size` (max 1 per axis, as Qt's texture mip chains are built)."""
	return max(1, size.width() >> level), max(1, size.height() >> level)


def pyramidDepth(w, h):
	"""Number of levels to allocate: PYRAMID_LEVELS, or the full chain for a very small backdrop."""
	return max(1, min(PYRAMID_LEVELS, int(math.floor(math.log2(max(w, h)))) + 1))

#: std140 layout of GlassUniforms, as compiled into the shaders (see the qsb reflection).
#: Scalars occupy one 16-byte slot each in arrays (std140 array stride rule).
UNIFORM_BLOCK_SIZE = 5568
UNIFORM_OFFSETS = {
	'uView': 0, 'uCard': 16, 'uShape': 32, 'uLens': 48, 'uSplit': 64, 'uTint': 80,
	'uLook': 96, 'uExtra': 112, 'uFill': 128, 'uFrost': 144, 'uFlip': 160,
	'uShort': 164, 'uCount': 168, 'uSquircle': 172, 'uSnell': 176, 'uK': 4288,
	'uRects': 5312, 'uRadii': 5440,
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


def _pack_common(buf, base, vw, vh, ydown, flip):
	_pack_vec4(buf, base, 'uView', (vw, vh, ydown, 0.0))
	_pack_float(buf, base, 'uFlip', flip)


def _snellTable(style):
	return np.asarray(model.edgeTable(style.edge), dtype=np.float32).reshape(-1)


def pack_ground(buf, base, vw, vh, ydown, flip):
	"""Backdrop pass (initial ground) and the final present pass."""
	_pack_common(buf, base, vw, vh, ydown, flip)


def pack_downsample(buf, base, dw, dh, sw, sh, ydown, flip):
	"""Blur-pyramid down pass: destination size in uView, source size in uCard.xy (for tap offsets)."""
	_pack_common(buf, base, dw, dh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (sw, sh, 0.0, 0.0))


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
	_pack_strided(buf, base, 'uSnell', _snellTable(s))


def pack_frost(buf, base, card, dpr, vw, vh, ydown, flip):
	s = card.style
	r = card.geometry()
	x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x, y, w, h))
	_pack_vec4(buf, base, 'uShape', (card.radius * dpr, 1.0 if card.squircle else 0.0, 0.0, 0.0))
	_pack_vec4(buf, base, 'uTint', (*s.tint, s.tintAmount))
	_pack_vec4(buf, base, 'uFrost', (s.blur, s.shine, 0.0, 0.0))
	_pack_vec4(buf, base, 'uExtra', (s.blurRim, s.blurFalloff, s.vibrancy, 0.0))


def pack_group(buf, base, group, dpr, vw, vh, ydown, flip):
	cards = group['members']
	rects = group['rects']
	x0 = min(r[0] for r in rects)
	y0 = min(r[1] for r in rects)
	x1 = max(r[0] + r[2] for r in rects)
	y1 = max(r[1] + r[3] for r in rects)
	s = cards[0].style
	short = float(min(min(r[2], r[3]) for r in rects))
	depth = max(2.0, s.depth * short)
	_pack_common(buf, base, vw, vh, ydown, flip)
	_pack_vec4(buf, base, 'uCard', (x0, y0, x1 - x0, y1 - y0))
	_pack_float(buf, base, 'uShort', short)
	_pack_vec4(buf, base, 'uLens', (s.depth, s.bend, s.zoom, 0.0))
	_pack_vec4(buf, base, 'uSplit', (s.dispersion, s.middleDispersion, s.saturate, s.blur))
	_pack_vec4(buf, base, 'uTint', (*s.tint, s.tintAmount))
	lx, ly = s.light
	_pack_vec4(buf, base, 'uLook', (s.haze, s.shine, lx, ly))
	_pack_vec4(buf, base, 'uExtra', (s.blurRim, s.blurFalloff, s.vibrancy, s.edgeBleed))
	_pack_vec4(buf, base, 'uFill', (*s.color, s.fill))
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


class RhiGround(QRhiWidget):
	"""A `QRhiWidget` that composites the stage the way `GpuGround` does: backdrop, then each card in order.

	`items()` gives the cards bottom first (the same objects `GpuGround` takes); `setImage` replaces the
	backdrop. The public attributes (`merge`, `mergeDistance`, `frames`, `continuous`, `ok`, `error`) and
	methods (`setImage`, `update`) mirror `GpuGround`, so `GlassView` can drive either GPU tier.
	"""

	failed = Signal(str)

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
		self._pyramid_tex = None
		self._pyramid_srb = None
		self._down_tex = []
		self._down_rt = []
		self._down_rp = []
		self._down_src_srb = []
		self._pyramid_depth = PYRAMID_LEVELS
		self._pyramid_dirty = True
		self._pyramid_builds = 0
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
		self.update()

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
		self._pyramid_tex = None
		self._pyramid_srb = None
		self._down_tex = []
		self._down_rt = []
		self._down_rp = []
		self._down_src_srb = []
		self._pyramid_depth = PYRAMID_LEVELS
		self._pyramid_dirty = True
		self._scene_tex = None
		self._copy_tex = None
		self._scene_rt = None
		self._scene_rp = None
		self._scene_srb = None
		self._copy_srb = None
		self._faces = {}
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
		             'frost.frag.qsb', 'image.frag.qsb', 'downsample.frag.qsb'):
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
		flag = flags if isinstance(flags, QRhiTexture.Flag) else QRhiTexture.Flag(flags)
		tex = self._rhi.newTexture(QRhiTexture.Format.RGBA8, QSize(size), 1, flag)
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
		depth = pyramidDepth(size.width(), size.height())
		self._pyramid_depth = depth
		self._scene_tex = self._newTexture(size, QRhiTexture.Flag.RenderTarget | QRhiTexture.Flag.UsedAsTransferSource)
		# The copy keeps the scene for glass cards that sit over another card: six filtered mip levels,
		# filled by our own down passes instead of the driver's box mip generator.
		# RHI allocates the full mip chain for a MipMapped texture; levels 0..depth-1 are filled by our own
		# down passes and the glass shaders clamp their lookup at level PYRAMID_LEVELS-1.
		self._copy_tex = self._newTexture(size, QRhiTexture.Flag.MipMapped)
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
		self._pyramid_dirty = True

	def _destroyPyramidResources(self):
		for srb in [self._pyramid_srb, *self._down_src_srb]:
			if srb is not None:
				self._destroy(srb)
		for rp in self._down_rp:
			self._destroy(rp)
		for rt in self._down_rt:
			self._destroy(rt)
		for tex in self._down_tex:
			self._destroy(tex)
		if self._pyramid_tex is not None:
			self._destroy(self._pyramid_tex)
		self._pyramid_tex = None
		self._pyramid_srb = None
		self._down_tex = []
		self._down_rt = []
		self._down_rp = []
		self._down_src_srb = []

	def _buildPyramidResources(self, size):
		"""The shared filtered blur pyramid of the backdrop, plus the five scratch levels it is built through."""
		self._destroyPyramidResources()
		depth = self._pyramid_depth
		vw, vh = size.width(), size.height()
		if depth >= 2:
			self._pyramid_tex = self._newTexture(size, QRhiTexture.Flag.MipMapped)
			self._pyramid_srb = self._makeSrb(self._pyramid_tex, self._sampler_mip)
			for level in range(1, depth):
				wi, hi = mipSize(size, level)
				tex = self._newTexture(QSize(wi, hi), QRhiTexture.Flag.RenderTarget | QRhiTexture.Flag.UsedAsTransferSource)
				rt = self._rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(tex))
				rp = rt.newCompatibleRenderPassDescriptor()
				rt.setRenderPassDescriptor(rp)
				if not rt.create():
					raise RuntimeError('could not create RHI blur pyramid target')
				self._own(rt)
				self._own(rp)
				self._down_tex.append(tex)
				self._down_rt.append(rt)
				self._down_rp.append(rp)
			for tex in self._down_tex[:-1]:
				self._down_src_srb.append(self._makeSrb(tex, self._sampler))
		self._pyramid_dirty = True

	def _buildPipelines(self):
		self._pipelines = {}
		scene = self._scene_rp
		self._makePipeline('ground', 'ground.frag.qsb', scene)
		self._makePipeline('glass', 'glass.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('group', 'group.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('frost', 'frost.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('image', 'image.frag.qsb', scene, blend=True, scissor=True)
		self._makePipeline('down', 'downsample.frag.qsb', self._down_rp[0] if self._down_rp else scene)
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
		self._buildPyramidResources(size)
		self._buildPipelines()
		self._pyramid_builds = 0
		self._size = QSize(size)

	def _rebuildForSize(self, size):
		for name in list(self._pipelines):
			self._destroy(self._pipelines.pop(name))
		self._destroyPyramidResources()
		for resource in (self._scene_srb, self._copy_srb, self._scene_rt, self._scene_rp,
		                 self._scene_tex, self._copy_tex):
			self._destroy(resource)
		self._scene_srb = self._copy_srb = self._scene_rt = self._scene_rp = None
		self._scene_tex = self._copy_tex = None
		self._buildSceneResources(size)
		self._buildPyramidResources(size)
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
		if self._pyramid_tex is not None:
			self._pyramid_srb = self._makeSrb(self._pyramid_tex, self._sampler_mip)
		self._down_src_srb = [self._makeSrb(tex, self._sampler) for tex in self._down_tex[:-1]]
		for entry in self._faces.values():
			entry[2] = self._makeSrb(entry[1], self._sampler)
		self._destroy(old)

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
		try:
			if not self.ok:
				return
			gpu_cards = self._render(cb)
			self.frames.append((start, (self._clock() - start) * 1000.0, gpu_cards))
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
		ops = self._ops(cards, dpr) if self.merge else [(None, c) for c in cards]

		# Textures: ground upload and per-card faces.
		uploads = []
		self._buildGroundTexture()
		if self._ground_dirty or self._pendingImage is not None:
			uploads.append((self._ground_tex, self.image.convertToFormat(QImage.Format.Format_RGBA8888)))
			self._ground_dirty = False
			self._pendingImage = None
			self._pyramid_dirty = True

		plans = []
		lower_rects = []
		can_share = self._pyramid_srb is not None and self._pyramid_depth >= 2
		for group, card in ops:
			if group is not None:
				rects = group['rects']
				x0 = min(r[0] for r in rects)
				y0 = min(r[1] for r in rects)
				x1 = max(r[0] + r[2] for r in rects)
				y1 = max(r[1] + r[3] for r in rects)
				rect = (x0, y0, x1 - x0, y1 - y0)
				style = group['members'][0].style
				use_scene = (not can_share) or needsSceneBackdrop(rect, style, 'group', lower_rects)
				plans.append({'kind': 'group', 'group': group, 'rect': rect, 'use_scene': use_scene})
				lower_rects.append(rect)
			elif getattr(card, 'face', None) is not None and not hasattr(card, 'gl'):
				r = card.geometry()
				rect = (r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr)
				plans.append({'kind': 'image', 'card': card, 'rect': rect})
				lower_rects.append(rect)
			elif hasattr(card, 'style') and hasattr(card, 'gl'):
				r = card.geometry()
				rect = (r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr)
				kind = 'frost' if card.style.style == 'frost' else 'glass'
				use_scene = (not can_share) or needsSceneBackdrop(rect, card.style, kind, lower_rects)
				plans.append({'kind': kind, 'card': card, 'rect': rect, 'use_scene': use_scene})
				lower_rects.append(rect)

		needs_scene_copy = any(plan.get('use_scene') for plan in plans)
		depth = self._pyramid_depth
		need_down = depth >= 2 and (self._pyramid_dirty or needs_scene_copy)
		down_slots = list(range(1, 1 + (depth - 1))) if need_down else []
		job_start = 1 + len(down_slots)
		n_slots = job_start + len(plans) + 1
		self._ensureCapacity(n_slots)
		buf = bytearray(n_slots * self._slot_size)
		pack_ground(buf, 0, vw, vh, ydown, flip_img)
		for level in range(1, len(down_slots) + 1):
			slot = down_slots[level - 1]
			dw, dh = mipSize(size, level)
			sw, sh = (vw, vh) if level == 1 else mipSize(size, level - 1)
			pack_downsample(buf, slot * self._slot_size, dw, dh, sw, sh, ydown, flip_rt)

		scene_jobs = []
		face_ids = set()
		slot = job_start
		for plan in plans:
			kind = plan['kind']
			if kind == 'image':
				entry = self._faceEntry(plan['card'], uploads)
				face_ids.add(id(plan['card']))
				r = plan['card'].geometry()
				x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
				pack_image(buf, slot * self._slot_size, x, y, w, h, vw, vh, ydown, flip_img)
				scene_jobs.append({
					'pipeline': 'image', 'srb': entry[2], 'scissor': _card_scissor(r, dpr, vh),
					'scene_copy': False, 'slot': slot,
				})
			elif kind == 'group':
				group = plan['group']
				pack_group(buf, slot * self._slot_size, group, dpr, vw, vh, ydown, flip_rt)
				scene_jobs.append({
					'pipeline': 'group',
					'srb': self._copy_srb if plan['use_scene'] else self._pyramid_srb,
					'scissor': _group_scissor(group['rects'], group['k'], vh),
					'scene_copy': bool(plan['use_scene']), 'slot': slot,
				})
			else:
				card = plan['card']
				base = slot * self._slot_size
				if kind == 'frost':
					pack_frost(buf, base, card, dpr, vw, vh, ydown, flip_rt)
				else:
					pack_glass(buf, base, card, dpr, vw, vh, ydown, flip_rt)
				scene_jobs.append({
					'pipeline': kind,
					'srb': self._copy_srb if plan['use_scene'] else self._pyramid_srb,
					'scissor': _card_scissor(card.geometry(), dpr, vh),
					'scene_copy': bool(plan['use_scene']), 'slot': slot,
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

		# The shared blur pyramid of the ground, built once per backdrop change.
		if self._pyramid_dirty and depth >= 2:
			self._buildFilteredPyramid(cb, rhi, self._pyramid_tex, down_slots, flip_rt)
			self._pyramid_dirty = False

		# Cards, bottom to top.
		for job in scene_jobs:
			if job['scene_copy']:
				self._buildFilteredPyramid(cb, rhi, self._copy_tex, down_slots, flip_rt)
			self._startPass(cb, self._scene_rt)
			cb.setGraphicsPipeline(self._pipelines[job['pipeline']])
			cb.setViewport(QRhiViewport(0, 0, vw, vh))
			cb.setScissor(QRhiScissor(*job['scissor']))
			cb.setShaderResources(job['srb'], 1, (0, job['slot'] * self._slot_size))
			cb.draw(3)
			cb.endPass()
			self._pass_open = False

		# Present the scene to the widget.
		self._startPass(cb, self.renderTarget())
		cb.setGraphicsPipeline(self._pipelines['present'])
		cb.setViewport(QRhiViewport(0, 0, vw, vh))
		cb.setShaderResources(self._scene_srb, 1, (0, present_slot * self._slot_size))
		cb.draw(3)
		cb.endPass()
		self._pass_open = False
		return sum(1 for c in cards if hasattr(c, 'gl'))

	def _buildFilteredPyramid(self, cb, rhi, dest, down_slots, flip_rt):
		"""Copy the current scene into dest level 0 and build levels 1..N-1 with the 13-tap down shader."""
		depth = self._pyramid_depth
		if dest is None:
			return
		vw, vh = self._size.width(), self._size.height()
		updates = rhi.nextResourceUpdateBatch()
		desc = QRhiTextureCopyDescription()
		desc.setPixelSize(QSize(vw, vh))
		desc.setSourceLevel(0)
		desc.setDestinationLevel(0)
		updates.copyTexture(dest, self._scene_tex, desc)
		cb.resourceUpdate(updates)
		if depth < 2:
			self._pyramid_builds += 1
			return
		for level in range(1, depth):
			wi, hi = mipSize(self._size, level)
			src_srb = self._scene_srb if level == 1 else self._down_src_srb[level - 2]
			self._startPass(cb, self._down_rt[level - 1])
			cb.setGraphicsPipeline(self._pipelines['down'])
			cb.setViewport(QRhiViewport(0, 0, wi, hi))
			cb.setShaderResources(src_srb, 1, (0, down_slots[level - 1] * self._slot_size))
			cb.draw(3)
			cb.endPass()
			self._pass_open = False
			updates = rhi.nextResourceUpdateBatch()
			desc = QRhiTextureCopyDescription()
			desc.setPixelSize(QSize(wi, hi))
			desc.setSourceLevel(0)
			desc.setDestinationLevel(level)
			updates.copyTexture(dest, self._down_tex[level - 1], desc)
			cb.resourceUpdate(updates)
		self._pyramid_builds += 1

	def _startPass(self, cb, rt, updates=None):
		self._pass_open = True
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
			return card.style.key()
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
