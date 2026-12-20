"""Style integration: `GlassStyle`, a `QProxyStyle` that paints glass behind widgets and standard controls.

Mark a widget with a dynamic property `glass` holding a glass spec (a string or mapping, as `borosilicate.decode`
takes) and install the style::

    app.setStyle(GlassStyle())
    card = MyCard()                       # a child of a painted parent
    card.setProperty('glass', 'liquid')

When Qt asks the style to paint the widget's background through `QStyle.PE_Widget` -- plain `QWidget` / `QFrame`
widgets do when `WA_StyledBackground` is set (the style's `polish` sets it for widgets that have `glass`) -- the style
captures what is behind the widget, builds a glass face with the CPU tier and draws it in place of the base style's
background. The widget's content and children are drawn on top as usual.

When the widget sits inside a `GlassView` whose GPU tier is active (`GlassSurface` is the convenient host), the style
does not build a CPU face: it registers the widget's face as a `GlassPane` on the view, keeps the pane mapped to the
widget as it moves, resizes, shows, hides or is destroyed, and draws only the widget's own text, icons, indicators and
focus ring. Hover, press, checked, focus and disabled states update the pane's style, so controls stay transparent
over the GPU layer. Faces of top-level windows (menus, dialogs, tooltips) stay on the CPU tier and use the GPU view's
backdrop under the window as their ground.

The same property on a standard control replaces that control's own panel with a glass face while its label, icon,
focus, hover and pressed states keep coming from the base style:

* `QPushButton`, `QToolButton` (capsule face, label and icon on top)
* `QLineEdit` (glass field; the frame primitive is dropped)
* `QComboBox` (glass field plus a drawn chevron; the drop-down list stays native)
* `QCheckBox`, `QRadioButton` (glass box or disc indicator, check or dot drawn in the text colour)
* `QSlider` (glass groove, lit fill and glass handle in either orientation)
* `QProgressBar` (glass track and glass progress fill; the native label stays)
* `QTabBar` / `QTabWidget` (glass tab shapes; the tab pane frame gets one face)
* `QMenu` (glass panel and glass highlight pill for the hovered item, native item text, icons and checks)
* `QListWidget` / `QListView` (glass pill on selected and hovered rows; the view is made transparent)
* `QGroupBox`, `QToolBar` (glass container face)

Style sheets can select those widgets on the property, e.g. ``*[glass="liquid"] QLabel { color: white; }``; the glass
background itself comes from the property plus this style, because Qt style sheets cannot add an effect or run a
shader. Dynamic properties tune it per widget: `glassRadius` (float, default is chosen per control: capsules for
buttons, fields and pills, the style's `radius` for menus, dialogs and panels) and `glassSquircle` (bool, default the
style's `squircle`). `glassBackdrop` may hold a `QImage` or image path to use instead of capturing what is behind a
widget, which is useful for top-level windows and for a fixed backdrop.

Notes and limits (experimental):

* Install the style on the application (`app.setStyle(GlassStyle())`) when style sheets are in use. Setting the style
  on one widget under a parent style sheet is not supported: Qt's style proxy stacking breaks there. The wrappers in
  `borosilicate.controls` install a local `GlassStyle` when the application has none.
* A top-level widget (a menu, popup or dialog) captures the owner window's background when it has a parent window;
  otherwise set `glassBackdrop`. Top-level glass widgets get `WA_TranslucentBackground` so their rounded corners show
  what is behind them.
* The background is captured and the face rebuilt on every repaint of the widget, so this is for static panels and
  controls, not per-frame animation. Use `GlassView` (GPU) or `GlassEffect` with a fixed backdrop image instead.
* Editable combo boxes keep their native text field; the field is made transparent over the glass combo face.
"""
from __future__ import annotations

import warnings
from dataclasses import replace

import numpy as np

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSlider, QCheckBox, QComboBox, QGroupBox,
                               QLineEdit, QMenu, QProgressBar, QProxyStyle, QPushButton, QRadioButton, QStyle,
                               QStyleOptionMenuItem, QTabBar, QTabWidget, QToolBar, QToolButton, QWidget)

from . import model
from .palette import accent as _accent, isDark as _isDark, role as _role, withAlpha as _withAlpha
from .widgets import GlassView, _loadImage, arrayToImage, imageToArray

__all__ = ('GlassStyle',)

_GLASS_OFF = (None, False, '', 'off', 'none', 'false')

#: Native controls that paint their own panel through a dedicated primitive/control hook. They must not also take the
#: generic `PE_Widget` background face, or the glass would be composited twice. Custom subclasses of QWidget/QFrame/
#: QAbstractButton/QDialog (switches, segmented controls, rows, popovers) still use the `PE_Widget` route.
_OWN_PANEL = (QPushButton, QToolButton, QCheckBox, QRadioButton, QLineEdit, QComboBox, QAbstractSlider, QProgressBar, QTabBar,
              QMenu, QAbstractItemView, QGroupBox, QToolBar)


def _imageHasContent(image: QImage) -> bool:
	"""True when any pixel of `image` has a non-zero alpha channel."""
	if image is None or image.isNull():
		return False
	img = image.convertToFormat(QImage.Format.Format_RGBA8888)
	w, h = img.width(), img.height()
	if w < 1 or h < 1:
		return False
	raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
	return bool(raw[:, :w * 4].reshape(h, w, 4)[..., 3].max() > 0)


def _fitArray(array: np.ndarray, w: int, h: int) -> np.ndarray:
	"""Resample a float RGB array to `h` x `w` (nearest) if rounding made it the wrong size."""
	gh, gw = array.shape[:2]
	if (gh, gw) == (h, w):
		return array
	if gh < 1 or gw < 1:
		return np.zeros((h, w, 3), np.float32)
	ys = np.clip((np.arange(h) * gh / max(1, h)).astype(np.int32), 0, gh - 1)
	xs = np.clip((np.arange(w) * gw / max(1, w)).astype(np.int32), 0, gw - 1)
	return array[np.ix_(ys, xs)]


class GlassStyle(QProxyStyle):
	"""A `QProxyStyle` that paints a glass face behind widgets and standard controls whose dynamic property `glass` is set.

	Args:
		base: optional base style (default: the application style, as `QProxyStyle()` uses).
		radius: default corner radius in logical pixels for glass panels (default 16).
		squircle: default corner shape for glass widgets (default True).
	"""

	def __init__(self, base=None, radius: float = 16.0, squircle: bool = True):
		if base is not None:
			super().__init__(base)
		else:
			super().__init__()
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self._warned: set[str] = set()
		self._active: set[int] = set()
		self._suppressPanels: set[int] = set()

	def polish(self, widget):
		super().polish(widget)
		if not isinstance(widget, QWidget):
			return
		if widget.property('glass') not in _GLASS_OFF:
			widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
			widget.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
			if widget.isWindow():
				widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
			if isinstance(widget, QTabWidget):
				try:
					bar = widget.tabBar()
					if bar.property('glass') in _GLASS_OFF:
						bar.setProperty('glass', widget.property('glass'))
					if widget.property('glassRadius') not in (None, '') and bar.property('glassRadius') in (None, ''):
						bar.setProperty('glassRadius', widget.property('glassRadius'))
				except Exception:  # noqa: BLE001 - a custom tab widget might not have a bar yet
					pass
			if isinstance(widget, QAbstractItemView):
				try:
					viewport = widget.viewport()
					viewport.setAutoFillBackground(False)
					viewport.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
					widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
					palette = widget.palette()
					palette.setColor(QPalette.ColorRole.HighlightedText, palette.color(QPalette.ColorRole.Text))
					widget.setPalette(palette)
				except Exception:  # noqa: BLE001
					pass

	def drawPrimitive(self, element, option, painter, widget=None):
		if widget is not None and id(widget) not in self._active:
			if element == QStyle.PrimitiveElement.PE_Widget:
				state = getattr(option, 'state', None)
				if self._drawWidgetGlass(widget, painter, state):
					return
			else:
				try:
					if self._drawControlPrimitive(element, option, painter, widget):
						return
				except Exception as error:  # noqa: BLE001 - a failed face falls back to the base style
					self._warnOnce(f'primitive:{type(error).__name__}', f'GlassStyle: glass primitive failed ({error}); '
					                                                  'painting normally')
		return super().drawPrimitive(element, option, painter, widget)

	def drawControl(self, element, option, painter, widget=None):
		if widget is not None and id(widget) not in self._active:
			try:
				if self._drawControlWidget(element, option, painter, widget):
					return
			except Exception as error:  # noqa: BLE001
				self._warnOnce(f'control:{type(error).__name__}', f'GlassStyle: glass control failed ({error}); '
				                                                 'painting normally')
		return super().drawControl(element, option, painter, widget)

	def drawComplexControl(self, control, option, painter, widget=None):
		if widget is not None and id(widget) not in self._active:
			try:
				if self._drawComplex(control, option, painter, widget):
					return
			except Exception as error:  # noqa: BLE001
				self._warnOnce(f'complex:{type(error).__name__}', f'GlassStyle: glass control failed ({error}); '
				                                                 'painting normally')
		return super().drawComplexControl(control, option, painter, widget)

	def _warnOnce(self, key: str, message: str):
		if key not in self._warned:
			self._warned.add(key)
			warnings.warn(message, RuntimeWarning, stacklevel=4)

	# --- specs and geometry ------------------------------------------------------------------------------------

	def _glassSpec(self, widget: QWidget):
		spec = widget.property('glass')
		if spec in _GLASS_OFF:
			return None
		try:
			glass = model.decode(spec)
		except (TypeError, ValueError) as error:
			self._warnOnce(f'decode:{error}', f'GlassStyle: widget {widget.objectName() or type(widget).__name__!r} has an '
			                                     f'invalid glass property ({error}); painting normally')
			return None
		return glass

	def _radius(self, widget: QWidget, rect: QRectF, kind: str = 'panel') -> float:
		raw = widget.property('glassRadius')
		if raw not in (None, ''):
			try:
				return max(0.0, float(raw))
			except (TypeError, ValueError):
				pass
		w, h = max(0.0, rect.width()), max(0.0, rect.height())
		short = min(w, h)
		if kind == 'pill':
			return short / 2.0
		if kind == 'check':
			return min(self.radius, short * 0.32)
		if kind == 'field':
			return max(6.0, min(10.0, short * 0.3))
		if kind == 'circle':
			return short / 2.0
		if kind == 'tab':
			return min(self.radius, short / 2.0)
		return min(self.radius, short / 2.0 if short > 0 else self.radius)

	def _squircle(self, widget: QWidget, default: bool | None = None) -> bool:
		raw = widget.property('glassSquircle')
		if raw not in (None, ''):
			return bool(raw)
		return self.squircle if default is None else bool(default)

	def _dpr(self, painter: QPainter, widget: QWidget) -> float:
		try:
			dpr = float(painter.device().devicePixelRatioF())
		except Exception:  # noqa: BLE001 - fall back to the widget's own ratio
			dpr = float(widget.devicePixelRatioF() or 1.0)
		return dpr if dpr > 0 else 1.0

	def _gpuHost(self, widget: QWidget):
		"""The GPU `GlassView` above `widget` when one can draw the widget's glass face on its GPU layer."""
		if widget is None or not isinstance(widget, QWidget) or widget.isWindow():
			return None
		ancestor = widget.parentWidget()
		while ancestor is not None:
			if isinstance(ancestor, GlassView):
				return ancestor if ancestor.gpu_active else None
			if ancestor.isWindow():
				return None
			ancestor = ancestor.parentWidget()
		return None

	def _backdropImage(self, widget: QWidget):
		value = widget.property('glassBackdrop')
		if value in _GLASS_OFF:
			return None
		try:
			if isinstance(value, QImage):
				return value if not value.isNull() else None
			return _loadImage(value)
		except Exception as error:  # noqa: BLE001
			self._warnOnce(f'backdrop:{error}', f'GlassStyle: invalid glassBackdrop ({error}); capturing behind instead')
			return None

	def _renderRegion(self, target: QWidget, region: QRect, dpr: float):
		if target is None or region.width() < 1 or region.height() < 1:
			return None
		w = max(1, int(round(region.width() * dpr)))
		h = max(1, int(round(region.height() * dpr)))
		pixmap = QPixmap(w, h)
		pixmap.setDevicePixelRatio(dpr)
		pixmap.fill(Qt.GlobalColor.transparent)
		painter = QPainter(pixmap)
		try:
			# No DrawWindowBackground: a plain layout page must stay transparent instead of contributing its
			# palette fill, while a widget whose paintEvent draws its own backdrop still paints normally.
			target.render(painter, QPoint(0, 0), QRegion(region), QWidget.RenderFlag(0))
		finally:
			painter.end()
		image = pixmap.toImage()
		if not _imageHasContent(image):
			return None
		return _fitArray(imageToArray(image), w, h)

	def _gpuBackdropGround(self, owner: QWidget, region: QRect, dpr: float):
		'''Ground for a top-level window over a GPU `GlassView`: its backdrop under `region`, in device pixels.

		A window (menu, dialog, tooltip) renders on the CPU tier; `QWidget.render` does not capture a GPU canvas,
		so crop the owner view's backdrop instead of falling back to a flat palette colour.
		'''
		target = owner
		while target is not None:
			if isinstance(target, GlassView) and target.gpu_active:
				backdrop = target._backdrop
				if backdrop is None or backdrop.isNull():
					return None
				try:
					origin = owner.mapTo(target, region.topLeft())
				except Exception:  # noqa: BLE001
					return None
				w = max(1, int(round(region.width() * dpr)))
				h = max(1, int(round(region.height() * dpr)))
				targetDpr = target.devicePixelRatioF() or 1.0
				x = int(round(origin.x() * targetDpr))
				y = int(round(origin.y() * targetDpr))
				cropRect = QRect(x, y, w, h)
				clamped = cropRect.intersected(backdrop.rect())
				if clamped.width() < 1 or clamped.height() < 1:
					return None
				piece = backdrop.copy(clamped)
				if piece.isNull():
					return None
				array = imageToArray(piece)
				if clamped != cropRect:
					filled = np.empty((h, w, 3), np.float32)
					filled[:] = array.reshape(-1, 3).mean(axis=0)
					offsetX = clamped.x() - cropRect.x()
					offsetY = clamped.y() - cropRect.y()
					fitted = _fitArray(array, clamped.width(), clamped.height())
					filled[offsetY:offsetY + clamped.height(), offsetX:offsetX + clamped.width()] = fitted
					array = filled
				return _fitArray(array, w, h)
			target = target.parentWidget()
		return None

	def _syntheticGround(self, widget: QWidget, w: int, h: int) -> np.ndarray:
		color = widget.palette().color(QPalette.ColorRole.Window)
		if not color.isValid():
			color = QColor('#20242c')
		rgb = np.array([color.redF(), color.greenF(), color.blueF()], np.float32)
		return np.tile(rgb, (max(1, h), max(1, w), 1))

	def _ground(self, widget: QWidget, dpr: float) -> np.ndarray:
		"""The picture behind `widget`'s whole rect (device resolution), capturing ancestors and their glass faces."""
		w = max(1, int(round(widget.width() * dpr)))
		h = max(1, int(round(widget.height() * dpr)))
		backdrop = self._backdropImage(widget)
		if backdrop is not None:
			image = backdrop
			if image.width() != w or image.height() != h:
				image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
			return _fitArray(imageToArray(image), w, h)
		if widget.isWindow():
			owner = widget.parentWidget()
			if owner is not None:
				try:
					origin = owner.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0)))
				except Exception:  # noqa: BLE001
					origin = widget.pos()
				region = QRect(origin, widget.size())
				ground = self._renderRegion(owner, region, dpr)
				if ground is not None:
					return ground
				ground = self._gpuBackdropGround(owner, region, dpr)
				if ground is not None:
					return ground
		else:
			ancestor = widget.parentWidget()
			while ancestor is not None:
				try:
					origin = widget.mapTo(ancestor, QPoint(0, 0))
				except Exception:  # noqa: BLE001
					origin = widget.pos()
				ground = self._renderRegion(ancestor, QRect(origin, widget.size()), dpr)
				if ground is not None:
					return ground
				ancestor = ancestor.parentWidget()
		return self._syntheticGround(widget, w, h)

	def _drawFace(self, widget: QWidget, painter: QPainter, rect: QRectF, glass, radius: float, squircle: bool,
	              ground: np.ndarray | None = None, dpr: float | None = None) -> bool:
		dpr = dpr or self._dpr(painter, widget)
		clip = QRectF(rect).intersected(QRectF(widget.rect()))
		if clip.width() < 0.5 or clip.height() < 0.5:
			return False
		if ground is None:
			ground = self._ground(widget, dpr)
		w = max(1, int(round(clip.width() * dpr)))
		h = max(1, int(round(clip.height() * dpr)))
		x0 = int(round(clip.x() * dpr))
		y0 = int(round(clip.y() * dpr))
		gh, gw = ground.shape[:2]
		x0c, y0c = max(0, x0), max(0, y0)
		x1c, y1c = min(gw, x0 + w), min(gh, y0 + h)
		if x1c <= x0c or y1c <= y0c:
			return False
		crop = ground[y0c:y1c, x0c:x1c]
		if (y1c - y0c, x1c - x0c) != (h, w):
			crop = _fitArray(crop, w, h)
		face = model.render(crop, 0, 0, w, h, max(0.0, radius) * dpr, glass, squircle)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		painter.drawImage(QRectF(clip), arrayToImage(face))
		painter.restore()
		return True

	def paintWidgetGlass(self, widget: QWidget, painter: QPainter, rect: QRectF | None = None, glass=None,
	                    radius: float | None = None, squircle: bool | None = None, state=None) -> bool:
		"""Paint a glass face for `widget` over `rect` (default the whole widget).

		Useful for custom widgets (and top-level windows such as dialogs) that paint their own background instead of
		going through `PE_Widget`. Respects `glass`, `glassRadius`, `glassSquircle` and `glassBackdrop` properties.
		"""
		if glass is None:
			glass = self._glassSpec(widget)
		if glass is None or widget.width() < 1 or widget.height() < 1:
			return False
		if state is not None:
			glass = self._stateGlass(glass, state)
		if id(widget) in self._active:
			return False
		rect = QRectF(widget.rect()) if rect is None else QRectF(rect)
		press = getattr(widget, '_pressRect', None)
		if callable(press):
			rect = press(rect)
		if radius is None:
			radius = self._radius(widget, rect, 'panel')
		if squircle is None:
			squircle = self._squircle(widget)
		host = self._gpuHost(widget)
		if host is not None:
			if host.syncGlassFace(widget, 'panel', rect, glass, radius, squircle, name='widget'):
				if getattr(widget, '_rim', False):
					self._drawRim(widget, painter, rect, radius)
				return True
		self._active.add(id(widget))
		try:
			dpr = self._dpr(painter, widget)
			ground = self._ground(widget, dpr)
			drawn = self._drawFace(widget, painter, rect, glass, radius, squircle, ground, dpr)
		finally:
			self._active.discard(id(widget))
		if drawn and getattr(widget, '_rim', False):
			self._drawRim(widget, painter, rect, radius)
		return drawn

	def _drawWidgetGlass(self, widget: QWidget, painter: QPainter, state=None) -> bool:
		if isinstance(widget, _OWN_PANEL) or bool(widget.property('_glassSelfPaint')):
			return False
		if getattr(widget, '_rowSelection', False):
			if self._glassSpec(widget) is None:
				return False
			return self._paintRowSelection(widget, painter)
		if widget.property('_flatPaint'):
			return True
		return self.paintWidgetGlass(widget, painter, state=state)

	def _paintRowSelection(self, widget: QWidget, painter: QPainter) -> bool:
		"""A selected row is a rounded accent wash, not a pane of glass."""
		rect = QRectF(widget.rect())
		press = getattr(widget, '_pressRect', None)
		if callable(press):
			rect = press(rect)
		dark = _isDark(widget)
		radius = min(self._radius(widget, rect, 'panel'), 9.0)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(_withAlpha(_accent(widget), 0.26 if dark else 0.14))
		painter.drawRoundedRect(rect, radius, radius)
		painter.restore()
		return True

	def _stateGlass(self, glass, state, strength: float = 1.0):
		try:
			enabled = bool(state & QStyle.StateFlag.State_Enabled)
			sunken = bool(state & QStyle.StateFlag.State_Sunken)
			hover = bool(state & QStyle.StateFlag.State_MouseOver)
			on = bool(state & QStyle.StateFlag.State_On)
		except Exception:  # noqa: BLE001
			return glass
		if not enabled:
			return replace(glass, shine=glass.shine * 0.6, tintAmount=min(1.0, glass.tintAmount + 0.05))
		if sunken:
			return replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.14 * strength), shine=glass.shine * 0.86)
		if hover:
			return replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.05 * strength), shine=glass.shine * 1.05)
		if on:
			return replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.08 * strength))
		return glass

	def _isFocused(self, widget: QWidget, option) -> bool:
		keyboard = getattr(widget, '_keyboardFocus', None)
		if keyboard is not None:
			return bool(keyboard)
		try:
			if option is not None and bool(option.state & QStyle.StateFlag.State_HasFocus):
				return True
		except Exception:  # noqa: BLE001
			pass
		return bool(widget.hasFocus())

	def _drawFocusRing(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float):
		"""A 3 px accent halo (about 50% alpha) that follows the control's exact corner shape.

		A widget cannot paint outside its own box, so the halo fills the outermost 3 px of `rect`.
		"""
		r = QRectF(rect)
		if r.width() < 8.0 or r.height() < 8.0:
			return
		color = _withAlpha(_accent(widget), 0.5)
		width = 3.0
		half = r.adjusted(width / 2, width / 2, -width / 2, -width / 2)
		rad = max(0.0, min(radius - width / 2, half.width() / 2.0, half.height() / 2.0))
		path = QPainterPath()
		path.addRoundedRect(half, rad, rad)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(color, width))
		painter.drawPath(path)
		painter.restore()

	def _drawRim(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float, strength: float = 1.0):
		"""A 1 px glass rim: bright along the top edge, fading toward the sides, a faint shade at the bottom."""
		r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
		if r.width() < 2.0 or r.height() < 2.0:
			return
		dark = _isDark(widget)
		rad = max(0.0, min(radius - 0.5, r.width() / 2.0, r.height() / 2.0))
		grad = QLinearGradient(r.topLeft(), r.bottomLeft())
		if dark:
			top, mid, low = QColor(255, 255, 255, 96), QColor(255, 255, 255, 20), QColor(255, 255, 255, 34)
		else:
			top, mid, low = QColor(255, 255, 255, 235), QColor(255, 255, 255, 40), QColor(0, 0, 0, 26)
		for stop, color in ((0.0, top), (0.45, mid), (1.0, low)):
			color = QColor(color)
			color.setAlphaF(color.alphaF() * strength)
			grad.setColorAt(stop, color)
		path = QPainterPath()
		path.addRoundedRect(r, rad, rad)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(QBrush(grad), 1.0))
		painter.drawPath(path)
		painter.restore()

	def _drawHairline(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float):
		r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
		rad = max(0.0, min(radius - 0.5, r.width() / 2.0, r.height() / 2.0))
		path = QPainterPath()
		path.addRoundedRect(r, rad, rad)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(_role('separator', _isDark(widget)), 1.0))
		painter.drawPath(path)
		painter.restore()

	def _buttonGlass(self, widget: QWidget, glass):
		"""Tint or fill a button face for its variant, destructive flag or tint colour."""
		variant = widget.property('buttonVariant')
		destructive = bool(widget.property('destructive'))
		tint = widget.property('tint')
		if not variant and not destructive and not tint:
			return glass
		if str(variant).casefold() == 'filled':
			if destructive:
				color = _role('red', _isDark(widget))
			else:
				color = QColor(tint) if tint else _accent(widget)
			if not color.isValid():
				color = QColor('#0088ff')
			rgb = (color.redF(), color.greenF(), color.blueF())
			return replace(glass, tint=rgb, tintAmount=max(0.86, glass.tintAmount), haze=min(0.10, glass.haze), shine=max(0.65, glass.shine))
		if tint:
			color = QColor(tint)
			if color.isValid():
				return replace(glass, tint=(color.redF(), color.greenF(), color.blueF()), tintAmount=max(0.32, glass.tintAmount))
		return glass

	def _paintControlFace(self, widget: QWidget, painter: QPainter, rect: QRectF, glass, state, kind: str = 'pill',
						  squircle: bool | None = None, focus: bool = False, ground: np.ndarray | None = None,
						  dpr: float | None = None, slot: str = 'panel'):
		# Press growth, stretch and follow transform the glass face around the widget (labels stay fixed).
		press = getattr(widget, '_pressRect', None)
		if callable(press) and kind in ('pill', 'panel'):
			rect = press(rect)
		radius = self._radius(widget, rect, kind)
		isSquircle = self._squircle(widget) if squircle is None else squircle
		glass = self._buttonGlass(widget, glass)
		modulated = self._stateGlass(glass, state)
		decorated = slot == 'panel' and kind in ('pill', 'panel', 'field')
		enabled = widget.isEnabled() if slot == 'panel' else bool(state & QStyle.StateFlag.State_Enabled)
		if not enabled:
			painter.save()
			painter.setOpacity(painter.opacity() * 0.45)
		try:
			host = self._gpuHost(widget)
			if host is not None and host.syncGlassFace(widget, slot, rect, modulated, radius, isSquircle, name=kind):
				drawn = True
			else:
				dpr = dpr or self._dpr(painter, widget)
				drawn = self._drawFace(widget, painter, rect, modulated, radius, isSquircle, ground, dpr)
			if drawn and decorated:
				if kind == 'field':
					self._drawHairline(widget, painter, rect, radius)
				else:
					self._drawRim(widget, painter, rect, radius)
		finally:
			if not enabled:
				painter.restore()
		if drawn and focus and enabled and self._isFocused(widget, None):
			self._drawFocusRing(widget, painter, rect, radius)

	# --- primitives ---------------------------------------------------------------------------------------------

	def _drawControlPrimitive(self, element, option, painter, widget: QWidget) -> bool:
		pe = QStyle.PrimitiveElement
		state = getattr(option, 'state', QStyle.StateFlag.State_Enabled)
		# Editable combo boxes draw a child QLineEdit over the combo face; keep that field transparent.
		if element in (pe.PE_PanelLineEdit, pe.PE_FrameLineEdit) and isinstance(widget, QLineEdit):
			parent = widget.parentWidget()
			if isinstance(parent, QComboBox) and self._glassSpec(parent) is not None:
				return True
		glass = self._glassSpec(widget)
		if glass is None:
			return False
		if element in (pe.PE_PanelButtonCommand, pe.PE_PanelButtonTool):
			if id(widget) in self._suppressPanels:
				return True
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'pill', focus=True, slot='panel')
			return True
		if element == pe.PE_PanelLineEdit:
			kind = 'pill' if getattr(widget, '_capsuleField', False) else 'field'
			self._paintControlFace(widget, painter, QRectF(widget.rect()), glass, state, kind, focus=True, slot='panel')
			return True
		if element in (pe.PE_FrameLineEdit, pe.PE_FrameTabBarBase, pe.PE_FrameDefaultButton):
			return True
		if element == pe.PE_FrameFocusRect:
			return True
		if element == pe.PE_IndicatorCheckBox:
			self._paintCheckIndicator(widget, option, painter, glass, radio=False)
			return True
		if element == pe.PE_IndicatorRadioButton:
			self._paintCheckIndicator(widget, option, painter, glass, radio=True)
			return True
		if element == pe.PE_PanelMenu:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'panel')
			return True
		if element == pe.PE_FrameTabWidget and isinstance(widget, QTabWidget):
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'panel')
			return True
		if element == pe.PE_FrameGroupBox:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'panel')
			return True
		if element == pe.PE_Frame and isinstance(widget, QAbstractItemView):
			return True
		if element == pe.PE_PanelItemViewItem:
			self._paintItemRow(widget, option, painter, glass, state)
			return True
		return False

	def _paintCheckIndicator(self, widget, option, painter, glass, radio: bool):
		rect = QRectF(option.rect)
		press = getattr(widget, '_pressRect', None)
		if callable(press):
			rect = press(rect)
		state = option.state
		kind = 'circle' if radio else 'check'
		squircle = False if radio else None
		self._paintControlFace(widget, painter, rect, glass, state, kind, squircle=squircle, slot='indicator')
		if self._isFocused(widget, option):
			radius = rect.width() / 2.0 if radio else self._radius(widget, rect, kind)
			self._drawFocusRing(widget, painter, rect, radius)
		color = widget.palette().color(QPalette.ColorRole.Text)
		if not color.isValid():
			color = QColor('#ffffff')
		checked = bool(state & QStyle.StateFlag.State_On)
		partial = bool(state & QStyle.StateFlag.State_NoChange)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		if not checked and not partial:
			outline = QColor(color)
			outline.setAlpha(120)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(outline, max(1.3, min(rect.width(), rect.height()) * 0.07)))
			if radio:
				painter.drawEllipse(rect.adjusted(2.4, 2.4, -2.4, -2.4))
			else:
				rad = self._radius(widget, rect, 'check')
				painter.drawRoundedRect(rect.adjusted(1.8, 1.8, -1.8, -1.8), max(0.0, rad - 1.0), max(0.0, rad - 1.0))
		if radio:
			if checked:
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(color)
				r = max(1.5, min(rect.width(), rect.height()) * 0.20)
				painter.drawEllipse(rect.center(), r, r)
		else:
			if checked or partial:
				pen = QPen(color, max(1.6, min(rect.width(), rect.height()) * 0.11), Qt.PenStyle.SolidLine,
				           Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
				painter.setPen(pen)
				painter.setBrush(Qt.BrushStyle.NoBrush)
				cx, cy = rect.center().x(), rect.center().y()
				s = min(rect.width(), rect.height()) * 0.22
				path = QPainterPath()
				if partial:
					path.moveTo(cx - s, cy)
					path.lineTo(cx + s, cy)
				else:
					path.moveTo(cx - s, cy)
					path.lineTo(cx - s * 0.15, cy + s * 0.72)
					path.lineTo(cx + s, cy - s * 0.62)
				painter.drawPath(path)
		painter.restore()

	def _paintItemRow(self, widget, option, painter, glass, state):
		selected = bool(state & QStyle.StateFlag.State_Selected)
		hover = bool(state & QStyle.StateFlag.State_MouseOver)
		slot = ('row', str(getattr(option, 'text', '')))
		try:
			if isinstance(widget, QAbstractItemView):
				row = widget.indexAt(option.rect.center()).row()
				if row >= 0:
					slot = ('row', int(row))
		except Exception:  # noqa: BLE001
			pass
		host = self._gpuHost(widget)
		if host is not None:
			host.removeGlassFace(widget, slot)
		if not (selected or hover):
			return
		rect = QRectF(option.rect).adjusted(4.0, 1.0, -4.0, -1.0)
		if rect.width() < 2 or rect.height() < 2:
			return
		dark = _isDark(widget)
		fill = _withAlpha(_accent(widget), 0.26 if dark else 0.14) if selected else _role('selection', dark)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(fill)
		radius = min(8.0, rect.height() / 2.0)
		painter.drawRoundedRect(rect, radius, radius)
		painter.restore()

	# --- controls -----------------------------------------------------------------------------------------------

	def _drawControlWidget(self, element, option, painter, widget: QWidget) -> bool:
		ce = QStyle.ControlElement
		glass = self._glassSpec(widget)
		if glass is None:
			return False
		state = getattr(option, 'state', QStyle.StateFlag.State_Enabled)
		if element == ce.CE_PushButtonBevel:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'pill', focus=True, slot='panel')
			return True
		if element == ce.CE_TabBarTabShape:
			rect = QRectF(option.rect)
			selected = bool(state & QStyle.StateFlag.State_Selected)
			base_tint = glass.tintAmount * (1.0 if selected else 0.35)
			modulated = replace(glass, tintAmount=min(1.0, base_tint + (0.24 if selected else 0.0)),
			                    shine=glass.shine * (1.25 if selected else 0.68))
			slot = 'tab'
			try:
				if isinstance(widget, QTabBar):
					index = widget.tabAt(option.rect.center())
					if index >= 0:
						slot = ('tab', int(index))
			except Exception:  # noqa: BLE001
				pass
			self._paintControlFace(widget, painter, rect, modulated, state, 'tab', slot=slot)
			return True
		if element == ce.CE_ProgressBarGroove:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'pill', slot='track')
			return True
		if element == ce.CE_ProgressBarContents:
			self._paintProgressContents(widget, option, painter, glass, state)
			return True
		if element == ce.CE_ProgressBarLabel:
			self._paintProgressLabel(widget, option, painter)
			return True
		if element == ce.CE_MenuItem:
			return self._drawMenuItem(widget, option, painter, glass, state)
		if element == ce.CE_MenuEmptyArea:
			return True
		if element == ce.CE_ToolBar:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'panel', slot='panel')
			return True
		return False

	def _accentColor(self, widget: QWidget) -> QColor:
		color = widget.palette().color(QPalette.ColorRole.Highlight)
		if not color.isValid():
			color = QColor('#6db8ff')
		return color

	def _drawAccentPill(self, widget: QWidget, painter: QPainter, rect: QRectF, alpha: int = 85):
		r = QRectF(rect)
		if r.width() < 1.0 or r.height() < 1.0:
			return
		color = self._accentColor(widget)
		color.setAlpha(max(0, min(255, int(alpha))))
		radius = min(r.width(), r.height()) / 2.0
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(color)
		painter.drawRoundedRect(r, radius, radius)
		painter.restore()

	def _paintProgressLabel(self, widget, option, painter):
		text = str(getattr(option, 'text', '') or '')
		if not text:
			return
		color = widget.palette().color(QPalette.ColorRole.Text)
		if not color.isValid():
			color = QColor('#000000')
		if not bool(getattr(option, 'state', QStyle.StateFlag.State_Enabled) & QStyle.StateFlag.State_Enabled):
			color.setAlpha(150)
		font = getattr(option, 'font', None)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
		if font is not None:
			painter.setFont(font)
		painter.setPen(color)
		painter.drawText(QRectF(widget.rect()), int(Qt.AlignmentFlag.AlignCenter), text)
		painter.restore()

	def _paintProgressContents(self, widget, option, painter, glass, state):
		host = self._gpuHost(widget)
		try:
			minimum = float(option.minimum)
			maximum = float(option.maximum)
			value = float(option.progress)
		except Exception:  # noqa: BLE001
			return
		rect = QRectF(widget.rect())
		indeterminate = (maximum > minimum and bool(widget.property('indeterminate'))) or (maximum <= minimum and bool(widget.property('indeterminate')))
		if getattr(widget, 'isIndeterminate', None) is not None:
			try:
				indeterminate = bool(widget.isIndeterminate())
			except Exception:  # noqa: BLE001
				pass
		if indeterminate:
			h = max(1.0, rect.height())
			pad = max(1.0, min(h * 0.14, 4.0))
			track = rect.adjusted(pad, pad, -pad, -pad)
			phase = float(getattr(widget, 'progressPhase', lambda: 0.0)())
			span = max(1.0, track.width() * 0.34)
			x = track.left() - span + (track.width() + span) * max(0.0, min(1.0, phase))
			fill = QRectF(max(track.left(), x), track.top(), min(span, track.right() - max(track.left(), x)), track.height())
			if fill.width() > 0.5 and fill.height() > 0.5:
				modulated = replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.18), shine=glass.shine * 1.15)
				self._paintControlFace(widget, painter, fill, modulated, state, 'pill', slot='fill')
				self._drawAccentPill(widget, painter, fill, 115)
			elif host is not None:
				host.removeGlassFace(widget, 'fill')
			return
		span = maximum - minimum
		if span <= 0:
			if host is not None:
				host.removeGlassFace(widget, 'fill')
			return
		fraction = max(0.0, min(1.0, (value - minimum) / span))
		if fraction <= 0.0:
			if host is not None:
				host.removeGlassFace(widget, 'fill')
			return
		h = max(1.0, rect.height())
		pad = max(1.0, min(h * 0.14, 4.0))
		track = rect.adjusted(pad, pad, -pad, -pad)
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal)
		if horizontal:
			fill = QRectF(track.left(), track.top(), track.width() * fraction, track.height())
		else:
			fill = QRectF(track.left(), track.bottom() - track.height() * fraction, track.width(), track.height() * fraction)
		if fill.width() < 0.5 or fill.height() < 0.5:
			if host is not None:
				host.removeGlassFace(widget, 'fill')
			return
		modulated = replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.18), shine=glass.shine * 1.15)
		self._paintControlFace(widget, painter, fill, modulated, state, 'pill', slot='fill')
		self._drawAccentPill(widget, painter, fill, 85)

	def _drawMenuItem(self, widget, option, painter, glass, state) -> bool:
		slot = ('item', str(getattr(option, 'text', '')))
		try:
			if isinstance(widget, QMenu):
				action = widget.actionAt(option.rect.center())
				if action is not None:
					slot = ('item', id(action))
		except Exception:  # noqa: BLE001
			pass
		host = self._gpuHost(widget)
		kind = getattr(option, 'menuItemType', None)
		sep = getattr(QStyleOptionMenuItem, 'MenuItemType', None)
		try:
			if sep is not None and kind in (sep.NoItem, sep.TearOff):
				if host is not None:
					host.removeGlassFace(widget, slot)
				return False
		except Exception:  # noqa: BLE001
			pass
		selected = bool(state & QStyle.StateFlag.State_Selected)
		enabled = bool(state & QStyle.StateFlag.State_Enabled)
		dark = _isDark(widget)
		full = QRectF(option.rect)
		try:
			separator = kind == sep.Separator
		except Exception:  # noqa: BLE001
			separator = False
		if host is not None:
			host.removeGlassFace(widget, slot)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		if separator:
			painter.setPen(QPen(_role('separator', dark), 1.0))
			y = round(full.center().y()) + 0.5
			painter.drawLine(QPointF(full.left() + 14.0, y), QPointF(full.right() - 14.0, y))
			painter.restore()
			return True
		row = full.adjusted(5.0, 1.0, -5.0, -1.0)
		if selected and enabled:
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(_accent(widget))
			painter.drawRoundedRect(row, 7.0, 7.0)
			label = QColor(255, 255, 255)
			secondary = QColor(255, 255, 255, 190)
		else:
			label = _role('label', dark)
			secondary = _role('secondaryLabel', dark)
			if not enabled:
				label = _withAlpha(_role('label', dark), 0.4)
				secondary = _withAlpha(secondary, 0.6)
		font = QFont(option.font)
		painter.setFont(font)
		text = str(getattr(option, 'text', ''))
		name, _, shortcut = text.partition('\t')
		left = row.left() + 9.0
		checkable = bool(getattr(option, 'menuHasCheckableItems', False))
		if checkable:
			if bool(getattr(option, 'checked', False)):
				painter.setPen(QPen(label, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
				painter.setBrush(Qt.BrushStyle.NoBrush)
				cx, cy = left + 6.0, row.center().y()
				check = QPainterPath()
				check.moveTo(cx - 4.0, cy + 0.2)
				check.lineTo(cx - 1.2, cy + 3.2)
				check.lineTo(cx + 4.2, cy - 3.0)
				painter.drawPath(check)
			left += 18.0
		icon = getattr(option, 'icon', None)
		if icon is not None and not icon.isNull():
			side = 16
			mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
			pixmap = icon.pixmap(QSize(side, side), painter.device().devicePixelRatio() if painter.device() is not None else 1.0, mode)
			painter.drawPixmap(QPointF(left, row.center().y() - side / 2.0), pixmap)
			left += side + 7.0
		right = row.right() - 9.0
		try:
			submenu = kind == sep.SubMenu
		except Exception:  # noqa: BLE001
			submenu = False
		if submenu:
			painter.setPen(QPen(secondary if not (selected and enabled) else label, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
			painter.setBrush(Qt.BrushStyle.NoBrush)
			cx, cy = right - 3.0, row.center().y()
			chevron = QPainterPath()
			chevron.moveTo(cx - 1.6, cy - 3.6)
			chevron.lineTo(cx + 1.6, cy)
			chevron.lineTo(cx - 1.6, cy + 3.6)
			painter.drawPath(chevron)
			right -= 12.0
		if shortcut:
			painter.setPen(secondary)
			painter.drawText(QRectF(left, row.top(), right - left, row.height()), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), shortcut)
		painter.setPen(label)
		metrics = painter.fontMetrics()
		avail = int(max(10.0, right - left - (metrics.horizontalAdvance(shortcut) + 24 if shortcut else 0)))
		painter.drawText(QRectF(left, row.top(), avail, row.height()), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
		                 metrics.elidedText(name, Qt.TextElideMode.ElideRight, avail))
		painter.restore()
		return True

	def pixelMetric(self, metric, option=None, widget=None):
		if isinstance(widget, QMenu) and self._glassSpec(widget) is not None:
			pm = QStyle.PixelMetric
			if metric in (pm.PM_MenuHMargin, pm.PM_MenuVMargin):
				return 6
			if metric == pm.PM_MenuPanelWidth:
				return 0
		return super().pixelMetric(metric, option, widget)

	def sizeFromContents(self, contents, option, size, widget=None):
		result = super().sizeFromContents(contents, option, size, widget)
		if contents == QStyle.ContentsType.CT_MenuItem and isinstance(widget, QMenu) and self._glassSpec(widget) is not None:
			sep = QStyleOptionMenuItem.MenuItemType
			if getattr(option, 'menuItemType', None) == sep.Separator:
				result.setHeight(9)
			else:
				result.setHeight(max(result.height(), 26))
				result.setWidth(result.width() + 16)
		return result

	def _drawComplex(self, control, option, painter, widget: QWidget) -> bool:
		cc = QStyle.ComplexControl
		glass = self._glassSpec(widget)
		if glass is None:
			return False
		state = getattr(option, 'state', QStyle.StateFlag.State_Enabled)
		if control == cc.CC_ToolButton:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'pill', focus=True, slot='panel')
			self._suppressPanels.add(id(widget))
			try:
				# Native styles draw their own button bevel inside CC_ToolButton over the face; draw only the label
				# (text, icon and menu arrow) so the glass stays visible on every base style.
				super().drawControl(QStyle.ControlElement.CE_ToolButtonLabel, option, painter, widget)
			finally:
				self._suppressPanels.discard(id(widget))
			return True
		if control == cc.CC_GroupBox and isinstance(widget, QGroupBox):
			self._paintGroupBox(widget, painter, glass, state)
			return True
		if control == cc.CC_ComboBox:
			self._paintComboBox(widget, option, painter, glass, state)
			return True
		if control == cc.CC_Slider:
			self._paintSlider(widget, option, painter, glass, state)
			return True
		return False

	def _paintGroupBox(self, widget, painter, glass, state):
		"""One face for the whole box and the title as plain text on it (no title plate)."""
		self._paintControlFace(widget, painter, QRectF(widget.rect()), glass, state, 'panel', slot='panel')
		title = widget.title()
		if title:
			font = QFont(widget.font())
			font.setPixelSize(12)
			font.setWeight(QFont.Weight.DemiBold)
			painter.save()
			painter.setFont(font)
			painter.setPen(_role('secondaryLabel', _isDark(widget)))
			painter.drawText(QRectF(16.0, 6.0, widget.width() - 32.0, 18.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
			                 painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(widget.width() - 32)))
			painter.restore()

	def _paintComboBox(self, widget, option, painter, glass, state):
		rect = QRectF(widget.rect())
		self._paintControlFace(widget, painter, rect, glass, state, 'field', focus=True, slot='panel')
		try:
			copy = option.__class__(option)
			super().drawControl(QStyle.ControlElement.CE_ComboBoxLabel, copy, painter, widget)
		except Exception:  # noqa: BLE001 - draw the current text ourselves if the base label fails
			text = getattr(option, 'currentText', '')
			if text:
				painter.save()
				painter.setPen(widget.palette().color(QPalette.ColorRole.Text))
				painter.setFont(option.font)
				painter.drawText(rect.adjusted(12, 0, -32, 0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
				painter.restore()
		try:
			arrow = self.subControlRect(QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, widget)
		except Exception:  # noqa: BLE001
			arrow = QRect(widget.width() - 28, 0, 24, widget.height())
		if arrow.width() > 2 and arrow.height() > 2:
			cx, cy = arrow.center().x() + 0.5, arrow.center().y() + 0.5
			s = 3.0
			color = _role('secondaryLabel', _isDark(widget))
			if not (state & QStyle.StateFlag.State_Enabled):
				color = _withAlpha(color, 0.6)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
			up = QPainterPath()
			up.moveTo(cx - s, cy - 2.2)
			up.lineTo(cx, cy - 2.2 - s * 0.8)
			up.lineTo(cx + s, cy - 2.2)
			down = QPainterPath()
			down.moveTo(cx - s, cy + 2.2)
			down.lineTo(cx, cy + 2.2 + s * 0.8)
			down.lineTo(cx + s, cy + 2.2)
			painter.drawPath(up)
			painter.drawPath(down)
			painter.restore()

	def _paintSlider(self, widget, option, painter, glass, state):
		try:
			groove = self.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderGroove, widget)
			handle = self.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, widget)
		except Exception:  # noqa: BLE001
			return
		if groove.width() < 2 or groove.height() < 2:
			return
		host = self._gpuHost(widget)
		if host is not None:
			dpr = 1.0
			ground = None
		else:
			dpr = self._dpr(painter, widget)
			ground = self._ground(widget, dpr)
		g = QRectF(groove)
		if g.height() < 8 and g.width() > g.height():
			cy = g.center().y()
			g = QRectF(g.left(), cy - 4.0, g.width(), 8.0)
		elif g.width() < 8 and g.height() > g.width():
			cx = g.center().x()
			g = QRectF(cx - 4.0, g.top(), 8.0, g.height())
		self._paintControlFace(widget, painter, g, glass, state, 'pill', ground=ground, dpr=dpr, slot='groove')
		text_color = widget.palette().color(QPalette.ColorRole.Text)
		light_text = text_color.isValid() and text_color.lightness() > 128
		rail = QColor(255, 255, 255, 58) if light_text else QColor(24, 24, 34, 58)
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal) or g.width() >= g.height()
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(rail)
		if horizontal:
			track_rail = QRectF(g.left() + 2.0, g.center().y() - 2.0, max(0.0, g.width() - 4.0), 4.0)
		else:
			track_rail = QRectF(g.center().x() - 2.0, g.top() + 2.0, 4.0, max(0.0, g.height() - 4.0))
		painter.drawRoundedRect(track_rail, 2.0, 2.0)
		painter.restore()
		h = QRectF(handle)
		if h.width() < 2 or h.height() < 2:
			h = QRectF(g.center().x() - 9, g.center().y() - 9, 18, 18)
		lift = 0.0
		liftFn = getattr(widget, 'sliderLift', None)
		if callable(liftFn):
			try:
				lift = float(liftFn())
			except Exception:  # noqa: BLE001
				lift = 0.0
		lift = max(0.0, lift)
		thumbScale = 0.6 + 0.4 * lift
		baseSize = max(h.width(), h.height(), 20.0)
		cx, cy = h.center().x(), h.center().y()
		thumbRect = QRectF(cx - baseSize / 2.0, cy - baseSize / 2.0, baseSize, baseSize)
		lifted = thumbRect.adjusted(-(thumbRect.width() * (thumbScale - 1.0) / 2.0),
									-(thumbRect.height() * (thumbScale - 1.0) / 2.0),
									thumbRect.width() * (thumbScale - 1.0) / 2.0,
									thumbRect.height() * (thumbScale - 1.0) / 2.0)
		# Held, the thumb becomes a lens: the track under it reads thicker and a glass dome rings it.
		magnified = QRectF(g.left(), g.center().y() - max(2.0, g.height() * 0.5 * (0.6 + 0.4 * min(1.0, lift))),
						   g.width(), max(4.0, g.height() * (0.6 + 0.4 * min(1.0, lift))))
		if lift > 0.01:
			lensGlass = replace(glass, tintAmount=max(0.05, glass.tintAmount * (1.0 - 0.55 * min(1.0, lift))),
								shine=glass.shine * 1.12)
			self._paintControlFace(widget, painter, magnified, lensGlass, state, 'pill', slot='lens')
			# a faint lens dome over the track around the thumb
			sheen = QLinearGradient(lifted.topLeft(), lifted.bottomRight())
			sheen.setColorAt(0.0, QColor(255, 255, 255, int(48 * min(1.0, lift))))
			sheen.setColorAt(0.55, QColor(255, 255, 255, 0))
			sheen.setColorAt(1.0, QColor(255, 255, 255, int(24 * min(1.0, lift))))
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setPen(QPen(QColor(255, 255, 255, int(55 * min(1.0, lift))), 1.0))
			painter.setBrush(sheen)
			painter.drawEllipse(lifted)
			painter.restore()
		elif host is not None:
			host.removeGlassFace(widget, 'lens')
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal) or g.width() >= g.height()
		try:
			sliderPos = float(option.sliderPosition)
			sliderMin = float(option.minimum)
			sliderMax = float(option.maximum)
			sliderFrac = (sliderPos - sliderMin) / (sliderMax - sliderMin) if sliderMax > sliderMin else 0.0
		except Exception:  # noqa: BLE001
			sliderFrac = 0.5
		sliderFrac = max(0.0, min(1.0, sliderFrac))
		if horizontal:
			end = g.left() + g.width() * sliderFrac
			fill = QRectF(g.left(), g.top(), max(0.0, end - g.left()), g.height())
		else:
			start = g.bottom() - g.height() * sliderFrac
			fill = QRectF(g.left(), start, g.width(), max(0.0, g.bottom() - start))
		if fill.width() > 0.5 and fill.height() > 0.5:
			fillGlass = replace(glass, tintAmount=min(1.0, glass.tintAmount + 0.16), shine=glass.shine * 1.1)
			self._paintControlFace(widget, painter, fill, fillGlass, QStyle.StateFlag.State_Enabled, 'pill', ground=ground,
			                       dpr=dpr, slot='fill')
			self._drawAccentPill(widget, painter, fill, 105)
		elif host is not None:
			host.removeGlassFace(widget, 'fill')
		# The magnified track under the lens is drawn before the thumb so it reads through the faded lens face.
		if lift > 0.01:
			line = QRectF(g.left(), g.center().y() - max(1.5, 3.0 * (0.6 + 0.4 * min(1.0, lift))),
					  g.width(), max(3.0, 6.0 * (0.6 + 0.4 * min(1.0, lift)))) if horizontal else QRectF(
						  g.center().x() - max(1.5, 3.0 * (0.6 + 0.4 * min(1.0, lift))), g.top(),
						  max(3.0, 6.0 * (0.6 + 0.4 * min(1.0, lift))), g.height())
			fillAlpha = min(1.0, lift) * 0.85
			rail = QColor(text_color)
			rail.setAlpha(int(40 * fillAlpha))
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(rail)
			painter.drawRoundedRect(line, min(line.width(), line.height()) / 2.0, min(line.width(), line.height()) / 2.0)
			if fill.width() > 0.5 and fill.height() > 0.5:
				accent = self._accentColor(widget)
				accent.setAlpha(int(170 * fillAlpha))
				painter.setBrush(accent)
				if horizontal:
					painter.drawRoundedRect(fill.adjusted(0.0, (fill.height() - line.height()) / 2.0, 0.0,
														 -(fill.height() - line.height()) / 2.0), line.height() / 2.0, line.height() / 2.0)
				else:
					painter.drawRoundedRect(fill.adjusted((fill.width() - line.width()) / 2.0, 0.0,
														 -(fill.width() - line.width()) / 2.0, 0.0), line.width() / 2.0, line.width() / 2.0)
			painter.restore()
		handleGlass = self._stateGlass(glass, state | QStyle.StateFlag.State_On, 1.0)
		handleGlass = replace(handleGlass, tintAmount=handleGlass.tintAmount * (1.0 - 0.95 * min(1.0, lift)),
							  shine=handleGlass.shine * (1.0 + 0.10 * min(1.0, lift)))
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QColor(0, 0, 0, 82))
		painter.drawEllipse(lifted.translated(0.0, 1.8))
		painter.restore()
		self._paintControlFace(widget, painter, lifted, handleGlass, state, 'circle', squircle=False, ground=ground,
							   dpr=dpr, slot='handle')
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		handle_rim = QColor(255, 255, 255, 165) if light_text else QColor(24, 24, 34, 78)
		painter.setPen(QPen(handle_rim, 1.0))
		painter.drawEllipse(lifted.adjusted(0.5, 0.5, -0.5, -0.5))
		painter.restore()
		if self._isFocused(widget, option):
			self._drawFocusRing(widget, painter, lifted, min(lifted.width(), lifted.height()) / 2.0)
