"""GlassStyle (experimental QProxyStyle): glass behind widgets whose dynamic property `glass` is set."""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from borosilicate import GlassStyle, decode, model
from borosilicate.widgets import imageToArray

ROOT = Path(__file__).resolve().parent.parent
LIQUID = {'style': 'liquid', 'look': 'thin'}
BLUE = QColor('#1450a0')
YELLOW = QColor('#f2c000')


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def rgb(image: QImage, x, y) -> np.ndarray:
	c = image.pixelColor(int(round(x)), int(round(y)))
	return np.array([c.red(), c.green(), c.blue()], np.float32)


def near(got, want, tol=4.0):
	assert np.abs(got - want).max() <= tol, f'got {np.round(got, 1)}, want {np.round(want, 1)}'


def paint_parent(p: QPainter, w: int, h: int):
	g = QLinearGradient(0, 0, 0, h)
	g.setColorAt(0.0, BLUE)
	g.setColorAt(1.0, QColor('#e0a020'))
	p.fillRect(0, 0, w, h, QBrush(g))
	p.fillRect(100, 50, 40, 35, YELLOW)


def parent_image(w: int, h: int) -> QImage:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	painter = QPainter(image)
	paint_parent(painter, w, h)
	painter.end()
	return image


class Parent(QWidget):
	def paintEvent(self, event):
		p = QPainter(self)
		paint_parent(p, self.width(), self.height())
		p.end()


def glass_over(ground: np.ndarray, radius: float, spec) -> np.ndarray:
	h, w = ground.shape[:2]
	face = model.render(ground, 0, 0, w, h, radius, decode(spec), True)
	a = face[..., 3:4]
	return (face[..., :3] * a + ground * (1.0 - a)) * 255.0


def test_glass_style_paints_behind_a_widget(app):
	parent = Parent()
	parent.resize(240, 160)
	card = QWidget(parent)
	card.setObjectName('card')
	card.setGeometry(30, 30, 140, 100)
	card.setProperty('glass', LIQUID)
	style = GlassStyle(radius=18)
	card.setStyle(style)
	parent.show()
	app.processEvents()
	try:
		assert card.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
		grabbed = parent.grab().toImage()
		# the ground is the parent's picture in the card's rectangle
		ground = imageToArray(parent_image(240, 160).copy(30, 30, 140, 100))
		want = glass_over(ground, 18, LIQUID)
		for x, y in ((90, 35), (30, 70), (110, 20), (20, 80)):
			near(rgb(grabbed, 30 + x, 30 + y), want[y, x], tol=4.0)
		# rounded corner is cut away: the parent shows through
		near(rgb(grabbed, 31, 31), rgb(parent_image(240, 160), 31, 31), tol=2.0)
	finally:
		parent.close()


def test_glass_style_radius_style_and_off(app):
	parent = Parent()
	parent.resize(240, 160)
	card = QWidget(parent)
	card.setGeometry(30, 30, 140, 100)
	card.setProperty('glass', LIQUID)
	card.setStyle(GlassStyle(radius=18))
	parent.show()
	app.processEvents()
	try:
		# radius 18: the corner at local (1, 1) is cut away, the parent's own pixel shows
		near(rgb(parent.grab().toImage(), 31, 31), rgb(parent_image(240, 160), 31, 31), tol=2.0)
		# glassRadius 0: the corner is filled with glass
		card.setProperty('glassRadius', 0)
		card.update()
		app.processEvents()
		ground = imageToArray(parent_image(240, 160).copy(30, 30, 140, 100))
		want = glass_over(ground, 0, LIQUID)
		near(rgb(parent.grab().toImage(), 31, 31), want[1, 1], tol=4.0)

		# frost changes the middle
		card.setProperty('glassRadius', 18)
		liquid = rgb(parent.grab().toImage(), 30 + 40, 30 + 90)
		card.setProperty('glass', 'frost')
		card.update()
		app.processEvents()
		frost = rgb(parent.grab().toImage(), 30 + 40, 30 + 90)
		assert np.abs(liquid - frost).max() > 5

		# off: no glass at all, the plain widget is transparent and the parent shows
		card.setProperty('glass', 'off')
		card.update()
		app.processEvents()
		near(rgb(parent.grab().toImage(), 30 + 40, 30 + 90), rgb(parent_image(240, 160), 70, 120), tol=2.0)
	finally:
		parent.close()


def test_glass_style_invalid_spec_warns_and_paints_normally(app):
	parent = Parent()
	parent.resize(240, 160)
	card = QWidget(parent)
	card.setGeometry(30, 30, 140, 100)
	card.setProperty('glass', 'not-a-glass')
	card.setStyle(GlassStyle(radius=18))
	with pytest.warns(RuntimeWarning, match='invalid glass'):
		parent.show()
		app.processEvents()
		image = parent.grab().toImage()
		app.processEvents()
	parent.close()
	near(rgb(image, 30 + 70, 30 + 50), rgb(parent_image(240, 160), 100, 80), tol=2.0)


def test_glass_style_leaves_other_widgets_alone(app):
	parent = Parent()
	parent.resize(240, 160)
	plain = QWidget(parent)
	plain.setGeometry(30, 30, 140, 100)
	style = GlassStyle(radius=18)
	parent.setStyle(style)
	parent.show()
	app.processEvents()
	try:
		image = parent.grab().toImage()
		near(rgb(image, 30 + 70, 30 + 50), rgb(parent_image(240, 160), 100, 80), tol=2.0)
	finally:
		parent.close()


def test_application_style_install(tmp_path):
	script = '''
import os
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget
from borosilicate import GlassStyle

app = QApplication([])


class Parent(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1450a0"))
        p.fillRect(50, 50, 60, 40, QColor("#f2c000"))
        p.end()


app.setStyle(GlassStyle(radius=16))
parent = Parent()
parent.resize(160, 120)
card = QWidget(parent)
card.setGeometry(20, 20, 120, 80)
card.setProperty("glass", "liquid")
parent.show()
app.processEvents()
image = parent.grab().toImage()
inside = image.pixelColor(80, 70)
outside = image.pixelColor(155, 115)
print(inside.red(), inside.green(), inside.blue(), outside.red(), outside.green(), outside.blue())
'''
	env = os.environ.copy()
	env['PYTHONPATH'] = str(ROOT / 'src')
	env['QT_QPA_PLATFORM'] = 'offscreen'
	env.pop('QT_SCALE_FACTOR', None)
	result = subprocess.run([sys.executable, '-c', script], env=env, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
	assert result.returncode == 0, result.stderr
	values = [int(v) for v in result.stdout.split()]
	inside, outside = np.array(values[:3], np.float32), np.array(values[3:], np.float32)
	near(outside, np.array([20.0, 80.0, 160.0], np.float32), tol=2.0)
	# the glass face over the yellow block is not the raw parent yellow
	assert np.abs(inside - np.array([242.0, 192.0, 0.0], np.float32)).max() > 8
