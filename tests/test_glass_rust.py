"""The Rust liquid-glass kernels (rust/borosilicate_kernel) against the numpy path. Skipped when the extension is not built.

glass.py is loaded by path, the way devtools/glass_checker.py does, so no app dependency (Qt, config) is imported.
"""
import importlib.util
import pathlib
import sys
from dataclasses import replace

import numpy as np
import pytest

try:
	borosilicate_kernel = pytest.importorskip('borosilicate_kernel')
except Exception as error:  # noqa: BLE001 - a broken native build skips, not fails
	pytest.skip(f'borosilicate_kernel is not importable: {error}', allow_module_level=True)


@pytest.fixture(scope='module')
def glass():
	from borosilicate import model
	return model


@pytest.fixture(scope='module')
def ground():
	rng = np.random.default_rng(7)
	g = np.zeros((700, 900, 3), np.float32)
	g[::20, :] = 1.0
	g[:, ::20] = .6
	g += rng.random(g.shape, dtype=np.float32) * .15
	g[:, :450, 2] += .3
	return np.clip(g, 0, 1)


def _numpy(glass, monkeypatch, *a, **k):
	monkeypatch.setattr(glass, '_liquidNative', lambda *args, **kw: None)
	monkeypatch.setattr(glass.native, 'boxBlur', lambda *args, **kw: None)
	return glass.render(*a, **k)


CARDS = [(40, 40, 300, 300, 40), (120, 80, 440, 250, 60), (500, 300, 200, 330, 100), (30, 20, 97, 61, 20)]


@pytest.mark.parametrize('look', ['liquid', 'thin'])
@pytest.mark.parametrize('squircle', [False, True])
@pytest.mark.parametrize('card', CARDS)
def test_face_matches_numpy(glass, ground, monkeypatch, look, squircle, card):
	g = glass.decode('liquid') if look == 'liquid' else glass.decode({'style': 'liquid', 'look': 'thin'})
	g = replace(g, tint=(.18, .55, .66), tintAmount=.3, haze=.6 if look == 'liquid' else g.haze)
	x, y, w, h, r = card
	called = []
	real = borosilicate_kernel.liquid_face
	monkeypatch.setattr(borosilicate_kernel, 'liquid_face', lambda *a: called.append(1) or real(*a))
	glass.native._rust.update(tried=True, mod=borosilicate_kernel)
	rust = glass.render(ground, x, y, w, h, r, g, squircle)
	assert called, 'the Rust face was not used'
	reference = _numpy(glass, monkeypatch, ground, x, y, w, h, r, g, squircle)
	assert rust.shape == reference.shape
	assert np.abs(rust - reference).max() <= 1 / 255 * 1.01


@pytest.mark.parametrize('shape', [(64, 80), (300, 257, 3), (41, 5, 3), (3, 200)])
@pytest.mark.parametrize('radius', [1, 4, 33])
def test_box_blur_matches_scipy(shape, radius):
	from scipy.ndimage import uniform_filter1d
	a = np.random.default_rng(1).random(shape, dtype=np.float32)
	ref = a
	for axis in (0, 1):
		for _ in range(3):
			ref = uniform_filter1d(ref, 2 * radius + 1, axis=axis, mode='nearest')
	out = borosilicate_kernel.box_blur(a, radius)
	assert out.dtype == np.float32 and out.shape == a.shape
	assert np.abs(out - ref).max() <= 1e-5


def test_backend_names(glass):
	glass.native._rust.update(tried=True, mod=borosilicate_kernel)
	assert glass.native.backend() == 'rust'
	glass.native._rust.update(tried=True, mod=None)
	assert glass.native.backend() in ('c', 'numpy')
	glass.native._rust.update(tried=True, mod=borosilicate_kernel)
