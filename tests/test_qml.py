"""The Qt Quick (QML) module: the CPU `Glass` item and the GPU `GlassEffect` ShaderEffect.

Most tests run on the offscreen software backend (where Qt Quick does not render a ShaderEffect); the GPU parity test
runs only with an OpenGL RHI window, e.g.:

    QT_QPA_PLATFORM=cocoa QSG_RHI_BACKEND=opengl PYTHONPATH=src python -m pytest -q tests/test_qml.py -k gpu
"""
import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip('PySide6')
pytest.importorskip('PySide6.QtQuick', reason='Qt Quick is not installed')
pytest.importorskip('PySide6.QtQml', reason='Qt QML is not installed')

from PySide6.QtCore import QEventLoop, QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtQuick import QQuickView
from PySide6.QtWidgets import QApplication

import borosilicate.qml  # noqa: F401 - registers Borosilicate 1.0
from borosilicate import decode, model
from borosilicate.checker import grid as checker_grid
from borosilicate.qml import Glass
from borosilicate.widgets import arrayToImage, imageToArray

LIQUID = {'style': 'liquid', 'look': 'thin'}
BLUE = QColor('#1450a0')
YELLOW = QColor('#f2c000')


@pytest.fixture(scope='module')
def app():
	return QApplication.instance() or QApplication([])


def _wait(app, ms=60):
	loop = QEventLoop()
	QTimer.singleShot(ms, loop.quit)
	loop.exec()


def _view(tmp_path, qml_text, w, h, wait_ms=0):
	path = tmp_path / 'scene.qml'
	path.write_text(qml_text, encoding='utf-8')
	view = QQuickView()
	view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
	view.resize(w, h)
	view.setSource(QUrl.fromLocalFile(str(path)))
	assert view.status() == QQuickView.Status.Ready, [e.toString() for e in view.errors()]
	view.show()
	if wait_ms:
		_wait(view, wait_ms)
	else:
		QApplication.processEvents()
	return view


def _close(view):
	view.close()
	view.deleteLater()
	QApplication.processEvents()


def rgb(image: QImage, x, y) -> np.ndarray:
	c = image.pixelColor(int(round(x)), int(round(y)))
	return np.array([c.red(), c.green(), c.blue()], np.float32)


def near(got, want, tol=4.0):
	assert np.abs(got - want).max() <= tol, f'got {np.round(got, 1)}, want {np.round(want, 1)}'


def glass_over(ground: np.ndarray, radius: float, spec, squircle=True) -> np.ndarray:
	h, w = ground.shape[:2]
	face = model.render(ground, 0, 0, w, h, radius, decode(spec), squircle)
	a = face[..., 3:4]
	return (face[..., :3] * a + ground * (1.0 - a)) * 255.0


def grid_ground(w: int, h: int) -> np.ndarray:
	array = checker_grid(w, h, 40, line=2)
	return array


def flat_ground(w: int, h: int, block=None) -> np.ndarray:
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	image.fill(BLUE)
	if block is not None:
		p = QPainter(image)
		p.fillRect(*block, YELLOW)
		p.end()
	return imageToArray(image)


def test_glass_cpu_item_renders_over_the_builtin_grid(app, tmp_path):
	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 200; height: 140
	Rectangle { anchors.fill: parent; color: "#1450a0" }
	Glass { objectName: "glass"; x: 20; y: 20; width: 140; height: 100; radius: 20; style: "liquid" }
}
''', 200, 140)
	root = view.rootObject()
	item = root.findChild(object, 'glass')
	assert isinstance(item, Glass) and item.style == 'liquid' and item.radius == 20.0 and item.squircle is True
	grabbed = view.grabWindow()
	assert grabbed.size().width() == 200 and grabbed.size().height() == 140

	# the grid ground, the CPU face, composited over the blue Qt Quick rectangle behind the item
	want = glass_over(grid_ground(140, 100), 20, {'style': 'liquid'}, True)
	for x, y in ((70, 50), (35, 25), (105, 75)):
		near(rgb(grabbed, 20 + x, 20 + y), want[y, x], tol=4.0)
	# rounded corner is cut away: the rectangle behind shows through
	near(rgb(grabbed, 21, 21), np.array([20.0, 80.0, 160.0], np.float32), tol=2.0)
	_close(view)


def test_glass_style_spec_and_property_updates(app, tmp_path):
	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 180; height: 120
	Rectangle { anchors.fill: parent; color: "#1450a0" }
	Glass { objectName: "glass"; x: 20; y: 20; width: 120; height: 80; radius: 8
		style: ({style: "liquid", look: "thin", tint: "#2a8cb0", "tint-amount": 0.3}) }
}
''', 180, 120)
	item = view.rootObject().findChild(object, 'glass')
	glass = item.style                      # decoded Glass, exposed as a plain value
	assert glass['style'] == 'liquid'
	decoded = decode(glass)
	assert decoded.style == 'liquid' and decoded.depth == pytest.approx(0.12) and decoded.tintAmount == 0.3
	assert decoded.tint == pytest.approx((42 / 255, 140 / 255, 176 / 255), abs=0.01)

	before = view.grabWindow()
	filled_corner = rgb(before, 20 + 10, 20 + 2)       # radius 8: inside the rounded shape
	assert np.abs(filled_corner - np.array([20.0, 80.0, 160.0], np.float32)).max() > 30

	item.setProperty('radius', 40)
	item.setProperty('squircle', False)
	_wait(view, 40)
	cut = rgb(view.grabWindow(), 20 + 10, 20 + 2)   # radius 40: outside the shape, background shows
	near(cut, np.array([20.0, 80.0, 160.0], np.float32), tol=2.0)

	item.setProperty('radius', 8)
	_wait(view, 40)
	liquid_center = rgb(view.grabWindow(), 20 + 60, 20 + 40)
	item.setProperty('style', 'frost')
	_wait(view, 40)
	frost_center = rgb(view.grabWindow(), 20 + 60, 20 + 40)
	assert item.style == 'frost'
	assert np.abs(liquid_center - frost_center).max() > 8
	_close(view)


def test_glass_backdrop_image_url(app, tmp_path):
	image = QImage(120, 80, QImage.Format.Format_RGBA8888)
	image.fill(BLUE)
	p = QPainter(image)
	p.fillRect(70, 10, 40, 50, YELLOW)
	p.end()
	assert image.save(str(tmp_path / 'backdrop.png'), 'PNG')

	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 120; height: 80
	Rectangle { anchors.fill: parent; color: "#101010" }
	Glass { objectName: "glass"; anchors.fill: parent; radius: 14; style: ({style: "frost", "tint-amount": 0.1}); backdrop: "backdrop.png" }
}
''', 120, 80)
	item = view.rootObject().findChild(object, 'glass')
	assert item.backdrop.isLocalFile() and item.backdrop.toLocalFile().endswith('backdrop.png')
	grabbed = view.grabWindow()
	ground = imageToArray(image)
	want = glass_over(ground, 14, {'style': 'frost', 'tint-amount': 0.1}, True)
	for x, y in ((60, 40), (30, 20), (20, 60)):
		near(rgb(grabbed, x, y), want[y, x], tol=4.0)
	near(rgb(grabbed, 1, 1), np.array([16.0, 16.0, 16.0], np.float32), tol=2.0)   # cut corner shows the rectangle
	_close(view)


def test_glass_backdrop_item_snapshot(app, tmp_path):
	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 200; height: 160
	Item { id: bg; anchors.fill: parent
		Rectangle { anchors.fill: parent; color: "#1450a0" }
		Rectangle { x: 60; y: 50; width: 40; height: 30; color: "#f2c000" }
	}
	Glass { objectName: "glass"; x: 40; y: 30; width: 120; height: 80; radius: 12; style: ({style: "liquid", look: "thin"}); backdropItem: bg }
}
''', 200, 160)
	item = view.rootObject().findChild(object, 'glass')
	# grabToImage is asynchronous: wait for the snapshot to arrive
	for _ in range(25):
		if item._snapshot is not None:
			break
		_wait(app, 60)
	assert item._snapshot is not None, 'backdropItem snapshot never arrived'
	assert (item._snapshot.width(), item._snapshot.height()) == (200, 160)  # the whole backdrop item, in device pixels
	grabbed = view.grabWindow()
	# the ground is the part of the backdrop behind the Glass (offset (40, 30)), not the whole backdrop squeezed in
	ground = flat_ground(120, 80)
	ground[20:50, 20:60] = (242 / 255, 192 / 255, 0.0)
	want = glass_over(ground, 12, LIQUID, True)
	for x, yy in ((80, 60), (25, 65), (100, 20), (30, 30)):
		near(rgb(grabbed, 40 + x, 30 + yy), want[yy, x], tol=4.5)
	_close(view)


def test_glass_effect_qml_type_and_compiled_shaders(app, tmp_path):
	shaders = Path(borosilicate.qml.__file__).resolve().parent / 'shaders'
	for name in ('glass.frag.qsb', 'frost.frag.qsb'):
		data = (shaders / name).read_bytes()
		assert len(data) > 200 and data[4:6] == b'\x78\x9c', f'{name} does not look like a QSB shader'
		assert (shaders / name[:-4]).exists(), f'missing shader source for {name}'

	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 140; height: 100
	Rectangle { id: bg; objectName: "bg"; anchors.fill: parent; color: "#1450a0" }
	GlassEffect { objectName: "fx"; x: 10; y: 10; width: 80; height: 60; radius: 12; style: "frost"; backdropItem: bg }
}
''', 140, 100)
	fx = view.rootObject().findChild(object, 'fx')
	assert fx is not None and fx.metaObject().superClass().className() == 'QQuickShaderEffect'
	assert fx.property('style') == 'frost' and fx.property('radius') == 12.0
	assert fx.property('backdropItem').objectName() == 'bg'
	_close(view)


@pytest.mark.skipif(os.environ.get('QT_QPA_PLATFORM', 'offscreen') == 'offscreen',
                    reason='ShaderEffect needs a GPU scene graph backend (run with QT_QPA_PLATFORM=cocoa QSG_RENDER_LOOP=basic)')
@pytest.mark.skipif(not (os.environ.get('QSG_RHI_BACKEND') == 'opengl' or os.environ.get('QSG_RENDER_LOOP') == 'basic'),
                    reason='grabWindow needs QSG_RENDER_LOOP=basic (or QSG_RHI_BACKEND=opengl) with the threaded render loop')
def test_glass_effect_gpu_matches_cpu(app, tmp_path):
	W, H = 260, 160
	view = _view(tmp_path, '''import QtQuick
import Borosilicate 1.0
Item {
	width: 260; height: 160
	Item { id: bg; anchors.fill: parent
		Rectangle { anchors.fill: parent; color: "#1450a0" }
		Rectangle { x: 30; y: 20; width: 40; height: 30; color: "#f2c000" }
		Rectangle { x: 180; y: 90; width: 50; height: 40; color: "#f2c000" }
	}
	GlassEffect { objectName: "liq"; x: 10; y: 10; width: 110; height: 140; radius: 18; backdropItem: bg; style: "liquid" }
	GlassEffect { objectName: "fr"; x: 140; y: 10; width: 110; height: 140; radius: 18; backdropItem: bg; style: "frost" }
}
''', W, H, wait_ms=1200)
	grabbed = view.grabWindow()
	scale = grabbed.width() / W
	ground = imageToArray(_image_with_blocks(W, H))

	def check(x, y, w, h, radius, spec, points):
		gr = np.ascontiguousarray(ground[y:y + h, x:x + w])
		want = glass_over(gr, radius, spec, True)
		for px, py in points:
			got = rgb(grabbed, (x + px) * scale, (y + py) * scale)
			near(got, want[py][px], tol=9.0)
		# the effect is really drawn: inside pixels differ from the flat background
		inside = rgb(grabbed, (x + points[0][0]) * scale, (y + points[0][1]) * scale)
		assert np.abs(inside - np.array([20.0, 80.0, 160.0], np.float32)).max() > 8

	check(10, 10, 110, 140, 18, 'liquid', [(60, 70), (100, 30), (25, 110)])
	check(140, 10, 110, 140, 18, 'frost', [(55, 70), (55, 110), (30, 30)])
	_close(view)


def _image_with_blocks(w, h):
	image = QImage(w, h, QImage.Format.Format_RGBA8888)
	image.fill(BLUE)
	p = QPainter(image)
	p.fillRect(30, 20, 40, 30, YELLOW)
	p.fillRect(180, 90, 50, 40, YELLOW)
	p.end()
	return image
