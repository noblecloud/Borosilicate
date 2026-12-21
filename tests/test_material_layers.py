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
