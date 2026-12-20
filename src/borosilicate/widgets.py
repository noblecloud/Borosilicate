"""Qt widgets for liquid glass: `GlassPane` (one pane) and `GlassView` (a widget that draws panes over a backdrop).

`GlassView` is self-contained: give it a backdrop image (or use the built-in grid) and add `GlassPane`s. It draws on
the GPU when a context can be made, preferring the `QRhiWidget` tier (`borosilicate.rhi`: Metal, Vulkan, Direct 3D or
OpenGL through Qt's RHI) and falling back to the OpenGL 4.1 `QOpenGLWidget` tier (`borosilicate.gpu`), then to the CPU
tier (`borosilicate.model.render`). `gpu_tier='auto'` picks the RHI tier on macOS (Metal, verified) and when
`BOROSILICATE_RHI_API` explicitly selects an RHI API; other platforms use the OpenGL fallback until their RHI backends
are verified. Choose the tier with `gpu_tier=` or `BOROSILICATE_GPU_TIER` (`auto`, `rhi`, `opengl`, `cpu`). Panes are
in logical widget coordinates; drag one with the mouse when `interactive` is on (default).

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRectF
    from borosilicate import GlassView

    app = QApplication([])
    view = GlassView(merge=True)
    view.addPane(QRectF(40, 40, 260, 200), {'style': 'liquid', 'look': 'thin'})
    view.addPane(QRectF(318, 40, 200, 200), {'style': 'liquid', 'look': 'thin'})
    view.resize(900, 600)
    view.show()
    app.exec()
"""
from __future__ import annotations

import os
import sys
import warnings
from pathlib import Path

import numpy as np

from PySide6.QtCore import Property, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap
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
	"""One glass pane in a `GlassView`: rect in logical widget coords, a Glass style (or spec) and corners.

	`radius` at or above half the pane's short side always draws a circle (or capsule), whether or not `squircle` is
	set. After changing a pane in place (`pane.rect`, `pane.style`, `pane.radius`, `pane.squircle`, or the `set*`
	methods), the view repaints: the setters call `GlassView.refresh()`; direct attribute writes need `view.refresh()`.
	"""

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
		self._view = None

	def geometry(self) -> QRectF:
		return QRectF(self.rect)

	def _touch(self):
		if self._view is not None:
			self._view._paneChanged(self)

	def setRect(self, rect):
		self.rect = QRectF(rect)
		self._touch()
		return self

	def setStyle(self, style):
		if isinstance(style, model.Glass):
			self.style = style
		else:
			decoded = model.decode(style)
			if decoded is None:
				raise ValueError('GlassPane needs a glass style (not None/off)')
			self.style = decoded
		self._touch()
		return self

	def setRadius(self, radius: float):
		self.radius = float(radius)
		self._touch()
		return self

	def setSquircle(self, squircle: bool):
		self.squircle = bool(squircle)
		self._touch()
		return self

	def __repr__(self):
		return f'GlassPane({self.rect!r}, style={self.style.style!r}, radius={self.radius!r})'


class _Overlay(QWidget):
	"""A transparent child of a `GlassView` that calls its painter function; ignores the mouse."""

	def __init__(self, view, paint):
		super().__init__(view)
		self._paint = paint
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
		                       | QPainter.RenderHint.SmoothPixmapTransform)
		self._paint(painter)
		painter.end()


class GlassView(QWidget):
	"""A widget that draws `GlassPane`s over a backdrop image (or the built-in grid), on the GPU when possible.

	Args:
		backdrop: QImage, path or None (None uses the built-in glass-checker grid).
		use_gpu: draw on a GPU tier when one can be made; `False` forces the CPU tier.
		merge: smooth-min nearby liquid panes of the same style into one blob (GPU tiers; off by default).
		merge_distance: proximity / smooth-min distance in logical px.
		interactive: allow dragging panes with the left mouse button.
		gpu_tier: `'auto'` (default), `'rhi'` (QRhiWidget only), `'opengl'` (QOpenGLWidget only) or `'cpu'`.
			`auto` uses RHI on macOS and when `BOROSILICATE_RHI_API` names an API; other platforms use the OpenGL
			fallback. `None` reads `BOROSILICATE_GPU_TIER`; `BOROSILICATE_RHI_API` picks an RHI API (`metal`,
			`vulkan`, `opengl`, `d3d11`, `d3d12`).
	"""

	paneMoved = Signal(object)

	def __init__(self, backdrop=None, parent=None, *, use_gpu: bool = True, merge: bool = False,
	             merge_distance: float = 80.0, interactive: bool = True, gpu_tier: str | None = None):
		super().__init__(parent)
		self._panes: list[GlassPane] = []
		self._source: QImage | None = None
		self._backdrop: QImage | None = None
		self._cpuGround: np.ndarray | None = None
		self._cpuCache: dict = {}
		self._gl = None
		self._overlay = None
		self._drag = None
		self._interactive = bool(interactive)
		self._merge = bool(merge)
		self._mergeDistance = float(merge_distance)
		self._use_gpu = bool(use_gpu)
		self._gpu_tier_request = gpu_tier
		self._gpu_tier = 'cpu'
		self._gpu_failure = None
		self._mergeWarned = False
		self.setMinimumSize(64, 64)
		self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
		if self._use_gpu:
			self._selectGpuTier()
		if merge:
			self._warnCpuMerge()
		if backdrop is not None:
			self.setBackdrop(backdrop)

	@staticmethod
	def _normaliseTier(value) -> str:
		text = '' if value is None else str(value).strip().lower()
		if not text:
			return 'auto'
		text = {'gl': 'opengl', 'gpu': 'auto', 'on': 'auto', 'off': 'cpu', 'none': 'cpu'}.get(text, text)
		if text not in ('auto', 'rhi', 'opengl', 'cpu'):
			raise ValueError(f'unknown gpu_tier {value!r}; use auto, rhi, opengl or cpu')
		return text

	def _requestedTier(self) -> str:
		raw = self._gpu_tier_request
		if raw is None:
			raw = os.environ.get('BOROSILICATE_GPU_TIER')
		return self._normaliseTier(raw)

	@staticmethod
	def _rhiAutoAllowed() -> bool:
		"""Auto may choose RHI only on the verified platform (macOS/Metal) or when the caller opts into an
		explicit RHI API with BOROSILICATE_RHI_API for testing. Windows/Linux stay on the OpenGL fallback
		until their RHI backends pass CI; gpu_tier='rhi' still forces RHI anywhere."""
		return sys.platform == 'darwin' or bool(os.environ.get('BOROSILICATE_RHI_API', '').strip())

	def _selectGpuTier(self):
		tier = self._requestedTier()
		if tier == 'cpu':
			self._gpu_tier = 'cpu'
			return
		try_rhi = tier == 'rhi' or (tier == 'auto' and self._rhiAutoAllowed())
		if try_rhi and self._rhiUsable():
			try:
				self._makeRhi()
				self._gpu_tier = 'rhi'
				return
			except ValueError:
				raise
			except Exception as error:
				self._gpu_failure = str(error)
				self._gl = None
			if tier == 'rhi':
				self._gpu_tier = 'cpu'
				return
		elif tier == 'rhi':
			self._gpu_tier = 'cpu'
			return
		if tier in ('auto', 'opengl') and self._glUsable():
			try:
				self._makeGl()
				self._gpu_tier = 'opengl'
				return
			except Exception as error:
				self._gpu_failure = str(error)
				self._gl = None
		self._gpu_tier = 'cpu'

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
			if not ok:
				return False
			try:
				# macOS CI/VM software OpenGL reports a valid context but QOpenGLWidget is not supported and
				# never paints; treat that software renderer as unavailable instead of showing a blank frame.
				if sys.platform == 'darwin':
					renderer = context.functions().glGetString(0x1F01)
					if isinstance(renderer, (bytes, bytearray)):
						renderer = renderer.decode('utf-8', 'replace')
					if 'software' in str(renderer or '').lower():
						return False
			except Exception:
				pass
			finally:
				context.doneCurrent()
			return True
		except Exception:  # noqa: BLE001 - no GL here: CPU tier carries on
			return False

	@staticmethod
	def _rhiUsable() -> bool:
		try:
			from .rhi import RhiGround
			return RhiGround.available()
		except Exception:
			return False

	def _makeGl(self):
		from .gpu import GpuGround
		image = self._buildBackdrop()
		view = GpuGround(image, self._paneItems, self.devicePixelRatioF())
		try:
			view.setParent(self)
			view.setGeometry(self.rect())
			view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
			view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			view.merge = self._merge
			view.mergeDistance = self._mergeDistance
			view.failed.connect(self._glFailed, Qt.ConnectionType.QueuedConnection)
			view.show()
		except Exception:
			view.deleteLater()
			raise
		self._gl = view
		self._gpu_tier = 'opengl'

	def _makeRhi(self):
		from .rhi import RhiGround
		image = self._buildBackdrop()
		view = RhiGround(image, self._paneItems, self.devicePixelRatioF())
		try:
			view.setParent(self)
			view.setGeometry(self.rect())
			view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
			view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			view.merge = self._merge
			view.mergeDistance = self._mergeDistance
			view.failed.connect(self._rhiFailed, Qt.ConnectionType.QueuedConnection)
			view.show()
		except Exception:
			view.deleteLater()
			raise
		self._gl = view
		self._gpu_tier = 'rhi'

	def _rhiFailed(self, reason):
		if self._gpu_tier != 'rhi' or self._gl is None:
			return
		self._gpu_failure = reason or getattr(self._gl, 'error', '')
		view = self._gl
		self._gl = None
		try:
			view.failed.disconnect(self._rhiFailed)
		except Exception:
			pass
		view.hide()
		view.setParent(None)
		view.deleteLater()
		self._gpu_tier = 'cpu'
		# A window that already holds a QRhiWidget must not also host a QOpenGLWidget: on macOS the
		# Metal layer and a late NSOpenGLContext collide. Fall back to CPU here; choosing the OpenGL
		# tier is still automatic when QRhiWidget is unavailable up front, or via gpu_tier='opengl'.
		self._warnCpuMerge()
		self.update()

	def _glFailed(self, reason):
		if self._gpu_tier != 'opengl' or self._gl is None:
			return
		reason = reason or getattr(self._gl, 'error', '') or 'OpenGL tier failed to initialize'
		self._gpu_failure = reason
		view = self._gl
		self._gl = None
		try:
			view.failed.disconnect(self._glFailed)
		except Exception:
			pass
		view.hide()
		view.setParent(None)
		view.deleteLater()
		self._gpu_tier = 'cpu'
		warnings.warn(f'OpenGL tier failed ({reason}); falling back to the CPU tier', RuntimeWarning, stacklevel=2)
		self._warnCpuMerge()
		self.update()

	@property
	def gpu_tier(self) -> str:
		"""The GPU tier in use: `'rhi'`, `'opengl'` or `'cpu'`."""
		return self._gpu_tier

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
		pane._view = self
		self._panes.append(pane)
		self._changed()
		return pane

	def removePane(self, pane: GlassPane):
		self._panes.remove(pane)
		pane._view = None
		self._cpuCache.pop(id(pane), None)
		self._changed()

	def clearPanes(self):
		for pane in self._panes:
			pane._view = None
		self._panes.clear()
		self._cpuCache.clear()
		self._changed()

	def refresh(self):
		"""Repaint after editing panes in place (after writing `pane.style`, `pane.rect`, ... directly).
		`GlassPane.setRect/setStyle/setRadius/setSquircle` already call this for you."""
		self._cpuCache.clear()
		self._changed()

	def _paneChanged(self, pane: GlassPane):
		self._cpuCache.pop(id(pane), None)
		self._changed()

	def _warnCpuMerge(self):
		if self._gl is None and self._merge and not self._mergeWarned:
			self._mergeWarned = True
			warnings.warn('GlassView merge=True has no effect on the CPU tier (no GPU tier is available); '
			              'panes are drawn separately', RuntimeWarning, stacklevel=3)

	def setOverlay(self, paint):
		"""Draw your own content (text, icons, controls) on top of the panes.

		`paint(painter)` is called with a `QPainter` (antialiased) in logical widget coordinates every time the view
		repaints, after the backdrop and every pane, on both the GPU and CPU tier. The overlay ignores the mouse, so
		panes stay draggable. Pass `None` to remove it. Call `view.update()` to repaint after your state changes."""
		if getattr(self, '_overlay', None) is not None:
			self._overlay.deleteLater()
			self._overlay = None
		if paint is not None:
			self._overlay = _Overlay(self, paint)
			self._overlay.setGeometry(self.rect())
			self._overlay.show()
			self._overlay.raise_()

	def grabImage(self, scale: float = 1.0) -> QImage:
		"""Render the whole view (backdrop, panes and overlay) to a `QImage`, `scale` times the widget size in pixels.
		Works offscreen, for screenshots; the view is shown first if it is not."""
		if not self.isVisible():
			self.show()
		from PySide6.QtWidgets import QApplication
		for _ in range(4):
			QApplication.processEvents()
		pixmap = self.grab()
		image = pixmap.toImage()
		want = (round(self.width() * scale), round(self.height() * scale))
		if (image.width(), image.height()) != want:
			image = image.scaled(*want, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		image.setDevicePixelRatio(1.0)
		return image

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
		self._warnCpuMerge()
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
		if getattr(self, '_overlay', None) is not None:
			self._overlay.setGeometry(self.rect())
			self._overlay.raise_()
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
