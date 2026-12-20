"""Save full-colour PNGs when a GPU parity test fails.

Set BOROSILICATE_TEST_ARTIFACTS to a directory; tests write the CPU, RHI and OpenGL pictures plus
their difference maps there. PNGs are written with Pillow as truecolour RGB (never paletted).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np


def _root():
	raw = os.environ.get('BOROSILICATE_TEST_ARTIFACTS')
	if not raw:
		return None
	root = Path(raw)
	root.mkdir(parents=True, exist_ok=True)
	return root


def _save_png(path: Path, image: np.ndarray) -> None:
	from PIL import Image
	array = np.asarray(image, dtype=np.float32)
	if array.ndim == 2:
		array = np.dstack([array, array, array])
	if array.shape[-1] == 4:
		array = array[..., :3]
	# Tests carry RGB in 0..255; accept 0..1 too.
	if array.size and float(np.nanmax(array)) <= 1.0:
		array = array * 255.0
	array = np.clip(array, 0.0, 255.0).round().astype(np.uint8)
	Image.fromarray(array, 'RGB').save(path, format='PNG')


def save_parity(name: str, cpu: np.ndarray, *, rhi: np.ndarray | None = None,
                opengl: np.ndarray | None = None) -> Path | None:
	"""Write `name_cpu.png`, the GPU tiers given, and absolute-difference pictures. No-op without the env var."""
	root = _root()
	if root is None:
		return None
	stem = re.sub(r'[^A-Za-z0-9_.-]+', '_', name).strip('_') or 'parity'
	_save_png(root / f'{stem}_cpu.png', cpu)
	if rhi is not None:
		_save_png(root / f'{stem}_rhi.png', rhi)
		_save_png(root / f'{stem}_diff_rhi_cpu.png', np.abs(np.asarray(rhi, dtype=np.float32) - np.asarray(cpu, dtype=np.float32)))
	if opengl is not None:
		_save_png(root / f'{stem}_opengl.png', opengl)
		_save_png(root / f'{stem}_diff_opengl_cpu.png', np.abs(np.asarray(opengl, dtype=np.float32) - np.asarray(cpu, dtype=np.float32)))
	if rhi is not None and opengl is not None:
		_save_png(root / f'{stem}_diff_rhi_opengl.png', np.abs(np.asarray(rhi, dtype=np.float32) - np.asarray(opengl, dtype=np.float32)))
	return root
