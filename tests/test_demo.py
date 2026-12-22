"""The demo app: construct, pump, navigate sections, exercise interactions and render offscreen shots."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from borosilicate import demo
from borosilicate.controls import (GlassCard, GlassDialog, GlassLineEdit, GlassListWidget, GlassMediaControls, GlassPopover,
                                   GlassPushButton, GlassSheet, GlassSparkline, GlassStatTile, GlassToast, GlassToolBar,
                                   GlassWeatherTile)
from borosilicate.widgets import GlassView, imageToArray

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
	win = demo.DemoWindow(use_gpu=False, section='controls')
	win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	win.show()
	for _ in range(6):
		app.processEvents()
	yield win
	win.close()
	win.deleteLater()
	for _ in range(4):
		app.processEvents()


def _run(args, timeout=150):
	env = os.environ.copy()
	env['PYTHONPATH'] = str(ROOT / 'src')
	env['QT_QPA_PLATFORM'] = 'offscreen'
	return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)


def _assert_not_blank(image):
	assert image.width() > 0 and image.height() > 0 and not image.isNull()
	arr = imageToArray(image.scaled(320, 200, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
	assert float(arr.std()) > 0.05
	assert float(arr.mean()) > 0.05


def test_section_aliases():
	assert demo.normalize_section('Controls') == 'controls'
	assert demo.normalize_section('glass lab') == 'lab'
	assert demo.normalize_section('glass-lab') == 'lab'
	assert demo.normalize_section('overview') == 'controls'
	with pytest.raises(ValueError):
		demo.normalize_section('nope')


def test_window_navigates_all_sections(window, app):
	assert window.section == 'controls'
	for key in demo.SECTION_KEYS:
		window.set_section(key)
		for _ in range(4):
			app.processEvents()
		assert window.section == key
		assert window._stack.currentWidget() is window._pages[key]
		status = window._status_label.text()
		assert status.startswith('Engine:')
		assert ('Appearance: Dark' if window.dark else 'Appearance: Light') in status
		assert demo.HINTS[key] in status
	window.set_section('lab')
	app.processEvents()
	assert window._sidebar.currentIndex() == demo.SECTION_KEYS.index('lab')
	window._sidebar._rowClicked(0)
	app.processEvents()
	assert window.section == 'controls'


def test_pages_have_expected_widgets(window):
	controls = window._pages['controls']
	buttons = controls.findChildren(GlassPushButton)
	assert len(buttons) >= 10
	assert any(b.text() == 'Extra' and b.controlSize() == 'xl' for b in buttons)
	containers = window._pages['containers']
	assert containers.findChildren(GlassCard)
	assert containers.findChildren(GlassListWidget)
	assert containers.findChildren(GlassToolBar)
	displays = window._pages['displays']
	assert displays.findChildren(GlassWeatherTile)
	assert len(displays.findChildren(GlassStatTile)) >= 2
	assert displays.findChildren(GlassSparkline)
	assert displays.findChildren(GlassMediaControls)
	lab = window._pages['lab']
	assert isinstance(lab.surface, GlassView)
	assert len(lab.panes) >= 6
	assert lab.look_seg.segments() == ['Thin', 'Liquid', 'Frost', 'Metaball']


def test_controls_respond(window, app):
	window.set_section('controls')
	app.processEvents()
	controls = window._pages['controls']
	button = next(b for b in controls.findChildren(GlassPushButton) if b.text() == 'Medium')
	button.click()
	app.processEvents()
	assert isinstance(window._toast, GlassToast)
	assert 'Medium' in window._toast.titleLabel.text()
	field = controls.findChildren(GlassLineEdit)[0]
	field.setText('hello')
	assert field.text() == 'hello'


def test_displays_media_and_shuffle(window, app):
	window.set_section('displays')
	app.processEvents()
	page = window._pages['displays']
	media = page.findChildren(GlassMediaControls)[0]
	media.nextButton.click()
	app.processEvents()
	assert window._track_label.text() == 'Neon Tide'
	before = window._sparkline.values()
	window._shuffle_data()
	app.processEvents()
	assert window._sparkline.values() != before
	assert isinstance(window._toast, GlassToast)


def test_containers_open_overlays(window, app):
	window.set_section('containers')
	app.processEvents()
	surface = window._pages['containers'].surface
	anchor = window._pages['containers'].findChildren(GlassPushButton)[0]
	window._show_popover(surface, anchor)
	app.processEvents()
	assert isinstance(window._popover, GlassPopover)
	assert window._popover.isVisible()
	window._close_popover()
	window._show_dialog(surface)
	app.processEvents()
	assert isinstance(window._dialog, GlassDialog)
	assert window._dialog.isVisible()
	window._dialog.reject()
	for _ in range(20):
		window._dialog.advanceDialog(100)
	app.processEvents()
	assert not window._dialog.isVisible()
	window._show_sheet(surface)
	app.processEvents()
	assert isinstance(window._sheet, GlassSheet)
	assert window._sheet.isOpen()
	window._sheet.close()
	for _ in range(20):
		window._sheet.advanceSheet(100)
	app.processEvents()
	assert not window._sheet.isOpen()
	window._close_sheet()


def test_lab_panes_respond(window, app):
	window.set_section('lab')
	app.processEvents()
	lab = window._pages['lab']
	first = lab.panes[0]
	lab.look_seg.setCurrentIndex(2)
	app.processEvents()
	assert lab.state['panes'][0]['look'] == 'frost'
	assert first.style.style == 'frost'
	assert not lab.sliders['depth'][0].isEnabled()
	lab.sliders['blur'][0].setValue(30)
	app.processEvents()
	assert lab.state['panes'][0]['blur'] == pytest.approx(0.03)
	assert first.style.blur == pytest.approx(0.03)
	lab.select_pane(4)
	assert lab.state['selected'] == 4
	count = len(lab.panes)
	lab._add_pane()
	assert len(lab.panes) == count + 1
	lab._remove_pane()
	assert len(lab.panes) == count
	lab._reset_panes()
	assert [entry['look'] for entry in lab.state['panes']].count('metaball') == 3
	pane = lab.panes[0]
	old_x = pane.rect.x()
	pane.rect.moveTo(old_x + 25, pane.rect.y() + 15)
	lab.canvas.paneMoved.emit(pane)
	assert lab.state['panes'][0]['rect'][0] == pytest.approx(old_x + 25)


def test_dark_toggle_keeps_section_and_lab_state(window, app):
	window.set_section('lab')
	app.processEvents()
	before = [list(entry['rect']) for entry in window._pages['lab'].state['panes']]
	window.set_dark(True)
	for _ in range(4):
		app.processEvents()
	assert window.dark is True
	assert window.section == 'lab'
	assert window._pages['lab'].dark is True
	assert [list(entry['rect']) for entry in window._pages['lab'].state['panes']] == before
	assert 'Appearance: Dark' in window._status_label.text()
	window.set_dark(False)
	app.processEvents()
	assert window.dark is False
	assert 'Appearance: Light' in window._status_label.text()


def test_window_grab_is_not_blank(window):
	image = window.grabImage(2.0)
	assert image.width() == window.width() * 2
	assert image.height() == window.height() * 2
	_assert_not_blank(image)


def test_shot_cli_lab_dark(tmp_path, app):
	out = tmp_path / 'lab.png'
	done = _run(['-m', 'borosilicate.demo', '--dark', '--cpu', '--section', 'lab', '--shot', str(out)])
	assert done.returncode == 0, done.stderr
	assert out.exists() and out.stat().st_size > 100_000
	image = QImage(str(out))
	assert (image.width(), image.height()) == (2560, 1600)
	_assert_not_blank(image)


def test_example_launcher_shot(tmp_path, app):
	out = tmp_path / 'displays.png'
	done = _run([str(ROOT / 'examples' / 'demo.py'), '--cpu', '--section', 'displays', '--shot', str(out)])
	assert done.returncode == 0, done.stderr
	assert out.exists() and out.stat().st_size > 100_000
	_assert_not_blank(QImage(str(out)))


def test_help_and_bad_section(tmp_path):
	done = _run(['-m', 'borosilicate.demo', '--help'])
	assert done.returncode == 0 and '--section' in done.stdout
	done = _run(['-m', 'borosilicate.demo', '--section', 'nope', '--shot', str(tmp_path / 'x.png')])
	assert done.returncode != 0
	assert not (tmp_path / 'x.png').exists()
