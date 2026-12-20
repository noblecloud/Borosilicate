"""Faithful interaction behaviour of the glass controls: press, switch, slider, segments, overlays and extras."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import borosilicate
from borosilicate import GlassStyle, model, motion, materials
from borosilicate.controls import (DEFAULT_GLASS, GLASS_CLEAR, GLASS_DARK, GLASS_FIELD, GLASS_REGULAR,
								   GlassBadge, GlassCheckBox, GlassColorSwatch, GlassDialog, GlassListRow,
								   GlassMenu, GlassPopover, GlassProgressBar, GlassPushButton, GlassSearchField,
								   GlassSegmentedControl, GlassSheet, GlassSidebar, GlassSlider, GlassSpinner,
								   GlassStepper, GlassSwitch, GlassTabBar, GlassToolBar, GlassToolButton, GlassLineEdit)
from borosilicate.widgets import imageToArray


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


class Backdrop(QWidget):
	def paintEvent(self, event):
		painter = QPainter(self)
		painter.fillRect(self.rect(), QColor('#4a5fc0'))
		painter.fillRect(0, self.height() // 2, self.width(), self.height() // 2, QColor('#c05a90'))
		painter.end()


def _pump(app, rounds=4):
	for _ in range(rounds):
		app.processEvents()


def test_faithful_exports_and_materials():
	for name in ('GLASS_REGULAR', 'GLASS_CLEAR', 'GLASS_FIELD', 'GLASS_DARK', 'GlassTabBar', 'GlassStepper',
				 'GlassSheet', 'materialTokens', 'materials'):
		assert hasattr(borosilicate, name), name
		assert name in borosilicate.__all__, name
	assert (GLASS_REGULAR, GLASS_CLEAR, GLASS_FIELD, GLASS_DARK) == ('regular', 'clear', 'field', 'dark')
	assert materials.spec('dark')['style'] == 'liquid'
	assert model.decode('clear').style == 'liquid'
	assert model.materialTokens('regular', 40.0)['bleed'] == pytest.approx(28.0)
	assert model.materialTokens('clear', 40.0)['blur'] == pytest.approx(8.611111)


def test_button_press_growth_release_and_pixels(app):
	parent = Backdrop()
	parent.resize(400, 200)
	button = GlassPushButton('Open', parent, size='lg', variant='glass')
	button.setGeometry(40, 40, 140, 40)
	parent.show()
	_pump(app)
	try:
		assert button.height() == 40 and button.controlSize() == 'lg'
		rest = imageToArray(parent.grab().toImage())
		QTest.mousePress(button, Qt.MouseButton.LeftButton, pos=QPoint(70, 20))
		for _ in range(5):
			button.advancePress(16.0)
		sx, sy, tx, ty = button.pressProgress()
		assert sx > 1.02 and sy > 1.02 and abs(tx) < 1e-3 and abs(ty) < 1e-3
		pressed = imageToArray(parent.grab().toImage())
		region = pressed[30:95, 30:195]
		rest_region = rest[30:95, 30:195]
		assert int((np.abs(region - rest_region).max(axis=2) > 3.0 / 255.0).sum()) > 120
		QTest.mouseRelease(button, Qt.MouseButton.LeftButton, pos=QPoint(70, 20))
		for _ in range(90):
			button.advancePress(16.0)
		assert button.pressProgress() == pytest.approx((1.0, 1.0, 0.0, 0.0), abs=1e-3)
	finally:
		parent.close()

	# Disabled controls do not grow.
	disabled = GlassPushButton('No')
	disabled.setEnabled(False)
	QTest.mousePress(disabled, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
	disabled.advancePress(32.0)
	assert disabled.pressProgress() == (1.0, 1.0, 0.0, 0.0)


def test_button_sizes_variants_loading_and_keyboard_press(app):
	parent = Backdrop()
	parent.resize(600, 260)
	small = GlassPushButton('S', parent, size='sm')
	medium = GlassPushButton('M', parent, size='md')
	large = GlassPushButton('L', parent, size='lg')
	assert (small.height(), medium.height(), large.height()) == (28, 32, 40)
	assert small.font().pixelSize() == 13 and large.font().pixelSize() == 14
	small.move(20, 20)
	medium.move(120, 20)
	large.move(220, 20)
	filled = GlassPushButton('Go', parent, variant='filled', tint='#ff8800')
	filled.setGeometry(20, 80, 120, 40)
	destructive = GlassPushButton('Delete', parent, destructive=True)
	destructive.setGeometry(160, 80, 120, 40)
	assert destructive.isDestructive() and bool(destructive.property('destructive'))
	with pytest.raises(ValueError):
		GlassPushButton('Bad', variant='nope')
	loading = GlassPushButton('Busy', parent)
	loading.setGeometry(300, 80, 120, 40)
	clicks = []
	loading.clicked.connect(lambda: clicks.append(True))
	loading.setLoading(True)
	assert loading.isLoading() and loading.loadingProgress() == 1.0
	QTest.mouseClick(loading, Qt.MouseButton.LeftButton, pos=QPoint(60, 20))
	_pump(app)
	assert not clicks
	loading.setLoading(False)
	assert loading.loadingProgress() == 0.0
	QTest.mouseClick(loading, Qt.MouseButton.LeftButton, pos=QPoint(60, 20))
	assert clicks == [True]
	# Keyboard press lights and holds at least 120 ms.
	parent.show()
	_pump(app)
	try:
		large.setFocus(Qt.FocusReason.TabFocusReason)
		_pump(app)
		QTest.keyPress(large, Qt.Key.Key_Space)
		for _ in range(3):
			large.advancePress(16.0)
		sx, _, _, _ = large.pressProgress()
		assert sx > 1.01
		QTest.keyRelease(large, Qt.Key.Key_Space)
		large.advancePress(32.0)
		assert large._pressPhysics.key_active
		for _ in range(10):
			large.advancePress(16.0)
		assert not large._pressPhysics.key_active
		for _ in range(90):
			large.advancePress(16.0)
		assert large.pressProgress() == pytest.approx((1.0, 1.0, 0.0, 0.0), abs=1e-3)
	finally:
		parent.close()


def test_switch_drag_swipe_click_and_keyboard(app):
	parent = Backdrop()
	parent.resize(360, 200)
	parent.show()
	_pump(app)
	try:
		w = GlassSwitch(parent, checked=False)
		w.setGeometry(30, 30, 52, 30)
		w.show()
		_pump(app)
		toggled, clicked = [], []
		w.toggled.connect(toggled.append)
		w.clicked.connect(lambda: clicked.append(True))
		assert w.size() == QSize(52, 30)
		# A tap toggles once and the thumb springs across.
		QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(12, 15))
		assert w.isChecked() and toggled == [True] and len(clicked) == 1
		assert w.switchPosition() < 1.0
		for _ in range(120):
			w.advanceSwitch(16.0)
		assert w.switchPosition() == pytest.approx(1.0, abs=0.01)
		assert w.switchLift() == pytest.approx(0.0, abs=0.01)
		# Dragging left past the threshold unchecks on release.
		QTest.mousePress(w, Qt.MouseButton.LeftButton, pos=QPoint(40, 15))
		QTest.mouseMove(w, QPoint(8, 15))
		assert w._switchPhysics.gesture['moved']
		QTest.mouseRelease(w, Qt.MouseButton.LeftButton, pos=QPoint(8, 15))
		assert not w.isChecked() and toggled == [True, False]
		for _ in range(120):
			w.advanceSwitch(16.0)
		assert w.switchPosition() == pytest.approx(0.0, abs=0.01)
		# A vertical swipe cancels without toggling.
		QTest.mousePress(w, Qt.MouseButton.LeftButton, pos=QPoint(20, 15))
		QTest.mouseMove(w, QPoint(20, 42))
		assert w._switchPhysics.gesture is None and not w.isChecked()
		QTest.mouseRelease(w, Qt.MouseButton.LeftButton, pos=QPoint(20, 42))
		assert not w.isChecked() and toggled == [True, False]
		# Keyboard toggles.
		w.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(w, Qt.Key.Key_Space)
		assert w.isChecked() and toggled[-1] is True
		QTest.keyClick(w, Qt.Key.Key_Return)
		assert not w.isChecked() and toggled[-1] is False
	finally:
		parent.close()


def test_slider_lift_scale_fade_and_keyboard(app):
	parent = Backdrop()
	parent.resize(360, 160)
	parent.show()
	_pump(app)
	try:
		slider = GlassSlider(Qt.Orientation.Horizontal, parent)
		slider.setGeometry(30, 40, 240, 36)
		slider.setRange(0, 100)
		slider.setValue(40)
		slider.show()
		_pump(app)
		assert slider.sliderLift() == 0.0
		rest = imageToArray(parent.grab().toImage())
		QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(120, 18))
		for _ in range(5):
			slider.advanceSlider(16.0)
		lift = slider.sliderLift()
		assert lift > 0.5
		assert slider._sliderPhysics.thumb_scale > 0.6 + 0.2
		assert slider._sliderPhysics.face_opacity < 0.55
		pressed = imageToArray(parent.grab().toImage())
		assert int((np.abs(pressed - rest).max(axis=2) > 3.0 / 255.0).sum()) > 100
		QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=QPoint(120, 18))
		for _ in range(120):
			slider.advanceSlider(16.0)
		assert slider.sliderLift() == pytest.approx(0.0, abs=0.01)
		before = slider.value()
		slider.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(slider, Qt.Key.Key_Right)
		assert slider.value() > before
		slider.setFocus()
		QTest.keyClick(slider, Qt.Key.Key_Home)
		assert slider.value() == slider.minimum()
	finally:
		parent.close()


def test_segmented_and_tab_bar_drag_and_keyboard(app):
	parent = Backdrop()
	parent.resize(500, 220)
	parent.show()
	_pump(app)
	try:
		seg = GlassSegmentedControl(['One', 'Two', 'Three'], 0, parent)
		seg.setGeometry(30, 30, 300, 36)
		seg.show()
		_pump(app)
		changes = []
		seg.currentChanged.connect(changes.append)
		QTest.mousePress(seg, Qt.MouseButton.LeftButton, pos=QPoint(30, 18))
		QTest.mouseMove(seg, QPoint(250, 18))
		assert seg._segmentPhysics.dragging and seg.selectionLift() >= 0.0
		QTest.mouseRelease(seg, Qt.MouseButton.LeftButton, pos=QPoint(250, 18))
		assert seg.currentIndex() == 2 and changes == [2]
		for _ in range(120):
			seg.advanceSegments(16.0)
		assert seg.selectionPosition() == pytest.approx(seg._slot() * 2, abs=0.5)
		assert seg.selectionLift() == pytest.approx(0.0, abs=0.01)
		# Arrow, Home and End navigate from the keyboard.
		seg.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(seg, Qt.Key.Key_Right)
		assert seg.currentIndex() == 0
		QTest.keyClick(seg, Qt.Key.Key_End)
		assert seg.currentIndex() == 2
		QTest.keyClick(seg, Qt.Key.Key_Home)
		assert seg.currentIndex() == 0
		QTest.keyClick(seg, Qt.Key.Key_Left)
		assert seg.currentIndex() == 2
		# Tab bar shares the engine and adds tabs.
		bar = GlassTabBar(['Home', 'Files'], 0, parent)
		bar.setGeometry(30, 90, 240, 36)
		bar.show()
		_pump(app)
		assert bar.count() == 2 and bar.tabText(1) == 'Files'
		assert bar.addTab('Settings') == 2 and bar.count() == 3
		bar.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(bar, Qt.Key.Key_End)
		assert bar.currentIndex() == 2
		bar.setTabText(2, 'Prefs')
		assert bar.tabText(2) == 'Prefs' and bar.segments() == ['Home', 'Files', 'Prefs']
		bar.removeTab(1)
		assert bar.count() == 2 and bar.tabText(1) == 'Prefs'
		# A press grows the request; disabled segments ignore input.
		seg.setEnabled(False)
		before = seg.currentIndex()
		QTest.mousePress(seg, Qt.MouseButton.LeftButton, pos=QPoint(30, 18))
		QTest.mouseRelease(seg, Qt.MouseButton.LeftButton, pos=QPoint(30, 18))
		assert seg.currentIndex() == before and seg._gesturePointer is None
	finally:
		parent.close()


def test_stepper_steps_holds_and_keyboard(app):
	parent = Backdrop()
	parent.resize(360, 180)
	parent.show()
	_pump(app)
	try:
		stepper = GlassStepper(5, 0, 10, 1, parent)
		stepper.setGeometry(30, 30, 110, 34)
		stepper.show()
		_pump(app)
		values = []
		stepper.valueChanged.connect(values.append)
		stepper.increase()
		assert stepper.value() == 6 and values == [6]
		stepper.decrease()
		assert stepper.value() == 5 and values[-1] == 5
		QTest.mouseClick(stepper, Qt.MouseButton.LeftButton, pos=QPoint(22, 17))
		assert stepper.value() == 4
		QTest.mouseClick(stepper, Qt.MouseButton.LeftButton, pos=QPoint(85, 17))
		assert stepper.value() == 5
		stepper.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(stepper, Qt.Key.Key_Up)
		assert stepper.value() == 6
		QTest.keyClick(stepper, Qt.Key.Key_Home)
		assert stepper.value() == 0
		QTest.keyClick(stepper, Qt.Key.Key_End)
		assert stepper.value() == 10
		stepper.setValue(99)
		assert stepper.value() == 10
	finally:
		parent.close()


def test_input_keyboard_focus_clear_trailing_and_sizes(app):
	parent = Backdrop()
	parent.resize(500, 240)
	parent.show()
	_pump(app)
	try:
		edit = GlassLineEdit(parent)
		edit.setGeometry(30, 30, 220, 36)
		edit.show()
		search = GlassSearchField(parent, size='lg')
		search.setGeometry(30, 90, 280, 40)
		search.show()
		small = GlassSearchField(parent, size='sm')
		small.show()
		medium = GlassSearchField(parent, size='md')
		medium.show()
		_pump(app)
		assert (small.height(), medium.height(), search.height()) == (28, 32, 40)
		assert edit.controlSize() is None and edit.height() == 36
		# A mouse click focuses without the keyboard ring; keyboard focus shows it.
		QTest.mouseClick(search, Qt.MouseButton.LeftButton, pos=QPoint(80, 20))
		_pump(app)
		assert search.hasFocus() and search._keyboardFocus is False
		assert not search.style()._isFocused(search, None)
		search.clearFocus()
		search.setFocus(Qt.FocusReason.TabFocusReason)
		_pump(app)
		assert search._keyboardFocus is True and search.style()._isFocused(search, None)
		# Search has a working clear button and placeholder.
		assert search.placeholderText() == 'Search' and search.isClearButtonEnabled()
		search.setText('graph'); _pump(app)
		assert search.text() == 'graph'
		search.clear()
		assert search.text() == ''
		# Trailing widget lands at the field's far end and text margins leave room.
		trailing = GlassPushButton('Go')
		trailing.setFixedSize(34, 24)
		search.setTrailingWidget(trailing)
		search.resize(300, 40)
		_pump(app)
		assert trailing.parentWidget() is search and trailing.geometry().right() >= 287
		assert search.textMargins().right() >= 26
		edit.setTrailingWidget(trailing)
		assert edit.trailingWidget() is trailing and trailing.parentWidget() is edit
	finally:
		parent.close()


def test_menu_morph_open_close_escape_and_focus(app):
	parent = Backdrop()
	parent.resize(520, 420)
	parent.show()
	_pump(app)
	trigger = GlassPushButton('More', parent)
	trigger.setGeometry(80, 60, 90, 36)
	menu = GlassMenu(parent)
	menu.setTrigger(trigger)
	menu.addAction('Copy')
	menu.addAction('Paste')
	menu.addAction('Select all')
	menu.popup(parent.mapToGlobal(QPoint(80, 100)))
	_pump(app)
	try:
		assert menu.isVisible() and menu.triggerWidget() is trigger
		assert menu.activeAction() is menu.actions()[0]
		base = None
		menu.advanceMenu(16.0)
		assert 0.0 < menu.morphProgress() < 1.0
		for _ in range(160):
			menu.advanceMenu(16.0)
		assert menu.morphProgress() == pytest.approx(1.0, abs=1e-3)
		base = menu.geometry()
		assert base.width() > 0 and base.height() > 0
		# Escape closes through the shorter close spring and hides when settled.
		QTest.keyClick(menu, Qt.Key.Key_Escape)
		assert menu._menuMotion.leaving
		for _ in range(200):
			menu.advanceMenu(16.0)
		assert not menu.isVisible()
		# Trigger widget geometry feeds the layout.
		mid = motion.MenuMorph()
		mid.spring.set(0.35, instant=True)
		layout = mid.layout(trigger.width(), trigger.height(), 220.0, 150.0, 14.0, trailing=True)
		assert 0.0 < layout['inset'] <= 1.0 and layout['lean'] != 0.0
	finally:
		menu.close()
		parent.close()


def test_dialog_animation_scrim_dismiss_and_escape(app):
	parent = Backdrop()
	parent.resize(560, 420)
	parent.show()
	_pump(app)
	dialog = GlassDialog(parent, 'Glass dialog', radius=24)
	dialog.setGeometry(100, 80, 300, 180)
	dialog.show()
	_pump(app)
	try:
		assert dialog.isDismissible() and dialog.dialogProgress() < 1.0
		assert dialog.dialogScale() < 1.0
		assert dialog.scrimWidget() is not None
		for _ in range(10):
			dialog.advanceDialog(16.0)
		mid = dialog.dialogProgress()
		assert 0.0 < mid < 1.0
		assert dialog.scrimOpacity() == pytest.approx(min(1.0, mid), abs=1e-3)
		for _ in range(120):
			dialog.advanceDialog(16.0)
		assert dialog.dialogProgress() == pytest.approx(1.0, abs=1e-3)
		assert dialog.dialogScale() == pytest.approx(1.0, abs=1e-3)
		image = dialog.grab().toImage()
		assert image.pixelColor(image.width() // 2, image.height() // 2).alpha() == 255
		assert dialog.scrimOpacity() == pytest.approx(1.0, abs=1e-3)
		# Escape asks to close; the spring shrinks it away before it hides.
		QTest.keyClick(dialog, Qt.Key.Key_Escape)
		assert dialog._closing and dialog.isVisible()
		for _ in range(160):
			dialog.advanceDialog(16.0)
		assert not dialog.isVisible() and not dialog._closing
		# A non-dismissible dialog ignores Escape and reject.
		alert = GlassDialog(parent, 'Must answer', dismissible=False, animated=False)
		alert.setGeometry(120, 100, 260, 150)
		alert.show()
		_pump(app)
		try:
			assert not alert.isDismissible()
			QTest.keyClick(alert, Qt.Key.Key_Escape)
			alert.reject()
			_pump(app)
			assert alert.isVisible()
		finally:
			alert.close()
	finally:
		dialog.close()
		parent.close()


def test_sheet_drag_snap_flick_close_and_scrim(app):
	parent = Backdrop()
	parent.resize(600, 600)
	parent.show()
	_pump(app)
	sheet = GlassSheet(parent, snap_points=(0.3, 0.65), active=0)
	sheet.open()
	_pump(app)
	try:
		assert sheet.isOpen() and sheet.isVisible()
		physics = sheet.sheetPhysics()
		assert physics is not None and len(sheet.snapPoints()) == 2
		assert sheet.scrimWidget() is not None
		sheet.advanceSheet(16.0)
		for _ in range(120):
			sheet.advanceSheet(16.0)
		assert sheet.activeIndex() == 0 and physics.value == pytest.approx(physics.rests[0], abs=1.0)
		start_y = sheet.y()
		assert sheet.height() > 0 and start_y > 0
		# Drag up enough to snap to the taller point.
		QTest.mousePress(sheet, Qt.MouseButton.LeftButton, pos=QPoint(120, 300))
		QTest.mouseMove(sheet, QPoint(120, 60))
		QTest.mouseRelease(sheet, Qt.MouseButton.LeftButton, pos=QPoint(120, 60))
		assert sheet.activeIndex() == 1
		for _ in range(120):
			sheet.advanceSheet(16.0)
		assert sheet.y() < start_y
		assert physics.value == pytest.approx(0.0, abs=1.0)
		# Keyboard moves between snaps; Escape dismisses.
		sheet.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(sheet, Qt.Key.Key_Down)
		assert sheet.activeIndex() == 0
		QTest.keyClick(sheet, Qt.Key.Key_Up)
		assert sheet.activeIndex() == 1
		QTest.keyClick(sheet, Qt.Key.Key_Escape)
		for _ in range(140):
			sheet.advanceSheet(16.0)
		assert not sheet.isVisible() and not sheet.isOpen()
		# A downward drag past the close threshold closes, and a non-dismissible sheet refuses.
		sheet.open()
		_pump(app)
		for _ in range(120):
			sheet.advanceSheet(16.0)
		QTest.mousePress(sheet, Qt.MouseButton.LeftButton, pos=QPoint(120, 20))
		QTest.mouseMove(sheet, QPoint(120, 380))
		QTest.mouseRelease(sheet, Qt.MouseButton.LeftButton, pos=QPoint(120, 380))
		for _ in range(160):
			sheet.advanceSheet(16.0)
		assert not sheet.isVisible() and not sheet.isOpen()
		locked = GlassSheet(parent, snap_points=(0.4,), dismissible=False)
		locked.open()
		_pump(app)
		try:
			locked.close()
			assert locked.isOpen()
		finally:
			locked.setDismissible(True)
			locked.close()
			for _ in range(140):
				locked.advanceSheet(16.0)
	finally:
		sheet.setDismissible(True)
		sheet.close()
		for _ in range(140):
			sheet.advanceSheet(16.0)
		parent.close()


def test_toolbar_title_spacer_keyboard_and_sidebar(app):
	parent = Backdrop()
	parent.resize(700, 420)
	parent.show()
	_pump(app)
	try:
		bar = GlassToolBar(parent)
		bar.setGeometry(30, 30, 460, 46)
		title = bar.addTitle('Files', '12 items')
		first = bar.addAction('Open')
		second = bar.addAction('Save')
		third = bar.addAction('Share')
		spacer = bar.addSpacer()
		bar.show()
		_pump(app)
		assert title.title() == 'Files' and title.subtitle() == '12 items'
		assert spacer.sizePolicy().horizontalPolicy() == bar.sizePolicy().horizontalPolicy() or spacer.sizePolicy().horizontalPolicy().name == 'Expanding'
		bar.setTitle('Files', '13 items')
		assert title.subtitle() == '13 items'
		buttons = bar._toolButtons()
		assert len(buttons) >= 3
		buttons[0].setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(buttons[0], Qt.Key.Key_Right)
		assert buttons[1].hasFocus()
		QTest.keyClick(buttons[1], Qt.Key.Key_End)
		assert buttons[-1].hasFocus()
		QTest.keyClick(buttons[-1], Qt.Key.Key_Home)
		assert buttons[0].hasFocus()
		# Sidebar rows share selection, arrows and collapse.
		sidebar = GlassSidebar(parent, radius=18)
		sidebar.setGeometry(30, 110, 260, 180)
		rows = [sidebar.addRow('Inbox', '12 conversations', badge='3', selected=True),
				sidebar.addRow('Drafts', '4 saved'), sidebar.addRow('Sent')]
		sidebar.show()
		_pump(app)
		changes = []
		sidebar.currentChanged.connect(changes.append)
		sidebar.setFocus(Qt.FocusReason.TabFocusReason)
		QTest.keyClick(sidebar, Qt.Key.Key_Down)
		assert sidebar.currentIndex() == 1 and rates_selected(rows, 1)
		QTest.keyClick(sidebar, Qt.Key.Key_End)
		assert sidebar.currentIndex() == 2
		QTest.keyClick(sidebar, Qt.Key.Key_Home)
		assert sidebar.currentIndex() == 0
		assert changes == [1, 2, 0]
		collapsed = []
		sidebar.collapsedChanged.connect(collapsed.append)
		sidebar.setCollapsed(True)
		assert sidebar.isCollapsed() and sidebar.width() == 52 and all(row.isHidden() for row in rows)
		sidebar.setCollapsed(False)
		assert not sidebar.isCollapsed() and sidebar.width() == 260 and all(not row.isHidden() for row in rows)
		assert collapsed == [True, False]
		QTest.mouseClick(rows[1], Qt.MouseButton.LeftButton, pos=QPoint(15, 15))
		_pump(app)
		assert sidebar.currentIndex() == 1
	finally:
		parent.close()


def rates_selected(rows, index):
	return all(row.isSelected() == (i == index) for i, row in enumerate(rows))


def test_progress_indeterminate_spinner_and_extra_press(app):
	parent = Backdrop()
	parent.resize(480, 240)
	parent.show()
	_pump(app)
	try:
		progress = GlassProgressBar(parent)
		progress.setGeometry(30, 30, 220, 26)
		progress.setRange(0, 0)
		progress.show()
		_pump(app)
		assert progress.isIndeterminate()
		phase = progress.progressPhase()
		progress.advanceProgress(240.0)
		assert progress.progressPhase() != phase
		progress.setRange(0, 100)
		progress.setValue(50)
		assert not progress.isIndeterminate() and progress.value() == 50
		spinner = GlassSpinner(parent, 32)
		spinner.setGeometry(290, 28, 32, 32)
		spinner.show()
		_pump(app)
		assert len(spinner.spokes()) == 8 and len(set(spinner.spokes())) > 1
		before = spinner._angle
		spinner.advance()
		assert spinner._angle != before and len(set(spinner.spokes())) >= 4
		# Color swatch growth and list row press emit on release.
		swatch = GlassColorSwatch('#ff6b8a', parent)
		swatch.setGeometry(30, 90, 44, 44)
		swatch.show()
		row = GlassListRow(parent, selected=False)
		row.setGeometry(100, 90, 180, 40)
		row.show()
		_pump(app)
		swatch_events = []
		swatch.clicked.connect(lambda: swatch_events.append(True))
		QTest.mousePress(swatch, Qt.MouseButton.LeftButton, pos=QPoint(22, 22))
		for _ in range(3):
			swatch.advancePress(16.0)
		assert swatch.pressProgress()[0] > 1.01
		QTest.mouseRelease(swatch, Qt.MouseButton.LeftButton, pos=QPoint(22, 22))
		assert swatch.isChecked() and swatch_events == [True]
		row_events = []
		row.clicked.connect(lambda: row_events.append(True))
		QTest.mousePress(row, Qt.MouseButton.LeftButton, pos=QPoint(40, 20))
		for _ in range(3):
			row.advancePress(16.0)
		assert row.pressProgress()[0] > 1.005
		QTest.mouseRelease(row, Qt.MouseButton.LeftButton, pos=QPoint(40, 20))
		assert row_events == [True]
		# Settings-style check box press grows its indicator face.
		check = GlassCheckBox('Sync', parent)
		check.setGeometry(30, 150, 120, 32)
		check.show()
		_pump(app)
		QTest.mousePress(check, Qt.MouseButton.LeftButton, pos=QPoint(12, 16))
		for _ in range(4):
			check.advancePress(16.0)
		assert check.pressProgress()[0] > 1.0
		QTest.mouseRelease(check, Qt.MouseButton.LeftButton, pos=QPoint(12, 16))
		assert check.isChecked()
	finally:
		parent.close()


def test_popover_animated_show_and_hide(app):
	parent = Backdrop()
	parent.resize(420, 260)
	parent.show()
	_pump(app)
	popover = GlassPopover(parent, radius=18)
	popover.setGeometry(60, 60, 240, 120)
	popover.showAnimated()
	_pump(app)
	try:
		assert popover.isVisible() and popover.popoverProgress() < 1.0
		for _ in range(10):
			popover.advancePopover(16.0)
		assert 0.0 < popover.popoverProgress() < 1.0
		for _ in range(120):
			popover.advancePopover(16.0)
		assert popover.popoverProgress() == pytest.approx(1.0, abs=1e-3)
		popover.hideAnimated()
		for _ in range(160):
			popover.advancePopover(16.0)
		assert not popover.isVisible()
	finally:
		popover.close()
		parent.close()
