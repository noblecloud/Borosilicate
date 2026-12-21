"""Tests for `borosilicate-snapshot`: PNG, inspect JSON, crop and fallback reporting."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run_snapshot(tmp_path, args, env_extra=None, timeout=120):
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = str(ROOT / 'src') + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, '-m', 'borosilicate.snapshot', *map(str, args)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)


_PROBE = r'''
import json, runpy, sys
from pathlib import Path
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (QApplication, QAbstractButton, QAbstractItemView, QAbstractSlider,
                               QAbstractSpinBox, QComboBox, QDialogButtonBox, QGroupBox, QLineEdit,
                               QMenu, QProgressBar, QScrollBar, QTabBar, QToolBar)
import borosilicate
from borosilicate.widgets import GlassView
script = Path(sys.argv[1]); out = Path(sys.argv[2])
sys.path.insert(0, str(script.parent))
views = []
real_init = GlassView.__init__
def init(self, *a, **k):
    real_init(self, *a, **k); views.append(self)
GlassView.__init__ = init
result = {}
def fake_exec(*a, **k):
    app = QApplication.instance()
    for _ in range(8): app.processEvents()
    view = views[-1]
    rows = []
    types = (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox,
             QDialogButtonBox, QGroupBox, QLineEdit, QMenu, QProgressBar, QScrollBar, QTabBar, QToolBar)
    for w in app.allWidgets():
        if not w.isVisible(): continue
        cls = type(w); mod = cls.__module__ or ''; name = cls.__name__
        try: glass = w.property('glass')
        except Exception: glass = None
        is_glass_control = mod.startswith('borosilicate.controls') and (name.startswith('Glass') or glass not in (None, False, '', 'off', 'none', 'false'))
        if not (is_glass_control or isinstance(w, types)): continue
        try:
            pos = w.mapToGlobal(QPoint(0, 0)) - view.mapToGlobal(QPoint(0, 0))
            x, y = pos.x(), pos.y()
        except Exception:
            x = y = 0
        text = None
        try:
            if callable(getattr(w, 'text', None)): text = w.text() or None
        except Exception: pass
        if text is None:
            try:
                if callable(getattr(w, 'currentText', None)): text = w.currentText() or None
            except Exception: pass
        rows.append({'class': name, 'object_name': w.objectName(),
                     'accessible_name': w.accessibleName() if hasattr(w, 'accessibleName') else '',
                     'text': text, 'x': float(x), 'y': float(y),
                     'width': float(w.width()), 'height': float(w.height())})
    result['rows'] = rows
    return 0
QApplication.exec = staticmethod(fake_exec)
sys.argv = [str(script)]
try:
    runpy.run_path(str(script), run_name='__main__')
except SystemExit:
    pass
out.write_text(json.dumps(result))
'''


def _visible_controls(tmp_path):
    probe = tmp_path / 'probe.py'
    probe.write_text(_PROBE, encoding='utf-8')
    result_path = tmp_path / 'probe.json'
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = str(ROOT / 'src')
    proc = subprocess.run([sys.executable, str(probe), str(ROOT / 'examples' / 'glass_controls.py'), str(result_path)],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(result_path.read_text())['rows']


def _png_size(path):
    from PySide6.QtGui import QImage
    image = QImage(str(path))
    assert not image.isNull(), path
    return image.width(), image.height()


def test_snapshot_json_lists_every_visible_control_of_glass_controls(tmp_path):
    out = tmp_path / 'controls.png'
    proc = _run_snapshot(tmp_path, [ROOT / 'examples' / 'glass_controls.py', out, '--tier', 'cpu',
                                    '--inspect', '--crop', 'Manage Account…'])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'tier: cpu' in proc.stdout
    assert out.is_file()
    json_path = out.with_suffix('.json')
    assert json_path.is_file()
    data = json.loads(json_path.read_text())
    assert data['tier'] == 'cpu' and data['fallback_reason'] is None
    assert data['scale'] == 2.0
    assert data['image']['width'] == data['size']['width'] * 2
    assert data['panes'] == [] and isinstance(data['controls'], list)

    expected = _visible_controls(tmp_path)
    assert expected, 'the probe should see glass_controls.py controls'
    actual = data['controls']

    def key(row):
        return (row['class'], row.get('object_name', ''), row.get('accessible_name', ''),
                row.get('text'), round(float(row['rect']['x']), 1), round(float(row['rect']['y']), 1),
                round(float(row['rect']['width']), 1), round(float(row['rect']['height']), 1))

    def probe_key(row):
        return (row['class'], row['object_name'], row['accessible_name'], row['text'],
                round(row['x'], 1), round(row['y'], 1), round(row['width'], 1), round(row['height'], 1))

    actual_keys = {key(row) for row in actual}
    missing = [row for row in expected if probe_key(row) not in actual_keys]
    assert not missing, f'visible controls missing from JSON: {missing[:5]}'
    assert len(actual) >= len(expected)
    for control in actual:
        assert {'class', 'object_name', 'rect', 'material', 'state'} <= set(control)
        assert {'checked', 'pressed', 'focused', 'value'} <= set(control['state'])

    by_text = {c['text']: c for c in actual if c['text']}
    by_name = {c['accessible_name']: c for c in actual if c['accessible_name']}
    assert by_text['Manage Account…']['class'] == 'GlassPushButton'
    assert by_name['Volume']['class'] == 'GlassSlider' and by_name['Volume']['state']['value'] == 62
    assert by_text['Medium']['material'] == 'field'
    progress = next(c for c in actual if c['class'] == 'GlassProgressBar')
    assert progress['state']['value'] == 68
    switch = next(c for c in actual if c['class'] == 'GlassSwitch')
    assert switch['state']['checked'] is True

    crop_path = out.with_name('controls-crop-Manage-Account.png')
    assert crop_path.is_file(), proc.stdout
    rect = by_text['Manage Account…']['rect']
    width, height = _png_size(crop_path)
    assert width == round(rect['width'] * 2 * 4)
    assert height == round(rect['height'] * 2 * 4)


def test_snapshot_fallback_size_crop_and_control_state(tmp_path):
    script = tmp_path / 'mini_app.py'
    script.write_text(textwrap.dedent('''
        import sys
        from PySide6.QtCore import QRectF
        from PySide6.QtWidgets import QApplication
        import borosilicate as pyrex

        app = QApplication([])
        view = pyrex.GlassView(merge=True, merge_distance=40)
        view.resize(320, 240)
        view.addPane(QRectF(20, 20, 120, 80), {'style': 'liquid', 'look': 'thin'}, radius=18, name='card')
        view.addPane(QRectF(135, 25, 70, 70), {'style': 'liquid', 'look': 'thin'}, radius=35,
                     squircle=False, name='drop')
        button = pyrex.GlassPushButton('Save', view)
        button.setObjectName('saveButton')
        button.setGeometry(60, 130, 100, 36)
        view.show()
        sys.exit(app.exec())
    '''), encoding='utf-8')
    out = tmp_path / 'mini.png'
    proc = _run_snapshot(tmp_path, [script, out, '--tier', 'rhi', '--size', '400x300',
                                    '--inspect', '--crop', 'card', '--crop', 'saveButton'])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'tier: cpu' in proc.stdout and 'fallback:' in proc.stdout
    data = json.loads(out.with_suffix('.json').read_text())
    assert data['tier'] == 'cpu' and data['requested_tier'] == 'rhi'
    assert data['fallback_reason']
    assert data['size'] == {'width': 400.0, 'height': 300.0}
    assert data['image'] == {'width': 800, 'height': 600}
    assert len(data['panes']) == 2
    assert [p['name'] for p in data['panes']] == ['card', 'drop']
    assert data['merged_groups'] == []  # merging is a GPU-tier feature
    panes = data['panes']
    assert panes[0]['style'] == 'liquid' and panes[0]['radius'] == 18.0
    assert panes[1]['squircle'] is False
    control = next(c for c in data['controls'] if c['class'] == 'GlassPushButton')
    assert control['object_name'] == 'saveButton' and control['text'] == 'Save'
    assert control['material'] == 'regular'
    assert {'checked', 'pressed', 'focused', 'value'} <= set(control['state'])
    assert control['rect'] == {'x': 60.0, 'y': 130.0, 'width': 100.0, 'height': 36.0}

    card_crop = tmp_path / 'mini-crop-card.png'
    save_crop = tmp_path / 'mini-crop-saveButton.png'
    assert card_crop.is_file() and save_crop.is_file(), proc.stdout
    assert _png_size(card_crop) == (120 * 2 * 4, 80 * 2 * 4)
    assert _png_size(save_crop) == (100 * 2 * 4, 36 * 2 * 4)


def test_merge_grouping_mirrors_gpu_rules():
    from PySide6.QtCore import QRectF
    from borosilicate import model
    from borosilicate.snapshot import _merge_groups, _find_crop_target

    class Pane:
        def __init__(self, rect, style, radius=20, name=''):
            self.rect = QRectF(rect)
            self.style = model.decode(style)
            self.radius = radius
            self.squircle = True
            self.name = name
            self.visible = True

    liquid = {'style': 'liquid', 'look': 'thin'}
    frost = {'style': 'frost', 'tint': (0.2, 0.5, 0.8)}
    panes = [
        Pane(QRectF(10, 10, 100, 60), liquid, name='a'),
        Pane(QRectF(120, 15, 80, 50), liquid, name='b'),
        Pane(QRectF(220, 15, 80, 50), frost, name='f'),
        Pane(QRectF(320, 15, 80, 50), liquid, name='c'),
        Pane(QRectF(410, 20, 60, 60), liquid, name='d'),
    ]
    ids, groups = _merge_groups(panes, True, 40, 'rhi')
    assert ids == [0, 0, None, 1, 1]
    assert groups[0]['panes'] == [0, 1] and groups[1]['panes'] == [3, 4]
    ids_cpu, groups_cpu = _merge_groups(panes, True, 40, 'cpu')
    assert ids_cpu == [None] * 5 and groups_cpu == []

    targets = [
        {'kind': 'pane', 'aliases': ['card'], 'rect': QRectF(0, 0, 10, 10), 'data': {}},
        {'kind': 'control', 'aliases': ['Save', 'saveButton', 'GlassPushButton'], 'rect': None,
         'widget': None, 'data': {}},
    ]
    assert _find_crop_target('card', targets)['kind'] == 'pane'
    assert _find_crop_target('saveButton', targets)['kind'] == 'control'
    assert _find_crop_target('GlassPush', targets)['kind'] == 'control'
    with pytest.raises(ValueError):
        _find_crop_target('missing', targets)
