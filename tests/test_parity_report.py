"""Scoring and regression-gate checks for tools/parity_report.py (no Qt render needed)."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('parity_report', ROOT / 'tools' / 'parity_report.py')
parity_report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parity_report)


def test_score_definitions():
	a = np.zeros((10, 10, 3), np.uint8)
	perfect = parity_report.score(a, a.copy())
	assert perfect == {'mean': 0.0, 'p99': 0.0, 'over16': 0.0}

	b = a.copy()
	b[..., 0] = 20                     # one channel differs by 20 on every pixel
	values = parity_report.score(a, b)
	assert values['mean'] == pytest.approx(20.0 / 3.0, abs=1e-3)
	assert values['p99'] == 20.0
	assert values['over16'] == 1.0

	c = a.copy()
	c[0, 0, 0] = 17                    # one pixel over 16
	assert parity_report.score(a, c)['over16'] == pytest.approx(0.01)


def _report(values):
	return {'tiers': {'rhi': {'status': 'ok', 'scenes': {'photo': values}}}}


def _scores(values):
	return {'version': 1, 'tolerance': {'mean': 0.5, 'p99': 2.0, 'over16': 0.005},
	        'platforms': {sys.platform: {'rhi': {'photo': values}}}}


def test_check_regressions_passes_within_tolerance(tmp_path):
	path = tmp_path / 'scores.json'
	path.write_text(json.dumps(_scores({'mean': 1.0, 'p99': 5.0, 'over16': 0.01})))
	report = _report({'mean': 1.4, 'p99': 6.5, 'over16': 0.014})
	messages, had_baseline = parity_report.check_regressions(report, path)
	assert had_baseline
	assert not any(message.startswith('REGRESSION') for message in messages)


def test_check_regressions_flags_past_stored_scores(tmp_path):
	path = tmp_path / 'scores.json'
	path.write_text(json.dumps(_scores({'mean': 1.0, 'p99': 5.0, 'over16': 0.01})))
	report = _report({'mean': 2.0, 'p99': 8.0, 'over16': 0.02})
	messages, had_baseline = parity_report.check_regressions(report, path)
	assert had_baseline
	assert sum(message.startswith('REGRESSION') for message in messages) == 3


def test_check_regressions_without_platform_baseline(tmp_path):
	path = tmp_path / 'scores.json'
	path.write_text(json.dumps({'platforms': {'other': {}}}))
	messages, had_baseline = parity_report.check_regressions(_report({'mean': 9.0, 'p99': 90.0, 'over16': 0.9}), path)
	assert not had_baseline
	assert 'skipped' in messages[0]
