"""Packaging metadata stays in step: package version, the `fast` extra pin, and the Rust kernel crate."""
from __future__ import annotations

import re
from pathlib import Path

from borosilicate import __version__

ROOT = Path(__file__).resolve().parents[1]


def _version(path: Path) -> str:
	match = re.search(r'^version\s*=\s*"([^"]+)"', path.read_text(), re.M)
	assert match, path
	return match.group(1)


def test_package_version_fast_extra_and_kernel_crate_agree():
	package = _version(ROOT / 'pyproject.toml')
	kernel = _version(ROOT / 'rust/borosilicate_kernel/pyproject.toml')
	crate = _version(ROOT / 'rust/borosilicate_kernel/Cargo.toml')
	assert package == kernel == crate == __version__
	assert f'fast = ["borosilicate-kernel=={package}"]' in (ROOT / 'pyproject.toml').read_text()


def test_kernel_distribution_name_differs_from_its_import_name():
	manifest = (ROOT / 'rust/borosilicate_kernel/pyproject.toml').read_text()
	assert 'name = "borosilicate-kernel"' in manifest
	assert 'module-name = "borosilicate_kernel"' in manifest
