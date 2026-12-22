"""Opt-in full-lens spectral split and bevel gather (Vetrino optical borrows)."""
import re
import struct
from pathlib import Path

import numpy as np
import pytest

from borosilicate import model, rhi

BASE = {
	'style': 'liquid', 'look': 'thin', 'tint-amount': 0.0, 'saturate': 1.0, 'blur': 0.01, 'dispersion': 0.0,
	'zoom': 1.0, 'bend': 1.0, 'depth': 0.2, 'shine': 1.0, 'haze': 0.0,
}


def _scene():
	h, w = 80, 120
	ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
	return np.stack([xs / w, ys / h, .5 + .5 * np.sin(xs * .7 + ys * .5)], -1).astype(np.float32)


def _render(**overrides):
	style = dict(BASE)
	style.update(overrides)
	return model.render(_scene(), 10, 10, 100, 60, 16, model.decode(style), True)


def _vec4(buf, offset):
	return struct.unpack_from('<4f', buf, offset)


def test_decode_spectral_split_and_bevel_gather_validation():
	glass = model.decode({'style': 'liquid', 'spectral-split': 0.08, 'bevel-gather': 0.5})
	assert glass.spectralSplit == pytest.approx(0.08)
	assert glass.bevelGather == pytest.approx(0.5)
	assert glass.materialExtras()
	assert glass.key() != model.decode('liquid').key()
	assert model.Glass().spectralSplit == 0.0 and model.Glass().bevelGather == 0.0
	assert not model.decode({'style': 'liquid', 'spectral-split': 0.0, 'bevel-gather': 0.0}).materialExtras()
	for bad in ({'spectral-split': -0.01}, {'spectral-split': float('nan')}, {'spectral-split': float('inf')},
	            {'bevel-gather': -0.01}, {'bevel-gather': 1.01}, {'bevel-gather': float('nan')},
	            {'bevel-gather': float('inf')}):
		with pytest.raises(ValueError):
			model.decode({'style': 'liquid', **bad})


def test_default_renders_are_byte_identical_with_new_opt_ins_off():
	base = _render()
	same = _render(**{'spectral-split': 0.0, 'bevel-gather': 0.0})
	assert np.array_equal(base, same)
	# Frost has no bevel or spectral split; the fields are liquid-only and leave it unchanged.
	ground = _scene()
	frost_plain = model.render(ground, 10, 10, 100, 60, 12, model.decode({'style': 'frost'}), True)
	frost_off = model.render(ground, 10, 10, 100, 60, 12,
	                         model.decode({'style': 'frost', 'spectral-split': 0.0, 'bevel-gather': 0.0}), True)
	assert np.array_equal(frost_plain, frost_off)


def test_spectral_split_cpu_pixel_sweep_is_full_lens_and_frost_aware():
	base = _render()
	diffs = []
	for strength in (0.02, 0.05, 0.1):
		face = _render(**{'spectral-split': strength})
		assert face.shape == base.shape and np.isfinite(face).all()
		diff = np.abs(face[..., :3] - base[..., :3]).mean(axis=-1)
		diffs.append(float(diff.mean()))
		# Unlike the rim-only fringe, the split reaches the flat middle of the pane.
		assert float(diff[25:35, 45:55].mean()) > 1e-3
	assert diffs[0] < diffs[1] < diffs[2]
	# It layers by the pane's frost weight: the clear bevel fringe changes less than the frosted middle at strength.
	strong = _render(**{'spectral-split': 0.1})
	diff = np.abs(strong[..., :3] - base[..., :3]).mean(axis=-1)
	assert float(diff[20:40, 35:65].mean()) > float(diff[25:35, 0:2].mean())
	# The middle taps are scaled down where the pane is clear, so a strength around a thin bevel still acts on the middle.
	clear = _render(**{'spectral-split': 0.08, 'depth': 0.05, 'blur': 0.0})
	plain = _render(**{'depth': 0.05, 'blur': 0.0})
	cdiff = np.abs(clear[..., :3] - plain[..., :3]).mean(axis=-1)
	assert float(cdiff[25:35, 45:55].mean()) > 1e-3


def test_bevel_gather_cpu_pixel_sweep_is_narrow_band_and_composes_with_snell():
	base = _render()
	diffs = []
	for strength in (0.25, 0.5, 1.0):
		face = _render(**{'bevel-gather': strength})
		assert face.shape == base.shape and np.isfinite(face).all()
		diff = np.abs(face[..., :3] - base[..., :3]).mean(axis=-1)
		diffs.append(float(diff.mean()))
		# The gather term lives in the bevel band and leaves the flat middle untouched.
		assert float(diff[25:35, 45:55].max()) < 1e-4
		assert float(diff[8:52, :8].mean()) > 1e-3
	assert diffs[0] < diffs[1] < diffs[2]
	# Composes with the Snell bevel instead of replacing it: the gather scales with bend (off at bend 0),
	# and both together differ from the Snell bevel alone and from a bend of one with no gather.
	no_bend = _render(**{'bend': 0.0})
	gather_no_bend = _render(**{'bevel-gather': 1.0, 'bend': 0.0})
	assert np.allclose(gather_no_bend, no_bend)
	half_bend = _render(**{'bend': 0.5})
	half_gather = _render(**{'bevel-gather': 1.0, 'bend': 0.5})
	assert float(np.abs(half_gather[..., :3] - half_bend[..., :3]).mean()) > 1e-4
	combined = _render(**{'bevel-gather': 1.0, 'bend': 1.0})
	snell_only = _render(**{'bend': 1.0})
	assert not np.allclose(combined, snell_only) and not np.allclose(combined, no_bend)


def test_pack_spectral_split_and_bevel_gather_in_spare_rim_disp_components():
	# No UBO growth: both new strengths share the spare z/w components of uRimDisp.
	assert rhi.UNIFORM_BLOCK_SIZE == 5792
	assert rhi.UNIFORM_OFFSETS['uRimDisp'] == 320
	style = model.decode({'style': 'liquid', 'look': 'thin', 'rim-dispersion': 0.06, 'rim-dispersion-width': 0.08,
	                      'spectral-split': 0.07, 'bevel-gather': 0.6})
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)

	class Card:
		def __init__(self):
			self.style = style
			self.radius = 20.0
			self.squircle = True

		def geometry(self):
			from PySide6.QtCore import QRectF
			return QRectF(10, 20, 100, 80)

	rhi.pack_glass(buf, 0, Card(), 1.0, 480, 360, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uRimDisp']) == pytest.approx((0.06, 0.08, 0.07, 0.6))
	# Default style leaves the spare components zero.
	buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
	card = Card()
	card.style = model.decode('liquid')
	rhi.pack_glass(buf, 0, card, 1.0, 480, 360, 0.0, 0.0)
	assert _vec4(buf, rhi.UNIFORM_OFFSETS['uRimDisp']) == pytest.approx((0.0, 0.05, 0.0, 0.0))


def test_all_shader_ubo_blocks_identical_including_measure():
	names = ['glass.vert', 'ground.frag', 'glass.frag', 'group.frag', 'frost.frag', 'image.frag', 'capture.frag',
	         'measure.frag']
	blocks = []
	for name in names:
		text = (Path(model.__file__).resolve().parent / 'shaders' / name).read_text()
		match = re.search(r'layout\(std140, binding = 0\) uniform GlassUniforms \{(.*?)\} gu;', text, re.S)
		assert match, name
		lines = [re.sub(r'//.*', '', line).strip() for line in match.group(1).splitlines()]
		blocks.append([line for line in lines if line])
		assert 'vec4 uRimDisp;' in text
	assert all(block == blocks[0] for block in blocks[1:])
