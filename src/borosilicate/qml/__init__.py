"""Qt Quick (QML) module for Borosilicate: `import Borosilicate 1.0`.

Importing this Python module registers the QML types below; QML code can then `import Borosilicate 1.0`:

* ``Glass`` -- a glass pane painted on the CPU (a `QQuickPaintedItem`, so it works on every Qt Quick backend,
  including the software one). `style` is any glass spec `borosilicate.decode` takes (a string or a JS object),
  `radius`, `squircle`, and either `backdrop` (an image URL; empty uses the built-in checker grid) or `backdropItem`
  (an Item whose rendering is grabbed with `grabToImage` as the ground). Child items draw on top of the glass.
* ``GlassEffect`` -- the GPU path, a `ShaderEffect` (`GlassEffect.qml` with `shaders/*.frag.qsb`): give it
  `backdropItem` (the item drawn behind it, e.g. the sky) and it refracts that item's live pixels. Style fields match
  `borosilicate.Glass` (`style`, `radius`, `squircle`, `tint`, `tintAmount`, `blur`, `depth`, `bend`, ...). Only a GPU
  scene graph backend renders a ShaderEffect; the software backend does not.

The QtQml/QtQuick imports are optional: nothing else in this package imports this module, and `import borosilicate`
works without Qt Quick.
"""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np

try:
	from PySide6.QtQml import QJSValue, QQmlEngine, QmlElement, qmlRegisterType
	from PySide6.QtQuick import QQuickItem, QQuickPaintedItem
except ImportError as error:  # pragma: no cover - a PySide6 install without QtQml/QtQuick
	raise ImportError('borosilicate.qml needs PySide6 QtQml and QtQuick') from error

from PySide6.QtCore import Property, QRect, QRectF, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QImage, QPainter

from .. import model
from ..checker import grid as checker_grid
from ..widgets import arrayToImage, imageToArray

QML_IMPORT_NAME = 'Borosilicate'
QML_IMPORT_MAJOR_VERSION = 1

_HERE = Path(__file__).resolve().parent


def _plain(value):
	"""A QML `var` arrives as a QJSValue when it is a JS object; turn it into plain Python."""
	if isinstance(value, QJSValue):
		return value.toVariant()
	if isinstance(value, dict):
		return {k: _plain(v) for k, v in value.items()}
	if isinstance(value, (list, tuple)):
		return [_plain(v) for v in value]
	return value


@QmlElement
class Glass(QQuickPaintedItem):
	"""A glass pane in QML, painted on the CPU over a backdrop image, a backdrop item's snapshot, or the built-in grid.

	Properties:
		style: a glass spec, as `borosilicate.decode` takes (default ``'liquid'``; a JS object needs parentheses,
			e.g. ``style: ({style: "liquid", look: "thin"})``).
		radius: corner radius in logical pixels (default 20).
		squircle: continuous-curvature corners (default True).
		backdrop: URL of an image file used as the ground (empty = built-in checker grid).
		backdropItem: an Item behind this one; when set, a snapshot (`grabToImage`) of that item is the ground. It is
			taken when the item is completed, when the size changes, and when `refresh()` is called -- it is a
			snapshot, not live; use `GlassEffect` for live refraction on the GPU.
	"""

	styleChanged = Signal()
	radiusChanged = Signal()
	squircleChanged = Signal()
	backdropChanged = Signal()
	backdropItemChanged = Signal()

	def __init__(self, parent=None):
		super().__init__(parent)
		self._styleSpec = 'liquid'
		self._glass = model.decode('liquid')
		self._radius = 20.0
		self._squircle = True
		self._backdrop = QUrl()
		self._backdropImage = None
		self._backdropItem = None
		self._snapshot = None
		self._pendingGrab = None
		self._cache = None
		self._grabTimer = QTimer(self)
		self._grabTimer.setSingleShot(True)
		self._grabTimer.timeout.connect(self._grabBackdrop)

	# --- properties ---------------------------------------------------------------------------------------------

	def _getStyle(self):
		return self._styleSpec

	def _setStyle(self, value):
		value = _plain(value)
		glass = model.decode(value)
		if glass is None:
			raise ValueError('Glass needs a glass style (not None/off)')
		self._styleSpec = value
		self._glass = glass
		self._cache = None
		self.styleChanged.emit()
		self.update()

	style = Property('QVariant', _getStyle, _setStyle, notify=styleChanged)

	def _getRadius(self) -> float:
		return self._radius

	def _setRadius(self, value):
		radius = float(value)
		if not radius >= 0.0:
			raise ValueError(f'radius must be zero or more, not {value!r}')
		self._radius = radius
		self._cache = None
		self.radiusChanged.emit()
		self.update()

	radius = Property(float, _getRadius, _setRadius, notify=radiusChanged)

	def _getSquircle(self) -> bool:
		return self._squircle

	def _setSquircle(self, value):
		self._squircle = bool(value)
		self._cache = None
		self.squircleChanged.emit()
		self.update()

	squircle = Property(bool, _getSquircle, _setSquircle, notify=squircleChanged)

	def _getBackdrop(self) -> QUrl:
		return self._backdrop

	def _setBackdrop(self, value):
		url = value if isinstance(value, QUrl) else QUrl(str(value or ''))
		if url.isRelative() and not url.isEmpty():
			# a relative QML url (`backdrop: "sky.png"`) is resolved against the QML file that wrote it
			try:
				context = QQmlEngine.contextForObject(self)
				if context is not None:
					url = context.baseUrl().resolved(url)
			except Exception:  # noqa: BLE001 - not created from QML: leave the relative url as it is
				pass
		self._backdrop = url
		self._backdropImage = None
		if not url.isEmpty():
			if not url.isLocalFile():
				warnings.warn(f'Glass: backdrop must be a local image file, not {url.toString()!r}; '
				              'using the built-in checker grid', RuntimeWarning, stacklevel=2)
			else:
				image = QImage(url.toLocalFile())
				if image.isNull():
					warnings.warn(f'Glass: could not read backdrop image {url.toLocalFile()!r}; '
					              'using the built-in checker grid', RuntimeWarning, stacklevel=2)
				else:
					self._backdropImage = image
		self._cache = None
		self.backdropChanged.emit()
		self.update()

	backdrop = Property(QUrl, _getBackdrop, _setBackdrop, notify=backdropChanged)

	def _getBackdropItem(self):
		return self._backdropItem

	def _setBackdropItem(self, item):
		if item is self._backdropItem:
			return
		self._backdropItem = item
		self._snapshot = None
		self._pendingGrab = None
		self._cache = None
		self.backdropItemChanged.emit()
		if item is not None:
			self._scheduleGrab()
		self.update()

	backdropItem = Property(QQuickItem, _getBackdropItem, _setBackdropItem, notify=backdropItemChanged)

	@Slot()
	def refresh(self):
		"""Drop the cached face, re-grab `backdropItem` (if set) and repaint."""
		self._cache = None
		if self._backdropItem is not None:
			self._scheduleGrab()
		self.update()

	# --- backdrop snapping --------------------------------------------------------------------------------------

	def _scheduleGrab(self):
		if self._backdropItem is not None:
			self._grabTimer.start(0)

	def _grabBackdrop(self):
		item = self._backdropItem
		if item is None or item.width() < 1 or item.height() < 1 or item.window() is None:
			return
		self._pendingGrab = None
		try:
			shared = item.grabToImage()
			result = shared.data() if hasattr(shared, 'data') else shared
		except Exception as error:  # noqa: BLE001 - a failed snapshot leaves the previous ground in place
			warnings.warn(f'Glass: grabbing backdropItem failed ({error})', RuntimeWarning, stacklevel=2)
			return
		if result is None:
			return
		self._pendingGrab = (shared, result)
		result.ready.connect(self._grabbed)

	def _grabbed(self):
		pending = self._pendingGrab
		if pending is None:
			return
		image = pending[1].image()
		if image is not None and not image.isNull():
			self._snapshot = image.copy()
			self._cache = None
			self.update()

	def componentComplete(self):
		super().componentComplete()
		self._scheduleGrab()
		self.update()

	def geometryChange(self, newGeometry, oldGeometry):
		super().geometryChange(newGeometry, oldGeometry)
		if getattr(self, '_backdropItem', None) is not None and newGeometry.size() != oldGeometry.size():
			self._scheduleGrab()

	# --- painting -----------------------------------------------------------------------------------------------

	def _snapshotCrop(self, w: int, h: int):
		"""The part of the `backdropItem` snapshot that lies behind this item, mapped into its rect."""
		item, snap = self._backdropItem, self._snapshot
		if item is None or snap is None or item.width() <= 0 or item.height() <= 0:
			return None, None
		p0 = self.mapToItem(item, 0.0, 0.0)
		p1 = self.mapToItem(item, self.width(), self.height())
		sx = snap.width() / item.width()
		sy = snap.height() / item.height()
		x0 = int(round(min(p0.x(), p1.x()) * sx))
		x1 = int(round(max(p0.x(), p1.x()) * sx))
		y0 = int(round(min(p0.y(), p1.y()) * sy))
		y1 = int(round(max(p0.y(), p1.y()) * sy))
		ix0, iy0 = max(0, x0), max(0, y0)
		ix1, iy1 = min(snap.width(), x1), min(snap.height(), y1)
		if ix1 <= ix0 or iy1 <= iy0:
			return None, None
		crop = snap.copy(QRect(ix0, iy0, ix1 - ix0, iy1 - iy0))
		return crop, ('item', snap.cacheKey(), (x0, y0, x1, y1), w, h)

	def _ground(self, w: int, h: int, dpr: float):
		image, key = self._snapshotCrop(w, h)
		if image is None:
			if self._backdropImage is not None:
				image = self._backdropImage
				key = ('image', image.cacheKey(), w, h)
			else:
				step = max(8, int(round(40 * dpr)))
				array = checker_grid(w, h, step, line=max(1, int(round(2 * dpr))))
				image = arrayToImage(np.dstack([array, np.ones(array.shape[:2], np.float32)]))
				key = ('grid', w, h, dpr)
		if image.width() != w or image.height() != h:
			image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		return image, key

	def _face(self, ground: QImage, w: int, h: int, dpr: float, key):
		cacheKey = (key, self._glass.key(), self._radius, self._squircle, w, h, dpr)
		if self._cache is not None and self._cache[0] == cacheKey:
			return self._cache[1]
		face = model.render(imageToArray(ground), 0, 0, w, h, self._radius * dpr, self._glass, self._squircle)
		image = arrayToImage(face)
		self._cache = (cacheKey, image)
		return image

	def paint(self, painter: QPainter):
		wl, hl = self.width(), self.height()
		if wl <= 0 or hl <= 0:
			return
		window = self.window()
		dpr = 1.0
		if window is not None:
			try:
				dpr = float(window.effectiveDevicePixelRatio())
			except Exception:  # noqa: BLE001
				dpr = 1.0
		if dpr <= 0:
			dpr = 1.0
		w, h = max(1, int(round(wl * dpr))), max(1, int(round(hl * dpr)))
		ground, key = self._ground(w, h, dpr)
		face = self._face(ground, w, h, dpr, key)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		if face.width() > w or face.height() > h:
			spad = (face.width() - w) / (2.0 * dpr)
			painter.drawImage(QRectF(-spad, -spad, face.width() / dpr, face.height() / dpr), face)
		else:
			painter.drawImage(QRectF(0.0, 0.0, wl, hl), face)


def _registerEffect():
	qml_file = _HERE / 'GlassEffect.qml'
	if not qml_file.exists():
		raise ImportError(f'borosilicate.qml is missing {qml_file}')
	qmlRegisterType(QUrl.fromLocalFile(str(qml_file)), QML_IMPORT_NAME, QML_IMPORT_MAJOR_VERSION, 0, 'GlassEffect')


_registerEffect()

__all__ = ['Glass']
