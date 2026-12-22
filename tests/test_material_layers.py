"""Opt-in material parity layers (face transfer/fill/cap, blur fill, directional highlight)."""
import numpy as np
import pytest

from borosilicate import materials, model

LUMA = np.array((0.2126, 0.7152, 0.0722), np.float32)


def _scene():
	h, w = 80, 120
	ground = np.full((h, w, 3), 0.5, np.float32)
	ground[:, :60, 0] = np.where(np.arange(60)[None, :] % 2 == 0, 0.85, 0.15)
	ground[10:30, 70:110] = (0.2, 0.7, 0.3)
	return ground


BASE = {
	'style': 'liquid', 'look': 'thin', 'tint-amount': 0.0, 'saturate': 1.0, 'blur': 0.01, 'dispersion': 0.0,
	'zoom': 1.0, 'bend': 0.0, 'depth': 0.1, 'shine': 1.0, 'haze': 0.0,
}


def _render(**overrides):
	style = dict(BASE)
	style.update(overrides)
	return model.render(_scene(), 10, 10, 100, 60, 16, model.decode(style), True)


def _flat(face):
	return face[20:40, 35:65, :3].mean(axis=(0, 1))


def test_decode_material_layers_and_validation():
	glass = model.decode({
		'style': 'liquid', 'face-white': 1.12, 'face-black': 0.08, 'face-saturation': 1.3,
		'face-fill': '#102030', 'face-fill-alpha': 0.25, 'face-max-luminance': 0.6,
		'blur-fill': 0.02, 'blur-fill-lighten': 0.8, 'blur-fill-darken': 0.1, 'blur-fill-normal': 0.3,
		'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
		'highlight-offset': -0.5, 'highlight-bias': -0.1875,
	})
	assert glass.faceWhite == pytest.approx(1.12) and glass.faceBlack == pytest.approx(0.08)
	assert glass.faceSaturation == pytest.approx(1.3) and glass.faceFill == pytest.approx((16 / 255, 32 / 255, 48 / 255))
	assert glass.faceFillAlpha == pytest.approx(0.25) and glass.faceMaxLuminance == pytest.approx(0.6)
	assert glass.blurFill == pytest.approx(0.02) and glass.blurFillDarken == pytest.approx(0.1)
	assert glass.highlightAmount == pytest.approx(0.5) and glass.highlightOffset == pytest.approx(-0.5)
	assert glass.highlightBias == pytest.approx(-0.1875)
	assert glass.materialExtras() and not model.decode('liquid').materialExtras()
	assert model.decode('liquid').key() != glass.key()
	for bad in ({'face-white': -1}, {'face-saturation': -0.1}, {'face-max-luminance': -0.2},
	            {'blur-fill': -0.01}, {'highlight-amount': -0.5}, {'highlight-spread': float('nan')},
	            {'highlight-height': -1}, {'highlight-offset': float('inf')}, {'highlight-bias': 'x'}):
		with pytest.raises(ValueError):
			model.decode({'style': 'liquid', **bad})


def test_material_tokens_face_cap_and_glass_helper():
	regular = model.materialTokens('regular', 40.0)
	assert regular['faceMaxLuminance'] == pytest.approx(0.94)
	assert model.materialTokens('clear', 40.0)['faceMaxLuminance'] == 0.0
	assert model.materialTokens('dark', 100.0)['faceMaxLuminance'] == pytest.approx(0.375)
	assert model.materialTokens('regular', 220.0, dark=True)['faceMaxLuminance'] == pytest.approx(0.35)
	assert model.materialTokens('regular', 40.0)['faceColorMatrixWhite'] == pytest.approx(0.96)
	g = materials.glass('regular', 40.0)
	assert isinstance(g, model.Glass)
	assert g.faceWhite == pytest.approx(regular['faceColorMatrixWhite'])
	assert g.faceBlack == pytest.approx(regular['faceColorMatrixBlack'])
	assert g.faceSaturation == pytest.approx(regular['faceSaturation'])
	assert g.faceFill == pytest.approx(regular['faceFill'])
	assert g.faceFillAlpha == pytest.approx(regular['faceFillAlpha'])
	assert g.faceMaxLuminance == pytest.approx(regular['faceMaxLuminance'])
	assert g.blurFill == pytest.approx(regular['blurFillBlurRadius'] * g.blur / regular['blur'])
	assert g.blurFillLighten == pytest.approx(regular['lightenOpacity'])
	assert g.blurFillNormal == pytest.approx(regular['normalOpacity'])
	assert g.highlightAmount == pytest.approx(regular['keyFillHighlightAmount'])
	assert g.highlightSpread == pytest.approx(regular['keyFillHighlightSpread'])
	assert g.highlightHeight == pytest.approx(regular['keyFillHighlightHeight'])
	assert g.highlightOffset == pytest.approx(regular['keyFillHighlightOffset'])
	assert g.highlightBias == pytest.approx(regular['keyFillHighlightColorBias'])
	# The helper is opt-in; the plain material presets still have no material extras.
	for name in model.MATERIAL_NAMES:
		assert not model.decode(name).materialExtras()
	with pytest.raises(ValueError):
		materials.glass('bogus')


def test_face_transfer_fill_and_luminance_cap_cpu():
	base = _render()
	flat0 = _flat(base)
	# white 1.6, black 0.1 maps luma y -> 1.5 y + 0.1 on a neutral grey
	transferred = _render(**{'face-white': 1.6, 'face-black': 0.1})
	assert _flat(transferred)[0] == pytest.approx(min(1.0, 1.5 * flat0[0] + 0.1), abs=0.015)
	# Saturation boosts chroma around the luma on the coloured patch.
	coloured = _render()
	boosted = _render(**{'face-saturation': 1.8})
	region = (slice(15, 25), slice(75, 105))
	grey0 = float(coloured[region][..., 1].mean() - coloured[region][..., 2].mean())
	grey1 = float(boosted[region][..., 1].mean() - boosted[region][..., 2].mean())
	assert grey1 > grey0 + 0.01
	# A full face fill replaces the face colour; partial fill mixes.
	filled = _render(**{'face-fill': '#ff0000', 'face-fill-alpha': 1.0})
	assert _flat(filled)[0] > 0.9 and _flat(filled)[1] < 0.15 and _flat(filled)[2] < 0.15
	half = _render(**{'face-fill': '#ff0000', 'face-fill-alpha': 0.5})
	assert 0.6 < _flat(half)[0] < _flat(filled)[0] and _flat(half)[1] > _flat(filled)[1]
	# Luminance cap holds the face's Rec.709 luma while keeping a neutral hue's channels equal.
	capped = _render(**{'face-max-luminance': 0.2})
	assert float((_flat(capped) @ LUMA)) <= 0.2 + 0.01  # the side-light term adds a small amount after the clamp
	# Frost honours the same face layer.
	ground = _scene()
	frost = model.render(ground, 10, 10, 100, 60, 12,
	                     model.decode({'style': 'frost', 'face-max-luminance': 0.3}), True)
	assert float((frost[20:40, 30:70, :3] @ LUMA).max()) <= 0.3 + 1e-3


def test_blur_fill_blends_coarse_backdrop_cpu():
	base = _render()
	region = (slice(20, 60), slice(15, 55))  # the checker half
	std0 = float(base[region][..., 0].std())
	filled = _render(**{'blur-fill': 0.15, 'blur-fill-normal': 1.0})
	assert float(filled[region][..., 0].std()) < std0 * 0.6
	# Lighten pulls the face up, darken pulls it down; both reshape toward the blurred fill.
	lighten = _render(**{'blur-fill': 0.15, 'blur-fill-lighten': 0.9})
	darken = _render(**{'blur-fill': 0.15, 'blur-fill-darken': 0.9})
	m0, ml, md = float(base[region][..., 0].mean()), float(lighten[region][..., 0].mean()), float(darken[region][..., 0].mean())
	assert ml > m0 > md
	# Calling it with no opacities is a no-op (output byte-identical to default).
	assert np.array_equal(_render(**{'blur-fill': 0.15}), base)


def test_directional_highlight_cpu():
	base = _render()
	lit = _render(**{'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
	                 'highlight-offset': -0.5})
	diff = np.abs(lit[..., :3] - base[..., :3])
	assert float(diff.max()) > 0.05 and float(diff.mean()) > 0.001
	# Bias curves the highlight colour; a negative bias darkens it.
	biased = _render(**{'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
	                    'highlight-offset': -0.5, 'highlight-bias': -0.25})
	assert float(biased[..., :3].mean()) < float(lit[..., :3].mean())
	# Off settings leave the default rim untouched.
	assert np.array_equal(_render(**{'highlight-amount': 0.0, 'highlight-bias': -0.25}), base)


def test_material_extras_skip_native_fast_kernel(monkeypatch):
	called = []

	def boom(*args, **kwargs):
		called.append(True)
		raise AssertionError('native fast kernel must not be used for opt-in material layers')

	monkeypatch.setattr(model, '_liquidNative', boom)
	face = _render(**{'face-white': 1.4, 'blur-fill': 0.1, 'blur-fill-lighten': 0.5,
	                  'highlight-amount': 0.4})
	assert face.shape == (60, 100, 4) and called == []
	# Default glass still takes the fast path when a kernel is available (the guard is extras-only).
	monkeypatch.setattr(model, '_liquidNative', lambda *a, **k: np.full((60, 100, 3), 0.25, np.float32))
	default = _render()
	assert np.allclose(default[..., :3], 0.25) and called == []

# --- remaining material layers: shadow, depth blur, rim dispersion, highlight angle -----------------------------


def test_decode_remaining_material_layers_and_validation():
	glass = model.decode({
		'style': 'liquid', 'shadow-offset': (0.0, 0.05), 'shadow-size': 0.2, 'shadow-height': 0.1, 'shadow-alpha': 0.5,
		'ring-shadow-width': 0.1, 'ring-shadow-blur': 0.05, 'ring-shadow-offset': (0.0, 0.02),
		'ring-shadow-alpha': 0.4, 'ring-shadow-mask': False,
		'depth-blur': 0.2, 'depth-blur-knots': (0.0, 0.1, 0.2, 0.4), 'depth-blur-widths': (0.2, 0.5, 0.8, 1.0),
		'rim-dispersion': 0.1, 'rim-dispersion-width': 0.06, 'highlight-angle': 1.0,
	})
	assert glass.shadowOffset == pytest.approx((0.0, 0.05)) and glass.shadowSize == pytest.approx(0.2)
	assert glass.shadowHeight == pytest.approx(0.1) and glass.shadowAlpha == pytest.approx(0.5)
	assert glass.ringShadowWidth == pytest.approx(0.1) and glass.ringShadowBlur == pytest.approx(0.05)
	assert glass.ringShadowOffset == pytest.approx((0.0, 0.02)) and glass.ringShadowAlpha == pytest.approx(0.4)
	assert glass.ringShadowMask is False
	assert glass.depthBlur == pytest.approx(0.2) and glass.depthBlurKnots == pytest.approx((0.0, 0.1, 0.2, 0.4))
	assert glass.depthBlurWidths == pytest.approx((0.2, 0.5, 0.8, 1.0))
	assert glass.rimDispersion == pytest.approx(0.1) and glass.rimDispersionWidth == pytest.approx(0.06)
	assert glass.highlightAngle == pytest.approx(1.0) and glass.materialExtras()
	assert model.decode({'style': 'liquid', 'highlight-angle': None}).highlightAngle is None
	assert not model.decode({'style': 'liquid', 'highlight-angle': None}).materialExtras()
	assert model.decode({'style': 'liquid', 'ring-shadow-mask': 0}).ringShadowMask is False
	assert model.decode({'style': 'liquid', 'ring-shadow-mask': 1}).ringShadowMask is True
	for bad in ({'shadow-offset': (0.0,)}, {'shadow-size': -0.1}, {'shadow-alpha': 1.5},
	            {'shadow-height': float('nan')}, {'ring-shadow-width': -1.0}, {'ring-shadow-blur': float('inf')},
	            {'ring-shadow-alpha': -0.1}, {'ring-shadow-mask': 'yes'}, {'depth-blur': -0.1},
	            {'depth-blur-knots': (0.0, 0.2, 0.1, 0.4)}, {'depth-blur-knots': (0.0, 0.1, 0.2)},
	            {'depth-blur-widths': (0.0, 0.5, 0.8, 1.5)}, {'rim-dispersion': -0.2},
	            {'rim-dispersion-width': -0.1}, {'highlight-angle': float('nan')}):
		with pytest.raises(ValueError):
			model.decode({'style': 'liquid', **bad})
	assert model.decode({'style': 'liquid', **{'shadow-size': 0.2}}).key() != model.decode('liquid').key()


def test_material_tokens_ring_shadow_and_glass_helper():
	regular = model.materialTokens('regular', 40.0)
	clear = model.materialTokens('clear', 40.0)
	assert regular['ringShadowWidth'] == pytest.approx(4.0)
	assert regular['ringShadowBlurRadius'] == pytest.approx(5.0)
	assert regular['ringShadowOffset'] == pytest.approx(8.0)
	assert regular['ringShadowOpacity'] == 0.0 and regular['ringShadowMask'] == 1.0
	assert clear['ringShadowMask'] == 0.0
	g = materials.glass('clear', 40.0)
	scale = g.blur / clear['blur']
	assert g.shadowOffset == pytest.approx((clear['shadowOffset'][0] * scale, clear['shadowOffset'][1] * scale))
	assert g.shadowSize == pytest.approx(clear['shadowSize'] * scale)
	assert g.shadowHeight == pytest.approx(clear['shadowHeight'] * scale)
	assert g.shadowAlpha == pytest.approx(clear['shadowAlpha'])
	assert g.ringShadowWidth == pytest.approx(clear['ringShadowWidth'] * scale)
	assert g.ringShadowBlur == pytest.approx(clear['ringShadowBlurRadius'] * scale)
	assert g.ringShadowOffset == pytest.approx((clear['ringShadowOffset'] * scale, 0.0))
	assert g.ringShadowAlpha == pytest.approx(clear['ringShadowOpacity'])
	assert g.ringShadowMask == bool(clear['ringShadowMask'])
	assert g.highlightAngle == pytest.approx(clear['keyFillHighlightAngle'])


def test_default_renders_are_byte_identical_with_identity_layers():
	base = _render()
	identity = _render(**{
		'shadow-offset': (0.0, 0.0), 'shadow-size': 0.0, 'shadow-height': 0.0, 'shadow-alpha': 0.0,
		'ring-shadow-width': 0.0, 'ring-shadow-blur': 0.0, 'ring-shadow-offset': (0.0, 0.0),
		'ring-shadow-alpha': 0.0, 'ring-shadow-mask': True, 'depth-blur': 0.0, 'rim-dispersion': 0.0,
		'highlight-angle': None,
	})
	assert np.array_equal(base, identity)
	assert base.shape == (60, 100, 4)
	assert model.shadowPad(model.decode(BASE), 60) == 0
	# The default frost path is unchanged too.
	ground = _scene()
	plain = model.render(ground, 10, 10, 100, 60, 12, model.decode({'style': 'frost'}), True)
	assert plain.shape == (60, 100, 4)


def test_shadow_layers_cpu_expand_canvas_and_fall_off():
	base = _render()
	style = dict(BASE, **{'shadow-offset': (0.0, 0.05), 'shadow-size': 0.2, 'shadow-height': 0.1, 'shadow-alpha': 0.5})
	glass = model.decode(style)
	pad = model.shadowPad(glass, 60)
	assert pad > 0
	face = model.render(_scene(), 10, 10, 100, 60, 16, glass, True)
	assert face.shape == (60 + 2 * pad, 100 + 2 * pad, 4)
	# Outside the pane the shadow is black with positive alpha near the lower edge and fades to zero.
	outside = face[..., 3].copy()
	assert float(outside[:pad, :].max()) >= 0.0
	bottom = face[pad + 60:pad + 60 + min(pad, 20), pad + 20:pad + 80]
	assert float(bottom[..., 3].max()) > 0.02
	assert np.all(bottom[..., :3] <= 1e-6)
	assert float(face[0, 0, 3]) == 0.0
	# Inside the opaque pane the face is unchanged; only the transparent corners show the shadow.
	inner = face[pad:pad + 60, pad:pad + 100]
	opaque = base[..., 3] >= 1.0
	assert opaque.sum() > 1000
	assert np.allclose(inner[..., 3][opaque], 1.0)
	assert np.allclose(inner[..., :3][opaque], base[..., :3][opaque])
	# Ring shadow stays inside the pane and darkens the rim more than the middle.
	ring = _render(**{'ring-shadow-width': 0.1, 'ring-shadow-blur': 0.05, 'ring-shadow-alpha': 0.5})
	assert ring.shape == base.shape
	diff = np.abs(ring[..., :3] - base[..., :3]).mean(axis=-1)
	rim = diff[8:52, 0:10]
	centre = diff[25:35, 40:60]
	assert rim.mean() > centre.mean() * 4.0 and centre.max() < 0.02
	# An unmasked ring extends outside and expands the canvas.
	outer = model.decode({'style': 'liquid', 'look': 'thin', 'ring-shadow-width': 0.1, 'ring-shadow-blur': 0.05,
	                      'ring-shadow-alpha': 0.4, 'ring-shadow-mask': False})
	assert model.shadowPad(outer, 60) > 0
	assert model.render(_scene(), 10, 10, 100, 60, 16, outer, True).shape[0] > 60


def test_depth_blur_four_knot_profile_and_cpu_render():
	base = _render()
	glass = model.decode({**BASE, 'depth-blur': 0.2})
	assert glass.materialExtras()
	blurred = _render(**{'depth-blur': 0.2})
	assert blurred.shape == base.shape
	assert float(np.abs(blurred - base).mean()) > 1e-3
	# The profile is piecewise linear between the four knots.
	profile = model._depthBlurWidth(glass, np.array((0.0, 0.04, 0.15, 0.335, 0.6), np.float32))
	assert profile[0] == pytest.approx(0.25, abs=1e-5)
	assert profile[1] == pytest.approx(0.425, abs=1e-4)
	assert profile[2] == pytest.approx(0.75, abs=1e-4)
	assert profile[3] == pytest.approx(0.95, abs=1e-4)
	assert profile[4] == pytest.approx(1.0, abs=1e-5)
	# A custom knot set changes where the blur sits.
	custom = _render(**{'depth-blur': 0.2, 'depth-blur-knots': (0.0, 0.05, 0.1, 0.2),
	                    'depth-blur-widths': (1.0, 1.0, 1.0, 1.0)})
	assert not np.allclose(custom, blurred)
	# Frost supports the same depth blur layer.
	ground = _scene()
	frost = model.render(ground, 10, 10, 100, 60, 12, model.decode({'style': 'frost', 'blur': 0.01}), True)
	frost_blur = model.render(ground, 10, 10, 100, 60, 12,
	                          model.decode({'style': 'frost', 'blur': 0.01, 'depth-blur': 0.2}), True)
	assert float(np.abs(frost_blur - frost).mean()) > 1e-3


def test_rim_dispersion_is_edge_band_only():
	base = _render()
	plain = _render(**{'dispersion': 0.8})
	fringed = _render(**{'dispersion': 0.8, 'rim-dispersion': 0.1, 'rim-dispersion-width': 0.08})
	diff = np.abs(fringed[..., :3] - plain[..., :3]).mean(axis=-1)
	rim = diff[10:50, 0:10]
	centre = diff[25:35, 40:60]
	assert rim.mean() > 1e-3 and rim.mean() > centre.mean() * 4.0
	# It layers on top of bulk dispersion rather than replacing it.
	no_bulk = _render(**{'rim-dispersion': 0.1})
	assert not np.allclose(no_bulk, fringed)
	# Default 0 is a no-op.
	assert np.array_equal(_render(**{'rim-dispersion': 0.0}), base)


def test_separate_highlight_angle_cpu():
	base = _render()
	lit = _render(**{'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
	                 'highlight-offset': -0.5})
	# An explicit angle equal to the light direction reproduces the default highlight.
	import math
	lx, ly = model.Glass().light
	angle = math.atan2(ly, lx)
	same = _render(**{'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
	                  'highlight-offset': -0.5, 'highlight-angle': angle})
	assert np.allclose(same, lit, atol=1e-5)
	# A different angle moves the highlight to another side of the pane.
	opposite = _render(**{'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
	                      'highlight-offset': -0.5, 'highlight-angle': angle + math.pi})
	assert float(np.abs(opposite - lit).mean()) > 1e-3
	assert not np.array_equal(opposite, lit)
	assert np.array_equal(_render(**{'highlight-amount': 0.0, 'highlight-angle': 0.0}), base)


def test_shader_ubo_blocks_identical_and_new_uniforms_present():
	import re
	from pathlib import Path
	names = ['glass.vert', 'ground.frag', 'glass.frag', 'group.frag', 'frost.frag', 'image.frag', 'capture.frag']
	blocks = []
	for name in names:
		text = Path(model.__file__).resolve().parent / 'shaders' / name
		source = text.read_text()
		match = re.search(r'layout\(std140, binding = 0\) uniform GlassUniforms \{(.*?)\} gu;', source, re.S)
		assert match, name
		lines = [re.sub(r'//.*', '', line).strip() for line in match.group(1).splitlines()]
		blocks.append([line for line in lines if line])
		for field in ('uShadow', 'uRing', 'uRingAlpha', 'uDepthA', 'uDepthB', 'uDepthC', 'uRimDisp', 'uHighlightAngle'):
			assert field in source, (name, field)
	assert all(block == blocks[0] for block in blocks[1:])
