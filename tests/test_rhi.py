"""The QRhiWidget GPU tier: shader packs, std140 packing, tier selection, and GPU parity when a window can be made.

The offscreen Qt platform has no QRhiWidget support, so the parity tests skip there; the shader and
packing tests run everywhere.
"""
import os
import struct
import sys
import time
import types

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from borosilicate import GlassPane, GlassView, capture, model, readability, rhi  # noqa: E402
from borosilicate.widgets import imageToArray  # noqa: E402
from gpu_artifacts import save_parity  # noqa: E402

STYLE = {'style': 'liquid', 'look': 'thin'}
FROST = {'style': 'frost', 'tint': (.2, .7, .8), 'tint-amount': .3}
W, H = 480, 360


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


class _Card:
	"""The slice of a glass card the RHI packer reads (GlassPane has the same surface)."""

	def __init__(self, rect=QRectF(10, 20, 100, 80), style=STYLE, radius=20.0, squircle=True):
		self.rect = QRectF(rect)
		self.style = model.decode(style)
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self.gl = None

	def geometry(self):
		return QRectF(self.rect)


# --- shaders and layouts (no display needed) ---------------------------------------------------------------


def test_group_shadow_early_out_and_edge_fan_sources():
	from borosilicate import gpu
	base = rhi.SHADER_DIR
	group = (base / 'group.frag').read_text()
	glass = (base / 'glass.frag').read_text()
	for src in (group, gpu.GLASS_GROUP):
		assert src.index('if (cover <= 0.0)') < src.index('float dm[8]')
	for src in (glass, group, gpu.GLASS.replace('//@blur13', gpu.BLUR13), gpu.GLASS_GROUP.replace('//@blur13', gpu.BLUR13)):
		assert 'vec3 edgeFan(' in src
		block = src[src.index('vec3 edgeFan('):src.index('vec3 vibrant(')]
		assert block.count('groundAt(') == 5
		for weight in ('0.30', '0.19', '0.16'):
			assert weight in block


def test_group_field_facing_melt_sources():
	from borosilicate import gpu
	group = (rhi.SHADER_DIR / 'group.frag').read_text()
	for src in (group, gpu.GLASS_GROUP):
		# Each member contributes an outward normal and each pair's smooth-min width is scaled by
		# how directly the two edges face each other; aligned normals reduce the width to zero.
		assert 'vec2 boxNormal(' in src and 'vec2 memberNormal(' in src
		assert 'float facing = k > 0.0 ? clamp(0.5 - 0.5 * dot(n[i], n[j]), 0.0, 1.0) : 0.0;' in src
		assert 'smin(d[i], d[j], k * facing)' in src
		assert 'smin(d[i], d[j], gu.uK' not in src and 'smin(d[i], d[j], uK' not in src


def test_group_per_shape_tint_sources():
	from borosilicate import gpu
	group = (rhi.SHADER_DIR / 'group.frag').read_text()
	for src in (group, gpu.GLASS_GROUP):
		assert 'vec4 uTints[8];' in src
		assert 'void adaptGroupTint(' in src
		# each member's own outline weights its tint, fading out over the fade distance from uAdaptExtra.w
		assert 'float tintFade = max(' in src and 'uAdaptExtra.w, 1.0);' in src
		assert 'float w = clamp(1.0 - max(dm[i], 0.0) / tintFade, 0.0, 1.0);' in src
		assert 'uTints[i].rgb' in src and 'uTints[i].a' in src
		assert 'adaptGroupTint(ti, ai, toneMix, labels, veil, dim, clearKind);' in src
	# every RHI shader repeats the uniform block, including those that do not read the tints
	for path in sorted((rhi.SHADER_DIR).glob('*.frag')) + sorted((rhi.SHADER_DIR).glob('*.vert')):
		assert 'vec4 uTints[8];' in path.read_text(), path.name


def test_shader_packs_are_portable():
	files = ['glass.vert.qsb', 'ground.frag.qsb', 'glass.frag.qsb', 'group.frag.qsb', 'frost.frag.qsb',
	         'image.frag.qsb', 'capture.frag.qsb', 'measure.frag.qsb']
	for name in files:
		path = rhi.SHADER_DIR / name
		assert path.is_file(), name
		shader = rhi.QShader.fromSerialized(path.read_bytes())
		assert shader.isValid(), name
		want = (rhi.QShader.Stage.VertexStage if name.endswith('.vert.qsb')
		        else rhi.QShader.Stage.FragmentStage)
		assert shader.stage() == want, name
		sources = {key.source().name for key in shader.availableShaders()}
		assert {'SpirvShader', 'GlslShader', 'HlslShader', 'MslShader'} <= sources, (name, sources)
	# GLSL covers core desktop OpenGL 3.3 and 4.1; SPIR-V covers Vulkan.
	versions = {
		key.sourceVersion().version() for key in shader.availableShaders()
		if key.source().name == 'GlslShader'
	}
	assert {330, 410} <= versions, versions


def test_uniform_layout_matches_qsb_reflection():
	assert rhi.UNIFORM_BLOCK_SIZE == 5920
	assert rhi.UNIFORM_OFFSETS == {
		'uView': 0, 'uCard': 16, 'uShape': 32, 'uLens': 48, 'uSplit': 64, 'uTint': 80,
		'uLook': 96, 'uExtra': 112, 'uFill': 128, 'uFrost': 144, 'uFace': 160, 'uFaceFill': 176,
		'uBlurFill': 192, 'uHighlight': 208, 'uShadow': 224, 'uRing': 240, 'uRingAlpha': 256,
		'uDepthA': 272, 'uDepthB': 288, 'uDepthC': 304, 'uRimDisp': 320, 'uHighlightAngle': 336,
		'uFlip': 352, 'uShort': 356, 'uCount': 360, 'uSquircle': 364, 'uSnell': 368,
		'uK': 4480, 'uRects': 5504, 'uRadii': 5632, 'uAdapt': 5760, 'uAdaptExtra': 5776, 'uTints': 5792,
	}
	# std140 pads scalar array elements to 16 bytes; 257 Snell entries end at uK, 64 K entries at uRects.
	assert rhi.UNIFORM_OFFSETS['uSnell'] + 257 * rhi.SCALAR_ARRAY_STRIDE == rhi.UNIFORM_OFFSETS['uK']
	assert rhi.UNIFORM_OFFSETS['uK'] + 64 * rhi.SCALAR_ARRAY_STRIDE == rhi.UNIFORM_OFFSETS['uRects']
	assert rhi.UNIFORM_OFFSETS['uRadii'] + 8 * 16 == rhi.UNIFORM_OFFSETS['uAdapt']
	assert rhi.UNIFORM_OFFSETS['uAdapt'] + 16 == rhi.UNIFORM_OFFSETS['uAdaptExtra']
	assert rhi.UNIFORM_OFFSETS['uAdaptExtra'] + 16 == rhi.UNIFORM_OFFSETS['uTints']
	assert rhi.UNIFORM_OFFSETS['uTints'] + 8 * 16 == rhi.UNIFORM_BLOCK_SIZE


def _vec4(buf, offset):
	return struct.unpack_from('<4f', buf, offset)


def test_pack_glass_frost_ground_and_image():
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	card = _Card(QRectF(10, 20, 100, 80), STYLE, radius=20, squircle=True)
	rhi.pack_glass(buf, 0, card, 2.0, W, H, 1.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((W, H, 1.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((20.0, 40.0, 200.0, 160.0))
	radius, squircle, _, _ = _vec4(buf, rhi.UNIFORM_OFFSETS['uShape'])
	assert radius == pytest.approx(40.0) and squircle == pytest.approx(1.0)
	s = card.style
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens']) == pytest.approx((s.depth, s.bend, s.zoom, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uSplit']) == pytest.approx((s.dispersion, s.middleDispersion, s.saturate, s.blur))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uTint']) == pytest.approx((*s.tint, s.tintAmount))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFill']) == pytest.approx((*s.color, s.fill))
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uFlip'])[0] == 0.0
	table = np.asarray(model.edgeTable(s.edge), dtype=np.float32).reshape(-1)
	snell = rhi.UNIFORM_OFFSETS['uSnell']
	assert struct.unpack_from('<f', buf, snell)[0] == pytest.approx(float(table[0]))
	assert struct.unpack_from('<f', buf, snell + rhi.SCALAR_ARRAY_STRIDE)[0] == pytest.approx(float(table[1]))
	assert struct.unpack_from('<f', buf, snell + 256 * rhi.SCALAR_ARRAY_STRIDE)[0] == pytest.approx(float(table[256]))

	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	frost = _Card(QRectF(5, 6, 50, 40), FROST, radius=12, squircle=False)
	rhi.pack_frost(buf, 0, frost, 2.0, W, H, 0.0, 1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((10.0, 12.0, 100.0, 80.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFrost']) == pytest.approx((frost.style.blur, frost.style.shine, 1.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFace']) == pytest.approx((1.0, 0.0, 1.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFaceFill']) == pytest.approx((1.0, 1.0, 1.0, 0.0))
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uFlip'])[0] == 1.0

	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_image(buf, 0, 4.0, 8.0, 16.0, 32.0, W, H, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((W, H, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((4.0, 8.0, 16.0, 32.0))

	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_ground(buf, 0, W, H, 0.0, 1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((W, H, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((0.0, 0.0, 0.0, 0.0))


def test_pack_group():
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	card = _Card(QRectF(10, 20, 100, 80), STYLE, radius=20, squircle=True)
	other = _Card(QRectF(10, 20, 100, 80), {'style': 'liquid', 'look': 'thin', 'tint': (0.2, 0.5, 0.9),
	                                        'tint-amount': 0.55}, radius=20, squircle=True)
	rects = [(20.0, 40.0, 200.0, 160.0), (260.0, 60.0, 120.0, 120.0)]
	group = {'members': [card, other], 'rects': rects, 'k': 12.0, 'pairs': {(0, 1): 12.0}}
	rhi.pack_group(buf, 0, group, 2.0, W, H, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((20.0, 40.0, 360.0, 160.0))
	# the singular tint stays the first member's; per-member tints pack as eight vec4s (unused slots zero)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uTint']) == pytest.approx((*card.style.tint, card.style.tintAmount))
	tints_off = rhi.UNIFORM_OFFSETS['uTints']
	assert _vec4(buf, tints_off) == pytest.approx((*card.style.tint, card.style.tintAmount))
	assert _vec4(buf, tints_off + 16) == pytest.approx((*other.style.tint, other.style.tintAmount))
	for slot in range(2, 8):
		assert _vec4(buf, tints_off + slot * 16) == pytest.approx((0.0, 0.0, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdaptExtra'])[3] == pytest.approx(model.MERGE_TINT_FADE * 2.0)
	# without a capture the group maps the full viewport at full resolution, as before
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((0.0, 0.0, 1.0 / W, 1.0 / H))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens']) == pytest.approx((card.style.depth, card.style.bend, card.style.zoom, 1.0))
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uShort'])[0] == pytest.approx(120.0)
	assert struct.unpack_from('<i', buf, rhi.UNIFORM_OFFSETS['uCount'])[0] == 2
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uSquircle'])[0] == 1.0
	k_off = rhi.UNIFORM_OFFSETS['uK']
	assert struct.unpack_from('<f', buf, k_off + (0 * 8 + 1) * rhi.SCALAR_ARRAY_STRIDE)[0] == 12.0
	assert struct.unpack_from('<f', buf, k_off + (1 * 8 + 0) * rhi.SCALAR_ARRAY_STRIDE)[0] == 12.0
	rects_off = rhi.UNIFORM_OFFSETS['uRects']
	assert _vec4(buf, rects_off) == pytest.approx(rects[0])
	assert _vec4(buf, rects_off + 16) == pytest.approx(rects[1])
	radii_off = rhi.UNIFORM_OFFSETS['uRadii']
	sharp, turn, sq, _ = _vec4(buf, radii_off)
	assert sharp == pytest.approx(50.0) and turn == pytest.approx(40.0) and sq == pytest.approx(1.0)
	# a region capture maps the rect origin and inverse size, and packs its scale for the blur's mip level
	rhi.pack_group(buf, 0, group, 2.0, W, H, 0.0, 0.0, capture=((100, 50, 300, 200), 0.5))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((100.0, 50.0, 1.0 / 300.0, 1.0 / 200.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens']) == pytest.approx((card.style.depth, card.style.bend, card.style.zoom, 0.5))


def test_pack_capture():
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_capture(buf, 0, 100.0, 50.0, 300.0, 200.0, 150, 100, W, H, 1.0, 0.0, 2)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((150.0, 100.0, 1.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((100.0, 50.0, 300.0, 200.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((float(W), float(H), 2.0, 0.0))
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uFlip'])[0] == 0.0


def test_capture_scale_normalisation(app):
	for raw, want in [('full', 'full'), ('', 'full'), ('off', 'full'), (1.0, 1.0), ('auto', 'auto'),
	                  ('perceptual', 'auto'), (0.5, 0.5), ('0.25', 0.25)]:
		assert rhi.RhiGround._normaliseCaptureScale(raw) == want
	for bad in ('bogus', 0, 0.0, 1.5, -1, float('nan')):
		with pytest.raises(ValueError):
			rhi.RhiGround._normaliseCaptureScale(bad)
	view = GlassView(gpu_tier='cpu', capture_scale='auto')
	assert view.captureScale == 'auto'
	view.captureScale = 0.5
	assert view.captureScale == 0.5
	with pytest.raises(ValueError):
		GlassView(gpu_tier='cpu', capture_scale='bogus')
	view.deleteLater()


def test_pack_material_layers():
	style = {'style': 'liquid', 'look': 'thin', 'face-white': 1.12, 'face-black': 0.08, 'face-saturation': 1.3,
	         'face-fill': '#102030', 'face-fill-alpha': 0.25, 'face-max-luminance': 0.6,
	         'blur-fill': 0.02, 'blur-fill-lighten': 0.8, 'blur-fill-darken': 0.1, 'blur-fill-normal': 0.3,
	         'highlight-amount': 0.5, 'highlight-spread': 2.094395102393195, 'highlight-height': 0.5,
	         'highlight-offset': -0.5, 'highlight-bias': -0.1875}
	card = _Card(QRectF(10, 20, 100, 80), style, radius=20, squircle=True)
	s = card.style
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_glass(buf, 0, card, 2.0, W, H, 1.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFace']) == pytest.approx((1.12, 0.08, 1.3, 0.25))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFaceFill']) == pytest.approx((*s.faceFill, 0.6))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uBlurFill']) == pytest.approx((0.02, 0.8, 0.1, 0.3))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uHighlight']) == pytest.approx((0.5, s.highlightSpread, 0.5, -0.5))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens']) == pytest.approx((s.depth, s.bend, s.zoom, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFrost'])[3] == pytest.approx(-0.1875)
	# A merged group packs the same layers from its members' shared style.
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	group = {'members': [card, card], 'rects': [(20.0, 40.0, 200.0, 160.0), (260.0, 60.0, 120.0, 120.0)],
	         'k': 12.0, 'pairs': {(0, 1): 12.0}}
	rhi.pack_group(buf, 0, group, 2.0, W, H, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFace']) == pytest.approx((1.12, 0.08, 1.3, 0.25))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uBlurFill']) == pytest.approx((0.02, 0.8, 0.1, 0.3))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uHighlight']) == pytest.approx((0.5, s.highlightSpread, 0.5, -0.5))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens'])[3] == pytest.approx(1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFrost'])[3] == pytest.approx(-0.1875)
	# Frost carries face transfer/fill and luma cap too.
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	frost = _Card(QRectF(5, 6, 50, 40), {'style': 'frost', 'face-white': 0.9, 'face-fill-alpha': 0.2,
	                                     'face-max-luminance': 0.5}, radius=12, squircle=False)
	rhi.pack_frost(buf, 0, frost, 2.0, W, H, 0.0, 1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFace']) == pytest.approx((0.9, 0.0, 1.0, 0.2))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFaceFill']) == pytest.approx((1.0, 1.0, 1.0, 0.5))


def test_pack_remaining_material_layers():
	style = {'style': 'liquid', 'look': 'thin', 'shadow-offset': (0.02, 0.05), 'shadow-size': 0.2,
	         'shadow-height': 0.1, 'shadow-alpha': 0.5, 'ring-shadow-width': 0.1, 'ring-shadow-blur': 0.05,
	         'ring-shadow-offset': (0.01, 0.02), 'ring-shadow-alpha': 0.4, 'ring-shadow-mask': False,
	         'depth-blur': 0.2, 'depth-blur-knots': (0.0, 0.1, 0.2, 0.4),
	         'depth-blur-widths': (0.2, 0.5, 0.8, 1.0), 'rim-dispersion': 0.1, 'rim-dispersion-width': 0.06,
	         'highlight-angle': 1.0}
	card = _Card(QRectF(10, 20, 100, 80), style, radius=20, squircle=True)
	s = card.style
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_glass(buf, 0, card, 2.0, W, H, 1.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShadow']) == pytest.approx((0.02, 0.15, 0.2, 0.5))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uRing']) == pytest.approx((0.1, 0.05, 0.01, 0.02))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uRingAlpha']) == pytest.approx((0.4, 0.0, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uDepthA']) == pytest.approx((0.2, 0.0, 0.1, 0.2))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uDepthB']) == pytest.approx((0.4, 0.2, 0.5, 0.8))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uDepthC']) == pytest.approx((1.0, 0.0, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uRimDisp']) == pytest.approx((0.1, 0.06, 0.0, 0.0))
	dx, dy = np.cos(1.0), np.sin(1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uHighlightAngle']) == pytest.approx((dx, dy, 1.0, 0.0))
	# Unset angle packs the normalized light direction with the flag clear.
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_glass(buf, 0, _Card(QRectF(10, 20, 100, 80), STYLE), 2.0, W, H, 1.0, 0.0)
	lx, ly = model.Glass().light
	norm = np.hypot(lx, ly)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uHighlightAngle']) == pytest.approx((lx / norm, ly / norm, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShadow']) == pytest.approx((0.0, 0.0, 0.0, 0.0))
	# Group and frost pack the same layers from their style.
	group = {'members': [card, card], 'rects': [(20.0, 40.0, 200.0, 160.0), (260.0, 60.0, 120.0, 120.0)],
	         'k': 12.0, 'pairs': {(0, 1): 12.0}}
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_group(buf, 0, group, 2.0, W, H, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShadow']) == pytest.approx((0.02, 0.15, 0.2, 0.5))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uDepthA']) == pytest.approx((0.2, 0.0, 0.1, 0.2))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uHighlightAngle']) == pytest.approx((dx, dy, 1.0, 0.0))
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	frost = _Card(QRectF(5, 6, 50, 40), {'style': 'frost', 'shadow-size': 0.2, 'shadow-alpha': 0.3,
	                                     'depth-blur': 0.1}, radius=12, squircle=False)
	rhi.pack_frost(buf, 0, frost, 2.0, W, H, 0.0, 1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShadow']) == pytest.approx((0.0, 0.0, 0.2, 0.3))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uDepthA'])[0] == pytest.approx(0.1)


def test_shadow_expands_scissor_footprint_and_capture_rect():
	style = {'style': 'liquid', 'look': 'thin', 'shadow-size': 0.2, 'shadow-height': 0.1, 'shadow-alpha': 0.5}
	card = _Card(QRectF(10, 20, 100, 80), style, radius=20, squircle=True)
	plain = _Card(QRectF(10, 20, 100, 80), STYLE, radius=20, squircle=True)
	pad = model.shadowPad(card.style, 80.0)
	assert pad > 0
	plain_scissor = rhi._card_scissor(plain.geometry(), 1.0, H)
	shadow_scissor = rhi._card_scissor(card.geometry(), 1.0, H, rhi._card_pad(card, 1.0))
	assert shadow_scissor[0] == plain_scissor[0] - pad and shadow_scissor[1] == plain_scissor[1] - pad
	assert shadow_scissor[2] == plain_scissor[2] + 2 * pad and shadow_scissor[3] == plain_scissor[3] + 2 * pad
	_, plain_foot = capture.opDescriptor((None, plain), 1.0)
	_, shadow_foot = capture.opDescriptor((None, card), 1.0)
	assert shadow_foot[0] == plain_foot[0] - pad and shadow_foot[2] == plain_foot[2] + 2 * pad
	# A merged group scissor and descriptor footprint include the shadow reach too.
	group = {'members': [card, card], 'rects': [(20.0, 40.0, 200.0, 160.0), (260.0, 60.0, 120.0, 120.0)],
	         'k': 12.0, 'pairs': {(0, 1): 12.0}}
	plain_group = dict(group, members=[plain, plain])
	assert rhi._group_scissor(group['rects'], 12.0, H, pad)[0] == rhi._group_scissor(plain_group['rects'], 12.0, H)[0] - pad
	_, group_foot = capture.opDescriptor((group, None), 1.0)
	_, plain_group_foot = capture.opDescriptor((plain_group, None), 1.0)
	gpad = model.shadowPad(card.style, 120.0)
	assert gpad > 0 and group_foot[2] == plain_group_foot[2] + 2 * gpad
def test_pack_adaptive_uniforms_for_glass_frost_and_group():
	look = readability.AdaptedLook(tone='dark', mix=0.5, labels=1.0, veil=0.25, shadow_scale=1.5)
	card = _Card(QRectF(10, 20, 100, 80), STYLE, radius=20, squircle=True)
	card.look = look
	card.adaptiveKind = 'regular'
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_glass(buf, 0, card, 2.0, W, H, 1.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdapt']) == pytest.approx((0.5, 1.0, 0.25, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdaptExtra']) == pytest.approx((1.0, 0.0, 0.0, 0.0))
	# a clear look packs its dim and converts its frost sigma to a share of the pane's shorter side
	clear = readability.AdaptedLook(tone='dark', mix=1.0, labels=1.0, dim=0.375, frost=3.0)
	frost = _Card(QRectF(5, 6, 50, 40), FROST, radius=12, squircle=False)
	frost.look = clear
	frost.adaptiveKind = 'clear'
	rhi.pack_frost(buf, 0, frost, 2.0, W, H, 0.0, 1.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdapt']) == pytest.approx((1.0, 1.0, 0.0, 0.375))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdaptExtra']) == pytest.approx((1.0, 1.0, 3.0 / 40.0, 0.0))
	# a group packs its first member's look against the shortest member (device px / dpr)
	group = {'members': [card, card], 'rects': [(20.0, 40.0, 200.0, 160.0), (260.0, 60.0, 120.0, 120.0)],
	         'k': 12.0, 'pairs': {(0, 1): 12.0}}
	rhi.pack_group(buf, 0, group, 2.0, W, H, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdapt']) == pytest.approx((0.5, 1.0, 0.25, 0.0))
	# the group packs its tint fade in the spare uAdaptExtra.w slot, scaled by the device pixel ratio
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdaptExtra']) == pytest.approx((1.0, 0.0, 0.0, model.MERGE_TINT_FADE * 2.0))
	# no look packs zeros, so the default render path is unchanged
	plain = _Card(QRectF(10, 20, 100, 80), STYLE, radius=20, squircle=True)
	rhi.pack_glass(buf, 0, plain, 2.0, W, H, 1.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdapt']) == pytest.approx((0.0, 0.0, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uAdaptExtra']) == pytest.approx((0.0, 0.0, 0.0, 0.0))


def test_pack_measure_and_decode_pending_readings(app):
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	rhi.pack_measure(buf, 0, (10.0, 20.0, 80.0, 40.0), W, H, 0.0, 1.0, 3.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((W, H, 0.0, 0.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((10.0, 20.0, 80.0, 40.0))
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((3.0, 0.0, 0.0, 0.0))
	assert struct.unpack_from('<f', buf, rhi.UNIFORM_OFFSETS['uFlip'])[0] == 1.0

	class _Result:
		def __init__(self, data, size):
			self.data = data
			self.pixelSize = size

	widget = rhi.RhiGround(QImage(16, 16, QImage.Format.Format_RGBA8888), [], 1.0)
	widget._clock = lambda: 1.0
	widget._adaptivePending = {
		'result': _Result(bytes([255, 0, 255, 0, 64, 128, 32, 16]), QSize(2, 1)),
		'ids': [11, 12], 'rects': [(1.0, 2.0, 3.0, 4.0), (5.0, 6.0, 7.0, 8.0)],
		'count': 2, 'start': 0.9,
	}
	readings = widget._pendingAdaptiveReadings()
	assert widget._adaptivePending is None
	assert widget.adaptiveStats['completed'] == 1
	assert widget.adaptiveStats['lastLatencyMs'] == pytest.approx(100.0, abs=0.01)
	assert readings[0][0] == 11 and readings[0][1] == (1.0, 2.0, 3.0, 4.0)
	assert readings[0][2].luma == pytest.approx(1.0) and readings[0][2].bright == pytest.approx(1.0)
	assert readings[1][2].luma == pytest.approx(64 / 255.0)
	# a stalled readback is dropped instead of blocking the frame
	widget._adaptivePending = {
		'result': _Result(b'', QSize(0, 0)), 'ids': [11], 'rects': [(1.0, 2.0, 3.0, 4.0)],
		'count': 1, 'start': -5.0,
	}
	assert widget._pendingAdaptiveReadings() is None
	assert widget.adaptiveStats['dropped'] == 1 and widget.adaptiveStats['pending'] == 0
	widget.deleteLater()


def test_all_rhi_shaders_share_one_uniform_block():
	import re
	files = sorted((rhi.SHADER_DIR).glob('*.frag')) + sorted((rhi.SHADER_DIR).glob('*.vert'))
	assert rhi.SHADER_DIR.joinpath('measure.frag') in files
	field_re = re.compile(r'^\s*(vec4|float|int)\s+(\w+)(\[\d+\])?\s*;')
	blocks = {}
	for path in files:
		source = path.read_text()
		start = source.index('uniform GlassUniforms {')
		end = source.index('} gu;', start)
		fields = []
		for line in source[start:end].splitlines()[1:]:
			match = field_re.match(line)
			if match:
				fields.append((match.group(1), match.group(2), match.group(3) or ''))
		blocks[path.name] = fields
		assert any(name == 'uAdapt' for _t, name, _a in fields), path.name
		assert any(name == 'uAdaptExtra' for _t, name, _a in fields), path.name
	first = blocks['glass.frag']
	for name, fields in blocks.items():
		assert fields == first, name
	# the measurement shader samples the 16 x 16 jittered grid the CPU measure_levels uses
	measure = (rhi.SHADER_DIR / 'measure.frag').read_text()
	assert 'const int GRID = 16;' in measure and 'step(0.6' in measure and 'uAdaptExtra' in measure


def test_merge_key_includes_adaptive_look(app):
	widget, cards = _rhi_ground([((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20)])
	card = cards[0]
	assert widget._mergeKey(card) == widget._mergeKey(cards[1])
	card.look = readability.AdaptedLook(tone='dark', mix=1.0, labels=1.0)
	assert widget._mergeKey(card) != widget._mergeKey(cards[1])
	card.look = None
	card.adaptiveKind = 'clear'
	assert widget._mergeKey(card) != widget._mergeKey(cards[1])
	widget.deleteLater()


def test_merge_key_ignores_tint_but_not_other_style_fields(app):
	from dataclasses import replace
	from borosilicate import gpu
	from render_pass_harness import Card, plan_passes
	base = model.decode(STYLE)
	red = replace(base, tint=(1.0, 0.1, 0.1), tintAmount=0.5)
	blue = replace(base, tint=(0.1, 0.1, 1.0), tintAmount=0.2)
	cards = [Card(20, 20, 80, 60, style=red), Card(110, 30, 70, 60, style=blue)]
	for backend in ('rhi', 'opengl'):
		plan = plan_passes(backend, cards, merge=True)
		assert plan.merged_groups == 1 and plan.merged_members == 2, backend
		# a non-tint style field still splits the run
		split = plan_passes(backend, [cards[0], Card(110, 30, 70, 60, style=replace(blue, depth=blue.depth + 0.1))], merge=True)
		assert split.merged_groups == 0 and split.unmerged == 2, backend
	# both implementations key on Glass.mergeKey(), which drops tint and tint amount only
	assert red.mergeKey() == blue.mergeKey()
	assert red.mergeKey() == red.key()[:1] + red.key()[3:]
	assert red.key() != blue.key()
	red_spec = {'style': 'liquid', 'look': 'thin', 'tint': (1.0, 0.1, 0.1), 'tint-amount': 0.5}
	blue_spec = {'style': 'liquid', 'look': 'thin', 'tint': (0.1, 0.1, 1.0), 'tint-amount': 0.2}
	widget, widget_cards = _rhi_ground([((20, 20, 80, 60), 20, red_spec), ((110, 30, 70, 60), 20, blue_spec)])
	assert widget._mergeKey(widget_cards[0]) == widget._mergeKey(widget_cards[1])
	widget.merge = True
	planner = type('P', (), {'merge': True, 'mergeDistance': 80.0})()
	assert gpu.GpuGround._mergeKey(planner, widget_cards[0]) == gpu.GpuGround._mergeKey(planner, widget_cards[1])
	widget.deleteLater()


# --- tier selection (offscreen-safe with mocked availability) ----------------------------------------------


def _opt_in_rhi(monkeypatch):
	"""Set an explicit RHI API so auto-selects RHI on any CI platform (the documented opt-in)."""
	if not os.environ.get('BOROSILICATE_RHI_API'):
		monkeypatch.setenv('BOROSILICATE_RHI_API', {'darwin': 'metal', 'win32': 'd3d11'}.get(sys.platform, 'opengl'))


def test_auto_rhi_gating(app, monkeypatch):
	monkeypatch.setattr(GlassView, '_makeRhi', lambda self: None)
	monkeypatch.setattr(GlassView, '_makeGl', lambda self: None)
	monkeypatch.setattr(GlassView, '_rhiUsable', staticmethod(lambda: True))
	monkeypatch.setattr(GlassView, '_glUsable', staticmethod(lambda: True))
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	monkeypatch.delenv('BOROSILICATE_RHI_API', raising=False)
	for platform, want in (('darwin', True), ('linux', False), ('win32', False)):
		monkeypatch.setattr(sys, 'platform', platform)
		assert GlassView._rhiAutoAllowed() is want
		view = GlassView()
		view.deleteLater()
		assert view.gpu_tier == ('rhi' if want else 'opengl')
	monkeypatch.setattr(sys, 'platform', 'linux')
	monkeypatch.setenv('BOROSILICATE_RHI_API', 'vulkan')
	assert GlassView._rhiAutoAllowed() is True
	view = GlassView()
	view.deleteLater()
	assert view.gpu_tier == 'rhi'


def test_gpu_tier_normalisation(app, monkeypatch):
	for raw, want in [(None, 'auto'), ('', 'auto'), ('AUTO', 'auto'), ('rhi', 'rhi'), ('gl', 'opengl'),
	                  ('opengl', 'opengl'), ('off', 'cpu'), ('cpu', 'cpu')]:
		assert GlassView._normaliseTier(raw) == want
	with pytest.raises(ValueError):
		GlassView._normaliseTier('bogus')
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	assert GlassView(gpu_tier='cpu').gpu_tier == 'cpu'
	assert GlassView(use_gpu=False).gpu_tier == 'cpu'
	monkeypatch.setenv('BOROSILICATE_GPU_TIER', 'cpu')
	assert GlassView().gpu_tier == 'cpu'
	# use_gpu=False wins over an explicit GPU tier or environment value
	monkeypatch.setenv('BOROSILICATE_GPU_TIER', 'rhi')
	assert GlassView(use_gpu=False).gpu_tier == 'cpu'
	monkeypatch.setenv('BOROSILICATE_GPU_TIER', 'nonsense')
	with pytest.raises(ValueError):
		GlassView()


def test_gpu_tier_selection_order_and_fallback(app, monkeypatch):
	calls = []

	def fake_rhi(self):
		calls.append('rhi')
		self._gl = 'rhi-widget'

	def fake_gl(self):
		calls.append('gl')
		self._gl = 'gl-widget'

	def boom(self):
		calls.append('rhi-fail')
		raise RuntimeError('no RHI here')

	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	monkeypatch.setattr(GlassView, '_rhiAutoAllowed', staticmethod(lambda: True))
	monkeypatch.setattr(GlassView, '_makeRhi', fake_rhi)
	monkeypatch.setattr(GlassView, '_makeGl', fake_gl)
	monkeypatch.setattr(GlassView, '_rhiUsable', staticmethod(lambda: True))
	monkeypatch.setattr(GlassView, '_glUsable', staticmethod(lambda: True))
	view = GlassView()
	assert view.gpu_tier == 'rhi' and view.gpu_active and calls == ['rhi']
	view.deleteLater()

	calls.clear()
	view = GlassView(gpu_tier='opengl')
	assert view.gpu_tier == 'opengl' and calls == ['gl']
	view.deleteLater()

	# automatic order: RHI, then OpenGL, then CPU
	calls.clear()
	monkeypatch.setattr(GlassView, '_rhiUsable', staticmethod(lambda: False))
	view = GlassView()
	assert view.gpu_tier == 'opengl' and calls == ['gl']
	view.deleteLater()

	calls.clear()
	monkeypatch.setattr(GlassView, '_glUsable', staticmethod(lambda: False))
	view = GlassView()
	assert view.gpu_tier == 'cpu' and calls == [] and not view.gpu_active
	view.deleteLater()

	# a failed RHI start falls back to OpenGL under auto, but a forced rhi stays CPU
	calls.clear()
	monkeypatch.setattr(GlassView, '_rhiUsable', staticmethod(lambda: True))
	monkeypatch.setattr(GlassView, '_glUsable', staticmethod(lambda: True))
	monkeypatch.setattr(GlassView, '_makeRhi', boom)
	view = GlassView()
	assert view.gpu_tier == 'opengl' and calls == ['rhi-fail', 'gl'] and view._gpu_failure == 'no RHI here'
	view.deleteLater()

	calls.clear()
	view = GlassView(gpu_tier='rhi')
	assert view.gpu_tier == 'cpu' and calls == ['rhi-fail'] and not view.gpu_active
	view.deleteLater()


def test_rhi_api_name_validation(app):
	monkeypatch = pytest.MonkeyPatch()
	try:
		for name in ('metal', 'vulkan', 'opengl', 'd3d11', 'd3d12', 'null'):
			assert name in rhi.RHI_API_NAMES
		with pytest.raises(ValueError, match='unknown RHI API'):
			rhi.RhiGround(QImage(1, 1, QImage.Format.Format_RGBA8888), [], 1.0, api='bogus')
	finally:
		monkeypatch.undo()


def test_offscreen_has_no_rhi_widget(app):
	if app.platformName().lower() != 'offscreen':
		pytest.skip('not the offscreen platform')
	assert rhi.RhiGround.available() is False
	view = GlassView()
	assert view.gpu_tier == 'cpu' and not view.gpu_active


# --- retained group capture planning (no GPU needed) ---------------------------------------------------------


def _rhi_ground(panes, size=(W, H), style=STYLE):
	image = QImage(size[0], size[1], QImage.Format.Format_RGBA8888)
	image.fill(QColor(30, 50, 70, 255))
	cards = [_Card(QRectF(*pane[0]), pane[2] if len(pane) > 2 else style, radius=pane[1]) for pane in panes]
	widget = rhi.RhiGround(image, lambda: cards, 1.0)
	widget.merge = True
	widget.mergeDistance = 80.0
	return widget, cards


def _plans(widget, cards, vw=W, vh=H, dpr=1.0):
	return widget._capturePlan(widget._ops(cards, dpr), vw, vh, dpr, 0.0, 1.0)


def test_capture_plan_shares_one_region_capture_across_groups(app):
	panes = [((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20),
	         ((300, 20, 80, 60), 20), ((390, 30, 70, 60), 20)]
	widget, cards = _rhi_ground(panes)
	plans, by_index = _plans(widget, cards)
	# both merged groups read the same untouched backdrop, so one capture serves them
	assert len(plans) == 1
	plan = plans[0]
	assert plan.members == (0, 1)
	assert by_index[0] is plan and by_index[1] is plan
	assert plan.scale == 1.0 and plan.taps == 1
	# the capture covers the groups' regions, not the whole viewport
	assert plan.size[0] * plan.size[1] < W * H
	assert plan.rect[0] <= 20 and plan.rect[1] <= 20
	assert plan.rect[0] + plan.rect[2] >= 460 and plan.rect[1] + plan.rect[3] >= 90
	widget.deleteLater()


def test_capture_plan_invalidation(app):
	top = ((20, 10, 60, 40), 12)
	reach = ((40, 150, 70, 60), 12, FROST)      # a frost card below the group, close enough to reach its region
	group = [((30, 230, 80, 60), 20), ((120, 240, 70, 60), 20)]
	widget, cards = _rhi_ground([top, reach] + group)
	plans, _ = _plans(widget, cards)
	assert len(plans) == 1
	signature = plans[0].signature
	# a card above the group does not feed its capture
	cards[0].rect.moveTo(30, 10)
	plans_top, _ = _plans(widget, cards)
	assert plans_top[0].signature == signature
	# the group's own panes moving does not either: the backdrop below is unchanged
	cards[2].rect.moveTo(32, 232)
	plans_self, _ = _plans(widget, cards)
	assert plans_self[0].signature == signature
	# a draw below that reaches the region does invalidate it
	cards[1].rect.moveTo(50, 160)
	plans_reach, _ = _plans(widget, cards)
	assert plans_reach[0].signature != signature
	signature = plans_reach[0].signature
	# a new backdrop does
	other = QImage(W, H, QImage.Format.Format_RGBA8888)
	other.fill(QColor(200, 120, 40, 255))
	widget.setImage(other)
	plans_backdrop, _ = _plans(widget, cards)
	assert plans_backdrop[0].signature != signature
	# a resize does
	plans_resize, _ = _plans(widget, cards, W + 40, H)
	assert plans_resize[0].signature != plans_backdrop[0].signature
	# a style with a wider blur reaches further and changes the capture rect
	blurred = {'style': 'liquid', 'look': 'thin', 'blur': 0.08, 'blur-rim': 1.0}
	widget_blur, cards_blur = _rhi_ground([top, reach] + group, style=blurred)
	plans_blur, _ = _plans(widget_blur, cards_blur)
	assert plans_blur[0].size[0] * plans_blur[0].size[1] >= plans[0].size[0] * plans[0].size[1]
	# capture scale auto: sharp glass stays at full resolution, a fully blurred pane goes coarse
	widget_blur.captureScale = 'auto'
	plans_auto, _ = _plans(widget_blur, cards_blur)
	assert plans_auto[0].scale < 1.0
	widget.captureScale = 'auto'
	plans_sharp, _ = _plans(widget, cards)
	assert plans_sharp[0].scale == 1.0
	for item in (widget, widget_blur):
		item.deleteLater()


# --- real GPU tests (skipped on the offscreen platform) ------------------------------------------------------


def _need_rhi(app):
	if not rhi.RhiGround.available():
		pytest.skip('QRhiWidget is not supported on this platform')


def _need_gl():
	if not GlassView._glUsable():
		pytest.skip('OpenGL 4.1 core context is not usable here (software renderer or unsupported)')


def _panes(view, panes):
	for rect, style, radius, squircle in panes:
		view.addPane(rect, style, radius=radius, squircle=squircle)


def _render(app, panes, gpu, *, tier=None, merge=False):
	view = GlassView(use_gpu=gpu, merge=merge if gpu else False, merge_distance=80, gpu_tier=tier)
	view.resize(W, H)
	_panes(view, panes)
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


def _render_merged_flat(app, panes, *, tier='rhi', squircle=True):
	backdrop = QImage(W, H, QImage.Format.Format_RGBA8888)
	backdrop.fill(QColor(30, 40, 50, 255))
	view = GlassView(backdrop, use_gpu=True, merge=True, merge_distance=80, gpu_tier=tier)
	view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	if view._gl is not None:
		view._gl.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	view.resize(W, H)
	for entry in panes:
		rect, radius = entry[0], entry[1]
		style = entry[2] if len(entry) > 2 else STYLE
		view.addPane(QRectF(*rect), style, radius=radius, squircle=squircle)
	view.show()
	for _ in range(6):
		app.processEvents()
	used, failure = view.gpu_tier, view._gpu_failure
	image = view.grabImage()
	image.setDevicePixelRatio(1.0)
	array = imageToArray(image) * 255.0
	view.close()
	view.deleteLater()
	app.processEvents()
	return array, used, failure


@pytest.mark.parametrize('squircle', [False, True])
def test_rhi_facing_melt_keeps_overlap_outline_and_bridges_gap(app, squircle):
	_need_rhi(app)
	background = np.array((30.0, 40.0, 50.0), np.float32)
	# A pane contained inside another, and two identical panes: their aligned edge normals give a zero
	# melt width, so the outline is exactly the union rather than a k/4-smoothed swell above the top edge.
	for label, panes in (
		('contained', [((140, 100, 200, 140), 30), ((200, 110, 80, 80), 20)]),
		('duplicate', [((140, 100, 200, 140), 30), ((140, 100, 200, 140), 30)]),
	):
		array, used, failure = _render_merged_flat(app, panes, squircle=squircle)
		if used != 'rhi':
			pytest.skip(f'RHI tier could not start: {failure or "unknown"}')
		assert np.abs(array[96, 240] - background).max() < 1.0, f'{label} swelled past its outline'
		assert np.abs(array[170, 240] - background).max() > 5.0, f'{label} lost the glass face'
	# Facing edges still melt: the midpoint of a 20 px gap is covered by the joined outline.
	array, used, failure = _render_merged_flat(
		app, [((100, 120, 120, 100), 30), ((240, 120, 120, 100), 30)], squircle=squircle)
	if used != 'rhi':
		pytest.skip(f'RHI tier could not start: {failure or "unknown"}')
	assert np.abs(array[170, 230] - background).max() > 5.0


@pytest.mark.parametrize('tier', ['rhi', 'opengl'])
def test_merged_group_per_shape_tint_and_fade(app, tier):
	if tier == 'rhi':
		_need_rhi(app)
	else:
		_need_gl()
	red = {'style': 'liquid', 'look': 'thin', 'tint': (1.0, 0.15, 0.15), 'tint-amount': 0.75}
	blue = {'style': 'liquid', 'look': 'thin', 'tint': (0.15, 0.3, 1.0), 'tint-amount': 0.75}
	panes = [((80, 120, 140, 100), 30, red), ((250, 120, 140, 100), 30, blue)]
	array, used, failure = _render_merged_flat(app, panes, tier=tier)
	if used != tier:
		pytest.skip(f'{tier} tier could not start: {failure or "unknown"}')
	y = 170
	redness = lambda x: float(array[y, x, 0] - array[y, x, 2])
	blueness = lambda x: float(array[y, x, 2] - array[y, x, 0])
	# each pane keeps its own tint across its face, including next to the melted seam
	assert redness(150) > 80.0
	assert blueness(330) > 80.0
	assert redness(218) > 80.0
	assert blueness(252) > 80.0
	# the tint fades out over its fade distance beyond its own outline: still present 5 px out,
	# gone ~12 px out, so the other pane's colour owns the far side of the gap
	assert redness(225) > 15.0 and redness(225) < redness(150) * 0.75
	assert redness(232) < 15.0
	assert blueness(245) > 15.0 and blueness(245) < blueness(330) * 0.9
	assert blueness(238) < 35.0
	# the gap itself is bridged (the merged outline covers the midpoint)
	assert float(np.abs(array[y, 233] - np.array((30.0, 40.0, 50.0))).max()) > 5.0


def test_rhi_selected_automatically_and_resizes(app, monkeypatch):
	_need_rhi(app)
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	_opt_in_rhi(monkeypatch)
	view = GlassView()
	view.resize(320, 240)
	view.addPane(QRectF(30, 20, 160, 120), STYLE, radius=30)
	view.show()
	for _ in range(4):
		app.processEvents()
	assert view.gpu_tier == 'rhi' and view.gpu_active
	assert view._gl.ok and view._gl.error == ''
	first = view.grabImage()
	assert (first.width(), first.height()) == (320, 240)
	view.resize(400, 300)
	for _ in range(6):
		app.processEvents()
	assert view._gl.ok and view.gpu_tier == 'rhi'
	second = view.grabImage()
	assert (second.width(), second.height()) == (400, 300)
	view.close()
	view.deleteLater()
	app.processEvents()


def test_rhi_frost_and_stacked_parity_with_cpu(app):
	_need_rhi(app)
	cases = [
		('frost', [(QRectF(60, 50, 240, 160), FROST, 40, True)]),
		('stacked', [(QRectF(50, 40, 220, 170), STYLE, 40, True),
		             (QRectF(150, 110, 210, 150), FROST, 30, False)]),
	]
	for name, panes in cases:
		cpu, _, _ = _render(app, panes, gpu=False)
		got, tier, _ = _render(app, panes, gpu=True, tier='rhi')
		assert tier == 'rhi'
		diff = float(np.abs(cpu - got).mean())
		if diff >= 4.0:
			save_parity(f'rhi_cpu_{name}', cpu, rhi=got)
		assert diff < 4.0, f'RHI/CPU mean difference {diff:.2f}/255 ({name})'


def test_rhi_and_opengl_tiers_agree(app):
	_need_rhi(app)
	_need_gl()
	panes = [(QRectF(50, 40, 220, 170), STYLE, 40, True),
	         (QRectF(160, 120, 190, 140), FROST, 30, False)]
	cpu, _, _ = _render(app, panes, gpu=False)
	got_rhi, tier_rhi, rhi_failure = _render(app, panes, gpu=True, tier='rhi')
	if tier_rhi != 'rhi':
		pytest.skip(f'RHI tier could not start: {rhi_failure or "unknown"}')
	got_gl, tier_gl, gl_failure = _render(app, panes, gpu=True, tier='opengl')
	if tier_gl != 'opengl':
		pytest.skip(f'OpenGL tier could not start: {gl_failure or "unknown"}')
	d_rhi = float(np.abs(cpu - got_rhi).mean())
	d_gl = float(np.abs(cpu - got_gl).mean())
	d_cross = float(np.abs(got_rhi - got_gl).mean())
	if max(d_rhi, d_gl, d_cross) >= 4.0:
		save_parity('rhi_opengl_parity', cpu, rhi=got_rhi, opengl=got_gl)
	assert d_rhi < 4.0, f'RHI/CPU mean difference {d_rhi:.2f}/255'
	assert d_gl < 4.0, f'OpenGL/CPU mean difference {d_gl:.2f}/255'
	assert d_cross < 4.0, f'RHI/OpenGL mean difference {d_cross:.2f}/255'


def test_gpu_parity_remaining_material_layers(app):
	_need_rhi(app)
	_need_gl()
	cases = [
		('shadow', {'style': 'liquid', 'look': 'thin', 'shadow-offset': (0.0, 0.03), 'shadow-size': 0.12,
		            'shadow-height': 0.04, 'shadow-alpha': 0.5}),
		('ring_shadow', {'style': 'liquid', 'look': 'thin', 'ring-shadow-width': 0.08, 'ring-shadow-blur': 0.04,
		                 'ring-shadow-offset': (0.0, 0.02), 'ring-shadow-alpha': 0.5}),
		('depth_blur', {'style': 'liquid', 'look': 'thin', 'depth-blur': 0.12}),
		('rim_dispersion', {'style': 'liquid', 'look': 'thin', 'rim-dispersion': 0.06,
		                    'rim-dispersion-width': 0.08}),
		('highlight_angle', {'style': 'liquid', 'look': 'thin', 'highlight-amount': 0.5,
		                     'highlight-spread': 2.094395102393195, 'highlight-height': 0.5,
		                     'highlight-offset': -0.5, 'highlight-angle': 0.6}),
		('frost_shadow', {'style': 'frost', 'shadow-size': 0.1, 'shadow-alpha': 0.4}),
	]
	for label, style in cases:
		panes = [(QRectF(60, 50, 240, 160), style, 40, True)]
		cpu, _, _ = _render(app, panes, gpu=False)
		rhi_got, tier_rhi, rhi_failure = _render(app, panes, gpu=True, tier='rhi')
		if tier_rhi != 'rhi':
			pytest.skip(f'RHI tier could not start: {rhi_failure or "unknown"}')
		gl_got, tier_gl, gl_failure = _render(app, panes, gpu=True, tier='opengl')
		if tier_gl != 'opengl':
			pytest.skip(f'OpenGL tier could not start: {gl_failure or "unknown"}')
		for name, got in (('rhi', rhi_got), ('opengl', gl_got)):
			diff = float(np.abs(cpu - got).mean())
			if diff >= 4.0:
				save_parity(f'remaining_{label}_{name}', cpu, rhi=rhi_got if name == 'rhi' else None,
				            opengl=gl_got if name == 'opengl' else None)
			assert diff < 4.0, f'{name}/CPU mean difference {diff:.2f}/255 ({label})'
		cross = float(np.abs(rhi_got - gl_got).mean())
		assert cross < 4.0, f'RHI/OpenGL mean difference {cross:.2f}/255 ({label})'


def test_opengl_fallback_when_rhi_unavailable(app, monkeypatch):
	_need_gl()
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	monkeypatch.setattr(rhi.RhiGround, 'available', staticmethod(lambda: False))
	view = GlassView()
	view.resize(300, 220)
	view.addPane(QRectF(40, 30, 150, 120), STYLE, radius=25)
	view.show()
	for _ in range(4):
		app.processEvents()
	if view.gpu_tier == 'cpu':
		reason = view._gpu_failure or 'unknown'
		view.close()
		view.deleteLater()
		app.processEvents()
		pytest.skip(f'OpenGL tier could not start here: {reason}')
	assert view.gpu_tier == 'opengl' and view.gpu_active
	image = view.grabImage()
	assert (image.width(), image.height()) == (300, 220)
	view.close()
	view.deleteLater()
	app.processEvents()


def test_opengl_widget_failure_falls_back_to_cpu(app, monkeypatch):
	from PySide6.QtCore import Signal
	from PySide6.QtWidgets import QWidget
	from borosilicate import gpu as gpu_module

	class FakeGl(QWidget):
		failed = Signal(str)

		def __init__(self, image, items, scale):
			super().__init__()
			self.ok = False
			self.error = 'simulated GL init failure'
			self.merge = False
			self.mergeDistance = 80.0
			self.frames = []

		def setImage(self, image):
			pass

	monkeypatch.setattr(gpu_module, 'GpuGround', FakeGl)
	monkeypatch.setattr(GlassView, '_glUsable', staticmethod(lambda: True))
	view = GlassView(gpu_tier='opengl')
	assert view.gpu_tier == 'opengl' and isinstance(view._gl, FakeGl)
	with pytest.warns(RuntimeWarning, match='simulated GL init failure'):
		view._gl.failed.emit('simulated GL init failure')
		app.processEvents()
	assert view.gpu_tier == 'cpu' and not view.gpu_active
	assert view._gpu_failure == 'simulated GL init failure'
	view.close()
	view.deleteLater()
	app.processEvents()


def test_opengl_initialize_failure_falls_back_to_cpu(app, monkeypatch):
	_need_gl()
	from borosilicate.gpu import GpuGround

	def boom(self, source):
		raise RuntimeError('simulated GL program failure')

	monkeypatch.setattr(GpuGround, '_program', boom)
	view = GlassView(gpu_tier='opengl')
	view.resize(300, 220)
	view.addPane(QRectF(40, 30, 150, 120), STYLE, radius=25)
	with pytest.warns(RuntimeWarning, match='OpenGL tier failed'):
		view.show()
		for _ in range(8):
			app.processEvents()
	assert view.gpu_tier == 'cpu' and not view.gpu_active
	if 'simulated GL program failure' not in (view._gpu_failure or ''):
		reason = view._gpu_failure or 'unknown'
		view.close()
		view.deleteLater()
		app.processEvents()
		pytest.skip(f'OpenGL widget could not initialize here: {reason}')
	view.close()
	view.deleteLater()
	app.processEvents()


def test_auto_fallback_to_cpu_after_rhi_start_failure(app, monkeypatch):
	_need_rhi(app)
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	_opt_in_rhi(monkeypatch)

	def boom(self, size):
		raise RuntimeError('simulated RHI failure')

	monkeypatch.setattr(rhi.RhiGround, '_buildRhi', boom)
	view = GlassView()
	view.resize(300, 220)
	view.addPane(QRectF(40, 30, 150, 120), STYLE, radius=25)
	view.show()
	for _ in range(10):
		app.processEvents()
	# A window cannot mix QRhiWidget and QOpenGLWidget: runtime RHI failure falls back to CPU.
	assert view.gpu_tier == 'cpu' and not view.gpu_active
	assert 'simulated RHI failure' in (view._gpu_failure or '')
	image = view.grabImage()
	assert (image.width(), image.height()) == (300, 220)
	view.close()
	view.deleteLater()
	app.processEvents()


def test_rhi_metal_api_override_and_picture_card(app, monkeypatch):
	_need_rhi(app)
	if app.platformName().lower() != 'cocoa':
		pytest.skip('Metal override is macOS/cocoa only')
	monkeypatch.setenv('BOROSILICATE_RHI_API', 'metal')
	monkeypatch.delenv('BOROSILICATE_GPU_TIER', raising=False)
	from borosilicate.rhi import RhiGround
	ground = QImage(240, 180, QImage.Format.Format_RGBA8888)
	ground.fill(QColor(20, 20, 20, 255))
	face = QImage(160, 120, QImage.Format.Format_RGBA8888)
	face.fill(QColor(255, 0, 0, 255))
	card = types.SimpleNamespace(face=face, geometry=lambda: QRectF(40, 30, 160, 120))
	widget = RhiGround(ground, lambda: [card], 1.0)
	widget.resize(240, 180)
	widget.show()
	for _ in range(4):
		app.processEvents()
	assert widget.ok and widget.error == ''
	assert widget.api() == widget.Api.Metal
	image = widget.grabFramebuffer()
	dpr = widget.devicePixelRatioF()
	# the card's centre is opaque red on both Metal and the picture path
	x, y = int((40 + 80) * dpr), int((30 + 60) * dpr)
	assert image.pixelColor(x, y).getRgb()[:3] == (255, 0, 0)
	widget.close()
	widget.deleteLater()
	app.processEvents()


# --- retained group capture on a real RHI widget (skipped offscreen) -----------------------------------------


def _rhi_widget(app, panes, size=(W, H), style=STYLE):
	image = QImage(size[0], size[1], QImage.Format.Format_RGBA8888)
	image.fill(QColor(40, 70, 100, 255))
	cards = [_Card(QRectF(*rect), style, radius=radius) for rect, radius in panes]
	widget = rhi.RhiGround(image, lambda: cards, 1.0)
	widget.merge = True
	widget.mergeDistance = 80.0
	widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	widget.resize(*size)
	widget.show()
	for _ in range(6):
		app.processEvents()
	return widget, cards


def _mean_diff(a, b):
	return float(np.abs(imageToArray(a) - imageToArray(b)).mean()) * 255.0


def test_rhi_group_capture_retained_shared_and_invalidated(app):
	_need_rhi(app)
	panes = [((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20),
	         ((300, 20, 80, 60), 20), ((390, 30, 70, 60), 20),
	         ((40, 240, 80, 60), 20), ((130, 250, 70, 60), 20)]
	widget, cards = _rhi_widget(app, panes)
	try:
		assert widget.ok, widget.error
		# start from a cold cache so the first frame's capture is recorded
		widget._clearCaptures()
		widget.resetCaptureStats()
		first = widget.grabFramebuffer()
		s1 = dict(widget.frameCaptures[-1])
		# three merged groups read the same untouched backdrop: one shared region capture
		assert s1['groups'] == 3 and s1['plans'] == 1 and s1['captures'] == 1 and s1['hits'] == 0
		assert s1['capturedPixels'] < s1['fullPixels']
		second = widget.grabFramebuffer()
		s2 = dict(widget.frameCaptures[-1])
		assert s2['captures'] == 0 and s2['hits'] == 1
		assert s2['reusedPixels'] == s1['capturedPixels']
		assert _mean_diff(first, second) == 0.0
		# a new backdrop invalidates the capture and changes the picture
		other = QImage(W, H, QImage.Format.Format_RGBA8888)
		other.fill(QColor(200, 60, 30, 255))
		widget.setImage(other)
		third = widget.grabFramebuffer()
		s3 = dict(widget.frameCaptures[-1])
		assert s3['captures'] == 1 and s3['hits'] == 0
		assert _mean_diff(second, third) > 1.0
		# resizing drops the retained captures and recaptures at the new size
		dpr = widget.devicePixelRatioF()
		widget.resetCaptureStats()
		widget.resize(W + 80, H + 40)
		for _ in range(4):
			app.processEvents()
		fourth = widget.grabFramebuffer()
		assert widget.captureTotals['captures'] >= 1 and widget.captureTotals['capturedPixels'] > 0
		assert (fourth.width(), fourth.height()) == (round((W + 80) * dpr), round((H + 40) * dpr))
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()


def test_rhi_group_capture_scale_auto(app):
	_need_rhi(app)
	panes = [((20, 20, 80, 60), 20), ((110, 30, 70, 60), 20),
	         ((300, 20, 80, 60), 20), ((390, 30, 70, 60), 20)]
	widget, cards = _rhi_widget(app, panes)
	try:
		assert widget.ok, widget.error
		widget._clearCaptures()
		widget.resetCaptureStats()
		full = widget.grabFramebuffer()
		s_full = dict(widget.frameCaptures[-1])
		assert s_full['captures'] == 1
		# sharp glass: auto chooses device resolution, so the retained capture is reused untouched
		widget.captureScale = 'auto'
		auto = widget.grabFramebuffer()
		s_auto = dict(widget.frameCaptures[-1])
		assert s_auto['captures'] == 0 and s_auto['reusedPixels'] == s_full['capturedPixels']
		assert _mean_diff(full, auto) == 0.0
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()
	# a fully blurred pane: auto picks a coarser bucket and captures far fewer texels
	blurred = {'style': 'liquid', 'look': 'thin', 'blur': 0.08, 'blur-rim': 1.0}
	widget, cards = _rhi_widget(app, panes, style=blurred)
	try:
		assert widget.ok, widget.error
		widget._clearCaptures()
		widget.resetCaptureStats()
		full = widget.grabFramebuffer()
		s_full = dict(widget.frameCaptures[-1])
		widget.captureScale = 'auto'
		auto = widget.grabFramebuffer()
		s_auto = dict(widget.frameCaptures[-1])
		assert s_auto['captures'] == 1
		assert s_auto['capturedPixels'] * 16 <= s_full['capturedPixels']
		assert _mean_diff(full, auto) < 4.0
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()


# --- adaptive readability on the RHI tier (skipped offscreen) -------------------------------------------------


def _adaptive_backdrop(kind):
	image = QImage(240, 140, QImage.Format.Format_RGBA8888)
	if kind == 'busy':
		for y in range(140):
			for x in range(240):
				value = 245 if (x + y) % 2 else 12
				image.setPixelColor(x, y, QColor(value, value, value))
	else:
		image.fill(QColor('#f4f4f0' if kind == 'bright' else '#141418'))
	return image


def _render_adaptive(app, backdrop, *, gpu, tier, adaptive=True, pump=10):
	view = GlassView(backdrop, use_gpu=gpu, gpu_tier=tier, adaptive=adaptive)
	view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	view.resize(backdrop.width(), backdrop.height())
	pane = view.addPane(QRectF(40, 30, 80, 40), STYLE, radius=14)
	view.show()
	for _ in range(pump):
		app.processEvents()
	image = imageToArray(view.grabImage())
	info = (pane.tone, pane.look, view.gpu_tier,
	        dict(view._gl.adaptiveStats) if view._gl is not None and hasattr(view._gl, 'adaptiveStats') else None)
	view.close()
	view.deleteLater()
	app.processEvents()
	return image, info


def test_rhi_adaptive_parity_with_cpu_over_bright_dark_and_busy(app):
	_need_rhi(app)
	for kind in ('bright', 'dark', 'busy'):
		backdrop = _adaptive_backdrop(kind)
		cpu, cpu_info = _render_adaptive(app, backdrop, gpu=False, tier='cpu')
		got, gpu_info = _render_adaptive(app, backdrop, gpu=True, tier='rhi')
		assert gpu_info[2] == 'rhi', gpu_info
		assert gpu_info[0] == cpu_info[0], kind
		diff = float(np.abs(cpu - got).mean()) * 255.0
		if diff >= 4.0:
			save_parity(f'rhi_adaptive_{kind}', cpu * 255.0, rhi=got * 255.0)
		assert diff < 4.0, f'RHI/CPU adaptive mean difference {diff:.2f}/255 ({kind})'


def test_rhi_adaptive_live_readback_is_bounded_and_throttled(app):
	_need_rhi(app)
	backdrop = _adaptive_backdrop('bright')
	image = backdrop
	widget = rhi.RhiGround(image, lambda: [], 1.0)
	widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	widget.resize(image.width(), image.height())
	card = _Card(QRectF(40, 30, 80, 40), STYLE, radius=14)
	widget.items = lambda: [card]
	widget.adaptive = True
	readings = []
	widget.adaptiveReadings.connect(lambda items: readings.extend(items))
	widget.show()
	try:
		assert widget.ok, widget.error
		deadline = time.time() + 2.0
		while not readings and time.time() < deadline:
			app.processEvents()
			widget.grabFramebuffer()
			app.processEvents()
			time.sleep(0.005)
		assert readings, 'no live adaptive reading arrived'
		pid, rect, levels = readings[0]
		assert pid == id(card) and rect == (40.0, 30.0, 80.0, 40.0)
		assert levels.luma > 0.9 and levels.bright == pytest.approx(1.0) and levels.detail < 0.05
		stats = widget.adaptiveStats
		assert stats['requests'] >= 1 and stats['completed'] >= 1 and stats['dropped'] == 0
		assert stats['lastLatencyMs'] >= 0.0
		assert widget.adaptiveInterval == pytest.approx(0.12)
		# the measurement texture is small and fixed, never the full viewport
		assert widget._adaptiveStatsTex.pixelSize() == QSize(64, 1)
	finally:
		widget.close()
		widget.deleteLater()
		app.processEvents()
