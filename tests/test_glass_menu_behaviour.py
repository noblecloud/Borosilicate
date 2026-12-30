"""Menu behaviour: the chosen row blinks, the action fires once, the close spring runs, the card grows from its trigger."""
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from borosilicate import motion
from borosilicate.controls import GlassComboBox, GlassMenu, GlassPushButton


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


class Backdrop(QWidget):
	def paintEvent(self, event):
		painter = QPainter(self)
		painter.fillRect(self.rect(), QColor('#4a5fc0'))
		painter.end()


def _pump(app, rounds=4):
	for _ in range(rounds):
		app.processEvents()


def _step(menu, total_ms, step=8.0):
	spent = 0.0
	while spent < total_ms:
		menu.advanceMenu(step)
		spent += step


def _open(app, trigger_geometry=(80, 60, 90, 36), names=('Copy', 'Paste', 'Select all')):
	parent = Backdrop()
	parent.resize(520, 420)
	parent.show()
	_pump(app)
	trigger = GlassPushButton('More', parent)
	trigger.setGeometry(*trigger_geometry)
	trigger.show()
	trigger.show()
	menu = GlassMenu(parent)
	menu.setTrigger(trigger)
	fired = []
	for name in names:
		action = menu.addAction(name)
		action.triggered.connect(lambda checked=False, n=name: fired.append(n))
	menu.popup(parent.mapToGlobal(QPoint(80, 100)))
	_pump(app)
	_step(menu, 1500)
	return parent, trigger, menu, fired


def _row(menu, index):
	return menu.actionGeometry(menu.actions()[index]).center()


def _click_row(menu, index):
	point = _row(menu, index)
	QTest.mouseMove(menu, point)
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)


def test_click_blinks_fires_once_then_closes_with_the_spring(app):
	parent, trigger, menu, fired = _open(app)
	try:
		assert menu.isVisible() and menu.morphRect() is None
		_click_row(menu, 1)
		# nothing fires or hides yet: the chosen row blinks off first
		assert fired == [] and menu.isVisible() and menu.isChoosing()
		assert menu.itemBlinkedOff(menu.actions()[1]) and not menu.itemBlinkedOff(menu.actions()[0])
		menu.advanceMenu(8.0)
		assert menu.itemBlinkedOff(menu.actions()[1])
		_step(menu, 64.0)
		assert not menu.itemBlinkedOff(menu.actions()[1]) and fired == []
		# a second click while it is choosing does nothing
		_click_row(menu, 2)
		_step(menu, 72.0)
		assert fired == ['Paste']
		assert menu._menuMotion.leaving and menu.isVisible()
		_click_row(menu, 0)
		_step(menu, 1500)
		assert not menu.isVisible()
		assert fired == ['Paste']
	finally:
		menu.close()
		parent.close()


def test_return_and_space_choose_like_a_click(app):
	for key in (Qt.Key.Key_Return, Qt.Key.Key_Space, Qt.Key.Key_Enter):
		parent, trigger, menu, fired = _open(app)
		try:
			menu.setActiveAction(menu.actions()[2])
			QTest.keyClick(menu, key)
			assert fired == [] and menu.isChoosing() and menu.itemBlinkedOff(menu.actions()[2])
			_step(menu, 200.0)
			assert fired == ['Select all']
			assert menu._menuMotion.leaving
			_step(menu, 1500)
			assert not menu.isVisible() and fired == ['Select all']
		finally:
			menu.close()
			parent.close()


def test_typeahead_moves_the_highlight_and_mnemonic_chooses(app):
	parent, trigger, menu, fired = _open(app, names=('Copy', 'Cut', 'Paste', 'Select all', '&Undo'))
	try:
		QTest.keyClick(menu, Qt.Key.Key_P)
		assert menu.activeAction().text() == 'Paste' and fired == []
		menu._typeaheadAt = 0.0
		QTest.keyClick(menu, Qt.Key.Key_S)
		assert menu.activeAction().text() == 'Select all'
		menu._typeaheadAt = 0.0
		QTest.keyClick(menu, Qt.Key.Key_C)
		assert menu.activeAction().text() == 'Copy'
		QTest.keyClick(menu, Qt.Key.Key_C)
		assert menu.activeAction().text() == 'Cut'
		menu._typeaheadAt = 0.0
		QTest.keyClick(menu, Qt.Key.Key_U)
		assert menu.isChoosing()
		_step(menu, 200.0)
		assert fired == ['&Undo'] or fired == ['&Undo'.replace('&', '')] or fired == ['&Undo']
		_step(menu, 1500)
		assert not menu.isVisible()
	finally:
		menu.close()
		parent.close()


def test_escape_and_outside_close_still_work(app):
	parent, trigger, menu, fired = _open(app)
	try:
		QTest.keyClick(menu, Qt.Key.Key_Escape)
		assert menu._menuMotion.leaving and fired == []
		_step(menu, 1500)
		assert not menu.isVisible()
	finally:
		menu.close()
		parent.close()
	parent, trigger, menu, fired = _open(app)
	try:
		menu.hide()  # what Qt does for a click outside the popup
		assert not menu.isVisible() and fired == []
	finally:
		parent.close()


def test_exec_style_signals_and_submenu_chain(app):
	parent, trigger, menu, fired = _open(app)
	try:
		menu.close()
		sub = GlassMenu('More', menu)
		inner = sub.addAction('Inner')
		hits = []
		inner.triggered.connect(lambda: hits.append('inner'))
		top = menu.addMenu(sub)
		menu.popup(parent.mapToGlobal(QPoint(80, 100)))
		_pump(app)
		_step(menu, 1500)
		sub.popup(parent.mapToGlobal(QPoint(200, 120)))
		_pump(app)
		_step(sub, 1500)
		assert sub.isVisible() and menu.isVisible()
		point = sub.actionGeometry(inner).center()
		QTest.mouseMove(sub, point)
		QTest.mouseClick(sub, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
		_step(sub, 200.0)
		assert hits == ['inner']
		assert menu.isVisible() and menu.isChoosing()  # the parent waits for the child's fade
		_step(sub, 1500)
		_step(menu, 1500)
		assert not sub.isVisible()
	finally:
		menu.close()
		sub.close()
		parent.close()


def test_card_grows_out_of_the_trigger_capsule(app):
	parent = Backdrop()
	parent.resize(520, 420)
	parent.show()
	_pump(app)
	trigger = GlassPushButton('More', parent)
	trigger.setGeometry(80, 60, 90, 36)
	trigger.show()
	menu = GlassMenu(parent)
	menu.setTrigger(trigger)
	for name in ('Copy', 'Paste', 'Select all', 'Delete'):
		menu.addAction(name)
	menu.popup(parent.mapToGlobal(QPoint(80, 100)))
	_pump(app)
	# Reset the wall-clock-started morph to its opening frame: a real timer tick during _pump can
	# advance it past the trigger capsule on slower platforms.
	menu._menuClock.stop()
	menu._menuMotion.spring.value = 0.0
	menu._menuMotion.spring.velocity = 0.0
	menu._menuMotion.closed = False
	menu._menuMotion.leaving = False
	menu.advanceMenu(0.0)
	try:
		start = menu.morphRect()
		assert start is not None
		# the first frame is the trigger's capsule: its size, fully round
		assert start.width() == pytest.approx(90.0, abs=1.5) and start.height() == pytest.approx(36.0, abs=1.5)
		assert float(menu.property('glassRadius')) == pytest.approx(min(start.width(), start.height()) / 2.0, abs=1.0)
		widths = []
		early = None
		for _ in range(40):
			menu.advanceMenu(16.0)
			if early is None:
				early = menu.itemMorph(menu.actions()[0])
			rect = menu.morphRect()
			if rect is None:
				break
			widths.append(rect.width())
			assert rect.width() <= menu.width() + 0.5 and rect.height() <= menu.height() + 0.5
		assert max(widths) > start.width()
		# rows are hidden early in the spring and visible at the end
		assert early['opacity'] < 0.05 and early['dy'] != 0.0
		_step(menu, 1500)
		assert menu.morphRect() is None and float(menu.property('glassRadius')) == pytest.approx(14.0)
		assert menu.windowOpacity() == pytest.approx(1.0)
	finally:
		menu.close()
		parent.close()


def test_combo_popup_is_a_glass_menu_with_a_check_and_sets_the_index(app):
	parent = Backdrop()
	parent.resize(520, 420)
	parent.show()
	_pump(app)
	combo = GlassComboBox(parent)
	combo.setGeometry(100, 120, 180, 32)
	combo.addItems(['Frosted', 'Thin', 'Clear', 'Dark'])
	combo.setCurrentIndex(1)
	seen = []
	combo.currentIndexChanged.connect(seen.append)
	combo.activated.connect(lambda i: seen.append(('activated', i)))
	combo.show()
	_pump(app)
	try:
		combo.showPopup()
		_pump(app)
		menu = combo.popupMenu()
		assert isinstance(menu, GlassMenu) and menu.isVisible()
		checked = [a.text() for a in menu.actions() if a.isChecked()]
		assert checked == ['Thin']
		assert menu.activeAction().text() == 'Thin'
		# a non-editable combo lays the current row over the field
		row = menu.mapToGlobal(menu.actionGeometry(menu.actions()[1]).center()).y()
		field = combo.mapToGlobal(combo.rect().center()).y()
		assert abs(row - field) <= 3
		_step(menu, 1500)
		QTest.keyClick(menu, Qt.Key.Key_Down)
		QTest.keyClick(menu, Qt.Key.Key_Return)
		_step(menu, 300.0)
		assert combo.currentIndex() == 2 and combo.currentText() == 'Clear'
		assert seen == [2, ('activated', 2)]
		_step(menu, 1500)
		assert not menu.isVisible()
		combo.hidePopup()
	finally:
		parent.close()


def test_editable_combo_popup_opens_below_and_types_ahead(app):
	parent = Backdrop()
	parent.resize(520, 420)
	parent.show()
	_pump(app)
	combo = GlassComboBox(parent)
	combo.setEditable(True)
	combo.setGeometry(100, 60, 180, 32)
	combo.addItems(['Alpha', 'Beta', 'Gamma'])
	combo.setCurrentIndex(0)
	combo.show()
	_pump(app)
	try:
		combo.showPopup()
		_pump(app)
		menu = combo.popupMenu()
		assert menu.isVisible()
		assert menu.mapToGlobal(QPoint(0, 0)).y() >= combo.mapToGlobal(QPoint(0, combo.height())).y() - 1
		_step(menu, 1500)
		QTest.keyClick(menu, Qt.Key.Key_G)
		assert menu.activeAction().text() == 'Gamma'
		QTest.keyClick(menu, Qt.Key.Key_Return)
		_step(menu, 300.0)
		assert combo.currentText() == 'Gamma'
		_step(menu, 1500)
	finally:
		parent.close()
