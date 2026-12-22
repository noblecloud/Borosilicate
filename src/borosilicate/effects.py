"""A `QGraphicsEffect` that paints a widget or QGraphicsItem as a pane of glass (CPU tier).

    from PySide6.QtWidgets import QWidget
    from borosilicate import GlassEffect

    card = MyCardWidget()
    GlassEffect('liquid', radius=24, backdrop='behind', content=True, target=card)

`GlassEffect` works anywhere `QGraphicsEffect` does: pass `target=` (or call `effect.attach(target)`) to install it on
a `QWidget` or a `QGraphicsItem`. The glass face is built on the CPU with `borosilicate.model.render` from a ground:

* ``backdrop='self'`` (default): the item's own pixels are the ground, so the item becomes a glass rendition of itself
  (frosted / bent / tinted).
* ``backdrop='behind'``: captures what is behind the item -- the parent widget (including its other children) for a
  `QWidget` with a parent, or the scene for a `QGraphicsItem` -- by hiding the item for the capture. The item's own
  content is not part of the ground; set ``content=True`` to draw it on top of the glass.
* a `QImage` or image path: that picture, stretched to the item's size, is the ground. ``content=True`` draws the
  item's own pixels on top.

The face is cached while the ground's key (the source pixmap's key, the image, or the style, size and radius) is
unchanged. ``backdrop='behind'`` captures and rebuilds the face on every repaint: it re-renders the parent or scene
each time, so it is for static backdrops or cards that rarely move; for animation use a fixed backdrop image, or
`GlassView` / the GPU tier.

Limitations: a top-level widget has nothing behind it that Qt can grab, and an item in a scene is captured as its
scene bounding rectangle (no undo of item or view transforms). Both fall back to ``backdrop='self'`` with a warning.
"""
from __future__ import annotations

import os
import warnings
import weakref
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsEffect, QGraphicsItem, QWidget

from . import model
from .widgets import _loadImage, arrayToImage, imageToArray

__all__ = ('GlassEffect',)


class GlassEffect(QGraphicsEffect):
	"""Render a widget or QGraphicsItem as a glass pane (CPU face).

	Args:
		style: a glass spec (string, dict or `Glass`, as `borosilicate.decode` takes); None/off raises ValueError.
		radius: corner radius in logical pixels (default 20); at or above half the short side the pane is a
			circle or capsule.
		squircle: continuous-curvature corners (default True); ignored for a circle or capsule.
		backdrop: ``'self'`` (default, the item's own pixels), ``'behind'`` (capture the parent widget or scene
			behind the item), or a `QImage` / image path.
		content: draw the item's own pixels over the glass when the ground is not the item itself (default False).
		target: optional QWidget or QGraphicsItem to install the effect on now (same as `attach`).
	"""

	def __init__(self, style='liquid', radius: float = 20.0, squircle: bool = True, backdrop='self',
	             content: bool = False, target=None):
		super().__init__()
		self._glass = self._decode(style)
		self._radius = self._checkRadius(radius)
		self._squircle = bool(squircle)
		self._backdrop = 'self'
		self._backdropImage = None
		self._content = bool(content)
		self._targetRef = None
		self._cache = None
		self._drawing = False
		self._warned: set[str] = set()
		self._setBackdrop(backdrop, update=False)
		if target is not None:
			self.attach(target)

	# --- properties ---------------------------------------------------------------------------------------------

	@staticmethod
	def _decode(style):
		if isinstance(style, model.Glass):
			return style
		decoded = model.decode(style)
		if decoded is None:
			raise ValueError('GlassEffect needs a glass style (not None/off)')
		return decoded

	@staticmethod
	def _checkRadius(radius) -> float:
		value = float(radius)
		if not value >= 0.0:
			raise ValueError(f'radius must be zero or more, not {radius!r}')
		return value

	@property
	def style(self):
		"""The decoded `Glass` style."""
		return self._glass

	@style.setter
	def style(self, value):
		self._glass = self._decode(value)
		self._invalidate()

	@property
	def radius(self) -> float:
		return self._radius

	@radius.setter
	def radius(self, value):
		self._radius = self._checkRadius(value)
		self._invalidate()

	@property
	def squircle(self) -> bool:
		return self._squircle

	@squircle.setter
	def squircle(self, value):
		self._squircle = bool(value)
		self._invalidate()

	@property
	def content(self) -> bool:
		"""Draw the item's own pixels over the glass (only when the backdrop is not the item itself)."""
		return self._content

	@content.setter
	def content(self, value):
		self._content = bool(value)
		self.update()

	@property
	def backdrop(self):
		"""``'self'``, ``'behind'``, a `QImage` or the path it was loaded from."""
		return self._backdrop

	@backdrop.setter
	def backdrop(self, value):
		self._setBackdrop(value)

	def _setBackdrop(self, value, update=True):
		if value is None:
			value = 'self'
		image = None
		if isinstance(value, str) and value in ('self', 'behind'):
			pass
		elif isinstance(value, (QImage, Path)) or (isinstance(value, str) and value not in ('self', 'behind')):
			image = _loadImage(value)
		elif isinstance(value, os.PathLike):
			value = Path(value)
			image = _loadImage(value)
		else:
			raise TypeError(f"backdrop must be 'self', 'behind', a QImage or an image path, not {type(value).__name__}")
		self._backdrop = value
		self._backdropImage = image
		self._cache = None
		if update:
			self.update()

	def _invalidate(self):
		self._cache = None
		self.update()

	def refresh(self):
		"""Forget the cached face and repaint (after the backdrop or the content behind the item changed)."""
		self._invalidate()

	# --- installation -------------------------------------------------------------------------------------------

	def attach(self, target):
		"""Install this effect on a `QWidget` or `QGraphicsItem` (`target.setGraphicsEffect(self)`) and remember it,
		so ``backdrop='behind'`` knows what to capture. Returns the effect.

		The effect is also kept alive on the target: PySide does not transfer ownership on `setGraphicsEffect`, so a
		temporary effect (``widget.setGraphicsEffect(GlassEffect(...))``) is otherwise collected straight away.
		"""
		target.setGraphicsEffect(self)
		try:
			target._borosilicateGlassEffect = self
		except Exception:  # noqa: BLE001 - a wrapper that takes no Python attributes; the caller keeps a reference
			pass
		try:
			self._targetRef = weakref.ref(target)
		except TypeError:  # a wrapped C++ item that cannot be weakly referenced
			self._targetRef = lambda: target
		return self

	def _target(self):
		return None if self._targetRef is None else self._targetRef()

	def _warnOnce(self, key: str, message: str):
		if key not in self._warned:
			self._warned.add(key)
			warnings.warn(message, RuntimeWarning, stacklevel=3)

	# --- drawing ------------------------------------------------------------------------------------------------

	def draw(self, painter: QPainter):
		if self._drawing:  # a capture re-entered the effect: paint nothing, so the ground excludes the item
			return
		offset = QPoint()
		pixmap = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, offset, QGraphicsEffect.PixmapPadMode.NoPad)
		if pixmap.isNull():
			return
		w, h = pixmap.width(), pixmap.height()
		if w < 1 or h < 1:
			return
		dpr = float(pixmap.devicePixelRatio() or 1.0)
		rect = QRectF(float(offset.x()), float(offset.y()), w / dpr, h / dpr)
		ground, key, isSelf = self._ground(pixmap, w, h)
		if ground is None:
			self._warnOnce('behind',
				"GlassEffect backdrop='behind' could not capture what is behind the item (install it with "
				"`effect.attach(target)` or `GlassEffect(..., target=widget)` on a child widget or a scene item); "
				"drawing the item itself")
			ground, key, isSelf = pixmap.toImage(), ('self', pixmap.cacheKey()), True
		face = self._face(ground, w, h, dpr, key)
		if face.width() > w or face.height() > h:
			spad = (face.width() - w) / (2.0 * dpr)
			painter.drawImage(QRectF(rect.x() - spad, rect.y() - spad, face.width() / dpr, face.height() / dpr), face)
		else:
			painter.drawImage(rect, face)
		if self._content and not isSelf:
			painter.drawPixmap(offset, pixmap)

	def _ground(self, pixmap: QPixmap, w: int, h: int):
		"""The ground image (w x h pixels), its cache key, and whether it is the item's own pixels."""
		backdrop = self._backdrop
		if backdrop in ('self', None):
			return pixmap.toImage(), ('self', pixmap.cacheKey()), True
		if backdrop == 'behind':
			image = self._captureBehind(w, h)
			if image is None:
				return None, None, True
			return image, None, False
		image = self._backdropImage
		if image.size() != QSize(w, h):
			image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		return image, ('image', image.cacheKey(), w, h), False

	def _captureBehind(self, w: int, h: int):
		"""What is drawn behind the attached target, at w x h pixels, or None when there is nothing to capture."""
		target = self._target()
		if target is None:
			return None
		self._drawing = True
		try:
			if isinstance(target, QWidget):
				parent = target.parentWidget()
				if parent is None or target.width() < 1 or target.height() < 1:
					return None
				was = target.isVisible()
				target.setVisible(False)
				try:
					grabbed = parent.grab(QRect(target.pos(), target.size()))
				finally:
					if was:
						target.setVisible(True)
				image = grabbed.toImage()
			elif isinstance(target, QGraphicsItem):
				scene = target.scene()
				rect = target.sceneBoundingRect()
				if scene is None or rect.width() <= 0 or rect.height() <= 0:
					return None
				pixmap = QPixmap(w, h)
				pixmap.fill(Qt.GlobalColor.transparent)
				painter = QPainter(pixmap)
				painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
				painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
				was = target.isVisible()
				target.setVisible(False)
				try:
					scene.render(painter, QRectF(0, 0, w, h), rect, Qt.AspectRatioMode.IgnoreAspectRatio)
				finally:
					if was:
						target.setVisible(True)
					painter.end()
				image = pixmap.toImage()
			else:
				return None
		except Exception as error:  # noqa: BLE001 - a failed capture falls back to the item itself
			self._warnOnce(f'capture:{error}', f'GlassEffect could not capture the backdrop behind the item ({error}); '
			                                   'drawing the item itself')
			return None
		finally:
			self._drawing = False
		if image is None or image.isNull():
			return None
		if image.width() != w or image.height() != h:
			image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		return image

	def _face(self, ground: QImage, w: int, h: int, dpr: float, key):
		cacheKey = None if key is None else (key, self._glass.key(), self._radius, self._squircle, w, h, dpr)
		if cacheKey is not None and self._cache is not None and self._cache[0] == cacheKey:
			return self._cache[1]
		face = model.render(imageToArray(ground), 0, 0, w, h, self._radius * dpr, self._glass, self._squircle)
		image = arrayToImage(face)
		if cacheKey is not None:
			self._cache = (cacheKey, image)
		return image
