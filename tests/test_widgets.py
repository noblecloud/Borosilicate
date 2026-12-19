"""GlassView/GlassPane basics without a display (CPU tier), plus Qt properties."""
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

from borosilicate import GlassPane, GlassView


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def test_glass_view_adds_and_removes_panes(app):
	view = GlassView(use_gpu=False)
	view.resize(320, 240)
	pane = view.addPane(QRectF(20, 20, 120, 80), {'style': 'liquid', 'look': 'thin'}, radius=16)
	assert view.gpu_active is False and view.panes == [pane]
	assert pane.rect == QRectF(20, 20, 120, 80) and pane.style.style == 'liquid' and pane.squircle is True
	view.setBackdrop(None) if False else None
	view.clearPanes()
	assert view.panes == []


def test_glass_view_qt_properties(app):
	view = GlassView(use_gpu=False)
	assert view.merge is False and view.interactive is True
	with pytest.warns(RuntimeWarning, match='CPU tier'):
		view.merge = True
	view.mergeDistance = 64.0
	view.interactive = False
	assert view._merge is True and view._mergeDistance == 64.0 and view._interactive is False


def test_glass_pane_rejects_off_style(app):
	with pytest.raises(ValueError):
		GlassPane(QRectF(0, 0, 50, 50), 'off')


def test_cpu_glassview_renders_without_error(app):
	view = GlassView(use_gpu=False)
	view.resize(240, 180)
	view.addPane(QRectF(30, 30, 120, 90), {'style': 'liquid', 'look': 'thin'}, radius=20)
	view.show()
	app.processEvents()
	image = view.grab().toImage()
	app.processEvents()
	assert not image.isNull() and image.width() == 240 and image.height() == 180
	# a pixel inside the pane differs from the same pixel without the pane
	before = view.grab().toImage().pixelColor(80, 70).rgb()
	view.clearPanes()
	app.processEvents()
	after = view.grab().toImage().pixelColor(80, 70).rgb()
	assert before != after


def test_glass_pane_setters_repaint(app):
	view = GlassView(use_gpu=False)
	view.resize(220, 160)
	pane = view.addPane(QRectF(20, 20, 110, 80), {'style': 'liquid', 'look': 'thin'}, radius=20)
	before = view.grabImage().pixelColor(70, 60).rgb()
	pane.setStyle('frost').setRadius(8).setRect(QRectF(30, 30, 110, 80))
	after = view.grabImage().pixelColor(70, 60).rgb()
	assert after != before
	assert pane.rect == QRectF(30, 30, 110, 80) and pane.style.style == 'frost' and pane.radius == 8
	view.refresh()


def test_merge_cpu_warns_once(app):
	import warnings

	with pytest.warns(RuntimeWarning, match='CPU tier'):
		view = GlassView(use_gpu=False, merge=True)
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter('always')
		view.merge = True
		view.merge = False
		view.merge = True
	assert not caught


def test_overlay_paints_over_panes_and_grab_image(app):
	from PySide6.QtGui import QColor
	view = GlassView(use_gpu=False)
	view.resize(200, 120)
	view.addPane(QRectF(20, 20, 100, 60), 'frost', radius=12)
	view.setOverlay(lambda p: p.fillRect(150, 90, 30, 20, QColor('#ff0000')))
	image = view.grabImage(2.0)
	assert (image.width(), image.height()) == (400, 240)
	assert image.pixelColor(330, 200).red() > 200 and image.pixelColor(330, 200).green() < 50
	view.setOverlay(None)
	assert view._overlay is None
