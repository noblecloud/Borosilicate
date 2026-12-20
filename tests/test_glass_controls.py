"""Glass controls: wrappers for standard Qt controls, custom controls, and `GlassStyle` hooks over a backdrop."""
import warnings

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QMenu,
							   QProgressBar, QPushButton, QRadioButton, QSlider, QTabWidget, QToolBar, QToolButton,
							   QVBoxLayout, QWidget)

import borosilicate
from borosilicate import GlassStyle, decode, model
from borosilicate.controls import (DEFAULT_GLASS, GlassBadge, GlassCard, GlassChart, GlassCheckBox, GlassColorSwatch,
	GlassComboBox, GlassContextMenu, GlassDialog, GlassGroupBox, GlassLineEdit, GlassListRow, GlassListWidget,
	GlassMediaControls, GlassMenu, GlassModal, GlassNotification, GlassPill, GlassPopover, GlassProgressBar,
	GlassPushButton, GlassRadioButton, GlassSearchField, GlassSegmentedControl, GlassSettingsRow, GlassSidebar,
	GlassSlider, GlassSparkline, GlassSpinner, GlassStatTile, GlassSwitch, GlassTabWidget, GlassToast, GlassToolBar,
	GlassToolButton, GlassTooltip, GlassWeatherTile)
from borosilicate.widgets import imageToArray

LIQUID = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.14}


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


class Backdrop(QWidget):
	"""A colourful gradient with stripes and a contrasting bar, so glass has something to bend."""

	def paintEvent(self, event):
		painter = QPainter(self)
		gradient = QLinearGradient(0, 0, self.width(), self.height())
		gradient.setColorAt(0.0, QColor('#1450a0'))
		gradient.setColorAt(0.5, QColor('#c0308a'))
		gradient.setColorAt(1.0, QColor('#f2c000'))
		painter.fillRect(self.rect(), QBrush(gradient))
		painter.fillRect(0, max(0, self.height() // 2 - 12), self.width(), 24, QColor('#20c997'))
		for x in range(0, self.width(), 32):
			painter.fillRect(x, 0, 10, self.height(), QColor(255, 255, 255, 55))
		painter.end()


def region_image(parent: QWidget, widget: QWidget, app) -> np.ndarray:
	app.processEvents()
	pos = widget.mapTo(parent, QPoint(0, 0))
	image = parent.grab(widget.rect().translated(pos)).toImage()
	return imageToArray(image)


def assert_glass_diff(parent, widget, app, min_pixels: int = 8, min_fraction: float = 0.04):
	widget.setGlass('off')
	widget.update()
	off = region_image(parent, widget, app)
	widget.setGlass(DEFAULT_GLASS)
	widget.update()
	on = region_image(parent, widget, app)
	changed = np.abs(on - off).max(axis=2) > 3.0 / 255.0
	floor = max(min_pixels, int(widget.width() * widget.height() * min_fraction))
	assert int(changed.sum()) >= floor, f'{type(widget).__name__} changed only {int(changed.sum())} pixels'
	return off, on


def test_control_exports():
	names = ('DEFAULT_GLASS', 'GlassPushButton', 'GlassToolButton', 'GlassLineEdit', 'GlassSearchField',
	         'GlassComboBox', 'GlassCheckBox', 'GlassRadioButton', 'GlassSlider', 'GlassProgressBar',
	         'GlassTabWidget', 'GlassMenu', 'GlassContextMenu', 'GlassPopover', 'GlassDialog', 'GlassModal',
	         'GlassToolBar', 'GlassGroupBox', 'GlassListWidget', 'GlassListRow', 'GlassSidebar', 'GlassSwitch',
	         'GlassToggle', 'GlassSegmentedControl', 'GlassSpinner', 'GlassActivityIndicator', 'GlassBadge',
	         'GlassPill', 'GlassNotification', 'GlassToast', 'GlassMediaControls', 'GlassCard', 'GlassTooltip',
	         'GlassSettingsRow', 'GlassColorSwatch', 'GlassSparkline', 'GlassChart', 'GlassStatTile',
	         'GlassWeatherTile')
	for name in names:
		assert hasattr(borosilicate, name), name
		assert name in borosilicate.__all__, name
	assert borosilicate.GlassToggle is GlassSwitch
	assert borosilicate.GlassActivityIndicator is GlassSpinner
	assert borosilicate.GlassPill is GlassBadge
	assert borosilicate.GlassContextMenu is GlassMenu
	assert borosilicate.GlassModal is GlassDialog
	assert borosilicate.GlassChart is GlassSparkline


def test_wrappers_render_glass_over_backdrop(app):
	parent = Backdrop()
	parent.resize(1200, 500)
	widgets = []

	def add(widget, x, y, w, h):
		widget.setGeometry(x, y, w, h)
		widgets.append(widget)
		return widget

	add(GlassPushButton('Glass Button', parent), 40, 20, 140, 40)
	tool = add(GlassToolButton(parent), 195, 20, 95, 40)
	tool.setText('Tool')
	add(GlassLineEdit(parent), 305, 20, 190, 40).setPlaceholderText('Name')
	add(GlassSearchField(parent), 510, 20, 235, 40)
	combo = add(GlassComboBox(parent), 760, 20, 180, 40)
	combo.addItems(['Frosted', 'Thin', 'Clear'])
	add(GlassCheckBox('Sync', parent), 40, 80, 110, 32).setChecked(True)
	add(GlassRadioButton('Option', parent), 160, 80, 115, 32).setChecked(True)
	add(GlassSwitch(parent, checked=True), 285, 80, 52, 30)
	add(GlassSlider(Qt.Orientation.Horizontal, parent), 355, 80, 240, 36).setValue(64)
	add(GlassProgressBar(parent), 610, 80, 240, 28).setValue(70)
	add(GlassSpinner(parent, 30), 880, 80, 30, 30)
	add(GlassBadge('99+', parent), 930, 78, 50, 26)
	add(GlassSegmentedControl(['Day', 'Week', 'Month'], 1, parent), 40, 135, 260, 36)
	toolbar = add(GlassToolBar(parent), 330, 135, 330, 50)
	toolbar.addAction('Open')
	toolbar.addAction('Save')
	add(GlassMediaControls(parent), 690, 135, 420, 52)
	add(GlassGroupBox('Group box', parent), 40, 210, 200, 120)
	tabs = add(GlassTabWidget(parent), 260, 210, 360, 190)
	for name in ('General', 'Sound', 'Display'):
		page = QWidget()
		tabs.addTab(page, name)
		layout = QVBoxLayout(page)
		layout.addWidget(QLabel(name, page))
	listing = add(GlassListWidget(parent), 640, 210, 260, 140)
	for name in ('Inbox', 'Drafts', 'Sent', 'Archive'):
		listing.addItem(name)
		listing.item(listing.count() - 1).setSizeHint(QSize(0, 30))
	listing.setCurrentRow(1)
	row = add(GlassListRow(parent, selected=True), 920, 210, 230, 44)
	rowLayout = QVBoxLayout(row)
	rowLayout.setContentsMargins(12, 6, 12, 6)
	rowLayout.addWidget(QLabel('Selected row', row))
	add(GlassNotification('Glass ready', 'Your changes were saved.', parent), 920, 265, 230, 80)
	popover = add(GlassPopover(parent), 40, 350, 360, 130)
	popLayout = QVBoxLayout(popover)
	popLayout.setContentsMargins(18, 16, 18, 16)
	popLayout.addWidget(QLabel('Glass popover', popover))
	popLayout.addWidget(GlassPushButton('Action', popover))
	popLayout.addWidget(GlassSearchField(popover))
	parent.show()
	app.processEvents()
	try:
		with warnings.catch_warnings():
			warnings.simplefilter('error', RuntimeWarning)
			for widget in widgets:
				assert isinstance(widget.style(), GlassStyle), type(widget).__name__
				if not isinstance(widget, GlassSpinner):  # the spinner is bare spokes now, with no glass disc behind them
					assert_glass_diff(parent, widget, app)
			# tab bar and toolbar buttons inherit the wrapper's glass setup
			assert tabs.tabBar().property('glass') not in (None, 'off', 'none')
			assert any(child.property('glass') not in (None, 'off', 'none') for child in toolbar.findChildren(QToolButton))
			assert isinstance(toolbar.findChildren(QToolButton)[0].style(), GlassStyle)
			assert isinstance(popover.findChild(GlassPushButton).style(), GlassStyle)
	finally:
		parent.close()


def test_plain_style_hooks_standard_controls(app):
	parent = Backdrop()
	parent.resize(1050, 520)
	controls = []

	def add(widget, rect):
		widget.setGeometry(*rect)
		widget.setProperty('glass', 'off')
		style = GlassStyle()
		widget.setStyle(style)
		controls.append((widget, style, widget.geometry()))
		return widget

	add(QPushButton('Button', parent), (20, 20, 120, 36))
	tool = QToolButton(parent)
	tool.setText('Tool')
	add(tool, (155, 20, 95, 36))
	add(QLineEdit(parent), (265, 20, 190, 36))
	combo = QComboBox(parent)
	combo.addItems(['One', 'Two'])
	add(combo, (470, 20, 170, 36))
	check = QCheckBox('Check', parent)
	check.setChecked(True)
	add(check, (20, 80, 110, 32))
	radio = QRadioButton('Radio', parent)
	radio.setChecked(True)
	add(radio, (145, 80, 115, 32))
	slider = QSlider(Qt.Orientation.Horizontal, parent)
	slider.setValue(55)
	add(slider, (275, 80, 230, 36))
	progress = QProgressBar(parent)
	progress.setValue(62)
	add(progress, (520, 80, 230, 28))
	tabs = QTabWidget(parent)
	tabs.addTab(QWidget(), 'General')
	tabs.addTab(QWidget(), 'Sound')
	add(tabs, (20, 140, 330, 180))
	listing = QListWidget(parent)
	for name in ('Inbox', 'Drafts', 'Sent'):
		listing.addItem(name)
		listing.item(listing.count() - 1).setSizeHint(QSize(0, 30))
	listing.setCurrentRow(1)
	add(listing, (370, 140, 250, 140))
	add(QGroupBox('Group', parent), (640, 140, 190, 120))
	toolbar = QToolBar(parent)
	toolbar.addAction('Open')
	add(toolbar, (20, 345, 330, 50))
	parent.show()
	app.processEvents()
	try:
		for widget, style, _ in controls:
			before = region_image(parent, widget, app)
			widget.setProperty('glass', LIQUID)
			style.unpolish(widget)
			style.polish(widget)
			if isinstance(widget, QTabWidget):
				style.unpolish(widget.tabBar())
				style.polish(widget.tabBar())
			widget.update()
			after = region_image(parent, widget, app)
			changed = np.abs(after - before).max(axis=2) > 3.0 / 255.0
			floor = max(8, int(widget.width() * widget.height() * 0.01))
			assert int(changed.sum()) >= floor, f'{type(widget).__name__} changed only {int(changed.sum())} pixels'
	finally:
		parent.close()


def test_control_radius_and_squircle_properties(app):
	parent = Backdrop()
	parent.resize(320, 140)
	button = GlassPushButton('Go', parent, radius=18)
	button.setGeometry(60, 40, 180, 44)
	parent.show()
	app.processEvents()
	try:
		button.hide()
		parent.update()
		app.processEvents()
		ground = imageToArray(parent.grab().toImage())[button.y() + 2, button.x() + 2]
		button.show()
		app.processEvents()
		button.setGlass(DEFAULT_GLASS, radius=18)
		rounded = region_image(parent, button, app)
		button.setGlass(DEFAULT_GLASS, radius=0, squircle=False)
		square = region_image(parent, button, app)
		# the rounded corner is cut away and shows the parent; radius 0 fills it with glass
		corner_round = rounded[2, 2]
		corner_square = square[2, 2]
		assert np.abs(corner_round - ground).max() <= 0.04
		assert np.abs(corner_square - ground).max() > 0.035
	finally:
		parent.close()


def test_search_field_icon_and_lineedit_glass(app):
	parent = Backdrop()
	parent.resize(360, 160)
	edit = GlassLineEdit(parent)
	edit.setGeometry(20, 20, 220, 36)
	search = GlassSearchField(parent)
	search.setGeometry(20, 80, 260, 40)
	parent.show()
	app.processEvents()
	try:
		assert search.placeholderText() == 'Search'
		assert search.isClearButtonEnabled() and search.textMargins().left() >= 30
		search.setPlaceholderText('Find')
		search.setText('graph')
		assert search.text() == 'graph'
		edit_image = region_image(parent, edit, app)
		search_image = region_image(parent, search, app)
		# the magnifier and placeholder margin make the left strip visibly different from a plain field
		h = min(edit_image.shape[0], search_image.shape[0], 40)
		diff = np.abs(edit_image[4:h - 4, 8:28] - search_image[4:h - 4, 8:28]).max(axis=2) > 0.04
		assert int(diff.sum()) >= 8
	finally:
		parent.close()


def test_glass_backdrop_property_is_the_ground(app):
	parent = Backdrop()
	parent.resize(280, 140)
	blue = QImage(160, 80, QImage.Format.Format_RGB32)
	blue.fill(QColor('#0000ff'))
	popover = GlassPopover(parent)
	popover.setGeometry(50, 30, 160, 80)
	popover.setProperty('glassBackdrop', blue)
	parent.show()
	app.processEvents()
	try:
		image = region_image(parent, popover, app)
		center = image[image.shape[0] // 2, image.shape[1] // 4]
		assert center[2] > center[0] * 1.4 and center[2] > center[1] * 1.4
	finally:
		parent.close()


def test_menu_and_dialog_glass(app):
	parent = Backdrop()
	parent.resize(700, 520)
	parent.show()
	app.processEvents()
	menu = GlassMenu(parent)
	menu.addAction('Copy')
	menu.addAction('Paste')
	menu.addSeparator()
	menu.addAction('Select all')
	triggered = []
	menu.actions()[0].triggered.connect(lambda: triggered.append('copy'))
	menu.popup(parent.mapToGlobal(QPoint(120, 120)))
	app.processEvents()
	try:
		menu.setGlass('off')
		menu.update()
		app.processEvents()
		off = menu.grab().toImage()
		menu.setGlass(DEFAULT_GLASS)
		menu.update()
		app.processEvents()
		on = menu.grab().toImage()
		off_array, on_array = imageToArray(off), imageToArray(on)
		assert int((np.abs(on_array - off_array).max(axis=2) > 3.0 / 255.0).sum()) > 200
		assert on.pixelColor(menu.width() // 2, menu.height() // 2).alpha() == 255
		assert on.pixelColor(0, 0).alpha() < 40
		# the hovered item gets its own glass highlight pill
		before = imageToArray(menu.grab().toImage())
		menu.setActiveAction(menu.actions()[1])
		menu.update()
		app.processEvents()
		after = imageToArray(menu.grab().toImage())
		assert int((np.abs(after - before).max(axis=2) > 3.0 / 255.0).sum()) > 40
		assert menu.activeAction().text() == 'Paste'
		menu.actions()[0].trigger()
		assert triggered == ['copy']
	finally:
		menu.close()

	dialog = GlassDialog(parent, 'Glass dialog', radius=24)
	dialog.setGeometry(120, 100, 360, 220)
	layout = QVBoxLayout(dialog)
	layout.setContentsMargins(24, 24, 24, 24)
	layout.addWidget(QLabel('Glass dialog', dialog))
	layout.addWidget(GlassSearchField(dialog))
	close = GlassPushButton('Close', dialog)
	layout.addWidget(close)
	dialog.show()
	app.processEvents()
	try:
		assert isinstance(dialog.style(), GlassStyle)
		assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
		assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
		dialog.setGlass('off')
		dialog.update()
		app.processEvents()
		off = imageToArray(dialog.grab().toImage())
		dialog.setGlass(DEFAULT_GLASS)
		dialog.update()
		app.processEvents()
		on_image = dialog.grab().toImage()
		on = imageToArray(on_image)
		assert int((np.abs(on - off).max(axis=2) > 3.0 / 255.0).sum()) > 500
		assert on_image.pixelColor(dialog.width() // 2, dialog.height() // 2).alpha() == 255
		assert on_image.pixelColor(0, 0).alpha() < 40
		assert close.isVisible()
	finally:
		dialog.close()


def test_plain_menu_style_hook(app):
	parent = Backdrop()
	parent.resize(500, 360)
	parent.show()
	app.processEvents()
	menu = QMenu(parent)
	menu.addAction('One')
	menu.addAction('Two')
	style = GlassStyle(radius=14)
	menu.setStyle(style)
	menu.setProperty('glass', 'off')
	menu.popup(parent.mapToGlobal(QPoint(80, 80)))
	app.processEvents()
	try:
		off = menu.grab().toImage()
		menu.setProperty('glass', LIQUID)
		style.unpolish(menu)
		style.polish(menu)
		menu.update()
		app.processEvents()
		on = menu.grab().toImage()
		assert int((np.abs(imageToArray(on) - imageToArray(off)).max(axis=2) > 3.0 / 255.0).sum()) > 150
		assert on.pixelColor(0, 0).alpha() < 40
	finally:
		menu.close()
		parent.close()


def test_control_interactions(app):
	parent = Backdrop()
	parent.resize(1100, 700)
	clicks = []
	button = GlassPushButton('Go', parent)
	button.setGeometry(20, 20, 110, 36)
	button.clicked.connect(lambda: clicks.append('button'))
	tool = GlassToolButton(parent)
	tool.setGeometry(145, 20, 80, 36)
	tool.setText('Tool')
	tool.clicked.connect(lambda: clicks.append('tool'))
	edit = GlassLineEdit(parent)
	edit.setGeometry(240, 20, 180, 36)
	combo = GlassComboBox(parent)
	combo.setGeometry(435, 20, 160, 36)
	combo.addItems(['One', 'Two'])
	check = GlassCheckBox('Check', parent)
	check.setGeometry(20, 75, 110, 32)
	radioA = GlassRadioButton('A', parent)
	radioA.setGeometry(140, 75, 90, 32)
	radioB = GlassRadioButton('B', parent)
	radioB.setGeometry(235, 75, 90, 32)
	slider = GlassSlider(Qt.Orientation.Horizontal, parent)
	slider.setGeometry(20, 120, 240, 36)
	progress = GlassProgressBar(parent)
	progress.setGeometry(280, 122, 220, 28)
	switch = GlassSwitch(parent, checked=False)
	switch.setGeometry(20, 170, 52, 30)
	segmented = GlassSegmentedControl(['One', 'Two', 'Three'], 0, parent)
	segmented.setGeometry(90, 168, 260, 36)
	row = GlassListRow(parent, selected=True)
	row.setGeometry(370, 165, 220, 42)
	notification = GlassNotification('Title', 'Message', parent)
	notification.setGeometry(620, 20, 300, 76)
	media = GlassMediaControls(parent)
	media.setGeometry(20, 220, 440, 52)
	spinner = GlassSpinner(parent, 30)
	spinner.setGeometry(490, 228, 30, 30)
	badge = GlassBadge('1', parent)
	badge.setGeometry(550, 228, 40, 24)
	parent.show()
	app.processEvents()
	try:
		button.click()
		tool.click()
		assert clicks == ['button', 'tool']
		edit.setText('hello')
		assert edit.text() == 'hello'
		combo.setCurrentIndex(1)
		assert combo.currentText() == 'Two'
		check.click()
		assert check.isChecked()
		radioB.click()
		assert radioB.isChecked() and not radioA.isChecked()
		radioA.click()
		assert radioA.isChecked() and not radioB.isChecked()
		slider.setValue(73)
		assert slider.value() == 73
		progress.setValue(41)
		assert progress.value() == 41

		switch_events = []
		switch.toggled.connect(switch_events.append)
		switch.click()
		assert switch.isChecked() and switch_events == [True]
		switch.click()
		assert not switch.isChecked() and switch_events == [True, False]

		changes = []
		segmented.currentChanged.connect(changes.append)
		segmented.setCurrentIndex(2)
		assert segmented.currentIndex() == 2 and changes == [2]
		QTest.mouseClick(segmented, Qt.MouseButton.LeftButton, pos=QPoint(20, segmented.height() // 2))
		app.processEvents()
		assert segmented.currentIndex() == 0 and changes[-1] == 0
		segmented.setFocus()
		QTest.keyClick(segmented, Qt.Key.Key_Right)
		assert segmented.currentIndex() == 1 and changes[-1] == 1

		row_clicks = []
		row.clicked.connect(lambda: row_clicks.append(True))
		QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
		app.processEvents()
		assert row_clicks == [True]
		assert row.isSelected()
		row.setSelected(False)
		assert not row.isSelected() and row.property('glass') in ('off', None)
		row.setSelected(True)
		assert row.isSelected() and row.property('glass') not in ('off', None)

		dismissed = []
		notification.dismissed.connect(lambda: dismissed.append(True))
		notification.closeButton.click()
		assert dismissed == [True] and not notification.isVisible()

		plays, prevs, nexts, positions = [], [], [], []
		media.playToggled.connect(plays.append)
		media.previousClicked.connect(lambda: prevs.append(True))
		media.nextClicked.connect(lambda: nexts.append(True))
		media.positionChanged.connect(positions.append)
		media.playButton.click()
		assert plays == [True] and media.playButton.isChecked()
		media.playButton.click()
		assert plays == [True, False] and not media.playButton.isChecked()
		media.previousButton.click()
		media.nextButton.click()
		media.slider.setValue(55)
		assert prevs == [True] and nexts == [True] and positions[-1] == 55

		assert not spinner.isRunning()
		spinner.start(16)
		assert spinner.isRunning()
		angle = spinner._angle
		spinner.advance()
		assert spinner._angle != angle
		spinner.stop()
		assert not spinner.isRunning()

		old_width = badge.width()
		badge.setText('1234')
		assert badge.text() == '1234' and badge.width() > old_width
	finally:
		parent.close()


def test_kit_components_render_glass_over_backdrop(app):
	parent = Backdrop()
	parent.resize(1160, 440)
	parent.show()
	app.processEvents()
	widgets = []

	def place(widget, x, y, w, h):
		widget.setGeometry(x, y, w, h)
		widget.show()
		widgets.append(widget)
		return widget

	card = place(GlassCard(parent, 'Glass card', radius=20), 20, 20, 230, 150)
	cardText = QLabel('Reusable container', card)
	cardText.setWordWrap(True)
	card.body().addWidget(cardText)
	sidebar = place(GlassSidebar(parent, radius=18), 270, 20, 230, 150)
	sidebar.addRow('Inbox', '12 conversations', badge='3', selected=True)
	sidebar.addRow('Drafts', '4 saved')
	row = place(GlassSettingsRow('Sync', 'Keep devices aligned', GlassSwitch(checked=True), parent), 520, 20, 320, 56)
	row2 = place(GlassSettingsRow('Appearance', 'Choose a surface tone', GlassComboBox(parent), parent), 520, 88, 320, 56)
	row2.control.addItems(['Light', 'Dark', 'Auto'])
	swatch = place(GlassColorSwatch('#ff6b8a', parent, selected=True), 20, 190, 44, 44)
	swatch2 = place(GlassColorSwatch('#30d6a0', parent), 76, 190, 44, 44)
	spark = place(GlassSparkline([3, 5, 4, 8, 6, 9], parent, radius=16), 20, 250, 260, 150)
	stat = place(GlassStatTile('Wind', '18', 'km/h', 'Gusts up to 31 km/h', values=[12, 16, 14, 18, 21, 17], parent=parent),
				 300, 190, 280, 190)
	weather = place(GlassWeatherTile('Reykjavik', '4°', 'Light rain', values=[3, 2, 4, 5, 4, 6], parent=parent),
					600, 190, 280, 190)
	toast = place(GlassToast('Settings saved', parent, duration=0), 900, 20, 240, 74)
	try:
		with warnings.catch_warnings():
			warnings.simplefilter('error', RuntimeWarning)
			for widget in widgets:
				assert isinstance(widget.style(), GlassStyle), type(widget).__name__
				assert_glass_diff(parent, widget, app, min_fraction=0.035)
	finally:
		parent.close()


def test_kit_component_interactions(app):
	parent = Backdrop()
	parent.resize(900, 560)
	parent.show()
	app.processEvents()
	try:
		sidebar = GlassSidebar(parent)
		sidebar.setGeometry(20, 20, 240, 170)
		first = sidebar.addRow('Inbox', '12 conversations', badge='3', selected=True)
		second = sidebar.addRow('Drafts', '4 saved')
		third = sidebar.addRow('Sent')
		sidebar.show()
		app.processEvents()
		changes = []
		sidebar.currentChanged.connect(changes.append)
		assert sidebar.currentIndex() == 0 and first.isSelected() and not second.isSelected()
		QTest.mouseClick(second, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
		app.processEvents()
		assert sidebar.currentIndex() == 1 and changes == [1]
		assert second.isSelected() and not first.isSelected() and not third.isSelected()
		sidebar.setCurrentRow(2)
		assert sidebar.currentIndex() == 2 and third.isSelected() and changes[-1] == 2

		row = GlassSettingsRow('Sync', 'Keep devices aligned', GlassSwitch(checked=True), parent)
		row.setGeometry(20, 220, 360, 56)
		row.show()
		app.processEvents()
		row.setDetail('Updated detail')
		assert row.detailLabel.text() == 'Updated detail' and row.detailLabel.isVisible()
		combo = GlassComboBox()
		combo.addItems(['A', 'B'])
		old = row.control
		row.setControl(combo)
		assert row.control is combo and combo.parentWidget() is row and old.parentWidget() is None

		swatch = GlassColorSwatch('#4aa8ff', parent, selected=False)
		swatch.setGeometry(420, 20, 44, 44)
		color_events = []
		swatch.colorChanged.connect(lambda c: color_events.append(c.name()))
		assert swatch.color().name() == '#4aa8ff'
		swatch.click()
		assert swatch.isChecked()
		swatch.setColor('#30d6a0')
		assert swatch.color().name() == '#30d6a0' and color_events == ['#30d6a0']
		assert swatch.toolTip() == '#30d6a0'
		with pytest.raises(ValueError):
			swatch.setColor('not-a-colour')

		spark = GlassSparkline([1, 2, 3], parent)
		spark.setGeometry(20, 300, 240, 90)
		spark.setValues([4, 3, 5, 8])
		assert spark.values() == [4.0, 3.0, 5.0, 8.0]
		spark.setLineColor('#ff6b8a')
		assert GlassChart is GlassSparkline

		tile = GlassStatTile('Humidity', '62', '%', 'Dew point 9°', parent=parent)
		tile.setGeometry(300, 300, 240, 130)
		tile.show()
		app.processEvents()
		assert tile.sparkline is None
		tile.setValue('70', '%')
		assert tile.valueLabel.text() == '70' and tile.unitLabel.text() == '%'
		tile.setSubtitle('Dew point 11°')
		assert tile.subtitleLabel.text() == 'Dew point 11°' and tile.subtitleLabel.isVisible()
		tile.setValues([1, 3, 2, 4])
		assert tile.sparkline is not None and tile.sparkline.values() == [1.0, 3.0, 2.0, 4.0]
		weather = GlassWeatherTile('Oslo', '-2°', 'Snow showers', parent=parent)
		weather.setGeometry(600, 20, 220, 120)
		assert weather.titleLabel.text() == 'Oslo' and weather.valueLabel.text() == '-2°'
		assert weather.subtitleLabel.text() == 'Snow showers'

		card = GlassCard(parent, 'Card title', radius=20)
		card.setGeometry(580, 170, 250, 130)
		added = card.add(QLabel('Body', card))
		assert added.parentWidget() is card and card.titleLabel.text() == 'Card title'
		card.setTitle('New title')
		assert card.titleLabel.text() == 'New title' and card.body() is not None

		toast = GlassToast('Saved', parent, duration=1000)
		toast.setGeometry(20, 450, 260, 70)
		dismissed = []
		toast.dismissed.connect(lambda: dismissed.append(True))
		toast.show()
		app.processEvents()
		assert toast._timer.isActive()
		toast.dismiss()
		assert dismissed == [True] and not toast.isVisible() and not toast._timer.isActive()
		toast2 = GlassToast('Quick', parent, title='Title', duration=0)
		assert toast2.titleLabel.text() == 'Title' and toast2.messageLabel.text() == 'Quick'
		assert not toast2._timer.isActive()
		toast2.show()
		app.processEvents()
		assert not toast2._timer.isActive()
	finally:
		parent.close()


def test_glass_tooltip_window(app):
	parent = Backdrop()
	parent.resize(500, 320)
	parent.show()
	app.processEvents()
	tip = GlassTooltip('Glass hint', parent, radius=10)
	tip.showAt(QPoint(120, 80))
	app.processEvents()
	try:
		assert tip.text() == 'Glass hint'
		assert isinstance(tip.style(), GlassStyle)
		image = tip.grab().toImage()
		center = image.pixelColor(image.width() // 2, image.height() // 2)
		corner = image.pixelColor(0, 0)
		assert center.alpha() == 255 and corner.alpha() < 40
		before = imageToArray(image)
		tip.setGlass('off')
		tip.update()
		app.processEvents()
		after = imageToArray(tip.grab().toImage())
		assert int((np.abs(before - after).max(axis=2) > 3.0 / 255.0).sum()) > 40
		tip.setText('Another hint')
		assert tip.label.text() == 'Another hint'
		tip.setGlass(DEFAULT_GLASS)
		tip.update()
		app.processEvents()
	finally:
		tip.close()
		parent.close()
