"""The demo app: construct, pump, navigate sections, exercise interactions and render offscreen shots."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPalette
from PySide6.QtWidgets import QApplication, QLabel

from borosilicate import demo
from borosilicate.controls import (GlassCard, GlassDialog, GlassDisclosureButton, GlassLineEdit, GlassListWidget, GlassMediaControls,
                                   GlassPopover, GlassPushButton, GlassSheet, GlassSlider, GlassSparkline, GlassStatTile, GlassStepper, GlassToast,
                                   GlassToolBar, GlassWeatherTile)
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


def _luminance(color):
	def channel(value):
		value = value / 255.0
		return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
	return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())


def _contrast(foreground, background):
	high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
	return (high + 0.05) / (low + 0.05)


def _composite(foreground, background):
	alpha = foreground.alphaF()
	return QColor(round(foreground.red() * alpha + background.red() * (1 - alpha)), round(foreground.green() * alpha + background.green() * (1 - alpha)),
	              round(foreground.blue() * alpha + background.blue() * (1 - alpha)))


def _median_background(image, points):
	colors = [image.pixelColor(x, y) for x, y in points]
	return QColor(sorted(c.red() for c in colors)[len(colors) // 2], sorted(c.green() for c in colors)[len(colors) // 2],
	              sorted(c.blue() for c in colors)[len(colors) // 2])


def _sample_points(widget, root, fractions):
	return [widget.mapTo(root, QPoint(int(widget.width() * fx), int(widget.height() * fy))).toTuple() for fx, fy in fractions]


def _text_contrast(image, root, widget, role, fractions):
	ink = widget.palette().color(role)
	background = _median_background(image, _sample_points(widget, root, fractions))
	return _contrast(_composite(ink, background), background)


def _show_offscreen(app, dark, section):
	win = demo.DemoWindow(dark=dark, use_gpu=False, section=section)
	win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
	win.show()
	for _ in range(8):
		app.processEvents()
	return win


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


def test_dark_lab_inspector_text_contrast(app):
	win = _show_offscreen(app, True, 'lab')
	try:
		image = win.grab().toImage()
		panel = win._pages['lab'].panel
		title = next(label for label in panel.findChildren(QLabel) if label.text() == 'Glass lab')
		assert title.palette().color(QPalette.ColorRole.WindowText).lightness() > 180
		assert _text_contrast(image, win, title, QPalette.ColorRole.WindowText, [(0.95, 0.2), (0.95, 0.8), (0.9, 0.5)]) >= 4.5
		for button in panel.findChildren(GlassPushButton):
			if button.text() not in ('Add pane', 'Remove', 'Reset'):
				continue
			assert button.palette().color(QPalette.ColorRole.ButtonText).lightness() > 180
			ratio = _text_contrast(image, win, button, QPalette.ColorRole.ButtonText, [(0.88, 0.22), (0.88, 0.78), (0.12, 0.22), (0.12, 0.78)])
			assert ratio >= 4.5, f'{button.text()} contrast {ratio:.2f}'
	finally:
		win.close()


@pytest.mark.parametrize('dark', [False, True])
def test_sidebar_selected_item_contrast(app, dark):
	win = _show_offscreen(app, dark, 'controls')
	try:
		image = win.grab().toImage()
		row, title, detail = next(entry for entry in win._sidebar_rows if entry[0].isSelected())
		for label in (title, detail):
			ratio = _text_contrast(image, win, label, QPalette.ColorRole.WindowText, [(0.90, 0.25), (0.90, 0.75), (0.84, 0.5)])
			assert ratio >= 4.5, f'{label.text()} contrast {ratio:.2f}'
		# The sample background is the row itself, so also check the row's right edge.
		row_bg = _median_background(image, _sample_points(row, win, [(0.90, 0.25), (0.90, 0.75), (0.84, 0.5)]))
		for label in (title, detail):
			ink = label.palette().color(QPalette.ColorRole.WindowText)
			assert _contrast(_composite(ink, row_bg), row_bg) >= 4.5
	finally:
		win.close()


def test_disclosure_is_labelled(window, app):
	window.set_section('controls')
	app.processEvents()
	page = window._pages['controls']
	labels = [label.text() for label in page.findChildren(QLabel)]
	assert 'Disclosure' in labels
	disclosure = page.findChildren(GlassDisclosureButton)[0]
	assert disclosure.accessibleName() == 'Disclosure'
	row = disclosure.parentWidget()
	label = next(child for child in row.findChildren(QLabel) if child.text() == 'Disclosure')
	assert abs(label.mapTo(window, QPoint(0, label.height() // 2)).y() - disclosure.mapTo(window, QPoint(0, disclosure.height() // 2)).y()) <= 2


def test_media_scrubber_has_its_own_row(window, app):
	window.set_section('displays')
	app.processEvents()
	scrubber = window._scrubber
	media = window._media
	assert scrubber.parentWidget() is not media
	assert media.slider.isHidden()
	media_bottom = media.mapTo(window, QPoint(0, media.height())).y()
	scrubber_top = scrubber.mapTo(window, QPoint(0, 0)).y()
	assert scrubber_top >= media_bottom
	scrubber.setValue(60)
	assert window._time_label.text() == '1:00 / 3:42'


def test_status_line_has_bottom_breathing_room(window):
	assert window._shell.layout().contentsMargins().bottom() >= 16
	status_bottom = window._status_label.mapTo(window, QPoint(0, window._status_label.height())).y()
	assert window.height() - status_bottom >= 16


def test_wallpaper_studio_palette_and_texture():
	for dark in (False, True):
		image = demo.generate_wallpaper(320, 200, dark)
		assert (image.width(), image.height()) == (640, 400)
		corner = image.pixelColor(4, 4)
		if dark:
			assert max(corner.red(), corner.green(), corner.blue()) < 80
		else:
			assert min(corner.red(), corner.green(), corner.blue()) > 190
		# A 48 px patch over the drafting grid must contain crisp texture, not one flat colour.
		unique = {image.pixelColor(x, y).rgba() for x in range(300, 348) for y in range(200, 248)}
		assert len(unique) > 24


def test_ui_font_is_installed(app, window):
	families = QFontDatabase.families()
	if not families:
		pytest.skip('this Qt platform reports no font families')
	assert app.font().family() in families


@pytest.mark.parametrize('dark', [False, True])
def test_action_button_contrast(app, dark):
	win = _show_offscreen(app, dark, 'controls')
	try:
		image = win.grab().toImage()
		page = win._pages['controls']
		buttons = {button.text(): button for button in page.findChildren(GlassPushButton)}
		for name in ('Tinted', 'Primary'):
			ratio = _text_contrast(image, win, buttons[name], QPalette.ColorRole.ButtonText, [(0.85, 0.25), (0.85, 0.75), (0.15, 0.25), (0.15, 0.75)])
			assert ratio >= 4.5, f'{name} contrast {ratio:.2f}'
	finally:
		win.close()


def test_form_rows_share_a_label_column(window, app):
	window.set_section('controls')
	app.processEvents()
	page = window._pages['controls']
	labels = {label.text(): label for label in page.findChildren(QLabel)}
	xs = {labels[name].mapTo(window, QPoint(0, 0)).x() for name in ('Sizes', 'Disclosure', 'Actions', 'Search', 'Fields')}
	assert len(xs) == 1
	ys = {labels[name].mapTo(window, QPoint(0, 0)).x() for name in ('Switches', 'Volume', 'Segments', 'Tabs')}
	assert len(ys) == 1
	controls = {widget.mapTo(window, QPoint(0, 0)).x() for widget in (page.findChildren(GlassSlider)[0], page.findChildren(GlassStepper)[0])}
	assert len(controls) == 1


def test_style_catalogue_has_light_and_dark_variants():
	expected = {'Borosilicate', 'System', 'LevityDash', 'Bilal', 'Unzoid', 'Prism', 'Frosted'}
	assert expected.issubset(set(demo.STYLE_NAMES))
	assert demo.STYLE_NAMES[0] == 'Borosilicate'
	for name in demo.STYLE_NAMES:
		preset = demo.STYLE_PRESETS[name]
		assert preset['note']
		for role in ('material', 'field'):
			for appearance in ('light', 'dark'):
				spec = preset[role][appearance]
				assert isinstance(spec, dict)
				glass = demo.model.decode(spec)
				assert glass is not None
				for key, _, low, high, _, _, _ in demo.STYLE_PARAMS:
					value = getattr(glass, demo.STYLE_PARAM_FIELDS[key])
					assert low <= value <= high, f'{name} {role} {appearance} {key}={value}'
			assert preset[role]['light'] != preset[role]['dark'], f'{name} {role} has no light/dark difference'
	# The lookup normalizes case, spaces, dashes and aliases.
	assert demo.normalize_style('default') == 'Borosilicate'
	assert demo.normalize_style('system glass') == 'System'
	assert demo.normalize_style('levity-dash') == 'LevityDash'
	assert demo.normalize_style('unzoid') == 'Unzoid'
	with pytest.raises(ValueError):
		demo.normalize_style('not-a-style')


def test_set_style_changes_material_and_field_and_keeps_section(window, app):
	window.set_section('lab')
	app.processEvents()
	before_material = dict(window.material)
	before_field = dict(window.field)
	before_panes = [dict(entry, rect=list(entry['rect'])) for entry in window._pages['lab'].state['panes']]
	window.set_style('System')
	for _ in range(4):
		app.processEvents()
	assert window.style == 'System'
	assert window.material != before_material
	assert window.field != before_field
	assert window.section == 'lab'
	assert window._style_combo.currentText() == 'System'
	assert 'Style: System' in window._status_label.text()
	after_panes = [dict(entry, rect=list(entry['rect'])) for entry in window._pages['lab'].state['panes']]
	assert after_panes == before_panes
	# The sidebar combo switches style too, deferred to the next event loop turn like the appearance toggle.
	window._style_combo.setCurrentText('Prism')
	for _ in range(4):
		app.processEvents()
	assert window.style == 'Prism'
	assert window.section == 'lab'
	assert 'Style: Prism' in window._status_label.text()
	# Appearance and tier switches keep the chosen style.
	window.set_dark(True)
	app.processEvents()
	assert window.style == 'Prism'
	assert 'Style: Prism' in window._status_label.text()
	assert 'Appearance: Dark' in window._status_label.text()


def test_tune_panel_changes_param_live_and_resets(window, app):
	window.set_section('lab')
	app.processEvents()
	lab = window._pages['lab']
	window._tune_button.click()
	for _ in range(8):
		app.processEvents()
	pop = window._tune_popover
	assert isinstance(pop, GlassPopover) and pop.isVisible()
	assert set(window._tune_sliders) == set(demo.STYLE_PARAM_KEYS)
	# The popover stays inside the window and the tune sliders are compact.
	geo = pop.geometry()
	page_surface = window._pages['lab'].surface
	assert geo.left() >= 0 and geo.top() >= 0
	assert geo.right() <= page_surface.width() and geo.bottom() <= page_surface.height()
	base_blur = window.material['blur']
	slider = window._tune_sliders['blur'][0]
	slider.setValue(slider.value() + 10)
	for _ in range(4):
		app.processEvents()
	new_blur = round(base_blur + 10 * 0.001, 4)
	assert window.material['blur'] == pytest.approx(new_blur)
	assert window.field['blur'] == pytest.approx(new_blur)
	assert window.style_params()['blur'] == pytest.approx(new_blur)
	assert window._tune_sliders['blur'][1].text() == f'{new_blur:.3f}'
	# A control on a page and the lab panel card both follow the parameter live.
	bound = [(widget, role) for widget, role in window._glass_bindings if role == 'material']
	assert any(widget.property('glass').get('blur') == pytest.approx(new_blur) for widget, _ in bound)
	assert lab.panel.property('glass').get('blur') == pytest.approx(new_blur)
	# Overrides survive an appearance switch and stay per style.
	window.set_dark(True)
	for _ in range(4):
		app.processEvents()
	assert window.material['blur'] == pytest.approx(new_blur)
	window.set_style('Unzoid')
	app.processEvents()
	assert abs(window.material['blur'] - new_blur) > 1e-6
	window.set_style('Borosilicate')
	app.processEvents()
	window.set_dark(False)
	for _ in range(4):
		app.processEvents()
	assert window.material['blur'] == pytest.approx(new_blur)
	# Reset restores the style's own material but leaves the lab panes alone.
	window.set_section('lab')
	app.processEvents()
	panes_before = [dict(entry, rect=list(entry['rect'])) for entry in window._pages['lab'].state['panes']]
	window._toggle_tune_popover()
	for _ in range(8):
		app.processEvents()
	reset = next(button for button in window._tune_popover.findChildren(GlassPushButton) if button.text() == 'Reset')
	reset.click()
	for _ in range(4):
		app.processEvents()
	assert window.material['blur'] == pytest.approx(base_blur)
	assert window.field['blur'] == pytest.approx(base_blur)
	assert 'blur' not in window._style_params.get('Borosilicate', {})
	assert window._tune_sliders['blur'][1].text() == f'{base_blur:.3f}'
	panes_after = [dict(entry, rect=list(entry['rect'])) for entry in window._pages['lab'].state['panes']]
	assert panes_after == panes_before


def test_style_param_clamping_and_unknowns(window):
	assert window.set_style_param('blur', 99.0) == pytest.approx(0.06)
	assert window.material['blur'] == pytest.approx(0.06)
	assert window.set_style_param('depth', -5.0) == pytest.approx(0.02)
	assert window.material['depth'] == pytest.approx(0.02)
	window.reset_style_params()
	assert 'Borosilicate' not in window._style_params
	assert window.material == demo.DEMO_GLASS_LIGHT
	with pytest.raises(ValueError):
		window.set_style_param('no-such-param', 1.0)
	with pytest.raises(ValueError):
		window.set_style_param('blur', float('nan'))
	with pytest.raises(ValueError):
		window.set_style('not-a-style')


def test_cli_parses_style_aliases():
	parser = demo.build_parser()
	assert parser.parse_args(['--style', 'system']).style == 'System'
	assert parser.parse_args(['--style', 'default']).style == 'Borosilicate'
	assert parser.parse_args(['--style', 'levity']).style == 'LevityDash'
	with pytest.raises(SystemExit):
		parser.parse_args(['--style', 'not-a-style'])


def test_shot_cli_style(tmp_path, app):
	out = tmp_path / 'frosted.png'
	done = _run(['-m', 'borosilicate.demo', '--cpu', '--style', 'frosted', '--shot', str(out)])
	assert done.returncode == 0, done.stderr
	assert out.exists() and out.stat().st_size > 100_000
	_assert_not_blank(QImage(str(out)))
