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

from PySide6.QtWidgets import QStyleOptionButton, QStyleOptionToolButton

from . import model, motion, readability
from . import telemetry as _telemetry
from ._ink import checkPath, focusHalo, raisedKnob, roundedPath, specularRim
from .palette import accent, isDark, role, withAlpha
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
		adaptive: measure each glass widget's backdrop and adapt its ink tone and face (default False). A widget
			can override this with the `glassAdaptive` property, or opt in under a `GlassView(adaptive=True)`.
	"""

	def __init__(self, base=None, radius: float = 16.0, squircle: bool = True, adaptive: bool = False):
		if base is not None:
			super().__init__(base)
		else:
			super().__init__()
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self.adaptive = bool(adaptive)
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

	def pixelMetric(self, metric, option=None, widget=None):
		if widget is not None and self._glassSpec(widget) is not None:
			pm = QStyle.PixelMetric
			if metric in (pm.PM_IndicatorWidth, pm.PM_IndicatorHeight, pm.PM_ExclusiveIndicatorWidth,
			              pm.PM_ExclusiveIndicatorHeight) and isinstance(widget, (QCheckBox, QRadioButton)):
				return 16
			if metric == pm.PM_SliderLength and isinstance(widget, QAbstractSlider):
				return 26
			if metric == pm.PM_SliderThickness and isinstance(widget, QAbstractSlider):
				return 26
		return super().pixelMetric(metric, option, widget)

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
		if widget is not None and element == QStyle.ControlElement.CE_PushButtonLabel:
			custom = getattr(widget, '_drawCustomLabel', None)
			if callable(custom):
				try:
					if custom(option, painter):
						return
				except Exception as error:  # noqa: BLE001 - fall through to the base label
					self._warnOnce(f'label:{type(error).__name__}', f'GlassStyle: custom label failed ({error}); painting normally')
		shifted = self._loadingLabel(element, option, painter, widget)
		if shifted:
			return
		if widget is not None and id(widget) not in self._active:
			try:
				if self._drawControlWidget(element, option, painter, widget):
					return
			except Exception as error:  # noqa: BLE001
				self._warnOnce(f'control:{type(error).__name__}', f'GlassStyle: glass control failed ({error}); '
				                                                 'painting normally')
		return super().drawControl(element, option, painter, widget)

	def _loadingLabel(self, element, option, painter, widget) -> bool:
		"""A loading button slides its label aside for the spinner (or fades an icon out); drawn by the base style."""
		if widget is None or element != QStyle.ControlElement.CE_PushButtonLabel:
			return False
		hook = getattr(widget, '_labelShift', None)
		if not callable(hook):
			return False
		shift, opacity = hook()
		if not shift and opacity >= 1.0:
			return False
		moved = QStyleOptionButton(option)
		moved.rect = option.rect.translated(int(round(shift)), 0)
		painter.save()
		painter.setOpacity(painter.opacity() * opacity)
		try:
			QProxyStyle.drawControl(self, element, moved, painter, widget)
		finally:
			painter.restore()
		return True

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
		raw_shape = widget.property('buttonShape')
		if raw_shape not in (None, '') and kind in ('pill', 'circle'):
			symbol_only = bool(widget.property('buttonSymbolOnly'))
			if not symbol_only:
				text = getattr(widget, 'text', None)
				icon = getattr(widget, 'icon', None)
				has_label = bool(text()) if callable(text) else False
				has_icon = False
				if callable(icon):
					try:
						has_icon = not icon().isNull()
					except Exception:  # noqa: BLE001
						has_icon = False
				symbol_only = not has_label and has_icon
			size_spec = widget.property('controlSize')
			shape = motion.resolveButtonShape(raw_shape, size_spec if isinstance(size_spec, str) else None,
											  height=h, symbol_only=symbol_only)
			if shape in ('capsule', 'circle'):
				return short / 2.0
			if shape == 'rounded-4':
				return min(4.0, short / 2.0)
			return min(10.0, short * 0.3)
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

	def _buttonStyle(self, widget: QWidget) -> str:
		style = widget.property('buttonStyle')
		if style not in (None, ''):
			return str(style).casefold()
		variant = widget.property('buttonVariant')
		return str(variant).casefold() if variant not in (None, '') else 'glass'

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

	def _adaptiveEnabled(self, widget: QWidget) -> bool:
		"""Whether adaptive readability applies to `widget`: property override, style default, or an adaptive view."""
		if widget is None or not isinstance(widget, QWidget):
			return False
		if widget.property('glass') in _GLASS_OFF:
			return False
		raw = widget.property('glassAdaptive')
		if raw not in (None, ''):
			if isinstance(raw, str):
				return raw.strip().lower() in ('1', 'true', 'yes', 'on')
			try:
				return bool(raw)
			except Exception:  # noqa: BLE001
				return False
		if self.adaptive:
			return True
		ancestor = widget.parentWidget()
		while ancestor is not None:
			if isinstance(ancestor, GlassView):
				return bool(getattr(ancestor, 'adaptive', False))
			if ancestor.isWindow():
				break
			ancestor = ancestor.parentWidget()
		return False

	@staticmethod
	def _adaptiveKind(widget: QWidget) -> str:
		kind = str(widget.property('glassAdaptiveKind') or 'regular').strip().casefold()
		return kind if kind in ('regular', 'clear') else 'regular'

	def _adaptiveGround(self, widget: QWidget, dpr: float):
		"""The backdrop behind `widget` for adaptive statistics: explicit image, ancestor view backdrop, else capture."""
		w = max(1, int(round(widget.width() * dpr)))
		h = max(1, int(round(widget.height() * dpr)))
		backdrop = self._backdropImage(widget)
		if backdrop is not None:
			image = backdrop
			if image.width() != w or image.height() != h:
				image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
			return _fitArray(imageToArray(image), w, h)
		ancestor = widget.parentWidget()
		while ancestor is not None:
			if isinstance(ancestor, GlassView):
				view_image = getattr(ancestor, '_backdrop', None)
				if view_image is not None and not view_image.isNull():
					try:
						origin = widget.mapTo(ancestor, QPoint(0, 0))
					except Exception:  # noqa: BLE001
						origin = widget.pos()
					view_dpr = ancestor.devicePixelRatioF() or 1.0
					x = int(round(origin.x() * view_dpr))
					y = int(round(origin.y() * view_dpr))
					rect = QRect(x, y, max(1, int(round(widget.width() * view_dpr))),
					             max(1, int(round(widget.height() * view_dpr))))
					clamped = rect.intersected(view_image.rect())
					if clamped.width() >= 1 and clamped.height() >= 1:
						piece = view_image.copy(clamped)
						if not piece.isNull():
							array = imageToArray(piece)
							if clamped != rect:
								filled = np.empty((rect.height(), rect.width(), 3), np.float32)
								filled[:] = array.reshape(-1, 3).mean(axis=0)
								ox = clamped.x() - rect.x()
								oy = clamped.y() - rect.y()
								filled[oy:oy + clamped.height(), ox:ox + clamped.width()] = _fitArray(array, clamped.width(), clamped.height())
								array = filled
							return _fitArray(array, w, h)
				break
			if ancestor.isWindow():
				break
			ancestor = ancestor.parentWidget()
		return self._ground(widget, dpr)

	def _applyAdaptiveInk(self, widget: QWidget, tone: str) -> None:
		"""Update the widget's ink palette for the resolved tone (once per tone change)."""
		if getattr(widget, '_adaptiveToneApplied', None) == tone:
			return
		if not hasattr(widget, '_adaptiveBasePalette'):
			try:
				widget._adaptiveBasePalette = QPalette(widget.palette())
			except Exception:  # noqa: BLE001
				pass
		widget._adaptiveToneApplied = tone
		dark = tone == 'dark'
		synced = False
		for name in ('_syncButtonColors', '_syncFieldColors'):
			hook = getattr(widget, name, None)
			if callable(hook):
				try:
					hook()
					synced = True
				except Exception:  # noqa: BLE001
					pass
		if not synced:
			try:
				palette = QPalette(widget.palette())
				color = _role('label', dark)
				for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
					for part in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
						palette.setColor(group, part, color)
				for part in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
					palette.setColor(QPalette.ColorGroup.Disabled, part, _withAlpha(color, 0.55))
				widget.setPalette(palette)
			except Exception:  # noqa: BLE001
				pass
		try:
			widget.update()
		except Exception:  # noqa: BLE001
			pass

	def _clearAdaptive(self, widget: QWidget) -> None:
		"""Drop adaptive state and restore the widget's base palette."""
		for name in ('_adaptiveTone', '_adaptiveLook', '_adaptiveState', '_adaptiveInput', '_adaptiveActive'):
			try:
				delattr(widget, name)
			except AttributeError:
				pass
		base = getattr(widget, '_adaptiveBasePalette', None)
		try:
			delattr(widget, '_adaptiveToneApplied')
		except AttributeError:
			pass
		if base is not None:
			try:
				delattr(widget, '_adaptiveBasePalette')
				widget.setPalette(base)
			except Exception:  # noqa: BLE001
				pass
			for name in ('_syncButtonColors', '_syncFieldColors'):
				hook = getattr(widget, name, None)
				if callable(hook):
					try:
						hook()
					except Exception:  # noqa: BLE001
						pass

	def _ensureAdaptive(self, widget: QWidget, ground=None, dpr: float | None = None):
		"""Resolve the adaptive tone and look for `widget` from its backdrop; returns the look or None."""
		if not self._adaptiveEnabled(widget):
			if getattr(widget, '_adaptiveActive', False):
				self._clearAdaptive(widget)
			return None
		glass = self._glassSpec(widget)
		if glass is None:
			return None
		dpr = dpr or float(widget.devicePixelRatioF() or 1.0)
		if ground is None:
			try:
				ground = self._adaptiveGround(widget, dpr)
			except Exception:  # noqa: BLE001 - no readable backdrop: keep the base look
				ground = None
		if ground is None:
			return None
		array = np.asarray(ground, dtype=np.float32)
		if array.ndim != 3 or array.shape[2] < 3 or array.size == 0:
			return None
		levels = readability.measure_levels(array[..., :3], detail_px=max(1.0, 1.5 * dpr))
		kind = self._adaptiveKind(widget)
		base_dark = _isDark(widget, adaptive=False)
		appearance = 'dark' if base_dark else 'light'
		glass_prop = widget.property('glass')
		explicit_dark = isinstance(glass_prop, str) and glass_prop.strip().casefold() == 'dark'
		raw_flip = widget.property('glassAdaptiveFlip')
		if raw_flip not in (None, ''):
			if isinstance(raw_flip, str):
				flips = raw_flip.strip().lower() in ('1', 'true', 'yes', 'on')
			else:
				flips = bool(raw_flip)
		else:
			flips = readability.is_small(widget.width(), widget.height(), bool(widget.isWindow())) and not explicit_dark
		tint_tone = None
		if glass.tintAmount >= readability.STRONG_TINT:
			tint_tone = readability.tint_tone(glass.tint, glass.tintAmount)
		inp = readability.AdaptInput(kind=kind, appearance=appearance, flips=flips, tint_tone=tint_tone)
		state = getattr(widget, '_adaptiveState', None)
		if state is None or getattr(widget, '_adaptiveInput', None) != inp:
			state = readability.initial_adapt(appearance)
		state = readability.resolve_levels(state, inp, levels)
		look = readability.look_from_state(state, state.shown or levels, inp)
		widget._adaptiveActive = True
		widget._adaptiveTone = state.tone
		widget._adaptiveLook = look
		widget._adaptiveState = state
		widget._adaptiveInput = inp
		self._applyAdaptiveInk(widget, state.tone)
		return look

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
			# The whole stack of ancestors, painted down from the window, over the colour behind it: an ancestor with
			# a faint translucent face (a settings group, a card) must be seen through, not read as an opaque colour.
			top = widget.window()
			if top is not widget:
				try:
					origin = widget.mapTo(top, QPoint(0, 0))
				except Exception:  # noqa: BLE001
					origin = widget.pos()
				ground = self._renderStack(top, widget, QRect(origin, widget.size()), dpr, w, h)
				if ground is not None:
					return ground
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

	def _renderStack(self, top: QWidget, widget: QWidget, region: QRect, dpr: float, w: int, h: int):
		"""`top` rendered over `region`, composited (alpha respected) over what lies behind the window, or None."""
		pixmap = QPixmap(w, h)
		pixmap.setDevicePixelRatio(dpr)
		pixmap.fill(Qt.GlobalColor.transparent)
		painter = QPainter(pixmap)
		try:
			top.render(painter, QPoint(0, 0), QRegion(region), QWidget.RenderFlag(0))
		finally:
			painter.end()
		image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
		if image.isNull() or image.width() < 1 or image.height() < 1:
			return None
		iw, ih = image.width(), image.height()
		raw = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes()).reshape(ih, image.bytesPerLine())
		rgba = raw[:, :iw * 4].reshape(ih, iw, 4).astype(np.float32) / 255.0
		if float(rgba[..., 3].max()) <= 0.0:
			return None
		alpha = rgba[..., 3:4]
		if float(alpha.min()) < 0.999:
			base = self._gpuBackdropGround(top, region, dpr)
			if base is None:
				base = self._syntheticGround(widget, iw, ih)
			base = _fitArray(base, iw, ih)
			rgb = rgba[..., :3] + base * (1.0 - alpha)
		else:
			rgb = rgba[..., :3]
		return _fitArray(np.clip(rgb, 0.0, 1.0), w, h)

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
		tel = _telemetry.default_telemetry()
		if tel.enabled:
			with tel.time('cpu.face'):
				face = model.render(crop, 0, 0, w, h, max(0.0, radius) * dpr, glass, squircle)
			tel.tick('cpu.control')
		else:
			face = model.render(crop, 0, 0, w, h, max(0.0, radius) * dpr, glass, squircle)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		img = arrayToImage(face)
		spad = (img.width() - w) / (2.0 * dpr)
		painter.drawImage(QRectF(clip.x() - spad, clip.y() - spad, img.width() / dpr, img.height() / dpr), img)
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
		host = self._gpuHost(widget)
		dpr = self._dpr(painter, widget)
		look = None
		ground = None
		guard = host is None
		if guard:
			self._active.add(id(widget))
		try:
			if host is None:
				ground = self._ground(widget, dpr)
				look = self._ensureAdaptive(widget, ground=ground, dpr=dpr)
			else:
				look = self._ensureAdaptive(widget, dpr=dpr)
			pill = min(widget.width(), widget.height()) <= 56
			if pill:
				glass = self._appearanceGlass(widget, glass, 'pill')
			if radius is None:
				radius = self._radius(widget, rect, 'pill' if pill else 'panel')
			if squircle is None:
				squircle = self._squircle(widget, default=False if pill else None)
			kind = self._adaptiveKind(widget)
			if host is not None:
				if host.syncGlassFace(widget, 'panel', rect, glass, radius, squircle, name='widget',
				                      adaptive=look, adaptive_kind=kind):
					if getattr(widget, '_rim', False):
						self._drawRim(widget, painter, rect, radius, squircle=squircle)
					return True
				self._active.add(id(widget))
				guard = True
			if look is not None:
				glass = readability.adapt_glass(glass, look, kind, min(rect.width(), rect.height()))
			drawn = self._drawFace(widget, painter, rect, glass, radius, squircle, ground, dpr)
		finally:
			if guard:
				self._active.discard(id(widget))
		if drawn and getattr(widget, '_rim', False):
			self._drawRim(widget, painter, rect, radius, squircle=squircle)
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
		radius = min(self._radius(widget, rect, 'panel'), rect.height() / 2.0, 16.0)
		# A small pane of glass stained with the accent, lit at its rim; a flat wash if nothing behind can be read.
		colour = _accent(widget)
		glass = model.decode({'style': 'liquid', 'look': 'thin', 'tint': colour.name(), 'tint-amount': 0.34 if dark else 0.26,
							  'depth': 0.3, 'saturate': 1.3, 'haze': 0.0, 'middle-dispersion': 0.0})
		drawn = False
		if id(widget) not in self._active:
			self._active.add(id(widget))
			try:
				drawn = self._drawFace(widget, painter, rect, glass, radius, True)
			except Exception:  # noqa: BLE001 - fall back to the wash
				drawn = False
			finally:
				self._active.discard(id(widget))
		if not drawn:
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(_withAlpha(colour, 0.26 if dark else 0.14))
			painter.drawRoundedRect(rect, radius, radius)
			painter.restore()
			return True
		specularRim(painter, rect, radius, 0.8 if dark else 0.7, squircle=True)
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

	def _drawFocusRing(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float, squircle: bool | None = None):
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
		path = roundedPath(half, rad, self._squircle(widget) if squircle is None else squircle)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(color, width))
		painter.drawPath(path)
		painter.restore()

	def _drawRim(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float, strength: float = 1.0,
				 squircle: bool | None = None):
		"""A 1 px glass rim: bright along the top edge, fading toward the sides, a faint shade at the bottom."""
		r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
		if r.width() < 2.0 or r.height() < 2.0:
			return
		dark = _isDark(widget)
		rad = max(0.0, min(radius - 0.5, r.width() / 2.0, r.height() / 2.0))
		grad = QLinearGradient(r.topLeft(), r.bottomLeft())
		if not dark:
			# A cool keyline gives light glass a clean silhouette over pale cards; the white top rim then reads as specular.
			key = QColor(38, 48, 62)
			key.setAlphaF(0.14 * max(0.0, float(strength)))
			path = roundedPath(r, rad, self._squircle(widget) if squircle is None else squircle)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(key, 1.0))
			painter.drawPath(path)
			painter.restore()
		if dark:
			top, mid, low = QColor(255, 255, 255, 96), QColor(255, 255, 255, 20), QColor(255, 255, 255, 34)
		else:
			top, mid, low = QColor(255, 255, 255, 250), QColor(255, 255, 255, 60), QColor(38, 48, 62, 52)
		for stop, color in ((0.0, top), (0.45, mid), (1.0, low)):
			color = QColor(color)
			color.setAlphaF(color.alphaF() * strength)
			grad.setColorAt(stop, color)
		path = roundedPath(r, rad, self._squircle(widget) if squircle is None else squircle)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(QBrush(grad), 1.0))
		painter.drawPath(path)
		painter.restore()

	def _drawHairline(self, widget: QWidget, painter: QPainter, rect: QRectF, radius: float, squircle: bool | None = None):
		r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
		rad = max(0.0, min(radius - 0.5, r.width() / 2.0, r.height() / 2.0))
		path = roundedPath(r, rad, self._squircle(widget) if squircle is None else squircle)
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(_role('separator', _isDark(widget)), 1.0))
		painter.drawPath(path)
		painter.restore()

	def _appearanceGlass(self, widget: QWidget, glass, kind: str):
		"""A small control in a dark appearance is dark translucent glass: a light wash over the ground, not a dark tint."""
		if kind not in ('pill', 'field') or not _isDark(widget):
			return glass
		if glass.tintAmount > 0.0 and tuple(round(c, 3) for c in glass.tint) != (1.0, 1.0, 1.0):
			return glass   # a glass the app tinted on purpose keeps its colour
		amount = 0.09 if kind == 'field' else 0.12
		return replace(glass, tint=(1.0, 1.0, 1.0), tintAmount=amount, haze=min(glass.haze, 0.10), saturate=min(glass.saturate, 1.2))

	def _buttonGlass(self, widget: QWidget, glass):
		"""Tint or fill a button face for its variant, prominence, destructive flag or tint colour."""
		variant = widget.property('buttonVariant')
		style = widget.property('buttonStyle')
		style = str(style).casefold() if style not in (None, '') else ''
		prominence = str(widget.property('tintProminence') or 'automatic').casefold()
		destructive = bool(widget.property('destructive'))
		tint = widget.property('tint')
		if style == 'filled':
			variant = 'filled'
		if prominence == 'automatic':
			effective = 'primary' if str(variant).casefold() == 'filled' else 'legacy'
		else:
			effective = prominence
		if effective == 'none':
			return glass
		fill_color = None
		if destructive:
			fill_color = _role('red', _isDark(widget))
		elif tint:
			candidate = QColor(tint)
			fill_color = candidate if candidate.isValid() else _accent(widget)
		if effective == 'primary':
			color = fill_color or _accent(widget)
			if not color.isValid():
				color = _accent(widget)
			if not _isDark(widget):
				color = color.darker(112)
			rgb = (color.redF(), color.greenF(), color.blueF())
			return replace(glass, tint=rgb, tintAmount=0.96, haze=0.0, shine=0.4, saturate=1.0)
		if effective == 'secondary':
			color = fill_color or _accent(widget)
			rgb = (color.redF(), color.greenF(), color.blueF())
			return replace(glass, tint=rgb, tintAmount=max(0.34, glass.tintAmount), haze=min(glass.haze, 0.1), saturate=max(glass.saturate, 1.25))
		# legacy automatic: filled was handled as primary above; glass keeps red text / tint wash only
		if not variant and not destructive and not tint:
			return glass
		if str(variant).casefold() == 'filled':
			color = fill_color or _accent(widget)
			if not color.isValid():
				color = _accent(widget)
			if not _isDark(widget):
				color = color.darker(112)
			rgb = (color.redF(), color.greenF(), color.blueF())
			return replace(glass, tint=rgb, tintAmount=0.96, haze=0.0, shine=0.4, saturate=1.0)
		if tint:
			color = QColor(tint)
			if color.isValid():
				return replace(glass, tint=(color.redF(), color.greenF(), color.blueF()), tintAmount=max(0.32, glass.tintAmount))
		return glass

	def _paintControlFace(self, widget: QWidget, painter: QPainter, rect: QRectF, glass, state, kind: str = 'pill',
						  squircle: bool | None = None, focus: bool = False, ground: np.ndarray | None = None,
						  dpr: float | None = None, slot: str = 'panel'):
		host = self._gpuHost(widget)
		if isinstance(widget, (QPushButton, QToolButton)):
			bstyle = self._buttonStyle(widget)
			cluster_item = bool(widget.property('clusterItem'))
			enabled = widget.isEnabled() if slot == 'panel' else bool(state & QStyle.StateFlag.State_Enabled)
			hover = bool(state & QStyle.StateFlag.State_MouseOver) and enabled
			sunken = bool(state & QStyle.StateFlag.State_Sunken) and enabled
			on = bool(state & (QStyle.StateFlag.State_On | QStyle.StateFlag.State_Selected)) and enabled
			if bstyle in ('plain', 'link') or cluster_item or bstyle == 'borderless':
				if host is not None:
					host.removeGlassFace(widget, slot)
				show_fill = bstyle == 'borderless' or cluster_item
				if show_fill and (hover or sunken or on):
					dark = _isDark(widget)
					fill = role('controlFillStrong' if sunken else ('controlFill' if cluster_item else 'selection'), dark)
					if on and not cluster_item:
						fill = _withAlpha(_accent(widget), 0.24 if dark else 0.14)
					elif cluster_item and on:
						fill = role('selection', dark)
					inner = QRectF(rect).adjusted(1.0, 1.0, -1.0, -1.0) if cluster_item else QRectF(rect)
					r = self._radius(widget, inner, kind)
					painter.save()
					painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
					painter.setPen(Qt.PenStyle.NoPen)
					painter.setBrush(fill)
					painter.drawRoundedRect(inner, r, r)
					painter.restore()
				if focus and enabled and self._isFocused(widget, None):
					target = QRectF(rect).adjusted(1.0, 1.0, -1.0, -1.0) if cluster_item else QRectF(rect)
					r = self._radius(widget, target, kind)
					self._drawFocusRing(widget, painter, target, r, False)
				return
			if bstyle == 'accessorybar' and not (hover or sunken or on):
				if host is not None:
					host.removeGlassFace(widget, slot)
				return
		bezel = str(widget.property('bezelStyle') or '').casefold()
		if bezel == 'smallSquare':
			if host is not None:
				host.removeGlassFace(widget, slot)
			dark = _isDark(widget)
			enabled = bool(state & QStyle.StateFlag.State_Enabled)
			hover = bool(state & QStyle.StateFlag.State_MouseOver) and enabled
			sunken = bool(state & QStyle.StateFlag.State_Sunken) and enabled
			radius = min(4.0, min(rect.width(), rect.height()) / 2.0)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			if not enabled:
				painter.setOpacity(painter.opacity() * 0.45)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(role('controlFillStrong' if sunken else ('controlFill' if not hover else 'selection'), dark))
			painter.drawRoundedRect(rect, radius, radius)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(role('tertiaryLabel', dark), 1.0))
			painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
			painter.restore()
			if focus and enabled and self._isFocused(widget, None):
				self._drawFocusRing(widget, painter, rect, radius, False)
			return
		# Press growth, stretch and follow transform the glass face around the widget (labels stay fixed).
		press = getattr(widget, '_pressRect', None)
		if callable(press) and kind in ('pill', 'panel'):
			rect = press(rect)
		radius = self._radius(widget, rect, kind)
		if squircle is None:
			raw_shape = widget.property('buttonShape')
			if raw_shape not in (None, '') and widget.property('glassSquircle') in (None, ''):
				short = min(rect.width(), rect.height())
				resolved = motion.resolveButtonShape(raw_shape,
					widget.property('controlSize') if isinstance(widget.property('controlSize'), str) else None,
					height=short, symbol_only=False)
				isSquircle = False if resolved in ('rounded', 'rounded-4') else self._squircle(widget)
			else:
				isSquircle = self._squircle(widget)
		else:
			isSquircle = bool(squircle)
		dpr = dpr or self._dpr(painter, widget)
		look = self._ensureAdaptive(widget, ground=ground, dpr=dpr)
		glass = self._buttonGlass(widget, self._appearanceGlass(widget, glass, kind))
		if getattr(widget, '_loading', False) and slot == 'panel':
			# loading is not pressable and shows no hover; its face is a little flatter than an idle button
			state = state & ~(QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Sunken)
			glass = replace(glass, shine=glass.shine * 0.72)
		modulated = self._stateGlass(glass, state)
		decorated = slot == 'panel' and kind in ('pill', 'panel', 'field')
		enabled = widget.isEnabled() if slot == 'panel' else bool(state & QStyle.StateFlag.State_Enabled)
		if not enabled:
			painter.save()
			painter.setOpacity(painter.opacity() * 0.45)
		try:
			host = self._gpuHost(widget)
			adaptive_kind = self._adaptiveKind(widget)
			if host is not None and host.syncGlassFace(widget, slot, rect, modulated, radius, isSquircle, name=kind,
			                                           adaptive=look, adaptive_kind=adaptive_kind):
				drawn = True
			else:
				draw_glass = modulated
				if look is not None:
					draw_glass = readability.adapt_glass(modulated, look, adaptive_kind,
					                                     min(rect.width(), rect.height()))
				drawn = self._drawFace(widget, painter, rect, draw_glass, radius, isSquircle, ground, dpr)
			if drawn and decorated:
				if kind == 'field':
					self._drawHairline(widget, painter, rect, radius, isSquircle)
				else:
					self._drawRim(widget, painter, rect, radius, squircle=isSquircle)
		finally:
			if not enabled:
				painter.restore()
		if drawn and focus and enabled and self._isFocused(widget, None):
			self._drawFocusRing(widget, painter, rect, radius, isSquircle)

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
		if element == pe.PE_FrameTabBarBase and isinstance(widget, QTabBar) and widget.count():
			# the capsule track a segmented tab bar sits in
			self._ensureAdaptive(widget)
			bounds = QRectF(widget.tabRect(0))
			for i in range(1, widget.count()):
				bounds = bounds.united(QRectF(widget.tabRect(i)))
			bounds = bounds.adjusted(-2.0, -2.0, 2.0, 2.0)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(role('controlFill', isDark(widget)))
			painter.drawRoundedRect(bounds, bounds.height() / 2.0, bounds.height() / 2.0)
			painter.restore()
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
		box = QRectF(option.rect)
		size = min(16.0, box.width(), box.height())
		rect = QRectF(box.center().x() - size / 2.0, box.center().y() - size / 2.0, size, size)
		press = getattr(widget, '_pressRect', None)
		if callable(press):
			rect = press(rect)
		state = option.state
		host = self._gpuHost(widget)
		if host is not None:
			host.removeGlassFace(widget, 'indicator')
		self._ensureAdaptive(widget)
		dark = isDark(widget)
		enabled = bool(state & QStyle.StateFlag.State_Enabled)
		checked = bool(state & QStyle.StateFlag.State_On)
		partial = bool(state & QStyle.StateFlag.State_NoChange)
		filled = checked or partial
		hover = bool(state & QStyle.StateFlag.State_MouseOver) and enabled
		sunken = bool(state & QStyle.StateFlag.State_Sunken) and enabled
		rad = size / 2.0 if radio else 4.0
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		if not enabled:
			painter.setOpacity(painter.opacity() * 0.4)
		if filled:
			fill = accent(widget, dark)
			if sunken:
				fill = fill.darker(112)
			elif hover:
				fill = fill.lighter(106)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(fill)
			painter.drawRoundedRect(rect, rad, rad)
			# a faint top light keeps the filled shape from reading flat
			gloss = QLinearGradient(rect.topLeft(), rect.bottomLeft())
			gloss.setColorAt(0.0, QColor(255, 255, 255, 46))
			gloss.setColorAt(0.6, QColor(255, 255, 255, 0))
			painter.setBrush(gloss)
			painter.drawRoundedRect(rect, rad, rad)
		else:
			face = role('controlFill', True) if dark else role('knob', False)
			if dark:
				face = withAlpha(role('knob', True), 0.12)
			else:
				face.setAlphaF(0.92)
			if sunken:
				face = face.darker(108) if not dark else withAlpha(role('knob', True), 0.2)
			elif hover and dark:
				face = withAlpha(role('knob', True), 0.17)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(face)
			painter.drawRoundedRect(rect, rad, rad)
			# a subtle inner shadow along the top edge, then the 1 px border
			inner = QLinearGradient(rect.topLeft(), rect.bottomLeft())
			inner.setColorAt(0.0, withAlpha(role('shadow', dark), 0.5))
			inner.setColorAt(0.28, QColor(0, 0, 0, 0))
			painter.setBrush(inner)
			painter.drawRoundedRect(rect, rad, rad)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(role('tertiaryLabel', dark), 1.0))
			painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), max(0.0, rad - 0.5), max(0.0, rad - 0.5))
		mark = QColor(255, 255, 255)
		if radio:
			if checked:
				dot = size * 0.40
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(mark)
				painter.drawEllipse(rect.center(), dot / 2.0, dot / 2.0)
		elif filled:
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(mark, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
			painter.drawPath(checkPath(rect, mixed=partial and not checked))
		painter.restore()
		if enabled and self._isFocused(widget, option):
			focusHalo(painter, widget, rect, rad)

	def _paintItemRow(self, widget, option, painter, glass, state):
		selected = bool(state & QStyle.StateFlag.State_Selected)
		hover = bool(state & QStyle.StateFlag.State_MouseOver)
		self._ensureAdaptive(widget)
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
			hover = bool(state & QStyle.StateFlag.State_MouseOver) and bool(state & QStyle.StateFlag.State_Enabled)
			self._ensureAdaptive(widget)
			dark = isDark(widget)
			host = self._gpuHost(widget)
			if host is not None:
				try:
					host.removeGlassFace(widget, ('tab', int(widget.tabAt(option.rect.center()))))
				except Exception:  # noqa: BLE001
					pass
			capsule = rect.adjusted(1.0, 1.0, -1.0, -1.0)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			if isinstance(widget, QTabBar) and widget.count():
				# the capsule track under every tab, laid down by whichever tab Qt paints first
				first = 1 if (widget.currentIndex() == 0 and widget.count() > 1) else 0
				if widget.tabAt(option.rect.center()) == first:
					bounds = QRectF(widget.tabRect(0))
					for i in range(1, widget.count()):
						bounds = bounds.united(QRectF(widget.tabRect(i)))
					bounds = bounds.adjusted(-2.0, -2.0, 2.0, 2.0)
					painter.setPen(Qt.PenStyle.NoPen)
					painter.setBrush(role('controlFill', dark))
					painter.drawRoundedRect(bounds, bounds.height() / 2.0, bounds.height() / 2.0)
			if not bool(state & QStyle.StateFlag.State_Enabled):
				painter.setOpacity(painter.opacity() * 0.4)
			if selected:
				raisedKnob(painter, capsule, dark, faceAlpha=0.3 if dark else 1.0)
			elif hover:
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(role('controlFill', dark))
				painter.drawRoundedRect(capsule, capsule.height() / 2.0, capsule.height() / 2.0)
			painter.restore()
			return True
		if element == ce.CE_ProgressBarGroove:
			host = self._gpuHost(widget)
			if host is not None:
				host.removeGlassFace(widget, 'track')
			self._ensureAdaptive(widget)
			track = self._progressTrack(widget, state)
			painter.save()
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			if not bool(state & QStyle.StateFlag.State_Enabled):
				painter.setOpacity(painter.opacity() * 0.4)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(role('track', isDark(widget)))
			painter.drawRoundedRect(track, min(track.width(), track.height()) / 2.0, min(track.width(), track.height()) / 2.0)
			painter.restore()
			return True
		if element == ce.CE_ProgressBarContents:
			self._paintProgressContents(widget, option, painter, glass, state)
			return True
		if element == ce.CE_ProgressBarLabel:
			# The bar is a thin track; a percentage, if wanted, goes beside it.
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

	def _progressTrack(self, widget, state) -> QRectF:
		"""The thin capsule a progress bar draws: 4 to 6 px, centred across the widget's short side."""
		rect = QRectF(widget.rect())
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal) or rect.width() >= rect.height()
		thickness = max(2.0, min(6.0, (rect.height() if horizontal else rect.width()) * 0.5))
		if horizontal:
			return QRectF(rect.left(), rect.center().y() - thickness / 2.0, rect.width(), thickness)
		return QRectF(rect.center().x() - thickness / 2.0, rect.top(), thickness, rect.height())

	def _paintProgressContents(self, widget, option, painter, glass, state):
		host = self._gpuHost(widget)
		if host is not None:
			host.removeGlassFace(widget, 'fill')
		try:
			minimum = float(option.minimum)
			maximum = float(option.maximum)
			value = float(option.progress)
		except Exception:  # noqa: BLE001
			return
		track = self._progressTrack(widget, state)
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal) or track.width() >= track.height()
		indeterminate = bool(widget.property('indeterminate'))
		if getattr(widget, 'isIndeterminate', None) is not None:
			try:
				indeterminate = bool(widget.isIndeterminate())
			except Exception:  # noqa: BLE001
				pass
		radius = min(track.width(), track.height()) / 2.0
		fill = None
		if indeterminate:
			phase = float(getattr(widget, 'progressPhase', lambda: 0.0)())
			if horizontal:
				span = max(1.0, track.width() * 0.34)
				x = track.left() - span + (track.width() + span) * max(0.0, min(1.0, phase))
				fill = QRectF(x, track.top(), span, track.height())
			else:
				span = max(1.0, track.height() * 0.34)
				y = track.top() - span + (track.height() + span) * max(0.0, min(1.0, phase))
				fill = QRectF(track.left(), y, track.width(), span)
		else:
			span = maximum - minimum
			fraction = max(0.0, min(1.0, (value - minimum) / span)) if span > 0 else 0.0
			if fraction > 0.0:
				if horizontal:
					fill = QRectF(track.left(), track.top(), max(track.height(), track.width() * fraction), track.height())
				else:
					length = max(track.width(), track.height() * fraction)
					fill = QRectF(track.left(), track.bottom() - length, track.width(), length)
		if fill is None:
			return
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		if not bool(state & QStyle.StateFlag.State_Enabled):
			painter.setOpacity(painter.opacity() * 0.4)
		clip = QPainterPath()
		clip.addRoundedRect(track, radius, radius)
		painter.setClipPath(clip)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(accent(widget, isDark(widget)))
		painter.drawRoundedRect(fill, radius, radius)
		painter.restore()

	def _drawMenuItem(self, widget, option, painter, glass, state) -> bool:
		slot = ('item', str(getattr(option, 'text', '')))
		action = None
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
		blinkOff = getattr(widget, 'itemBlinkedOff', None)
		if selected and action is not None and callable(blinkOff) and blinkOff(action):
			selected = False
		enabled = bool(state & QStyle.StateFlag.State_Enabled)
		self._ensureAdaptive(widget)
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
		morph = getattr(widget, 'itemMorph', None)
		morph = morph(action) if callable(morph) and action is not None else None
		if morph is not None:
			# While the menu grows out of its trigger the rows are clipped to the growing card and fade in one after another.
			painter.setClipPath(morph['clip'])
			painter.setOpacity(painter.opacity() * morph['opacity'])
			painter.translate(0.0, morph['dy'])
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
		if control in (cc.CC_GroupBox, cc.CC_ComboBox, cc.CC_Slider):
			self._ensureAdaptive(widget)
		if control == cc.CC_ToolButton:
			rect = QRectF(widget.rect())
			self._paintControlFace(widget, painter, rect, glass, state, 'pill', focus=True, slot='panel')
			self._suppressPanels.add(id(widget))
			try:
				# Native styles draw their own button bevel inside CC_ToolButton over the face; draw only the label
				# (text, icon and menu arrow) so the glass stays visible on every base style.
				hook = getattr(widget, '_labelShift', None)
				shift, opacity = hook() if callable(hook) else (0.0, 1.0)
				if shift or opacity < 1.0:
					moved = QStyleOptionToolButton(option)
					moved.rect = option.rect.translated(int(round(shift)), 0)
					painter.save()
					painter.setOpacity(painter.opacity() * opacity)
					try:
						super().drawControl(QStyle.ControlElement.CE_ToolButtonLabel, moved, painter, widget)
					finally:
						painter.restore()
				else:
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
		for slot in ('groove', 'fill', 'lens'):
			if host is not None:
				host.removeGlassFace(widget, slot)
		dark = isDark(widget)
		enabled = bool(state & QStyle.StateFlag.State_Enabled)
		g = QRectF(groove)
		horizontal = bool(state & QStyle.StateFlag.State_Horizontal) or g.width() >= g.height()
		thickness = 5.0
		if horizontal:
			g = QRectF(g.left(), g.center().y() - thickness / 2.0, g.width(), thickness)
		else:
			g = QRectF(g.center().x() - thickness / 2.0, g.top(), thickness, g.height())
		h = QRectF(handle)
		if h.width() < 2 or h.height() < 2:
			h = QRectF(g.center().x() - 13, g.center().y() - 8, 26, 16)
		lift = 0.0
		liftFn = getattr(widget, 'sliderLift', None)
		if callable(liftFn):
			try:
				lift = float(liftFn())
			except Exception:  # noqa: BLE001
				lift = 0.0
		lift = max(0.0, min(1.0, lift))
		# A capsule knob wider than tall (taller than wide when the slider is vertical), growing while held.
		along, across = 24.0, 16.0
		grow = 1.0 + 0.22 * lift
		cx, cy = h.center().x(), h.center().y()
		if horizontal:
			knob = QRectF(cx - along * grow / 2.0, cy - across * grow / 2.0, along * grow, across * grow)
		else:
			knob = QRectF(cx - across * grow / 2.0, cy - along * grow / 2.0, across * grow, along * grow)
		try:
			frac = (float(option.sliderPosition) - float(option.minimum)) / (float(option.maximum) - float(option.minimum))
		except Exception:  # noqa: BLE001
			frac = 0.5
		frac = max(0.0, min(1.0, frac))
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		if not enabled:
			painter.setOpacity(painter.opacity() * 0.4)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(role('track', dark))
		painter.drawRoundedRect(g, thickness / 2.0, thickness / 2.0)
		if horizontal:
			fill = QRectF(g.left(), g.top(), max(0.0, cx - g.left()), g.height())
		else:
			fill = QRectF(g.left(), cy, g.width(), max(0.0, g.bottom() - cy))
		if fill.width() > 0.5 and fill.height() > 0.5 and frac > 0.0:
			painter.setBrush(accent(widget, dark))
			painter.drawRoundedRect(fill, thickness / 2.0, thickness / 2.0)
		radius = min(knob.width(), knob.height()) / 2.0
		if lift > 0.01:
			# Held, the knob turns into a clear glass lens over the track.
			lensGlass = replace(glass, tintAmount=max(0.04, glass.tintAmount * (1.0 - 0.6 * lift)), shine=glass.shine * 1.12)
			self._paintControlFace(widget, painter, knob, lensGlass, state, 'pill', slot='handle')
		elif host is not None:
			host.removeGlassFace(widget, 'handle')
		raisedKnob(painter, knob, dark, lens=lift, radius=radius)
		painter.restore()
		if enabled and self._isFocused(widget, option):
			focusHalo(painter, widget, knob, radius)
