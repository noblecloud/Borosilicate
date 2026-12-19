"""Qt widgets for liquid glass: `GlassPane` (one pane) and `GlassView` (a widget that draws panes over a backdrop).

`GlassView` is self-contained: give it a backdrop image (or use the built-in grid) and add `GlassPane`s. It draws on
the GPU (`qtliquidglass.gpu.GpuGround`, OpenGL 4.1 core) when a GL context can be made, and falls back to the CPU
tier (`qtliquidglass.model.render`) otherwise. Panes are in logical widget coordinates; drag one with the mouse when
`interactive` is on (default).

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRectF
    from qtliquidglass import GlassView

    app = QApplication([])
    view = GlassView(merge=True)
    view.addPane(QRectF(40, 40, 260, 200), {'style': 'liquid', 'look': 'apple'})
    view.addPane(QRectF(318, 40, 200, 200), {'style': 'liquid', 'look': 'apple'})
    view.resize(900, 600)
    view.show()
    app.exec()
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from PySide6.QtCore import Property, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import model
from .checker import grid as checker_grid


def imageToArray(image: QImage) -> np.ndarray:
	"""QImage -> H x W x 3 float32 0..1 RGB, for the CPU renderer."""
	img = image.convertToFormat(QImage.Format.Format_RGBA8888)
	w, h = img.width(), img.height()
	raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
	return (raw[:, :w * 4].reshape(h, w, 4)[..., :3].astype(np.float32) / 255.0)


def arrayToImage(face: np.ndarray) -> QImage:
	"""H x W x 4 float32 RGBA -> a QImage copy."""
	h, w = face.shape[:2]
	rgba = np.ascontiguousarray((np.clip(face, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8))
	return QImage(rgba.tobytes(), w, h, QImage.Format.Format_RGBA8888).copy()


def _loadImage(source) -> QImage:
	if isinstance(source, QImage):
		if source.isNull():
			raise ValueError('backdrop is a null QImage')
		return source.copy()
	if isinstance(source, (str, Path)):
		image = QImage(str(source))
		if image.isNull():
			raise ValueError(f'could not read backdrop image {str(source)!r}')
		return image
	raise TypeError(f'backdrop must be a QImage, path or None, not {type(source).__name__}')


class GlassPane:
	"""One glass pane in a `GlassView`: rect in logical widget coords, a Glass style (or spec) and corners."""

	def __init__(self, rect, style='liquid', radius: float = 40.0, squircle: bool = True, name: str = ''):
		self.rect = QRectF(rect)
		if isinstance(style, model.Glass):
			self.style = style
		else:
			decoded = model.decode(style)
			if decoded is None:
				raise ValueError('GlassPane needs a glass style (not None/off)')
			self.style = decoded
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self.name = str(name)
		self.gl = None   # marker the GPU renderer uses to tell glass cards from picture cards

	def geometry(self) -> QRectF:
		return QRectF(self.rect)

	def __repr__(self):
		return f'GlassPane({self.rect!r}, style={self.style.style!r}, radius={self.radius!r})'


class GlassView(QWidget):
	"""A widget that draws `GlassPane`s over a backdrop image (or the built-in grid), on the GPU when possible.

	Args:
		backdrop: QImage, path or None (None uses the built-in glass-checker grid).
		use_gpu: draw with the OpenGL 4.1 GPU tier when a core context can be created; otherwise the CPU tier.
		merge: smooth-min nearby liquid panes of the same style into one blob (GPU tier; off by default).
		merge_distance: proximity / smooth-min distance in logical px.
		interactive: allow dragging panes with the left mouse button.
	"""

	paneMoved = Signal(object)

	def __init__(self, backdrop=None, parent=None, *, use_gpu: bool = True, merge: bool = False,
	             merge_distance: float = 80.0, interactive: bool = True):
		super().__init__(parent)
		self._panes: list[GlassPane] = []
		self._source: QImage | None = None
		self._backdrop: QImage | None = None
		self._cpuGround: np.ndarray | None = None
		self._cpuCache: dict = {}
		self._gl = None
		self._drag = None
		self._interactive = bool(interactive)
		self._merge = bool(merge)
		self._mergeDistance = float(merge_distance)
		self._use_gpu = bool(use_gpu)
		self.setMinimumSize(64, 64)
		self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
		if self._use_gpu and self._glUsable():
			self._makeGl()
		if backdrop is not None:
			self.setBackdrop(backdrop)

	@staticmethod
	def _glUsable() -> bool:
		try:
			from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
			context = QOpenGLContext()
			if not context.create():
				return False
			surface = QOffscreenSurface()
			surface.setFormat(context.format())
			surface.create()
			ok = context.makeCurrent(surface)
			context.doneCurrent()
			return bool(ok)
		except Exception:  # noqa: BLE001 - no GL here: CPU tier carries on
			return False

	def _makeGl(self):
		from .gpu import GpuGround
		self._gl = GpuGround(self._buildBackdrop(), self._paneItems, self.devicePixelRatioF())
		self._gl.setParent(self)
		self._gl.setGeometry(self.rect())
		self._gl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self._gl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
		self._gl.merge = self._merge
		self._gl.mergeDistance = self._mergeDistance
		self._gl.show()

	def _paneItems(self):
		return self._panes

	# --- public API ---------------------------------------------------------------------------------------------

	@property
	def panes(self) -> list[GlassPane]:
		return list(self._panes)

	@property
	def gpu_active(self) -> bool:
		return self._gl is not None

	def addPane(self, rect, style='liquid', radius: float = 40.0, squircle: bool = True, name: str = '') -> GlassPane:
		pane = GlassPane(rect, style, radius, squircle, name)
		self._panes.append(pane)
		self._changed()
		return pane

	def removePane(self, pane: GlassPane):
		self._panes.remove(pane)
		self._cpuCache.pop(id(pane), None)
		self._changed()

	def clearPanes(self):
		self._panes.clear()
		self._cpuCache.clear()
		self._changed()

	def setBackdrop(self, source):
		"""Set the backdrop from a QImage or image path; scaled to the widget's device pixels."""
		self._source = _loadImage(source)
		self._refreshBackdrop()

	def _buildBackdrop(self) -> QImage:
		dpr = self.devicePixelRatioF()
		w = max(1, int(round(self.width() * dpr))) if self.width() > 1 else int(round(640 * dpr))
		h = max(1, int(round(self.height() * dpr))) if self.height() > 1 else int(round(400 * dpr))
		if self._source is not None:
			return self._source.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		step = max(8, int(round(40 * dpr)))
		array = checker_grid(w, h, step, line=max(1, int(round(2 * dpr))))
		return arrayToImage(np.dstack([array, np.ones(array.shape[:2], np.float32)]))

	def _refreshBackdrop(self):
		image = self._buildBackdrop()
		self._backdrop = image
		self._cpuCache.clear()
		if self._gl is not None:
			self._gl.setGeometry(self.rect())
			self._gl.setImage(image)
			self._gl.merge = self._merge
			self._gl.mergeDistance = self._mergeDistance
			self._gl.update()
		else:
			self._cpuGround = imageToArray(image)
			self.update()

	def _changed(self):
		if self._gl is not None:
			self._gl.merge = self._merge
			self._gl.mergeDistance = self._mergeDistance
			self._gl.update()
		self.update()

	# Qt Properties so QSS `qproperty-merge: true` / Designer can set them
	def _getMerge(self) -> bool:
		return self._merge

	def _setMerge(self, value: bool):
		self._merge = bool(value)
		self._changed()

	merge = Property(bool, _getMerge, _setMerge)

	def _getMergeDistance(self) -> float:
		return self._mergeDistance

	def _setMergeDistance(self, value: float):
		self._mergeDistance = float(value)
		self._changed()

	mergeDistance = Property(float, _getMergeDistance, _setMergeDistance)

	def _getInteractive(self) -> bool:
		return self._interactive

	def _setInteractive(self, value: bool):
		self._interactive = bool(value)

	interactive = Property(bool, _getInteractive, _setInteractive)

	# --- Qt events ----------------------------------------------------------------------------------------------

	def resizeEvent(self, event):
		super().resizeEvent(event)
		self._refreshBackdrop()

	def paintEvent(self, event):
		if self._gl is not None:
			return
		if self._backdrop is None or self._cpuGround is None:
			self._refreshBackdrop()
		painter = QPainter(self)
		painter.drawImage(QRectF(self.rect()), self._backdrop)
		dpr = self.devicePixelRatioF()
		for pane in self._panes:
			key = (pane.rect.x(), pane.rect.y(), pane.rect.width(), pane.rect.height(), pane.style.key(),
			       pane.radius, pane.squircle, dpr)
			hit = self._cpuCache.get(id(pane))
			if hit is None or hit[0] != key:
				r = pane.rect
				x = int(round(r.x() * dpr))
				y = int(round(r.y() * dpr))
				w = max(1, int(round(r.width() * dpr)))
				h = max(1, int(round(r.height() * dpr)))
				face = model.render(self._cpuGround, x, y, w, h, pane.radius * dpr, pane.style, pane.squircle)
				hit = (key, arrayToImage(face))
				self._cpuCache[id(pane)] = hit
			painter.drawImage(pane.rect, hit[1])
		painter.end()

	def _paneAt(self, pos: QPointF):
		for pane in reversed(self._panes):
			if pane.rect.contains(pos):
				return pane
		return None

	def mousePressEvent(self, event):
		if self._interactive and event.button() == Qt.MouseButton.LeftButton:
			pos = event.position()
			pane = self._paneAt(pos)
			if pane is not None:
				self._drag = (pane, pos - pane.rect.topLeft(), id(pane))
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		if self._drag is not None:
			pane, offset, pid = self._drag
			pane.rect.moveTo(event.position() - offset)
			self._cpuCache.pop(pid, None)
			self._changed()
			self.paneMoved.emit(pane)
			event.accept()
			return
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		if self._drag is not None:
			self._drag = None
			event.accept()
			return
		super().mouseReleaseEvent(event)
