"""GlassEffect (QGraphicsEffect, CPU face) on widgets and scene items, with no display."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsEffect, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QWidget

from borosilicate import GlassEffect, decode
from borosilicate import model
from borosilicate.widgets import imageToArray

LIQUID = {'style': 'liquid', 'look': 'thin'}
FROST = {'style': 'frost'}
GREEN = QColor('#00c800')
YELLOW = QColor('#f2c000')
BLUE = QColor('#123a80')


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def paint_sky(p: QPainter, w: int, h: int):
	"""A deterministic picture: vertical gradient plus a bright block, used for ground and expectations alike."""
	g = QLinearGradient(0, 0, 0, h)
	g.setColorAt(0.0, BLUE)
	g.setColorAt(1.0, QColor('#e0a020'))
	p.fillRect(QRectF(0, 0, w, h), QBrush(g))
	p.fillRect(QRectF(w * 0.15, h * 0.2, w * 0.3, h * 0.4), YELLOW)
	p.fillRect(QRectF(w * 0.6, h * 0.55, w * 0.25, h * 0.2), QColor('#20c0e0'))


def paint_parent(p: QPainter, w: int, h: int, block=(70, 50, 90, 60)):
	g = QLinearGradient(0, 0, 0, h)
	g.setColorAt(0.0, BLUE)
	g.setColorAt(1.0, QColor('#e0a020'))
	p.fillRect(QRectF(0, 0, w, h), QBrush(g))
	p.fillRect(QRect(*block), YELLOW)


def image_of(w: int, h: int, paint) -> QImage:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	image.fill(Qt.GlobalColor.transparent)
	painter = QPainter(image)
	paint(painter, w, h)
	painter.end()
	return image


def rgb(image: QImage, x, y) -> np.ndarray:
	c = image.pixelColor(int(round(x)), int(round(y)))
	return np.array([c.red(), c.green(), c.blue()], np.float32)


def glass_over(ground: np.ndarray, radius: float, spec, squircle=True) -> np.ndarray:
	"""The RGB (0..255) the CPU model makes of a face over a small ground (H x W x 3 float32), alpha composited."""
	h, w = ground.shape[:2]
	face = model.render(ground, 0, 0, w, h, radius, decode(spec), squircle)
	a = face[..., 3:4]
	return (face[..., :3] * a + ground * (1.0 - a)) * 255.0


def near(got, want, tol=3.5):
	assert np.abs(got - want).max() <= tol, f'got {np.round(got, 1)}, want {np.round(want, 1)}'


def test_install_validation_and_properties(app):
	widget = QWidget()
	effect = GlassEffect('liquid', radius=12, target=widget)
	assert isinstance(effect, QGraphicsEffect) and widget.graphicsEffect() is effect
	assert effect.style.style == 'liquid' and effect.radius == 12.0 and effect.squircle is True
	assert effect.backdrop == 'self' and effect.content is False

	item = QGraphicsRectItem(0, 0, 40, 30)
	other = GlassEffect(FROST)
	assert other.attach(item) is other and item.graphicsEffect() is other
	assert other.style.style == 'frost'

	with pytest.raises(ValueError):
		GlassEffect('off')
	with pytest.raises(ValueError):
		GlassEffect(None)
	with pytest.raises(ValueError):
		GlassEffect('liquid', radius=-1)
	with pytest.raises(TypeError):
		GlassEffect('liquid', backdrop=3.5)
	with pytest.raises(ValueError):
		GlassEffect('liquid', backdrop='/no/such/image.png')

	effect.style = FROST
	effect.radius = 8.0
	effect.squircle = False
	effect.content = True
	assert effect.style.style == 'frost' and effect.radius == 8.0 and effect.squircle is False and effect.content is True


def test_widget_self_face_matches_cpu_model(app):
	parent = QWidget()
	parent.resize(220, 150)
	parent_bg = QColor('#1450a0')

	class Source(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			paint_sky(p, self.width(), self.height())
			p.end()

	child = Source(parent)
	child.setGeometry(40, 30, 120, 80)
	parent.setStyleSheet(f'background: {parent_bg.name()};')
	effect = GlassEffect(LIQUID, radius=18, target=child)
	parent.show()
	app.processEvents()
	grabbed = parent.grab().toImage()
	parent.close()

	ground = imageToArray(image_of(120, 80, paint_sky))
	face = model.render(ground, 0, 0, 120, 80, 18, decode(LIQUID), True)
	outside = np.array([parent_bg.red(), parent_bg.green(), parent_bg.blue()], np.float32)
	for x, y in ((8, 8), (60, 40), (112, 72), (20, 60)):
		a = face[y, x, 3]
		want = face[y, x, :3] * 255.0 * a + outside * (1.0 - a)
		near(rgb(grabbed, 40 + x, 30 + y), want, tol=3.0)
	# the rounded corner is cut away: the parent colour shows through
	near(rgb(grabbed, 41, 31), outside, tol=1.5)
	assert effect._cache is not None


@pytest.mark.parametrize('spec', [LIQUID, FROST])
def test_widget_backdrop_image_content_and_path(app, tmp_path, spec):
	backdrop = image_of(120, 80, paint_sky)
	path = tmp_path / 'ground.png'
	assert backdrop.save(str(path), 'PNG')
	ground = imageToArray(backdrop)
	want_rgb = glass_over(ground, 14, spec)

	parent = QWidget()
	parent.resize(160, 110)

	class Square(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			p.fillRect(40, 25, 40, 30, QColor('#ff0000'))
			p.end()

	child = Square(parent)
	child.setGeometry(20, 15, 120, 80)
	effect = GlassEffect(spec, radius=14, backdrop=backdrop, target=child)
	parent.show()
	app.processEvents()

	for source, content in ((backdrop, False), (str(path), False), (backdrop, True)):
		effect.backdrop = source
		effect.content = content
		app.processEvents()
		grabbed = parent.grab().toImage()
		for x, y in ((20, 15), (100, 20), (15, 70)):
			near(rgb(grabbed, 20 + x, 15 + y), want_rgb[y, x], tol=3.0)
		if content:
			# the widget's own red square is drawn on top of the glass
			near(rgb(grabbed, 20 + 60, 15 + 40), np.array([255.0, 0.0, 0.0], np.float32), tol=2.0)
		else:
			# without content the square is not drawn: the glass over the backdrop shows instead
			near(rgb(grabbed, 20 + 60, 15 + 40), want_rgb[40, 60], tol=3.0)
		assert effect._cache is not None
	parent.close()


def test_widget_backdrop_behind_is_the_parent_not_the_child(app):
	block = (70, 50, 90, 60)

	class Parent(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			paint_parent(p, self.width(), self.height(), block)
			p.end()

	class Green(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			p.fillRect(self.rect(), GREEN)
			p.end()

	parent = Parent()
	parent.resize(240, 160)
	child = Green(parent)
	child.setGeometry(*block)
	effect = GlassEffect(LIQUID, radius=16, backdrop='behind', target=child)
	parent.show()
	app.processEvents()
	grabbed = parent.grab().toImage()
	parent.close()

	# the ground is the parent's picture in the child's rectangle (a yellow block), not the child's green
	full = image_of(240, 160, lambda p, w, h: paint_parent(p, w, h, block))
	ground = imageToArray(full.copy(QRect(*block)))
	want_rgb = glass_over(ground, 16, LIQUID)
	for x, y in ((45, 30), (5, 5), (80, 50)):
		near(rgb(grabbed, block[0] + x, block[1] + y), want_rgb[y, x], tol=3.5)
	got = rgb(grabbed, block[0] + 45, block[1] + 30)
	assert got[1] < 235, 'the child\'s own opaque green leaked into the glass'
	assert effect._cache is None


def test_item_backdrop_behind_and_self(app):
	scene = QGraphicsScene(0, 0, 260, 180)
	scene.addRect(0, 0, 260, 180, pen=Qt.PenStyle.NoPen, brush=BLUE)
	scene.addRect(40, 30, 100, 80, pen=Qt.PenStyle.NoPen, brush=YELLOW)
	item = QGraphicsRectItem(50, 40, 80, 60)
	item.setPen(Qt.PenStyle.NoPen)
	item.setBrush(GREEN)
	scene.addItem(item)
	effect = GlassEffect(LIQUID, radius=16, backdrop='behind', target=item)
	view = QGraphicsView(scene)
	view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
	view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
	view.resize(260, 180)
	view.show()
	app.processEvents()
	grabbed = view.grab().toImage()

	# the scene behind the item is the flat yellow block; the item's own green is not part of the ground
	ground = np.empty((60, 80, 3), np.float32)
	ground[:] = (242 / 255, 192 / 255, 0.0)
	want_rgb = glass_over(ground, 16, LIQUID)
	for x, y in ((40, 30), (60, 20), (70, 50)):
		pt = view.mapFromScene(QPointF(50 + x, 40 + y))
		near(rgb(grabbed, pt.x(), pt.y()), want_rgb[y, x], tol=4.0)
	center = view.mapFromScene(QPointF(90, 70))
	got = rgb(grabbed, center.x(), center.y())
	assert got[1] < 235, 'the item itself (green) leaked into the backdrop'
	# the rounded corner is cut away: the raw scene yellow shows, not the glass face
	corner = view.mapFromScene(QPointF(51, 41))
	near(rgb(grabbed, corner.x(), corner.y()), np.array([242.0, 192.0, 0.0], np.float32), tol=2.0)

	# backdrop='self': the item's own green becomes the ground
	effect.backdrop = 'self'
	effect.refresh()
	app.processEvents()
	grabbed = view.grab().toImage()
	ground[:] = (0.0, 200 / 255, 0.0)
	want_rgb = glass_over(ground, 16, LIQUID)
	got = rgb(grabbed, center.x(), center.y())
	near(got, want_rgb[30, 40], tol=4.0)
	assert got[1] > got[0]
	view.close()


def test_property_changes_repaint(app):
	parent = QWidget()
	parent.resize(200, 150)
	parent.setStyleSheet('background: #1450a0;')

	class Source(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			paint_sky(p, self.width(), self.height())
			p.end()

	child = Source(parent)
	child.setGeometry(30, 25, 120, 80)
	effect = GlassEffect(LIQUID, radius=0, target=child)
	parent.show()
	app.processEvents()
	full_corner = rgb(parent.grab().toImage(), 30 + 2, 25 + 2)   # radius 0: the corner is filled
	effect.radius = 34
	app.processEvents()
	round_corner = rgb(parent.grab().toImage(), 30 + 2, 25 + 2)   # radius 34: the corner is cut away
	assert np.abs(full_corner - round_corner).max() > 30
	liquid_center = rgb(parent.grab().toImage(), 30 + 60, 25 + 40)
	effect.style = FROST
	effect.radius = 0
	app.processEvents()
	frosted = rgb(parent.grab().toImage(), 30 + 60, 25 + 40)
	assert np.abs(liquid_center - frosted).max() > 10
	effect.refresh()
	parent.close()


def test_behind_without_target_warns_and_draws_itself(app):
	parent = QWidget()
	parent.resize(160, 120)
	parent.setStyleSheet('background: #1450a0;')

	class Source(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			p.fillRect(self.rect(), QColor('#3070d0'))
			p.end()

	child = Source(parent)
	child.setGeometry(20, 20, 80, 60)
	# installed the plain Qt way: the effect never learns its widget, so 'behind' cannot capture and falls back
	effect = GlassEffect(LIQUID, radius=12, backdrop='behind')
	child.setGraphicsEffect(effect)   # plain Qt install: no attach(), so 'behind' cannot find the target
	with pytest.warns(RuntimeWarning, match='attach'):
		parent.show()
		app.processEvents()
		image = parent.grab().toImage()
		app.processEvents()
	parent.close()
	got = rgb(image, 20 + 40, 20 + 30)
	want = rgb(image, 20 + 1, 20 + 30)
	assert got[2] > 100 and np.abs(got - want).max() < 80   # a glass face over the item's own blue, not a crash


def test_toplevel_behind_falls_back_with_warning(app):
	class Source(QWidget):
		def paintEvent(self, event):
			p = QPainter(self)
			p.fillRect(self.rect(), QColor('#3070d0'))
			p.end()

	top = Source()
	top.resize(120, 80)
	GlassEffect(LIQUID, radius=12, backdrop='behind', target=top)
	with pytest.warns(RuntimeWarning, match='behind'):
		top.show()
		app.processEvents()
		image = top.grab().toImage()
		app.processEvents()
	top.close()
	assert rgb(image, 60, 40)[2] > 100


def test_attach_keeps_the_effect_alive(app):
	import gc
	import weakref

	widget = QWidget()
	reference = weakref.ref(GlassEffect(FROST, radius=8, target=widget))
	gc.collect()
	assert reference() is not None and widget.graphicsEffect() is reference()
	item = QGraphicsRectItem(0, 0, 20, 20)
	item_ref = weakref.ref(GlassEffect(LIQUID, target=item))
	gc.collect()
	assert item_ref() is not None and item.graphicsEffect() is item_ref()
