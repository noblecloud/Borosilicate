"""GPU-hosted glass controls: `GlassSurface` registers control faces as panes on the GPU tier.

The host tests need a window platform with `QRhiWidget` (the offscreen platform has no GPU tier) and skip with
that reason. The CPU fallback tests run everywhere.
"""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage, QLinearGradient, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

import borosilicate
from borosilicate import GlassStyle, GlassSurface, GlassView
from borosilicate import rhi
from borosilicate.controls import (DEFAULT_GLASS, GlassCard, GlassCheckBox, GlassComboBox, GlassDialog,
                                   GlassGroupBox, GlassLineEdit, GlassListWidget, GlassMenu, GlassPopover,
                                   GlassProgressBar, GlassPushButton, GlassRadioButton, GlassSearchField,
                                   GlassSegmentedControl, GlassSlider, GlassSwitch, GlassTabWidget, GlassToolBar,
                                   GlassToolButton)
from borosilicate.widgets import imageToArray

GLASS = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.12}
W, H = 860, 560


class _SelfPainted(QWidget):
	"""A custom widget that calls `GlassStyle.paintWidgetGlass` itself instead of going through `PE_Widget`."""

	def __init__(self, parent=None):
		super().__init__(parent)
		self.setProperty('glass', GLASS)
		self.setProperty('_glassSelfPaint', True)
		self.setStyle(GlassStyle())

	def paintEvent(self, event):
		painter = QPainter(self)
		self.style().paintWidgetGlass(self, painter)
		painter.setPen(QColor('#ffffff'))
		painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'Self')
		painter.end()


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _backdrop() -> QImage:
	image = QImage(W, H, QImage.Format.Format_RGB32)
	painter = QPainter(image)
	gradient = QLinearGradient(0, 0, W, H)
	gradient.setColorAt(0.0, QColor('#1450a0'))
	gradient.setColorAt(0.5, QColor('#c0308a'))
	gradient.setColorAt(1.0, QColor('#f2c000'))
	painter.fillRect(0, 0, W, H, gradient)
	painter.fillRect(0, 250, W, 36, QColor('#20c997'))
	painter.fillRect(650, 0, 210, H, QColor('#7a1fa0'))
	for x in range(0, W, 40):
		painter.fillRect(x, 0, 8, H, QColor(255, 255, 255, 45))
	painter.end()
	return image


def _pump(app, rounds: int = 8):
	for _ in range(rounds):
		app.processEvents()


def _need_rhi(app):
	if app.platformName().lower() in ('offscreen', 'minimal') or not rhi.RhiGround.available():
		pytest.skip('GPU host tests need a window platform with QRhiWidget (offscreen has no GPU tier)')


def _surface(app, build=None, *, tier='rhi', use_gpu=True):
	view = GlassSurface(use_gpu=use_gpu, gpu_tier=tier)
	view.resize(W, H)
	view.setBackdrop(_backdrop())
	if build is not None:
		build(view)
	view.show()
	_pump(app)
	if tier == 'rhi' and use_gpu and view.gpu_tier != 'rhi':
		failure = view._gpu_failure or 'unknown'
		view.close()
		view.deleteLater()
		app.processEvents()
		pytest.skip(f'GPU host tests need the RHI tier: {failure}')
	return view


def _close(app, view):
	view.close()
	view.deleteLater()
	_pump(app, 4)


def _pane(view, widget, slot='panel'):
	for entry in view._hostFaces.values():
		if entry['widget'] is widget and entry['slot'] == slot:
			return entry['pane']
	raise AssertionError(f'no hosted face {slot!r} for {type(widget).__name__}; have {_slots(view, widget)}')


def _slots(view, widget):
	return [entry['slot'] for entry in view._hostFaces.values() if entry['widget'] is widget]


def _has_face(view, widget, slot='panel'):
	return any(entry['widget'] is widget and entry['slot'] == slot for entry in view._hostFaces.values())


def _grab(view) -> np.ndarray:
	return imageToArray(view.grabImage())


def _changed(before, after, x0=0, y0=0, x1=None, y1=None) -> int:
	x1 = before.shape[1] if x1 is None else x1
	y1 = before.shape[0] if y1 is None else y1
	a = before[y0:y1, x0:x1]
	b = after[y0:y1, x0:x1]
	return int((np.abs(a - b).max(axis=2) > 3.0 / 255.0).sum())


# --- CPU fallback (runs on every platform) --------------------------------------------------------------------


def test_glass_surface_export_and_cpu_fallback(app):
	assert 'GlassSurface' in borosilicate.__all__
	assert borosilicate.GlassSurface is GlassSurface
	state = {}

	def build(view):
		button = GlassPushButton('Open', view)
		button.setGeometry(60, 50, 140, 40)
		card = GlassCard(view, 'Glass card', radius=18)
		card.setGeometry(60, 120, 240, 110)
		card.body().addWidget(QLabel('Body text', card))
		state['button'] = button
		state['card'] = card

	view = _surface(app, build, use_gpu=False)
	try:
		assert view.gpu_tier == 'cpu' and not view.gpu_active
		assert view._hostFaces == {} and view.panes == []
		button = state['button']
		before = _grab(view)
		button.setGlass('off')
		button.update()
		_pump(app)
		after = _grab(view)
		# the CPU GlassStyle face is painted on the widget itself, with no GPU panes
		assert _changed(before, after, 50, 40, 210, 100) >= 400
		assert view._hostFaces == {}
	finally:
		_close(app, view)

	cpu = GlassSurface(gpu_tier='cpu')
	assert cpu.gpu_tier == 'cpu' and not cpu.gpu_active
	cpu.deleteLater()


def test_glass_surface_auto_falls_back_to_cpu_without_gpu(app):
	if app.platformName().lower() not in ('offscreen', 'minimal'):
		pytest.skip('only checks the automatic CPU fallback on the offscreen platform')
	state = {}

	def build(view):
		button = GlassPushButton('Open', view)
		button.setGeometry(40, 30, 130, 40)
		state['button'] = button

	view = _surface(app, build, tier=None)
	try:
		assert view.gpu_tier == 'cpu' and not view.gpu_active
		assert view._hostFaces == {} and view.panes == []
		button = state['button']
		on = _grab(view)
		button.setGlass('off')
		button.update()
		_pump(app)
		off = _grab(view)
		assert _changed(on, off, 30, 20, 180, 80) >= 300
	finally:
		_close(app, view)


def test_cpu_view_clips_panes_outside_the_view(app):
	view = GlassView(use_gpu=False)
	view.resize(200, 150)
	view.setBackdrop(_backdrop().copy(0, 0, 200, 150))
	view.addPane(QRectF(50, 100, 120, 100), GLASS, radius=20)
	view.addPane(QRectF(320, 320, 80, 80), GLASS, radius=16)
	view.show()
	_pump(app)
	try:
		image = view.grabImage()
		assert (image.width(), image.height()) == (200, 150)
		assert view._cpuGround is not None
	finally:
		_close(app, view)


# --- GPU host tests (need a window platform with QRhiWidget) ---------------------------------------------------


def test_rhi_surface_hosts_control_faces(app, monkeypatch):
	_need_rhi(app)
	state = {}

	def build(view):
		inputs = GlassLineEdit(view)
		inputs.setPlaceholderText('Name')
		inputs.setGeometry(330, 30, 160, 40)
		search = GlassSearchField(view)
		search.setGeometry(500, 30, 200, 40)
		combo = GlassComboBox(view)
		combo.addItems(['Thin', 'Frosted'])
		combo.setGeometry(710, 30, 130, 40)
		button = GlassPushButton('Glass', view)
		button.setGeometry(40, 30, 120, 40)
		tool = GlassToolButton(view)
		tool.setText('Tool')
		tool.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
		tool.setGeometry(170, 30, 90, 40)
		check = GlassCheckBox('Sync', view)
		check.setGeometry(40, 90, 120, 32)
		check.setChecked(True)
		radio = GlassRadioButton('Fast', view)
		radio.setGeometry(170, 90, 120, 32)
		radio.setChecked(True)
		switch = GlassSwitch(view, checked=True)
		switch.setGeometry(300, 92, 52, 30)
		segmented = GlassSegmentedControl(['Day', 'Week', 'Month'], 1, view)
		segmented.setGeometry(370, 90, 260, 36)
		slider = GlassSlider(Qt.Orientation.Horizontal, view)
		slider.setGeometry(40, 140, 260, 36)
		slider.setValue(60)
		progress = GlassProgressBar(view)
		progress.setGeometry(320, 144, 220, 28)
		progress.setValue(65)
		toolbar = GlassToolBar(view)
		toolbar.setGeometry(560, 134, 270, 46)
		toolbar.addAction('Open')
		toolbar.addAction('Save')
		popover = GlassPopover(view, radius=18)
		popover.setGeometry(40, 200, 280, 110)
		layout = QVBoxLayout(popover)
		layout.setContentsMargins(14, 12, 14, 12)
		inner = GlassPushButton('Inner', popover)
		layout.addWidget(inner)
		card = GlassCard(view, 'Card', radius=18)
		card.setGeometry(340, 200, 220, 120)
		card.body().addWidget(QLabel('Card body', card))
		tabs = GlassTabWidget(view)
		tabs.setGeometry(580, 200, 250, 150)
		for name in ('One', 'Two', 'Three'):
			tabs.addTab(QWidget(), name)
		listing = GlassListWidget(view)
		listing.setGeometry(40, 340, 250, 140)
		for name in ('Inbox', 'Drafts', 'Sent', 'Archive'):
			listing.addItem(name)
			listing.item(listing.count() - 1).setSizeHint(QSize(0, 30))
		listing.setCurrentRow(1)
		group = GlassGroupBox('Group', view)
		group.setGeometry(320, 350, 200, 110)
		groupLayout = QVBoxLayout(group)
		groupLayout.addWidget(GlassCheckBox('Nested', group))
		selfpainted = _SelfPainted(view)
		selfpainted.setGeometry(560, 370, 150, 48)
		view.addPane(QRectF(20, 20, 820, 130), GLASS, radius=24, name='backdrop-panel')
		state.update(button=button, tool=tool, edit=inputs, search=search, combo=combo, check=check, radio=radio,
		             switch=switch, segmented=segmented, slider=slider, progress=progress, toolbar=toolbar,
		             popover=popover, inner=inner, card=card, tabs=tabs, listing=listing, group=group,
		             selfpainted=selfpainted)

	view = _surface(app, build)
	try:
		assert view.gpu_tier == 'rhi' and view.gpu_active
		button = state['button']
		# every control with the glass property has pane(s) hosted on the GPU view
		for key in ('button', 'tool', 'edit', 'search', 'combo', 'card', 'popover', 'toolbar', 'group', 'tabs',
		            'selfpainted'):
			widget = state[key]
			assert _has_face(view, widget), f'{type(widget).__name__} has no hosted face'
		assert _has_face(view, state['check'], 'indicator')
		assert _has_face(view, state['radio'], 'indicator')
		assert _has_face(view, state['switch'])
		assert _has_face(view, state['segmented'])
		for slot in ('groove', 'fill', 'handle'):
			assert _has_face(view, state['slider'], slot), slot
		for slot in ('track', 'fill'):
			assert _has_face(view, state['progress'], slot), slot
		for index in range(3):
			assert _has_face(view, state['tabs'].tabBar(), ('tab', index)), index
		assert _has_face(view, state['listing'], ('row', 1))
		assert _has_face(view, state['inner'])

		# pane rectangles map widget-local rects into view coordinates
		pane = _pane(view, button)
		origin = button.mapTo(view, QPoint(0, 0))
		assert pane.rect == QRectF(origin.x(), origin.y(), button.width(), button.height())
		inner_pane = _pane(view, state['inner'])
		inner_origin = state['inner'].mapTo(view, QPoint(0, 0))
		assert inner_pane.rect == QRectF(inner_origin.x(), inner_origin.y(), state['inner'].width(),
		                                 state['inner'].height())
		assert inner_pane.rect.x() > state['popover'].x()

		# user panes draw below hosted faces; parents draw below their children
		user_pane = view.panes[0]
		assert user_pane.name == 'backdrop-panel'
		assert view.panes.index(user_pane) < view.panes.index(_pane(view, state['popover']))
		assert view.panes.index(_pane(view, state['popover'])) < view.panes.index(inner_pane)

		# the controls took the GPU path: the CPU face builder is never called for them
		original = GlassStyle._drawFace

		def boom(self, *args, **kwargs):
			raise AssertionError('CPU face rendered for a hosted control')

		monkeypatch.setattr(GlassStyle, '_drawFace', boom)
		_pump(app)
		view.grabImage()
		monkeypatch.setattr(GlassStyle, '_drawFace', original)

		# foreground text still paints over the GPU panes
		text_button = state['button']
		text_button.setText('')
		text_button.update()
		_pump(app)
		blank = _grab(view)
		text_button.setText('Glass')
		text_button.update()
		_pump(app)
		labelled = _grab(view)
		box = QRectF(text_button.mapTo(view, QPoint(0, 0)), text_button.size())
		assert _changed(blank, labelled, int(box.x()), int(box.y()), int(box.right()), int(box.bottom())) >= 30

		# turning glass off removes the hosted pane and the region shows the backdrop
		image_on = _grab(view)
		text_button.setGlass('off')
		text_button.update()
		_pump(app)
		assert not _has_face(view, text_button)
		image_off = _grab(view)
		region = QRectF(origin.x(), origin.y(), button.width(), button.height())
		changed = _changed(image_on, image_off, int(region.x()), int(region.y()), int(region.right()),
		                   int(region.bottom()))
		assert changed >= 300, changed
		text_button.setProperty('glass', GLASS)
		text_button.update()
		_pump(app)
		assert _has_face(view, text_button)
	finally:
		_close(app, view)


def test_rhi_surface_states_sync_and_cleanup(app):
	_need_rhi(app)
	state = {}

	def build(view):
		button = GlassPushButton('Press', view)
		button.setGeometry(40, 30, 130, 40)
		check = GlassCheckBox('Check', view)
		check.setGeometry(40, 90, 120, 32)
		slider = GlassSlider(Qt.Orientation.Horizontal, view)
		slider.setGeometry(200, 90, 220, 36)
		slider.setValue(20)
		progress = GlassProgressBar(view)
		progress.setGeometry(460, 94, 220, 28)
		progress.setValue(50)
		tabs = GlassTabWidget(view)
		tabs.setGeometry(40, 150, 330, 170)
		for name in ('One', 'Two', 'Three'):
			tabs.addTab(QWidget(), name)
		listing = GlassListWidget(view)
		listing.setGeometry(400, 150, 240, 160)
		for name in ('A', 'B', 'C'):
			listing.addItem(name)
			listing.item(listing.count() - 1).setSizeHint(QSize(0, 30))
		listing.setCurrentRow(0)
		popover = GlassPopover(view, radius=16)
		popover.setGeometry(40, 350, 260, 100)
		inner = GlassPushButton('Inner', popover)
		inner.setGeometry(20, 20, 120, 40)
		state.update(button=button, check=check, slider=slider, progress=progress, tabs=tabs, listing=listing,
		             popover=popover, inner=inner)

	view = _surface(app, build)
	try:
		assert view.gpu_tier == 'rhi'
		button = state['button']
		pane = _pane(view, button)
		base_tint = pane.style.tintAmount
		base = _grab(view)

		# hover modulates the pane face
		app.sendEvent(button, QEnterEvent(QPointF(10.0, 10.0), QPointF(10.0, 10.0), QPointF(10.0, 10.0)))
		app.sendEvent(button, QEvent(QEvent.Type.HoverEnter))
		_pump(app)
		hovered = pane.style.tintAmount
		assert hovered > base_tint
		hover_image = _grab(view)
		assert _changed(base, hover_image, button.x(), button.y(), button.x() + button.width(),
		                button.y() + button.height()) > 50

		# press deepens the face and release returns to the hover state
		QTest.mousePress(button, Qt.MouseButton.LeftButton, pos=QPoint(60, 20))
		_pump(app)
		pressed = pane.style.tintAmount
		assert pressed > hovered
		pressed_image = _grab(view)
		assert _changed(hover_image, pressed_image) > 100
		QTest.mouseRelease(button, Qt.MouseButton.LeftButton, pos=QPoint(60, 20))
		_pump(app)
		assert pane.style.tintAmount < pressed
		app.sendEvent(button, QEvent(QEvent.Type.HoverLeave))
		app.sendEvent(button, QEvent(QEvent.Type.Leave))
		_pump(app)
		assert pane.style.tintAmount == pytest.approx(base_tint)

		# focus ring draws on the widget over the GPU face
		view.setFocus()
		button.clearFocus()
		_pump(app)
		unfocused = _grab(view)
		button.setFocus()
		_pump(app)
		assert button.hasFocus()
		focused = _grab(view)
		assert _changed(unfocused, focused, button.x(), button.y(), button.x() + button.width(),
		                button.y() + button.height()) > 100

		# checked state updates the checkbox indicator face
		check = state['check']
		indicator = _pane(view, check, 'indicator')
		unchecked_key = indicator.style.key()
		before_check = _grab(view)
		check.click()
		_pump(app)
		assert check.isChecked() and indicator.style.key() != unchecked_key
		after_check = _grab(view)
		assert _changed(before_check, after_check, check.x(), check.y(), check.x() + check.width(),
		                check.y() + check.height()) > 30

		# slider and progress fill faces follow their values
		slider = state['slider']
		fill = _pane(view, slider, 'fill')
		start_width = fill.rect.width()
		slider.setValue(85)
		_pump(app)
		assert _pane(view, slider, 'fill').rect.width() > start_width
		slider.setValue(0)
		_pump(app)
		assert not _has_face(view, slider, 'fill')
		slider.setValue(50)
		_pump(app)
		assert _has_face(view, slider, 'fill')
		progress = state['progress']
		progress.setValue(0)
		_pump(app)
		assert not _has_face(view, progress, 'fill')
		progress.setValue(75)
		_pump(app)
		assert _has_face(view, progress, 'fill')
		assert _pane(view, progress, 'fill').rect.width() > _pane(view, progress, 'track').rect.width() * 0.5

		# tab faces swap their selected modulation; removed tabs are pruned
		tabs = state['tabs']
		bar = tabs.tabBar()
		first_tab = _pane(view, bar, ('tab', 0))
		second_tab = _pane(view, bar, ('tab', 1))
		first_tint = first_tab.style.tintAmount
		second_tint = second_tab.style.tintAmount
		assert first_tint > second_tint
		tabs.setCurrentIndex(1)
		_pump(app)
		first_after = _pane(view, bar, ('tab', 0)).style.tintAmount
		second_after = _pane(view, bar, ('tab', 1)).style.tintAmount
		assert second_after > first_after
		tabs.removeTab(2)
		_pump(app, 10)
		assert not _has_face(view, bar, ('tab', 2))

		# list selection moves the row pill and prunes the previous row
		listing = state['listing']
		assert _has_face(view, listing, ('row', 0)) and not _has_face(view, listing, ('row', 2))
		listing.setCurrentRow(2)
		_pump(app, 10)
		assert _has_face(view, listing, ('row', 2)) and not _has_face(view, listing, ('row', 0))
		row_pane = _pane(view, listing, ('row', 2))
		row_rect = listing.visualRect(listing.model().index(2, 0))
		assert row_rect.isValid() and row_pane.rect.center().y() == pytest.approx(
			listing.mapTo(view, row_rect.center()).y(), abs=2.0)

		# geometry changes on an ancestor move nested faces with the widget
		inner = state['inner']
		popover = state['popover']
		inner_pane = _pane(view, inner)
		before_x, before_y = inner_pane.rect.x(), inner_pane.rect.y()
		popover.move(popover.x() + 17, popover.y() + 13)
		_pump(app)
		assert inner_pane.rect.x() == pytest.approx(before_x + 17, abs=0.5)
		assert inner_pane.rect.y() == pytest.approx(before_y + 13, abs=0.5)

		# hide and show toggle pane visibility
		button.hide()
		_pump(app)
		assert pane.visible is False
		button.show()
		_pump(app)
		assert pane.visible is True

		# deleting a control removes its faces and panes
		count_before = len(view._hostFaces)
		inner.deleteLater()
		QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
		_pump(app, 10)
		assert not any(entry['widget'] is inner for entry in view._hostFaces.values())
		assert len(view._hostFaces) < count_before
	finally:
		_close(app, view)


def test_glass_surface_and_plain_glassview_host_controls(app):
	_need_rhi(app)
	state = {}

	def build(view):
		button = GlassPushButton('Go', view)
		button.setGeometry(40, 30, 120, 40)
		state['button'] = button

	view = _surface(app, build)
	try:
		assert isinstance(view, GlassSurface) and view.gpu_tier == 'rhi'
		assert _has_face(view, state['button'])
	finally:
		_close(app, view)

	view2 = GlassView(gpu_tier='rhi', interactive=False)
	view2.resize(400, 240)
	view2.setBackdrop(_backdrop().copy(0, 0, 400, 240))
	button2 = GlassPushButton('Go', view2)
	button2.setGeometry(30, 30, 120, 40)
	view2.show()
	_pump(app)
	try:
		if view2.gpu_tier != 'rhi':
			pytest.skip(f'RHI tier could not start: {view2._gpu_failure or "unknown"}')
		assert view2.gpu_active and _has_face(view2, button2)
	finally:
		_close(app, view2)


def test_rhi_surface_top_level_windows_keep_cpu_glass(app):
	_need_rhi(app)
	state = {}

	def build(view):
		button = GlassPushButton('Menu', view)
		button.setGeometry(60, 60, 100, 36)
		state['button'] = button

	view = _surface(app, build)
	try:
		assert view.gpu_tier == 'rhi'
		dialog = GlassDialog(view, 'Glass dialog', radius=20)
		dialog.resize(320, 190)
		layout = QVBoxLayout(dialog)
		layout.setContentsMargins(22, 20, 22, 20)
		layout.addWidget(QLabel('Glass dialog', dialog))
		layout.addWidget(GlassPushButton('Close', dialog))
		dialog.move(view.mapToGlobal(QPoint(220, 150)))
		dialog.show()
		_pump(app)
		try:
			assert isinstance(dialog.style(), GlassStyle)
			# top-level windows are separate windows: nothing inside them is hosted on the surface
			assert not any(entry['widget'].window() is dialog for entry in view._hostFaces.values())
			image = dialog.grab().toImage()
			dpr = dialog.devicePixelRatioF() or 1.0
			corner = image.pixelColor(1, 1)
			assert corner.alpha() < 40
			sample = image.pixelColor(int(image.width() - 16 * dpr), int(36 * dpr))
			assert sample.alpha() == 255
			# the CPU fallback grounds the dialog on the GPU surface's backdrop, not a flat grey palette
			channels = (sample.red(), sample.green(), sample.blue())
			assert max(channels) - min(channels) > 18, channels
		finally:
			dialog.close()
			dialog.deleteLater()
			_pump(app, 4)

		menu = GlassMenu(view)
		menu.addAction('Copy')
		menu.addAction('Paste')
		menu.addSeparator()
		menu.addAction('Select all')
		menu.popup(view.mapToGlobal(QPoint(60, 110)))
		_pump(app)
		try:
			image = menu.grab().toImage()
			dpr = menu.devicePixelRatioF() or 1.0
			corner = image.pixelColor(1, 1)
			assert corner.alpha() < 40
			sample = image.pixelColor(int(image.width() - 6 * dpr), int(image.height() // 2))
			assert sample.alpha() == 255
			channels = (sample.red(), sample.green(), sample.blue())
			assert max(channels) - min(channels) > 18, channels
		finally:
			menu.close()
			menu.deleteLater()
			_pump(app, 4)
	finally:
		_close(app, view)
