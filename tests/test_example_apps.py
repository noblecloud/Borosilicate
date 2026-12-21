"""Smoke tests for the small interactive example apps: each renders a 2x screenshot offscreen."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('name', ['calculator', 'todo', 'music', 'moving_light'])
def test_example_app_renders(name, tmp_path):
	out = tmp_path / f'{name}.png'
	env = os.environ.copy()
	env['QT_QPA_PLATFORM'] = 'offscreen'
	env.pop('PYTHONPATH', None)
	result = subprocess.run([sys.executable, str(ROOT / 'examples' / f'{name}.py'), '--shot', str(out)],
							cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
	assert result.returncode == 0, result.stderr
	assert out.exists() and out.stat().st_size > 20000
