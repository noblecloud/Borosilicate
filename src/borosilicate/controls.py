"""Drop-in glass controls: wrappers for standard Qt controls and a few custom controls.

The standard widgets here set the `glass` dynamic property on creation and rely on `GlassStyle` (installed locally
when the application style is not already a `GlassStyle`). Their labels, icons, focus, hover and pressed states stay
with the base style; only the control's panel or indicator is drawn as glass:

	from PySide6.QtWidgets import QApplication
	from borosilicate.controls import GlassPushButton, GlassSearchField

	app = QApplication([])
	button = GlassPushButton('Open')
	search = GlassSearchField(placeholder='Search')

Every wrapper accepts `glass=` (a spec, default `{'style': 'liquid', 'look': 'thin'}`), `radius=` (`glassRadius`) and
`squircle=` (`glassSquircle`), and has `setGlass(glass, radius=None, squircle=None)` to change them later.

Custom controls here (`GlassCard`, `GlassSidebar`, `GlassListRow`, `GlassSettingsRow`, `GlassSwitch`,
`GlassSegmentedControl`, `GlassSpinner`, `GlassBadge`, `GlassNotification`, `GlassToast`, `GlassMediaControls`,
`GlassColorSwatch`, `GlassSparkline`, `GlassStatTile`, `GlassWeatherTile`, `GlassPopover`, `GlassDialog`,
`GlassTooltip`, `GlassMenu`) use the same `PE_Widget` glass face from `GlassStyle`, so they compose over any painted
backdrop, `GlassView` pane or other glass card. On the CPU tier the face is painted into the widget; inside a GPU
`GlassSurface` or GPU `GlassView` the face is hosted on the view's GPU layer instead.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QKeyEvent, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPalette,
						   QImage, QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QDialog, QFrame,
							   QGraphicsEffect, QScrollArea,
							   QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QProgressBar, QPushButton,
							   QRadioButton, QSizePolicy, QSlider, QStyle, QTabWidget, QToolBar, QToolButton,
							   QVBoxLayout, QWidget, QWidgetAction)

import numpy as np

from . import model, motion
from ._ink import dimmed, focusHalo, raisedKnob, roundedPath, softShadow, specularRim
from .palette import accent, isDark, role, withAlpha
from .palette import accent as _accent, isDark as _isDark, role as _role, withAlpha as _withAlpha
from .style import GlassStyle

__all__ = ('DEFAULT_GLASS', 'GLASS_REGULAR', 'GLASS_CLEAR', 'GLASS_FIELD', 'GLASS_DARK', 'GlassPushButton',
		   'GlassToolButton', 'GlassLineEdit', 'GlassSearchField', 'GlassComboBox', 'GlassCheckBox',
		   'GlassRadioButton', 'GlassSlider', 'GlassProgressBar', 'GlassTabWidget', 'GlassMenu', 'GlassContextMenu',
		   'GlassPopover', 'GlassDialog', 'GlassModal', 'GlassToolBar', 'GlassGroupBox', 'GlassListWidget',
		   'GlassListRow', 'GlassSidebar', 'GlassSwitch', 'GlassToggle', 'GlassSegmentedControl', 'GlassTabBar',
		   'GlassStepper', 'GlassSheet', 'GlassSpinner', 'GlassActivityIndicator', 'GlassBadge', 'GlassPill',
		   'GlassNotification', 'GlassToast', 'GlassMediaControls', 'GlassCard', 'GlassTooltip', 'GlassSettingsRow',
		   'GlassColorSwatch', 'GlassSparkline', 'GlassChart', 'GlassStatTile', 'GlassWeatherTile', 'GlassSettingsGroup',
		   'GlassHelpButton', 'GlassDisclosureButton', 'GlassPushDisclosureButton', 'GlassCircularButton',
		   'GlassSmallSquarePair', 'GlassFlexiblePushButton', 'GlassButtonCluster',
		   'BUTTON_STYLES', 'TINT_PROMINENCES')

#: Button chrome styles accepted by `buttonStyle=` / `setButtonStyle`.
BUTTON_STYLES = ('glass', 'filled', 'borderless', 'plain', 'link', 'accessoryBar', 'accessoryBarAction', 'toolbar')
#: Tint prominence modes accepted by `tintProminence=` / `setTintProminence`.
TINT_PROMINENCES = ('automatic', 'none', 'secondary', 'primary')


def _beadGlass(dark: bool, lift: float):
	"""The selection bead: clear, thick-rimmed glass with a light wash; held, it clears and magnifies a little more."""
	return model.decode({'style': 'liquid', 'look': 'thin', 'tint': '#ffffff',
						 'tint-amount': (0.07 if dark else 0.16) * (1.0 - 0.6 * lift), 'depth': 0.24, 'bend': 1.0,
						 'zoom': 1.05 + 0.08 * lift, 'dispersion': 0.45 + 0.6 * lift, 'middle-dispersion': 0.0,
						 'saturate': 1.45, 'shine': 1.3, 'haze': 0.0})


def _premultipliedArray(image: QImage) -> np.ndarray:
	img = image.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
	w, h = img.width(), img.height()
	raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
	return raw[:, :w * 4].reshape(h, w, 4).astype(np.float32) / 255.0


def glassBead(widget: QWidget, painter: QPainter, rect: QRectF, radius: float, dark: bool, lift: float, ink: QImage,
			  dpr: float) -> bool:
	"""Draw `ink` (the widget's own labels, transparent elsewhere) and over it a bead of clear glass at `rect` that
	bends what is under it: the ground behind the widget, its face, and the ink. False if no ground could be read,
	so the caller can draw a plain knob instead."""
	style = widget.style()
	groundOf = getattr(style, '_ground', None)
	if groundOf is None:
		return False
	try:
		ground = groundOf(widget, dpr)
	except Exception:  # noqa: BLE001 - no picture behind: the caller draws a plain knob
		return False
	if ground is None or ground.ndim != 3:
		return False
	ground = ground[..., :3]
	spec = getattr(style, '_glassSpec', None)
	face = spec(widget) if spec is not None else None
	if face is not None and face.tintAmount > 0.0:
		# The field's own stain, roughly as its face shows it.
		amount = min(1.0, face.tintAmount) * 0.6
		ground = ground * (1.0 - amount) + np.asarray(face.tint, np.float32) * amount
	layer = _premultipliedArray(ink)
	if layer.shape[:2] == ground.shape[:2]:
		ground = ground * (1.0 - layer[..., 3:4]) + layer[..., :3]
	painter.drawImage(QRectF(0.0, 0.0, ink.width() / dpr, ink.height() / dpr), ink)
	x, y = int(round(rect.x() * dpr)), int(round(rect.y() * dpr))
	w, h = max(2, int(round(rect.width() * dpr))), max(2, int(round(rect.height() * dpr)))
	bead = model.render(np.ascontiguousarray(ground, np.float32), x, y, w, h, radius * dpr, _beadGlass(dark, lift))
	rgba = np.ascontiguousarray((np.clip(bead, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8))
	image = QImage(rgba.tobytes(), w, h, QImage.Format.Format_RGBA8888).copy()
	softShadow(painter, rect, radius, role('shadow', dark), blur=10.0, dy=3.0, strength=0.9 if dark else 0.6)
	painter.save()
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
	painter.drawImage(QRectF(x / dpr, y / dpr, w / dpr, h / dpr), image)
	# The liquid face softens what it shows, so the ink under the bead's flat middle is drawn again, sharp, at the
	# bead's magnification: the rim still bends the track and the sky, the label stays legible.
	glass = _beadGlass(dark, lift)
	inset = glass.depth * min(rect.width(), rect.height()) * 0.55
	flat = QRectF(rect).adjusted(inset, inset * 0.6, -inset, -inset * 0.6)
	if flat.width() > 2.0 and flat.height() > 2.0:
		c = rect.center()
		painter.save()
		painter.setClipPath(roundedPath(flat, min(flat.width(), flat.height()) / 2.0))
		painter.translate(c)
		painter.scale(glass.zoom, glass.zoom)
		painter.translate(-c)
		painter.drawImage(QRectF(0.0, 0.0, ink.width() / dpr, ink.height() / dpr), ink)
		painter.restore()
	# Light through the bead gathers along its far (bottom) edge.
	inner = QRectF(rect).adjusted(1.3, 1.3, -1.3, -1.3)
	glow = QLinearGradient(inner.topLeft(), inner.bottomLeft())
	glow.setColorAt(0.0, QColor(255, 255, 255, 0))
	glow.setColorAt(0.55, QColor(255, 255, 255, 0))
	glow.setColorAt(1.0, QColor(255, 255, 255, 80 if dark else 110))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.setPen(QPen(QBrush(glow), 1.4))
	painter.drawPath(roundedPath(inner, max(0.0, radius - 1.3)))
	painter.restore()
	specularRim(painter, rect, radius, 1.0 if dark else 0.85)
	return True

#: Neutral material presets: the measured regular, clear, field and dark tokens (see `model.MATERIALS`).
GLASS_REGULAR = 'regular'
GLASS_CLEAR = 'clear'
GLASS_FIELD = 'field'
GLASS_DARK = 'dark'
#: Default spec for wrapper controls: the measured regular glass material.
DEFAULT_GLASS = GLASS_REGULAR

_LOCAL_STYLE: GlassStyle | None = None


class _MotionClock(QObject):
	"""Ticks one widget's springs at about 60 fps; stepping is deterministic with `advance(ms)`."""

	def __init__(self, owner: QWidget, step, interval: int = 16):
		super().__init__(owner)
		self._step = step
		self._timer = QTimer(self)
		self._timer.setTimerType(Qt.TimerType.PreciseTimer)
		self._timer.setInterval(int(interval))
		self._timer.timeout.connect(self._tick)
		self._elapsed = QElapsedTimer()

	def start(self):
		if not self._timer.isActive():
			self._elapsed.start()
			self._timer.start()

	def stop(self):
		self._timer.stop()

	def isActive(self) -> bool:
		return self._timer.isActive()

	def _tick(self):
		if not self._elapsed.isValid():
			self._elapsed.start()
		dt = min(0.1, max(0.0, self._elapsed.restart() / 1000.0))
		if self._step(dt) is False:
			self._timer.stop()

	def advance(self, milliseconds: float):
		dt = min(0.1, max(0.0, float(milliseconds) / 1000.0))
		result = self._step(dt)
		if result is False:
			self._timer.stop()
		return result


class _GlassScaleEffect(QGraphicsEffect):
	"""Scale and fade the whole rendered overlay (face, children and text) during its open/close swell."""

	def __init__(self, parent=None):
		super().__init__(parent)
		self._scale = 1.0
		self._opacity = 1.0

	def setValues(self, scale: float, opacity: float):
		scale = max(0.5, min(1.1, float(scale)))
		opacity = max(0.0, min(1.0, float(opacity)))
		if abs(scale - self._scale) > 1e-4 or abs(opacity - self._opacity) > 1e-4:
			self._scale = scale
			self._opacity = opacity
			self.update()

	def boundingRectFor(self, rect: QRectF) -> QRectF:
		width = rect.width() * self._scale
		height = rect.height() * self._scale
		return QRectF(rect.center().x() - width / 2.0, rect.center().y() - height / 2.0, width, height)

	def draw(self, painter: QPainter):
		pixmap = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, QPoint(0, 0),
								   QGraphicsEffect.PixmapPadMode.NoPad)
		if pixmap.isNull():
			return
		painter.save()
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		painter.setOpacity(self._opacity)
		center = QRectF(pixmap.rect()).center()
		painter.translate(center)
		painter.scale(self._scale, self._scale)
		painter.translate(-center)
		painter.drawPixmap(0, 0, pixmap)
		painter.restore()


def _set_overlay_effect(widget: QWidget, attr: str, scale: float, opacity: float) -> None:
	"""Attach/update/remove the scale-fade effect for a dialog or popover."""
	effect = getattr(widget, attr, None)
	if scale >= 0.999 and opacity >= 0.999:
		if effect is not None:
			widget.setGraphicsEffect(None)
			setattr(widget, attr, None)
		return
	if effect is None:
		effect = _GlassScaleEffect(widget)
		widget.setGraphicsEffect(effect)
		setattr(widget, attr, effect)
	effect.setValues(scale, opacity)


def _focusableInside(root: QWidget) -> list:
	"""Visible, enabled descendants of `root` that Tab reaches, in the application's focus-chain order."""
	found = []
	start = root.nextInFocusChain()
	widget = start
	guard = 0
	while widget is not None and guard < 4096:
		guard += 1
		if widget is not root and root.isAncestorOf(widget) and widget.isVisibleTo(root) and widget.isEnabled() \
				and bool(widget.focusPolicy() & Qt.FocusPolicy.TabFocus):
			found.append(widget)
		widget = widget.nextInFocusChain()
		if widget is start or widget is None:
			break
	return found


def _initialFocus(root: QWidget):
	"""Give the default button (else the first focusable control) of an overlay the keyboard focus."""
	inside = QApplication.focusWidget()
	if inside is not None and (inside is root or root.isAncestorOf(inside)):
		return inside
	chain = _focusableInside(root)
	target = None
	for widget in chain:
		if isinstance(widget, QPushButton) and widget.isDefault():
			target = widget
			break
	if target is None:
		target = chain[0] if chain else None
	if target is not None:
		target.setFocus(Qt.FocusReason.TabFocusReason)
	return target


def _trapFocus(root: QWidget, forward: bool) -> bool:
	"""Move focus to the next/previous control inside `root`, wrapping at the ends; False when it has none."""
	chain = _focusableInside(root)
	if root.focusPolicy() & Qt.FocusPolicy.TabFocus:
		chain.insert(0, root)
	if not chain:
		return False
	current = QApplication.focusWidget()
	try:
		index = chain.index(current)
	except ValueError:
		index = -1 if forward else 0
	chain[(index + (1 if forward else -1)) % len(chain)].setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
	return True


def _set_font_px(widget: QWidget, pixels: float):
	font = QFont(widget.font())
	font.setPixelSize(max(1, int(round(float(pixels)))))
	widget.setFont(font)


def _apply_control_size(widget: QWidget, size) -> tuple[float, float, float]:
	height, padding, font = motion.sizeTokens(size)
	_set_font_px(widget, font)
	widget.setFixedHeight(max(MIN_HIT_TARGET, int(round(height))))
	widget.setProperty('controlSize', size if isinstance(size, str) else str(height))
	return height, padding, font


def _glassValue(glass):
	return dict(glass) if isinstance(glass, dict) else glass


def _ensureStyle(widget: QWidget) -> GlassStyle:
	"""Use the application's `GlassStyle` when present, else install a shared local one on `widget`."""
	global _LOCAL_STYLE
	app = QApplication.instance()
	if app is not None:
		current = app.style()
		if isinstance(current, GlassStyle):
			return current
	if isinstance(widget.style(), GlassStyle):
		return widget.style()
	if _LOCAL_STYLE is None:
		_LOCAL_STYLE = GlassStyle()
	widget.setStyle(_LOCAL_STYLE)
	return _LOCAL_STYLE


def _configure(widget: QWidget, glass, radius, squircle):
	widget.setProperty('glass', _glassValue(glass))
	if radius is not None:
		widget.setProperty('glassRadius', float(radius))
	if squircle is not None:
		widget.setProperty('glassSquircle', bool(squircle))
	_ensureStyle(widget)


def _reapply(widget: QWidget, glass, radius=None, squircle=None):
	widget.setProperty('glass', _glassValue(glass))
	if radius is not None:
		widget.setProperty('glassRadius', float(radius))
	if squircle is not None:
		widget.setProperty('glassSquircle', bool(squircle))
	style = _ensureStyle(widget)
	style.unpolish(widget)
	style.polish(widget)
	widget.update()


def _tunePlaceholder(widget: QWidget):
    palette = widget.palette()
    color = palette.color(QPalette.ColorRole.Text)
    color.setAlpha(195)
    palette.setColor(QPalette.ColorRole.PlaceholderText, color)
    widget.setPalette(palette)


def _closeIcon(widget: QWidget) -> QIcon:
	size = 14
	pixmap = QPixmap(size * 2, size * 2)
	pixmap.setDevicePixelRatio(2.0)
	pixmap.fill(Qt.GlobalColor.transparent)
	painter = QPainter(pixmap)
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setPen(QPen(_role('secondaryLabel', _isDark(widget)), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
	painter.drawLine(QPointF(4.2, 4.2), QPointF(9.8, 9.8))
	painter.drawLine(QPointF(9.8, 4.2), QPointF(4.2, 9.8))
	painter.end()
	return QIcon(pixmap)


#: Accessible names for controls that have no text of their own; set on first show when the app named none.
_ACCESSIBLE_DEFAULTS = {'GlassSwitch': 'Switch', 'GlassSpinner': 'Loading', 'GlassStepper': 'Stepper', 'GlassSlider': 'Slider',
						'GlassColorSwatch': 'Colour', 'GlassSegmentedControl': 'Segments', 'GlassTabBar': 'Tabs',
						'GlassProgressBar': 'Progress', 'GlassSearchField': 'Search', 'GlassLineEdit': 'Text field',
						'GlassComboBox': 'Choice'}
#: A pointer target is never smaller than this on either side.
MIN_HIT_TARGET = 24


def _ensureAccessibleName(widget: QWidget) -> None:
	"""Name an unlabeled control: icon-only buttons take their tool tip, others a role word."""
	if widget.accessibleName():
		return
	if isinstance(widget, QAbstractButton):
		if widget.text().replace('&', '').strip():
			return
		tip = widget.toolTip().strip()
		if tip:
			widget.setAccessibleName(tip)
			return
	elif isinstance(widget, QLineEdit) and widget.placeholderText():
		widget.setAccessibleName(widget.placeholderText())
		return
	name = _ACCESSIBLE_DEFAULTS.get(type(widget).__name__)
	if name is None:
		for klass in type(widget).__mro__:
			name = _ACCESSIBLE_DEFAULTS.get(klass.__name__)
			if name is not None:
				break
	if name is None and isinstance(widget, QAbstractButton):
		name = 'Button'
	if name:
		widget.setAccessibleName(name)


def _ensureHitTarget(widget: QWidget) -> None:
	"""Raise a fixed-size interactive control that is under 24 px a side to 24 px."""
	if widget.focusPolicy() == Qt.FocusPolicy.NoFocus or not isinstance(widget, (QAbstractButton, QSlider, QComboBox, QLineEdit)) \
			and type(widget).__name__ not in ('GlassStepper', 'GlassSegmentedControl', 'GlassTabBar', 'GlassListRow'):
		return
	if widget.minimumWidth() < MIN_HIT_TARGET:
		widget.setMinimumWidth(MIN_HIT_TARGET)
	if widget.minimumHeight() < MIN_HIT_TARGET:
		widget.setMinimumHeight(MIN_HIT_TARGET)
	if widget.maximumWidth() < MIN_HIT_TARGET:
		widget.setMaximumWidth(MIN_HIT_TARGET)
	if widget.maximumHeight() < MIN_HIT_TARGET:
		widget.setMaximumHeight(MIN_HIT_TARGET)


class _GlassMixin:
	_keyboardFocus = None

	def showEvent(self, event):
		_ensureAccessibleName(self)
		_ensureHitTarget(self)
		super().showEvent(event)

	def configureGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None, adaptive=None):
		_configure(self, glass, radius, squircle)
		if adaptive is not None:
			self.setProperty('glassAdaptive', bool(adaptive))
		return self

	def setGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None):
		_reapply(self, glass, radius, squircle)
		return self

	def setAdaptive(self, adaptive: bool = True):
		"""Turn adaptive readability on or off for this control (resolves ink tone from its backdrop)."""
		self.setProperty('glassAdaptive', bool(adaptive))
		style = self.style()
		if isinstance(style, GlassStyle):
			style.unpolish(self)
			style.polish(self)
		self.update()
		return self

	def _keyboardFocusEvent(self, event):
		try:
			reason = event.reason()
		except Exception:  # noqa: BLE001
			reason = Qt.FocusReason.OtherFocusReason
		mouse = reason in (Qt.FocusReason.MouseFocusReason, Qt.FocusReason.PopupFocusReason, Qt.FocusReason.NoFocusReason)
		self._keyboardFocus = not mouse
		self.update()

	def focusInEvent(self, event):
		self._keyboardFocusEvent(event)
		super().focusInEvent(event)

	def focusOutEvent(self, event):
		self._keyboardFocus = False
		super().focusOutEvent(event)
		self.update()


class _PressMixin:
	"""Press growth, drag stretch, pointer light and keyboard Enter/Space press for glass controls."""

	_pressPhysics = None
	_pressClock = None
	_motionNow = 0.0

	def _initPress(self):
		if self._pressPhysics is None:
			self._pressPhysics = motion.PressPhysics()
			self._motionNow = 0.0
			self._pressClock = _MotionClock(self, self._pressStep)
		return self

	def _pressStep(self, dt: float, now_ms: float | None = None) -> bool:
		if now_ms is None:
			self._motionNow += dt * 1000.0
			now_ms = self._motionNow
		p = self._pressPhysics
		p.step(dt, now_ms=now_ms)
		self.update()
		return not p.settled

	def _keyLight(self) -> tuple[float, float]:
		return 50.0, 50.0

	def _pressDown(self, x: float, y: float, *, touch=False):
		p = self._pressPhysics
		if p is None:
			return False
		box = self.rect()
		ok = p.down(x, y, box.width(), box.height(), touch=touch, stretches=True, enabled=self.isEnabled() and not getattr(self, '_loading', False),
					pointer_id=1, left=0.0, top=0.0)
		if ok:
			self._pressClock.start()
		return ok

	def _pressMove(self, x: float, y: float):
		if self._pressPhysics is not None and self._pressPhysics.pressed:
			self._pressPhysics.move(x, y)

	def _pressUp(self):
		if self._pressPhysics is None:
			return
		self._pressPhysics.up()
		self._pressClock.start()

	def _pressKeyDown(self, event):
		if getattr(self, '_loading', False) or not self.isEnabled() or event.isAutoRepeat():
			return False
		if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
			return False
		width = max(1, self.width())
		height = max(1, self.height())
		if self._pressPhysics is None:
			return False
		return self._pressPhysics.key_down(width, height, self._keyLight(), enabled=True, now_ms=self._motionNow)

	def _pressKeyUp(self, event):
		if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) or event.isAutoRepeat():
			return
		if self._pressPhysics is not None and self._pressPhysics.key_active:
			self._pressPhysics.key_up(self._motionNow)
			self._pressClock.start()

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self._pressDown(event.position().x(), event.position().y())
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		self._pressMove(event.position().x(), event.position().y())
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self._pressUp()
			if getattr(self, '_loading', False):
				event.accept()
				return
		super().mouseReleaseEvent(event)

	def keyPressEvent(self, event):
		self._pressKeyDown(event)
		if getattr(self, '_loading', False) and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
			event.accept()
			return
		super().keyPressEvent(event)

	def keyReleaseEvent(self, event):
		self._pressKeyUp(event)
		if getattr(self, '_loading', False) and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
			event.accept()
			return
		super().keyReleaseEvent(event)

	def _pressRect(self, rect: QRectF) -> QRectF:
		"""The face rectangle transformed by the current press growth, stretch and follow."""
		if self._pressPhysics is None:
			return QRectF(rect)
		sx, sy, tx, ty = self._pressPhysics.transform
		if abs(sx - 1.0) < 1e-5 and abs(sy - 1.0) < 1e-5 and abs(tx) < 1e-4 and abs(ty) < 1e-4:
			return QRectF(rect)
		r = QRectF(rect)
		cx, cy = r.center().x(), r.center().y()
		w, h = r.width() * sx, r.height() * sy
		return QRectF(cx - w / 2.0 + tx, cy - h / 2.0 + ty, w, h)

	def pressProgress(self) -> tuple[float, float, float, float]:
		"""Current press transform (scale x, scale y, translate x, translate y) for tests and custom painters."""
		if self._pressPhysics is None:
			return 1.0, 1.0, 0.0, 0.0
		return self._pressPhysics.transform

	def advancePress(self, milliseconds: float):
		"""Deterministically advance press springs by `milliseconds` (the test helper; the timer does this live)."""
		if self._pressClock is None:
			return
		self._pressClock.stop()
		self._pressClock.advance(milliseconds)


class _PressGlassMixin(_PressMixin, _GlassMixin):
	pass


class _ButtonMixin(_PressGlassMixin):
	"""Button look: sizes and shapes, variant/prominence/tint, styles, loading spinner and width morph."""

	_variant = 'glass'
	_destructive = False
	_tint = None
	_loading = False
	_sizeSpec = None
	_shape = None
	_buttonStyle = None
	_tintProminence = 'automatic'

	def _initButton(self, *, size=None, variant='glass', destructive=False, tint=None, loading=False, shape=None,
					tintProminence='automatic', buttonStyle=None, bezelStyle=None):
		self._initPress()
		requested = str(variant).casefold()
		if requested in ('glassprominent', 'prominent'):
			requested = 'filled'
		if requested not in ('glass', 'filled'):
			raise ValueError(f'button variant {variant!r} is not glass or filled')
		self._variant = requested
		self._destructive = bool(destructive)
		self._tint = QColor(tint) if tint is not None else None
		self._loading = bool(loading)
		self._shape = None
		if shape is not None:
			self._shape = motion.normalizeButtonShape(shape)
		self._tintProminence = self._checkProminence(tintProminence)
		self._buttonStyle = self._checkButtonStyle(buttonStyle) if buttonStyle is not None else None
		self._spinnerPhase = 0
		self._loadSpring = motion.Spring(1.0 if self._loading else 0.0, stiffness=420.0, damping=34.0)
		self._loadClock = _MotionClock(self, self._loadStep)
		self._morphBase = None
		self._spinnerTimer = QTimer(self)
		self._spinnerTimer.setInterval(40)
		self._spinnerTimer.timeout.connect(self._spin)
		self.setProperty('buttonVariant', self._variant)
		self.setProperty('destructive', self._destructive)
		self.setProperty('tintProminence', self._tintProminence)
		if self._shape is not None:
			self.setProperty('buttonShape', self._shape)
		if self._buttonStyle is not None:
			self.setProperty('buttonStyle', self._buttonStyle)
			if self._buttonStyle in ('glass', 'filled'):
				self._variant = self._buttonStyle
				self.setProperty('buttonVariant', self._variant)
		if bezelStyle is not None:
			self.setProperty('bezelStyle', str(bezelStyle))
		if self._tint is not None:
			self.setProperty('tint', self._tint.name())
		if size is not None:
			self.setSize(size)
		font = QFont(self.font())
		font.setWeight(QFont.Weight.Medium)
		if self._buttonStyle == 'link':
			font.setUnderline(True)
		self.setFont(font)
		if self._buttonStyle == 'link':
			self.setCursor(Qt.CursorShape.PointingHandCursor)
		if self._loading:
			self._startLoading()
			self._announceLoading()
		self._syncButtonColors()

	@staticmethod
	def _checkProminence(value) -> str:
		key = str(value).casefold()
		if key not in TINT_PROMINENCES:
			raise ValueError(f'tint prominence {value!r} is not one of {", ".join(TINT_PROMINENCES)}')
		return key

	@staticmethod
	def _checkButtonStyle(value) -> str:
		key = str(value).casefold()
		known = {name.casefold(): name for name in BUTTON_STYLES}
		if key not in known:
			raise ValueError(f'button style {value!r} is not one of {", ".join(BUTTON_STYLES)}')
		return known[key]

	def _effectiveButtonStyle(self) -> str:
		if self._buttonStyle is not None:
			return self._buttonStyle
		return self._variant

	def _effectiveProminence(self) -> str:
		if self._tintProminence != 'automatic':
			return self._tintProminence
		if self._variant == 'filled' or (self._buttonStyle is not None and self._buttonStyle.casefold() == 'filled'):
			return 'primary'
		return 'automatic'

	def _prominenceColor(self) -> QColor:
		dark = _isDark(self)
		if self._destructive:
			return _role('red', dark)
		if self._tint is not None and self._tint.isValid():
			return QColor(self._tint)
		return _accent(self)

	def _syncButtonColors(self):
		"""Label colours by style and prominence: white on a primary button, tint/red on secondary, roles otherwise."""
		dark = _isDark(self)
		style = self._effectiveButtonStyle().casefold()
		prom = self._effectiveProminence()
		primary = prom == 'primary'
		if style == 'link':
			color = _role('red', dark) if self._destructive else _accent(self)
		elif style == 'borderless' or (style == 'plain' and bool(self.property('clusterItem'))):
			color = _role('red', dark) if self._destructive else _role('secondaryLabel' if style == 'borderless' else 'label', dark)
		elif style == 'plain':
			color = _role('red', dark) if self._destructive else _role('label', dark)
		elif primary:
			color = QColor(255, 255, 255)
		elif prom == 'secondary':
			color = self._prominenceColor()
		elif self._destructive:
			color = _role('red', dark)
		else:
			color = _role('label', dark)
		progress = self.loadingProgress()
		if progress > 0.0:
			# loading dims the label towards the secondary colour (a prominent button towards 70% white)
			dim = _withAlpha(color, 0.7) if primary else _role('secondaryLabel', dark)
			color = QColor(*(int(round(color.getRgb()[i] + (dim.getRgb()[i] - color.getRgb()[i]) * min(1.0, progress))) for i in range(4)))
		palette = QPalette(self.palette())
		for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
			for part in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
				palette.setColor(group, part, color)
		for part in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
			palette.setColor(QPalette.ColorGroup.Disabled, part, _withAlpha(color, 0.55))
		self.setPalette(palette)

	def variant(self) -> str:
		return self._variant

	def setVariant(self, variant: str):
		variant = str(variant).casefold()
		if variant in ('glassprominent', 'prominent'):
			variant = 'filled'
		if variant not in ('glass', 'filled'):
			raise ValueError(f'button variant {variant!r} is not glass or filled')
		self._variant = variant
		self.setProperty('buttonVariant', variant)
		self._syncButtonColors()
		self.update()
		return self

	def shape(self):
		"""The configured button shape (`None` keeps the default capsule look, `'automatic'` follows the size rule)."""
		return self._shape

	def setShape(self, shape):
		self._shape = None if shape is None else motion.normalizeButtonShape(shape)
		self.setProperty('buttonShape', self._shape)
		self.updateGeometry()
		self.update()
		return self

	def buttonStyle(self):
		return self._buttonStyle

	def setButtonStyle(self, buttonStyle):
		if buttonStyle is None:
			self._buttonStyle = None
			self.setProperty('buttonStyle', None)
		else:
			self._buttonStyle = self._checkButtonStyle(buttonStyle)
			self.setProperty('buttonStyle', self._buttonStyle)
			if self._buttonStyle in ('glass', 'filled'):
				self._variant = self._buttonStyle
				self.setProperty('buttonVariant', self._variant)
		font = QFont(self.font())
		font.setUnderline(self._buttonStyle == 'link')
		self.setFont(font)
		if self._buttonStyle == 'link':
			self.setCursor(Qt.CursorShape.PointingHandCursor)
		else:
			self.unsetCursor()
		self._syncButtonColors()
		self.updateGeometry()
		self.update()
		return self

	def tintProminence(self) -> str:
		return self._tintProminence

	def setTintProminence(self, prominence: str):
		self._tintProminence = self._checkProminence(prominence)
		self.setProperty('tintProminence', self._tintProminence)
		self._syncButtonColors()
		self.update()
		return self

	def isDestructive(self) -> bool:
		return self._destructive

	def setDestructive(self, destructive: bool):
		self._destructive = bool(destructive)
		self.setProperty('destructive', self._destructive)
		self._syncButtonColors()
		self.update()
		return self

	def tint(self):
		return QColor(self._tint) if self._tint is not None else None

	def setTint(self, tint):
		self._tint = QColor(tint) if tint is not None else None
		if self._tint is not None:
			self.setProperty('tint', self._tint.name())
		else:
			self.setProperty('tint', None)
		self._syncButtonColors()
		self.update()
		return self

	def isLoading(self) -> bool:
		return self._loading

	def setLoading(self, loading: bool):
		loading = bool(loading)
		if loading == self._loading:
			return self
		self._loading = loading
		self.setProperty('loading', loading)
		if loading:
			self._startLoading()
			if self._pressPhysics is not None and self._pressPhysics.pressed:
				self._pressUp()
		self._loadSpring.set(1.0 if loading else 0.0)
		if self._loadSpring.settled:
			self._loadStep(0.0)
		self._loadClock.start()
		self._announceLoading()
		self._syncButtonColors()
		self.update()
		return self

	def loadingProgress(self) -> float:
		"""How far the loading spinner has slid in (0..1), a spring that settles after `setLoading`."""
		spring = getattr(self, '_loadSpring', None)
		return float(spring.value) if spring is not None else (1.0 if self._loading else 0.0)

	def advanceLoading(self, milliseconds: float):
		"""Deterministically advance the loading morph by `milliseconds` (test helper; the timer does this live)."""
		self._loadClock.stop()
		self._loadClock.advance(milliseconds)

	def _loadStep(self, dt: float) -> bool:
		self._loadSpring.advance(dt)
		self._syncButtonColors()
		self._applyMorphWidth()
		self.updateGeometry()
		self.update()
		if self._loadSpring.settled:
			if not self._loading:
				self._spinnerTimer.stop()
				self._morphBase = None
			return False
		return True

	def _startLoading(self):
		self._spinnerTimer.start()
		self.setProperty('loading', True)

	def _announceLoading(self):
		"""Loading is a state a screen reader hears: the accessible description says so and the event is posted."""
		base = self.property('_baseAccessibleDescription')
		if base is None:
			base = self.accessibleDescription()
			self.setProperty('_baseAccessibleDescription', base)
		self.setAccessibleDescription(f'{base} (loading)'.strip() if self._loading else base)
		try:
			from PySide6.QtGui import QAccessible, QAccessibleEvent
			if QAccessible.isActive():
				QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.Event.DescriptionChanged))
		except Exception:  # noqa: BLE001
			pass

	def _spinnerDiameter(self) -> float:
		return 2.0 * max(5.0, min(8.0, self.height() * 0.22))

	def _hasLabel(self) -> bool:
		return bool(self.text()) if hasattr(self, 'text') else False

	def _loadingExtra(self) -> float:
		"""Width the spinner and its gap add to a labelled button, in px, following the spring."""
		if not self._hasLabel():
			return 0.0
		height, _pad, _ = motion.sizeTokens(self._sizeSpec)
		side = max(10.0, min(16.0, (self.height() if self.height() > 0 else height) * 0.44))
		return max(0.0, self.loadingProgress()) * (side + 6.0)

	def _applyMorphWidth(self):
		"""A button laid out by hand (no layout) grows its own width when the spinner needs room, and gives it back."""
		parent = self.parentWidget()
		if parent is None or parent.layout() is not None or self.minimumWidth() == self.maximumWidth() or not self._hasLabel():
			return
		if self._morphBase is None:
			self._morphBase = self.width()
		extra = self._loadingExtra()
		need = self.fontMetrics().horizontalAdvance(self.text()) + extra + 2 * motion.sizeTokens(self._sizeSpec)[1]
		width = int(round(max(self._morphBase, min(self._morphBase + extra, need))))
		if width != self.width():
			self.resize(width, self.height())

	def _labelShift(self) -> tuple[float, float]:
		"""(horizontal shift, opacity) of the label while the spinner slides in; icon-only buttons fade the icon out instead."""
		progress = max(0.0, self.loadingProgress())
		if progress <= 0.0:
			return 0.0, 1.0
		if not self._hasLabel():
			return 0.0, max(0.0, 1.0 - progress * 1.4)
		return self._loadingExtra() / 2.0, 1.0

	def _spin(self):
		self._spinnerPhase = (self._spinnerPhase + 30) % 360
		self.update()

	def sizeHint(self) -> QSize:
		hint = super().sizeHint()
		text = self.text() if hasattr(self, 'text') else ''
		height, pad, _ = motion.sizeTokens(self._sizeSpec)
		shape = self._resolvedShape(height)
		if shape == 'circle':
			side = int(round(height)) if self._sizeSpec is not None else max(hint.width(), hint.height(), int(round(height)))
			return QSize(side, side)
		if text:
			width = self.fontMetrics().horizontalAdvance(text) + int(round(pad * 2))
			return QSize(max(hint.width(), width) + int(round(self._loadingExtra())), int(round(height)) if self._sizeSpec is not None else hint.height())
		icon = self.icon() if hasattr(self, 'icon') else None
		if icon is not None and not icon.isNull():
			side = int(round(height)) if self._sizeSpec is not None else max(hint.height(), int(round(height)))
			return QSize(max(hint.width(), side), side)
		return QSize(max(hint.width(), int(round(height))), int(round(height))) if self._sizeSpec is not None else hint

	def _resolvedShape(self, height: float | None = None):
		"""The effective border shape: None for the legacy default capsule, else rounded/capsule/rounded-4/circle."""
		if self._shape is None:
			return None
		has_label = bool(self.text()) if hasattr(self, 'text') else False
		icon = self.icon() if hasattr(self, 'icon') else None
		symbol_only = bool(self.property('buttonSymbolOnly')) or (not has_label and icon is not None and not icon.isNull())
		return motion.resolveButtonShape(self._shape, self._sizeSpec, height=height, symbol_only=symbol_only)

	def controlSize(self):
		return self._sizeSpec

	def setSize(self, size):
		self._sizeSpec = size
		_apply_control_size(self, size)
		self.updateGeometry()
		self.update()
		return self

	def _loadingPos(self) -> QPointF:
		"""Spinner centre: leading the label (label plus spinner centred as a group), or the icon-only centre."""
		progress = max(0.0, self.loadingProgress())
		if self._hasLabel():
			side = self._spinnerDiameter()
			label = float(self.fontMetrics().horizontalAdvance(self.text()))
			if hasattr(self, 'icon') and not self.icon().isNull():
				label += self.iconSize().width() + 4
			group = label + progress * (side + 6.0)
			return QPointF((self.width() - group) / 2.0 + side / 2.0, self.height() / 2.0)
		return QPointF(self.width() / 2.0, self.height() / 2.0)

	def paintEvent(self, event):
		super().paintEvent(event)
		progress = max(0.0, self.loadingProgress())
		if progress > 0.0:
			painter = QPainter(self)
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setOpacity(min(1.0, progress * 1.2))
			cx, cy = self._loadingPos().x(), self._loadingPos().y()
			r = max(5.0, min(8.0, self.height() * 0.22)) * (0.55 + 0.45 * min(1.0, progress))
			spinner_color = (QColor(255, 255, 255, 220) if (self._effectiveProminence() == 'primary'
				or self._variant == 'filled') else _role('secondaryLabel', _isDark(self)))
			pen = QPen(spinner_color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(pen)
			rect = QRectF(cx - r, cy - r, r * 2, r * 2)
			painter.drawArc(rect, int((self._spinnerPhase + 210) * 16), int(260 * 16))
			painter.end()


# --- standard widgets ---------------------------------------------------------------------------------------------

class GlassPushButton(_ButtonMixin, QPushButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, size=None, variant='glass',
				 destructive=False, tint=None, loading=False, shape=None, tintProminence='automatic',
				 buttonStyle=None, bezelStyle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)
		self._initButton(size=size, variant=variant, destructive=destructive, tint=tint, loading=loading, shape=shape,
						 tintProminence=tintProminence, buttonStyle=buttonStyle, bezelStyle=bezelStyle)


class GlassToolButton(_ButtonMixin, QToolButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, size=None, variant='glass',
				 destructive=False, tint=None, loading=False, shape=None, tintProminence='automatic',
				 buttonStyle=None, bezelStyle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)
		self._initButton(size=size, variant=variant, destructive=destructive, tint=tint, loading=loading, shape=shape,
						 tintProminence=tintProminence, buttonStyle=buttonStyle, bezelStyle=bezelStyle)


def _drawChevron(widget: QWidget, painter: QPainter, down: bool):
	"""Paint a small disclosure chevron centred in the widget in the current label colour."""
	if not widget.isEnabled():
		painter.setOpacity(painter.opacity() * 0.45)
	color = _role('secondaryLabel', _isDark(widget))
	s = max(4.0, min(widget.width(), widget.height()) * 0.22)
	cx, cy = widget.width() / 2.0, widget.height() / 2.0
	path = QPainterPath()
	if down:
		path.moveTo(cx - s, cy - s * 0.5)
		path.lineTo(cx, cy + s * 0.5)
		path.lineTo(cx + s, cy - s * 0.5)
	else:
		path.moveTo(cx - s * 0.5, cy - s)
		path.lineTo(cx + s * 0.5, cy)
		path.lineTo(cx - s * 0.5, cy + s)
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	painter.drawPath(path)


class _ChevronMixin:
	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		try:
			_drawChevron(self, painter, self.isChecked() or bool(self.property('chevronDown')))
		finally:
			painter.end()


class GlassHelpButton(GlassPushButton):
	"""A circular help button with a centred question mark (one per view; never in a toolbar)."""

	def __init__(self, parent=None, *, size='md', glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__('?', parent, glass=glass, radius=radius, squircle=squircle, size=size, shape='circle', **kwargs)
		side = max(MIN_HIT_TARGET, int(round(motion.sizeTokens(size)[0])))
		self.setFixedSize(side, side)
		self.setToolTip('Help')
		self.setAccessibleName('Help')


class GlassDisclosureButton(_ChevronMixin, GlassToolButton):
	"""A bare disclosure chevron with no button backing; check it to point the chevron down."""

	def __init__(self, parent=None, *, size='mini', glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(parent, glass=glass, radius=radius, squircle=squircle, size=size, buttonStyle='borderless', **kwargs)
		self.setCheckable(True)
		side = max(MIN_HIT_TARGET, int(round(motion.sizeTokens(size)[0])))
		self.setFixedSize(side, side)
		self.setAccessibleName('Disclosure')


class GlassPushDisclosureButton(_ChevronMixin, GlassPushButton):
	"""A rounded-square push disclosure button with a centred chevron; check it to point down."""

	def __init__(self, parent=None, *, size='sm', glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__('', parent, glass=glass, radius=radius, squircle=squircle, size=size, shape='rounded',
						 bezelStyle='pushDisclosure', **kwargs)
		self.setCheckable(True)
		side = max(MIN_HIT_TARGET, int(round(motion.sizeTokens(size)[0])))
		self.setFixedSize(side, side)
		self.setAccessibleName('Expand')


class GlassCircularButton(GlassPushButton):
	"""A circular action button for a single symbol or short value; stays square as its size changes."""

	def __init__(self, *args, size='md', **kwargs):
		kwargs.setdefault('shape', 'circle')
		kwargs['size'] = size
		super().__init__(*args, **kwargs)
		self._syncCircleSize()

	def _syncCircleSize(self):
		side = max(MIN_HIT_TARGET, int(round(motion.sizeTokens(self._sizeSpec)[0])))
		self.setFixedSize(side, side)

	def setSize(self, size):
		super().setSize(size)
		if hasattr(self, '_sizeSpec'):
			self._syncCircleSize()
		return self


class GlassSmallSquarePair(QWidget):
	"""A compact pair of outlined square buttons (plus/minus by default) for increment and decrement actions."""

	def __init__(self, parent=None, *, first='+', second='−', glass=DEFAULT_GLASS, spacing=2, **kwargs):
		super().__init__(parent)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(0, 0, 0, 0)
		layout.setSpacing(int(spacing))
		self.firstButton = GlassPushButton(str(first), self, glass=glass, size='mini', shape='rounded-4',
											bezelStyle='smallSquare', **kwargs)
		self.secondButton = GlassPushButton(str(second), self, glass=glass, size='mini', shape='rounded-4',
											bezelStyle='smallSquare', **kwargs)
		self.plusButton = self.firstButton
		self.minusButton = self.secondButton
		for button in (self.firstButton, self.secondButton):
			button.setFixedSize(MIN_HIT_TARGET, MIN_HIT_TARGET)
			layout.addWidget(button)
		self.firstButton.setAccessibleName('Increase' if str(first) == '+' else (str(first) or 'Button'))
		self.secondButton.setAccessibleName('Decrease' if str(second) in ('−', '-') else (str(second) or 'Button'))
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

	def sizeHint(self) -> QSize:
		return QSize(MIN_HIT_TARGET * 2 + 2, MIN_HIT_TARGET)


class GlassFlexiblePushButton(GlassPushButton):
	"""A push button sized for a multi-line label (text separated by newlines or wrapped at its width)."""

	def __init__(self, text='', parent=None, **kwargs):
		kwargs.setdefault('shape', 'rounded')
		super().__init__(str(text), parent, **kwargs)

	def _lines(self):
		lines = str(self.text()).split('\n')
		return lines or ['']

	def _multilineMetrics(self):
		height, pad, _ = motion.sizeTokens(self._sizeSpec)
		metrics = QFontMetrics(self.font())
		lines = self._lines()
		text_width = max((metrics.horizontalAdvance(line) for line in lines), default=0)
		vpad = max(10.0, pad * 0.7)
		need_height = int(round(metrics.lineSpacing() * len(lines) + vpad * 2))
		if self._sizeSpec is not None:
			need_height = max(need_height, int(round(height)))
		need_width = int(round(text_width + pad * 2))
		return need_width, need_height

	def sizeHint(self) -> QSize:
		super_hint = super().sizeHint()
		width, height = self._multilineMetrics()
		return QSize(max(super_hint.width(), width), max(super_hint.height(), height))

	def minimumSizeHint(self) -> QSize:
		return self.sizeHint()

	def setSize(self, size):
		super().setSize(size)
		width, height = self._multilineMetrics()
		self.setMinimumHeight(height)
		self.setMaximumHeight(16777215)
		self.updateGeometry()
		return self

	def _drawCustomLabel(self, option, painter) -> bool:
		if '\n' not in str(self.text()):
			return False
		painter.save()
		try:
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
			painter.setFont(option.font if hasattr(option, 'font') else self.font())
			color = self.palette().color(QPalette.ColorRole.ButtonText)
			if not self.isEnabled():
				color.setAlphaF(color.alphaF() * 0.55)
			if self._effectiveProminence() == 'primary' or self._effectiveButtonStyle().casefold() == 'filled':
				color = QColor(255, 255, 255) if self.isEnabled() else QColor(255, 255, 255, 140)
			painter.setPen(color)
			metrics = QFontMetrics(self.font())
			lines = self._lines()
			total = metrics.lineSpacing() * len(lines)
			top = (self.height() - total) / 2.0
			shift, opacity = self._labelShift()
			painter.setOpacity(painter.opacity() * opacity)
			for i, line in enumerate(lines):
				line_rect = QRectF(shift, top + i * metrics.lineSpacing(), self.width(), metrics.lineSpacing())
				painter.drawText(line_rect, int(Qt.AlignmentFlag.AlignCenter), line)
		finally:
			painter.restore()
		return True


class GlassButtonCluster(_GlassMixin, QFrame):
	"""A cluster of buttons sharing one glass capsule (toolbar item groups, floating action clusters)."""

	def __init__(self, parent=None, buttons=None, glass=DEFAULT_GLASS, radius=None, squircle=None, *,
				 spacing=2, padding=3, buttonStyle='plain'):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._buttons = []
		self._buttonStyle = buttonStyle
		self._layout = QHBoxLayout(self)
		self._layout.setContentsMargins(int(padding), int(padding), int(padding), int(padding))
		self._layout.setSpacing(int(spacing))
		self.configureGlass(glass, radius, squircle)
		for button in buttons or []:
			self.addButton(button)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

	def _prepareButton(self, button):
		button.setProperty('clusterItem', True)
		if isinstance(button, _ButtonMixin):
			button.setButtonStyle(self._buttonStyle)
		return button

	def addButton(self, button=None, *, text='', icon=None, tooltip='', checkable=False):
		"""Add an existing button/widget, or create a flat toolbar button on the cluster face."""
		if isinstance(button, QWidget):
			widget = button
			if isinstance(widget, _ButtonMixin):
				self._prepareButton(widget)
		else:
			widget = GlassToolButton(self)
			if isinstance(button, str) and button and not text:
				text = button
			if icon is not None:
				widget.setIcon(icon)
			if text:
				widget.setText(str(text))
			if icon is not None and text:
				widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
			elif icon is not None:
				widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
			else:
				widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
			if checkable:
				widget.setCheckable(True)
			if tooltip:
				widget.setToolTip(str(tooltip))
			self._prepareButton(widget)
		if widget.parentWidget() is not self:
			widget.setParent(self)
		self._layout.addWidget(widget)
		if widget not in self._buttons:
			self._buttons.append(widget)
		return widget

	def addWidget(self, widget):
		return self.addButton(widget)

	def buttons(self) -> list:
		return list(self._buttons)

	def sizeHint(self) -> QSize:
		return self._layout.sizeHint()


class GlassLineEdit(_PressGlassMixin, QLineEdit):
	def __init__(self, *args, glass=GLASS_FIELD, radius=None, squircle=None, size=None, clearable=False,
				 trailing=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._initPress()
		self._sizeSpec = size
		if size is not None:
			_apply_control_size(self, size)
		if clearable:
			self.setClearButtonEnabled(True)
		self._trailingWidget = None
		self.setTextMargins(8, 0, 0, 0)
		self._syncFieldColors()
		if trailing is not None:
			self.setTrailingWidget(trailing)
		self.configureGlass(glass, radius, squircle)

	def _syncFieldColors(self):
		dark = _isDark(self)
		palette = QPalette(self.palette())
		palette.setColor(QPalette.ColorRole.PlaceholderText, _role('tertiaryLabel', dark))
		palette.setColor(QPalette.ColorRole.Text, _role('label', dark))
		self.setPalette(palette)

	def controlSize(self):
		return self._sizeSpec

	def setSize(self, size):
		self._sizeSpec = size
		_apply_control_size(self, size)
		self.updateGeometry()
		self.update()
		return self

	def trailingWidget(self):
		return self._trailingWidget

	def setTrailingWidget(self, widget):
		"""Place a trailing action or widget (a QAction or QWidget) at the field's far end."""
		if self._trailingWidget is not None:
			try:
				self.removeAction(self._trailingWidget)
			except Exception:  # noqa: BLE001
				self._trailingWidget.setParent(None)
		self._trailingWidget = widget
		if widget is not None:
			if hasattr(widget, 'setParent'):
				widget.setParent(self)
			else:
				self.addAction(widget, QLineEdit.ActionPosition.TrailingPosition)
		left = 34 if isinstance(self, GlassSearchField) else 8
		self.setTextMargins(left, 0, 32 if widget is not None else 0, 0)
		self.update()
		return self

	def sizeHint(self) -> QSize:
		hint = super().sizeHint()
		height = int(round(motion.sizeTokens(self._sizeSpec)[0])) if self._sizeSpec is not None else 36
		return QSize(max(hint.width(), 180), max(hint.height(), height))


class GlassSearchField(GlassLineEdit):
	"""A glass line edit with a leading magnifier, placeholder and a clear button."""

	_capsuleField = True

	def __init__(self, *args, glass=GLASS_FIELD, radius=None, squircle=None, size=None, clearable=True, trailing=None,
				 **kwargs):
		super().__init__(*args, glass=glass, radius=radius, squircle=squircle, size=size, clearable=clearable,
						 trailing=trailing, **kwargs)
		if not self.placeholderText():
			self.setPlaceholderText('Search')
		self.setTextMargins(34, 0, 2 if trailing is None else 32, 0)

	def sizeHint(self) -> QSize:
		hint = super().sizeHint()
		height = int(round(motion.sizeTokens(self._sizeSpec)[0])) if self._sizeSpec is not None else 36
		return QSize(max(hint.width(), 240), max(hint.height(), height))

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		color = _role('secondaryLabel', _isDark(self))
		if not self.isEnabled():
			color = _withAlpha(color, 0.5)
		pen = QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
		painter.setPen(pen)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		cx, cy = 17.0, self.height() / 2.0
		s = 4.6
		painter.drawEllipse(QRectF(cx - s, cy - s - 0.8, 2 * s, 2 * s))
		painter.drawLine(QRectF(cx + s * 0.65, cy + s * 0.65 - 0.8, 2.6, 2.2).topLeft(),
						 QRectF(cx + s * 0.65, cy + s * 0.65 - 0.8, 2.6, 2.2).bottomRight())
		painter.end()

	def resizeEvent(self, event):
		super().resizeEvent(event)
		widget = getattr(self, '_trailingWidget', None)
		if widget is not None and isinstance(widget, QWidget):
			height = max(16, min(self.height() - 6, widget.sizeHint().height()))
			fixed = widget.minimumWidth() == widget.maximumWidth() and widget.maximumWidth() < 16777215
			width = widget.width() if fixed else max(18, widget.sizeHint().width())
			width = max(18, min(width, self.width() - 12))
			widget.setGeometry(self.width() - width - 6, (self.height() - height) // 2, width, height)


class GlassComboBox(_PressGlassMixin, QComboBox):
	"""A glass pop-up button. Its list is a `GlassMenu`: a check on the current row, which sits over the field (over
	the field's text when not editable, below the field when editable), arrow keys, typeahead and the menu's blink."""

	def __init__(self, *args, glass=GLASS_FIELD, radius=None, squircle=None, size=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._initPress()
		self._sizeSpec = size
		self._popupMenu = None
		self._popupClosedAt = 0.0
		if size is not None:
			_apply_control_size(self, size)
		self.configureGlass(glass, radius, squircle)

	def controlSize(self):
		return self._sizeSpec

	def setSize(self, size):
		self._sizeSpec = size
		_apply_control_size(self, size)
		self.updateGeometry()
		self.update()
		return self

	def popupMenu(self):
		"""The glass menu of the open popup (or of the last one shown)."""
		return self._popupMenu

	def _buildPopup(self) -> GlassMenu:
		menu = GlassMenu(self.window(), glass=DEFAULT_GLASS, radius=14)
		menu.setTrigger(self)
		model = self.model()
		root = self.rootModelIndex()
		current = self.currentIndex()
		for row in range(self.count()):
			if self.itemData(row, Qt.ItemDataRole.AccessibleDescriptionRole) == 'separator':
				menu.addSeparator()
				continue
			action = menu.addAction(self.itemIcon(row), self.itemText(row).replace('&', '&&'))
			action.setCheckable(True)
			action.setChecked(row == current)
			flags = model.flags(model.index(row, self.modelColumn(), root))
			action.setEnabled(bool(flags & Qt.ItemFlag.ItemIsEnabled))
			action.triggered.connect(lambda checked=False, i=row: self._popupChosen(i))
			if row == current:
				menu.setInitialAction(action)
		menu.aboutToHide.connect(self._popupHidden)
		return menu

	def _popupChosen(self, index: int):
		self.setCurrentIndex(index)
		self.activated.emit(index)
		self.textActivated.emit(self.itemText(index))

	def _popupHidden(self):
		self._popupClosedAt = time.monotonic()

	def showPopup(self):
		if not self.isEnabled() or self.count() == 0:
			return
		old = self._popupMenu
		if old is not None and old.isVisible():
			old.closeAnimated()
			return
		if time.monotonic() - self._popupClosedAt < 0.2 and self.underMouse():
			# the click that dismissed the popup landed on the field; do not open it again
			return
		if old is not None:
			old.deleteLater()
		menu = self._popupMenu = self._buildPopup()
		menu.ensurePolished()
		menu.sizeHint()  # lays the rows out so actionGeometry is valid
		origin = self.mapToGlobal(QPoint(0, 0))
		if self.isEditable():
			menu.setMinimumWidth(self.width())
			pos = QPoint(origin.x(), origin.y() + self.height() + 4)
		else:
			menu.setMinimumWidth(self.width() + 16)
			pos = QPoint(origin.x() - 8, origin.y())
			current = next((a for a in menu.actions() if a.isChecked()), None) or (menu.actions() or [None])[0]
			if current is not None:
				row = menu.actionGeometry(current)
				pos.setY(origin.y() + (self.height() - row.height()) // 2 - row.top())
		menu.popup(pos)

	def hidePopup(self):
		menu = self._popupMenu
		if menu is not None and menu.isVisible():
			menu.closeAnimated()
		else:
			super().hidePopup()


class GlassCheckBox(_PressGlassMixin, QCheckBox):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._initPress()
		self.configureGlass(glass, radius, squircle)


class GlassRadioButton(_PressGlassMixin, QRadioButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._initPress()
		self.configureGlass(glass, radius, squircle)


class GlassSlider(_GlassMixin, QSlider):
	"""A glass slider with a thumb that lifts into a magnified lens while held."""

	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._sliderPhysics = motion.SliderPhysics()
		self._sliderClock = _MotionClock(self, self._sliderStep)
		self.configureGlass(glass, radius, squircle)

	def _sliderStep(self, dt: float) -> bool:
		self._sliderPhysics.step(dt)
		self.update()
		return not self._sliderPhysics.lift.settled

	def sliderLift(self) -> float:
		return self._sliderPhysics.value

	def advanceSlider(self, milliseconds: float):
		self._sliderClock.stop()
		self._sliderClock.advance(milliseconds)

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
			self._sliderPhysics.down()
			self._sliderClock.start()
		super().mousePressEvent(event)

	def mouseReleaseEvent(self, event):
		self._sliderPhysics.up()
		self._sliderClock.start()
		super().mouseReleaseEvent(event)

	def mouseCancelEvent(self, event):
		self._sliderPhysics.up()
		self._sliderClock.start()
		super().mouseCancelEvent(event)

	def keyPressEvent(self, event):
		super().keyPressEvent(event)
		if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp,
						   Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End):
			self._sliderPhysics.down()
			self._sliderClock.start()

	def keyReleaseEvent(self, event):
		super().keyReleaseEvent(event)
		if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp,
						   Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End):
			self._sliderPhysics.up()
			self._sliderClock.start()

	def focusOutEvent(self, event):
		self._sliderPhysics.up()
		self._sliderClock.start()
		super().focusOutEvent(event)


class GlassProgressBar(_GlassMixin, QProgressBar):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._progressPhase = 0.0
		self._progressTimer = QTimer(self)
		self._progressTimer.setInterval(16)
		self._progressTimer.timeout.connect(self._progressStep)
		self.configureGlass(glass, radius, squircle)

	def isIndeterminate(self) -> bool:
		return bool(self.property('indeterminate')) or (self.minimum() == 0 and self.maximum() == 0)

	def indeterminate(self) -> bool:
		return self.isIndeterminate()

	def setIndeterminate(self, indeterminate: bool = True):
		"""Switch between a determinate fill and a travelling indeterminate bar."""
		self.setProperty('indeterminate', bool(indeterminate))
		if indeterminate:
			self._progressTimer.start()
		else:
			self._progressTimer.stop()
			self._progressPhase = 0.0
		self.update()
		return self

	def setValue(self, value):
		if self.isIndeterminate() and not self.property('indeterminate'):
			super().setValue(value)
			return
		super().setValue(value)

	def _progressStep(self):
		self._progressPhase = (self._progressPhase + 0.018) % 1.0
		self.update()

	def progressPhase(self) -> float:
		return self._progressPhase

	def advanceProgress(self, milliseconds: float):
		if milliseconds is None:
			return
		self._progressPhase = (self._progressPhase + max(0.0, float(milliseconds)) / 1200.0) % 1.0
		self.update()

	def setRange(self, minimum: int, maximum: int):
		before = self.isIndeterminate()
		super().setRange(minimum, maximum)
		if self.isIndeterminate() and not before:
			self._progressTimer.start()
		elif not self.isIndeterminate() and before:
			self._progressTimer.stop()
			self._progressPhase = 0.0
		self.update()

	def showEvent(self, event):
		super().showEvent(event)
		if self.isIndeterminate():
			self._progressTimer.start()

	def hideEvent(self, event):
		self._progressTimer.stop()
		super().hideEvent(event)


class GlassTabWidget(_GlassMixin, QTabWidget):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)
		self._syncTabBar()

	def _syncTabBar(self):
		bar = self.tabBar()
		bar.setProperty('glass', self.property('glass'))
		if self.property('glassRadius') not in (None, ''):
			bar.setProperty('glassRadius', self.property('glassRadius'))
		if self.property('glassSquircle') not in (None, ''):
			bar.setProperty('glassSquircle', self.property('glassSquircle'))
		_ensureStyle(bar)
		bar.update()

	def setGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None):
		super().setGlass(glass, radius, squircle)
		self._syncTabBar()
		return self


class GlassMenu(_GlassMixin, QMenu):
	"""A glass menu: its card grows out of the trigger's capsule, rows fade in, a chosen row blinks, then the card fades out.

	A click, Return/Enter or Space on an enabled action blinks that row (off then on, `BLINK_OFF_MS` / `BLINK_ON_MS`),
	then the action fires exactly once through the normal `QMenu` path (so `triggered`, `exec()` and submenu chains work)
	and the close spring runs before the popup hides. Escape closes with the same spring; a click outside closes at once.
	"""

	BLINK_OFF_MS = 60.0
	BLINK_ON_MS = 60.0
	TYPEAHEAD_S = 1.0

	def __init__(self, *args, glass=DEFAULT_GLASS, radius=14, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self._menuMotion = motion.MenuMorph()
		self._menuClock = _MotionClock(self, self._menuStep)
		self._menuBase = None
		self._menuTrigger = None
		self._menuAnimating = False
		self._closing = False
		self._morph = None
		self._morphSetup = None
		self._cardRadius = float(radius)
		self._cardSquircle = None
		self._holdClose = False
		self._forceHide = False
		self._flash = None
		self._blinkOff = False
		self._chosenAction = None
		self._replay = None
		self._typeahead = ''
		self._typeaheadAt = 0.0
		self._initialAction = None
		self.configureGlass(glass, radius, squircle)

	def setInitialAction(self, action):
		"""The row that is highlighted when the menu opens (default: the first enabled row)."""
		self._initialAction = action
		return self

	def setTrigger(self, widget: QWidget | None):
		"""Name the control a menu opens from; the morph starts at its box."""
		self._menuTrigger = widget
		return self

	def triggerWidget(self):
		return self._menuTrigger

	def menuMotion(self):
		return self._menuMotion

	def morphProgress(self) -> float:
		return self._menuMotion.progress

	def morphRect(self) -> QRectF | None:
		"""The card's current rectangle in menu coordinates while it grows or shrinks (None when settled)."""
		return QRectF(self._morph['rect']) if self._morph is not None else None

	def isChoosing(self) -> bool:
		"""True from the click or key that chose an action until the menu has hidden."""
		return self._chosenAction is not None or self._holdClose

	# --- morph -----------------------------------------------------------------------------------------------------

	def _pressRect(self, rect):
		return QRectF(self._morph['rect']) if self._morph is not None else rect

	def _setupMorph(self):
		"""Where the capsule starts (the trigger's box in menu coordinates) and which side the card grows towards."""
		card = QRectF(self.rect())
		trigger = self._menuTrigger
		start = None
		if trigger is not None and trigger.isVisibleTo(trigger.window()):
			top_left = self.mapFromGlobal(trigger.mapToGlobal(QPoint(0, 0)))
			start = QRectF(top_left.x(), top_left.y(), trigger.width(), trigger.height())
		if start is None:
			start = QRectF(card.right() - 44.0, 0.0, 44.0, 28.0)
		up = start.center().y() > card.center().y()
		align = self.property('glassMenuAlign')
		if align in ('start', 'end'):
			trailing = align != 'start'
		else:
			trailing = abs(start.right() - card.right()) <= abs(start.left() - card.left())
		self._morphSetup = {'start': start, 'up': up, 'trailing': trailing, 'valid': trigger is not None}

	def _morphFrame(self) -> dict:
		setup = self._morphSetup
		card = QRectF(self.rect())
		start = setup['start']
		fw, fh = min(start.width(), card.width()), min(start.height(), card.height())
		up, trailing = setup['up'], setup['trailing']
		layout = self._menuMotion.layout(fw, fh, card.width(), card.height(), self._cardRadius, trailing=trailing, up=up)
		t = max(0.0, min(1.0, self._menuMotion.progress))
		grown = max(0.0, min(1.0, (t - 0.27) / 0.73)) ** 1.45
		left0 = card.width() - fw if trailing else 0.0
		top0 = card.height() - fh if up else 0.0
		# Carry the capsule from the trigger's own place to where the card stands as it grows.
		k = 1.0 - grown
		x = layout['left'] + (start.left() - left0) * k
		y = layout['top'] + (start.top() - top0) * k
		w = min(card.width(), max(2.0, layout['width']))
		# The reference morph bulges taller than wide early on; that must start from the trigger's own height.
		dip = math.sin((math.pi * t) / 0.4) ** 2 if t < 0.4 else 0.0
		plain = fh * (1.0 - 0.2 * dip) + (card.height() - fh) * grown
		ramp = max(0.0, min(1.0, t / 0.12))
		h = min(card.height(), max(2.0, plain + (layout['height'] - plain) * ramp))
		x = max(0.0, min(card.width() - w, x))
		y = max(0.0, min(card.height() - h, y))
		rect = QRectF(x, y, w, h)
		corner = min(layout['corner'], w / 2.0, h / 2.0)
		path = QPainterPath()
		path.addRoundedRect(rect, corner, corner)
		return {'rect': rect, 'corner': corner, 'clip': path, 'content': layout['content_opacity'], 'opacity': layout['opacity'],
				'up': up, 'settled': layout['settled']}

	def itemMorph(self, action):
		"""Per row while the card grows: the shared clip, a staggered fade and a small settle (None when settled)."""
		morph = self._morph
		if morph is None:
			return None
		actions = [a for a in self.actions() if a.isVisible()]
		try:
			index = actions.index(action)
		except ValueError:
			index = 0
		spread = 0.6
		count = max(1, len(actions))
		fade = max(0.0, min(1.0, morph['content'] * (1.0 + spread) - spread * index / count))
		return {'clip': morph['clip'], 'opacity': fade, 'dy': (1.0 - fade) * (6.0 if morph['up'] else -6.0)}

	def itemBlinkedOff(self, action) -> bool:
		return bool(self._blinkOff and action is self._chosenAction)

	def _morphShape(self, frame):
		"""Corner radius of this frame; a very round card is a true round rect so the face and its rim agree."""
		if self._cardSquircle is None:
			self._cardSquircle = self.property('glassSquircle')
		self.setProperty('glassRadius', frame['corner'])
		self.setProperty('glassSquircle', False if frame['corner'] > self._cardRadius * 1.15 else self._cardSquircle)

	def _endMorph(self):
		self._morph = None
		self.setProperty('glassRadius', self._cardRadius)
		if self._cardSquircle is not None:
			self.setProperty('glassSquircle', self._cardSquircle)
			self._cardSquircle = None
		self.setWindowOpacity(1.0)
		self.update()

	def _menuStep(self, dt: float):
		if self._flash is not None:
			return self._flashStep(dt)
		progress = self._menuMotion.step(dt)
		if self._menuAnimating and self._menuBase is not None:
			if self._morphSetup is None:
				self._setupMorph()
			if self._menuMotion.leaving and progress <= 0.0:
				self._menuAnimating = False
				self._menuClock.stop()
				self._endMorph()
				self._finishHide()
				return False
			frame = self._morphFrame()
			if frame['settled'] and not self._menuMotion.leaving:
				self._menuAnimating = False
				self._menuClock.stop()
				self._endMorph()
				return False
			self._morph = frame
			self._morphShape(frame)
			self.setWindowOpacity(max(0.05, min(1.0, frame['opacity'])))
			self.update()
		return not self._menuMotion.settled

	def _finishHide(self):
		self._forceHide = True
		try:
			super().setVisible(False)
		finally:
			self._forceHide = False

	def setVisible(self, visible):
		# A chosen action makes Qt hide the popup straight away; keep it up and run the close spring first.
		if not visible and self._holdClose and not self._forceHide and self.isVisible() and not motion.prefers_reduced_motion():
			if not self._closing:
				self.closeAnimated()
			return
		super().setVisible(visible)

	def closeEvent(self, event):
		# QMenu closes itself with `close()` after an action fires; keep it up for the close spring.
		if self._holdClose and not self._forceHide and self.isVisible() and not motion.prefers_reduced_motion():
			event.ignore()
			if not self._closing:
				self.closeAnimated()
			return
		super().closeEvent(event)

	def showEvent(self, event):
		super().showEvent(event)
		if self._menuBase is None:
			self._menuBase = self.geometry()
		self._closing = False
		self._holdClose = False
		self._chosenAction = None
		self._flash = None
		self._blinkOff = False
		self._cardRadius = float(self.property('glassRadius') or self._cardRadius)
		self._setupMorph()
		if self._menuTrigger is None or motion.prefers_reduced_motion():
			# Without a trigger there is no origin box to morph from; open at the card geometry.
			self._menuAnimating = False
			self._menuClock.stop()
			self._menuMotion.open(instant=True)
			self._endMorph()
		else:
			self._menuAnimating = True
			self._menuMotion.open()
			self._morph = self._morphFrame()
			self._morphShape(self._morph)
			self.setWindowOpacity(max(0.05, self._morph['opacity']))
			self._menuClock.start()
		try:
			first = self._initialAction
			if first is None or first not in self.actions() or not first.isEnabled():
				first = next((a for a in self.actions() if a.isEnabled() and not a.isSeparator()), None)
			if first is not None:
				self.setActiveAction(first)
		except Exception:  # noqa: BLE001
			pass

	def hideEvent(self, event):
		self._menuAnimating = False
		self._menuClock.stop()
		self._menuBase = None
		self._holdClose = False
		self._chosenAction = None
		self._replay = None
		self._flash = None
		self._blinkOff = False
		self._closing = False
		self._morphSetup = None
		self._endMorph()
		super().hideEvent(event)

	def popup(self, *args, **kwargs):
		self._menuBase = None
		self._menuMotion = motion.MenuMorph()
		return super().popup(*args, **kwargs)

	def advanceMenu(self, milliseconds: float):
		"""Deterministically step the menu morph (for tests); the timer does this live."""
		self._menuClock.stop()
		self._menuClock.advance(milliseconds)

	def closeAnimated(self):
		"""Close with the shorter release spring (121, 15.4)."""
		if not self.isVisible():
			self.close()
			return
		if self._closing:
			return
		if self._menuBase is None:
			self._menuBase = self.geometry()
		if self._morphSetup is None:
			self._setupMorph()
		self._closing = True
		self._menuAnimating = True
		self._menuMotion.close()
		self._menuClock.start()

	# --- choosing an action ----------------------------------------------------------------------------------------

	@staticmethod
	def _choosable(action) -> bool:
		return (action is not None and action.isEnabled() and action.isVisible() and not action.isSeparator()
				and action.menu() is None and not isinstance(action, QWidgetAction))

	def _menuChain(self):
		menu = self
		while isinstance(menu, GlassMenu):
			yield menu
			menu = menu.parentWidget()

	def _beginChoose(self, action, replay):
		"""Start the blink of `action`; `replay` is the native event that fires it when the blink is over."""
		self._chosenAction = action
		self._replay = replay
		self.setActiveAction(action)
		for menu in self._menuChain():
			menu._holdClose = True
		self._flash = 0.0
		self._blinkOff = True
		self.update()
		self._menuClock.start()

	def _flashStep(self, dt: float):
		self._flash += dt * 1000.0
		if self._flash < self.BLINK_OFF_MS:
			off = True
		elif self._flash < self.BLINK_OFF_MS + self.BLINK_ON_MS:
			off = False
		else:
			self._flash = None
			self._blinkOff = False
			self.update()
			self._commitChoice()
			return not self._menuMotion.settled or self._closing
		if off != self._blinkOff:
			self._blinkOff = off
			self.update()
		return True

	def _commitChoice(self):
		"""Fire the chosen action once through the native path; its hide request starts the close spring."""
		action, replay = self._chosenAction, self._replay
		self._replay = None
		if action is None or replay is None:
			return
		self.setActiveAction(action)
		try:
			replay()
		finally:
			if not self._closing and self.isVisible():
				# The native path did not fire it (disabled meanwhile, say): carry on as an open menu.
				self._chosenAction = None
				for menu in self._menuChain():
					menu._holdClose = False
			elif self._closing:
				self._menuClock.start()

	def mousePressEvent(self, event):
		if self._closing or self._flash is not None:
			event.accept()
			return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		if self._closing or self._flash is not None:
			event.accept()
			return
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		if self._closing or self._flash is not None:
			event.accept()
			return
		if event.button() == Qt.MouseButton.LeftButton and not motion.prefers_reduced_motion():
			action = self.actionAt(event.position().toPoint())
			if self._choosable(action):
				copy = QMouseEvent(event)
				self._beginChoose(action, lambda: QMenu.mouseReleaseEvent(self, copy))
				event.accept()
				return
		super().mouseReleaseEvent(event)

	def _typeaheadStep(self, event) -> bool:
		text = event.text()
		if not text or not text.isprintable() or text.isspace():
			return False
		if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
			return False
		now = time.monotonic()
		if now - self._typeaheadAt > self.TYPEAHEAD_S:
			self._typeahead = ''
		self._typeaheadAt = now
		self._typeahead += text.casefold()
		rows = [a for a in self.actions() if a.isEnabled() and a.isVisible() and not a.isSeparator()]
		if len(self._typeahead) == 1:
			for action in rows:
				name = action.text()
				at = name.find('&')
				if at >= 0 and at + 1 < len(name) and name[at + 1].casefold() == self._typeahead and self._choosable(action):
					self._typeahead = ''
					self._chooseByKey(action)
					return True

		def clean(action):
			return action.text().replace('&', '').partition('\t')[0].strip().casefold()

		active = self.activeAction()
		ordered = rows
		if active in rows and len(set(self._typeahead)) == 1:
			# the same letter again steps to the next row that starts with it
			index = rows.index(active)
			ordered = rows[index + 1:] + rows[:index + 1]
			needle = self._typeahead[0]
		else:
			needle = self._typeahead
		match = next((a for a in ordered if clean(a).startswith(needle)), None)
		if match is None:
			return False
		self.setActiveAction(match)
		return True

	def _chooseByKey(self, action):
		def fire():
			QMenu.keyPressEvent(self, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
		self._beginChoose(action, fire)

	def keyPressEvent(self, event):
		if self._closing or self._flash is not None:
			event.accept()
			return
		key = event.key()
		if key == Qt.Key.Key_Escape:
			event.accept()
			self.closeAnimated()
			return
		if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and not event.isAutoRepeat() and not motion.prefers_reduced_motion():
			action = self.activeAction()
			if self._choosable(action):
				event.accept()
				self._chooseByKey(action)
				return
		if key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self._typeaheadStep(event):
			event.accept()
			return
		super().keyPressEvent(event)


class _ToolbarTitle(QWidget):
	"""Bold title line with an optional smaller subtitle, painted over the toolbar's glass."""

	def __init__(self, title='', subtitle='', parent=None):
		super().__init__(parent)
		self._title = str(title)
		self._subtitle = str(subtitle) if subtitle else ''
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

	def title(self) -> str:
		return self._title

	def subtitle(self) -> str:
		return self._subtitle

	def setTitle(self, title, subtitle=None):
		self._title = str(title)
		if subtitle is not None:
			self._subtitle = str(subtitle) if subtitle else ''
		self.updateGeometry()
		self.update()

	def sizeHint(self) -> QSize:
		metrics = self.fontMetrics()
		width = max(metrics.horizontalAdvance(self._title), metrics.horizontalAdvance(self._subtitle)) + 16
		height = metrics.height() + (metrics.height() - 4 if self._subtitle else 0) + 8
		return QSize(max(60, width), max(24, height))

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
		color = self.palette().color(QPalette.ColorRole.Text)
		if not color.isValid():
			color = QColor('#ffffff')
		rect = QRectF(self.rect()).adjusted(8.0, 2.0, -8.0, -2.0)
		font = QFont(self.font())
		font.setPixelSize(14)
		font.setWeight(QFont.Weight.DemiBold)
		painter.setFont(font)
		painter.setPen(color)
		if self._subtitle:
			title_rect = QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.56)
			sub_rect = QRectF(rect.left(), title_rect.bottom() - 1.0, rect.width(), rect.height() * 0.44)
			painter.drawText(title_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._title)
			sub_font = QFont(self.font())
			sub_font.setPixelSize(11)
			sub_font.setWeight(QFont.Weight.Medium)
			painter.setFont(sub_font)
			sub = QColor(color)
			sub.setAlpha(170)
			painter.setPen(sub)
			painter.drawText(sub_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._subtitle)
		else:
			painter.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._title)
		painter.end()


class GlassToolBar(_GlassMixin, QToolBar):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=16, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self._titleWidget = None
		self.configureGlass(glass, radius, squircle)

	def _styleToolButton(self, child):
		if isinstance(child, QToolButton):
			if child.property('clusterItem'):
				return
			if child.property('glass') in (None, False, '', 'off', 'none', 'false'):
				child.setProperty('glass', _glassValue(self.property('glass')))
				raw_radius = self.property('glassRadius')
				if raw_radius not in (None, ''):
					try:
						child.setProperty('glassRadius', max(8.0, min(14.0, float(raw_radius) * 0.6)))
					except (TypeError, ValueError):
						pass
				_ensureStyle(child)
				child.update()
			if not child.property('toolbarItem'):
				child.setProperty('toolbarItem', True)
				child.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
				child.installEventFilter(self)

	def childEvent(self, event):
		super().childEvent(event)
		if event.type() == QEvent.Type.ChildAdded:
			self._styleToolButton(event.child())

	def addAction(self, *args, **kwargs):
		result = super().addAction(*args, **kwargs)
		for child in self.findChildren(QToolButton):
			self._styleToolButton(child)
		return result

	def _toolButtons(self) -> list[QToolButton]:
		return [button for button in self.findChildren(QToolButton) if button.isEnabled() and not button.isHidden()
				and button.property('toolbarItem')]

	def addTitle(self, title, subtitle='') -> _ToolbarTitle:
		"""Add a bold window title with an optional subtitle at the toolbar's front."""
		widget = _ToolbarTitle(title, subtitle, self)
		self.addWidget(widget)
		self._titleWidget = widget
		return widget

	def setTitle(self, title, subtitle=None):
		if self._titleWidget is None:
			return self.addTitle(title, subtitle or '')
		self._titleWidget.setTitle(title, subtitle)
		return self._titleWidget

	def titleWidget(self):
		return self._titleWidget

	def addSpacer(self) -> QWidget:
		"""Add an expanding spacer that pushes later buttons to the far end."""
		spacer = QWidget(self)
		spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
		spacer.setMinimumWidth(8)
		spacer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.addWidget(spacer)
		return spacer

	def addButtonGroup(self, buttons=None, **kwargs) -> GlassButtonCluster:
		"""Add a group of toolbar buttons sharing one glass capsule; returns the `GlassButtonCluster`."""
		glass = _glassValue(self.property('glass'))
		if glass in (None, False, '', 'off', 'none', 'false'):
			glass = DEFAULT_GLASS
		cluster = GlassButtonCluster(self, buttons=buttons, glass=glass, **kwargs)
		self.addWidget(cluster)
		return cluster

	def addLabel(self, text: str = '', role_name: str = 'secondaryLabel') -> QLabel:
		"""Add a plain, unglassed text label (toolbar status/title copy sits on the bar, not on glass)."""
		label = QLabel(str(text), self)
		font = QFont(label.font())
		font.setPixelSize(12)
		font.setWeight(QFont.Weight.Medium)
		label.setFont(font)
		label.setProperty('glass', None)
		color = _role(role_name, _isDark(self))
		palette = label.palette()
		for part in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
			palette.setColor(part, color)
		label.setPalette(palette)
		self.addWidget(label)
		return label

	def _stepFocus(self, current: QToolButton, key) -> bool:
		buttons = self._toolButtons()
		if not buttons:
			return False
		try:
			index = buttons.index(current)
		except ValueError:
			index = -1
		if key == Qt.Key.Key_Home:
			target = buttons[0]
		elif key == Qt.Key.Key_End:
			target = buttons[-1]
		elif key == Qt.Key.Key_Right:
			target = buttons[(index + 1) % len(buttons)] if index >= 0 else buttons[0]
		elif key == Qt.Key.Key_Left:
			target = buttons[(index - 1) % len(buttons)] if index >= 0 else buttons[-1]
		else:
			return False
		target.setFocus(Qt.FocusReason.TabFocusReason)
		return True

	def eventFilter(self, watched, event):
		if isinstance(watched, QToolButton) and event.type() == QEvent.Type.KeyPress:
			if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
				if self._stepFocus(watched, event.key()):
					event.accept()
					return True
		return super().eventFilter(watched, event)

	def keyPressEvent(self, event):
		if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
			buttons = self._toolButtons()
			if buttons:
				focus = QApplication.focusWidget()
				current = focus if isinstance(focus, QToolButton) and focus in buttons else buttons[0]
				if self._stepFocus(current, event.key()):
					event.accept()
					return
		super().keyPressEvent(event)


class GlassGroupBox(_GlassMixin, QGroupBox):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=16, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassListWidget(_GlassMixin, QListWidget):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=10, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


# --- custom widgets ----------------------------------------------------------------------------------------------

class GlassPopover(_GlassMixin, QFrame):
	"""An in-window glass panel usable as a popover or small modal card.

	Shown with `showAnimated()` it is presented: focus moves to its default button (else its first control) and Tab
	cycles inside it, Escape and a click outside close it (unless `setDismissible(False)`), and focus returns to where
	it was. A plain `show()` leaves it a static card with none of that.
	"""

	dismissed = Signal()

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=20, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._popoverMotion = motion.DialogMotion()
		self._popoverClock = _MotionClock(self, self._popoverStep)
		self._popoverBase = None
		self._popoverAnimating = False
		self._scaleEffect = None
		self._dismissible = True
		self._presented = False
		self._outsideFilter = False
		self._returnFocus = None
		self.configureGlass(glass, radius, squircle)

	def isDismissible(self) -> bool:
		return self._dismissible

	def setDismissible(self, dismissible: bool):
		self._dismissible = bool(dismissible)
		return self

	def isPresented(self) -> bool:
		return self._presented

	def popoverProgress(self) -> float:
		return self._popoverMotion.value

	def _popoverStep(self, dt: float) -> bool:
		value = self._popoverMotion.step(dt)
		if not self._popoverAnimating:
			return False
		if self._popoverMotion.leaving and self._popoverMotion.spring.value < 0.02:
			self._popoverAnimating = False
			self._popoverClock.stop()
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			self.hide()
			return False
		_set_overlay_effect(self, '_scaleEffect', self._popoverMotion.scale, self._popoverMotion.opacity)
		if self._popoverMotion.spring.settled:
			self._popoverAnimating = False
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			self._popoverClock.stop()
			return False
		return True

	def _present(self):
		self._presented = True
		self._returnFocus = QApplication.focusWidget()
		self.raise_()
		_initialFocus(self)
		app = QApplication.instance()
		if app is not None and not self._outsideFilter:
			app.installEventFilter(self)
			self._outsideFilter = True

	def _unpresent(self):
		was = self._presented
		self._presented = False
		if self._outsideFilter:
			app = QApplication.instance()
			if app is not None:
				app.removeEventFilter(self)
			self._outsideFilter = False
		target, self._returnFocus = self._returnFocus, None
		if was and target is not None and not self.isAncestorOf(target):
			try:
				if target.isVisible():
					target.setFocus(Qt.FocusReason.OtherFocusReason)
			except RuntimeError:
				pass

	def showAnimated(self):
		"""Show with the dialog swell (scale 0.92 to 1 and fade); plain `show()` stays immediate."""
		self._popoverBase = self.geometry()
		self._popoverMotion = motion.DialogMotion()
		self.show()
		self._present()
		if motion.prefers_reduced_motion():
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			return self
		self._popoverMotion.open()
		self._popoverAnimating = True
		_set_overlay_effect(self, '_scaleEffect', self._popoverMotion.scale, self._popoverMotion.opacity)
		self._popoverClock.start()
		return self

	def hideAnimated(self):
		self._unpresent()
		if not self.isVisible() or motion.prefers_reduced_motion():
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			self.hide()
			return self
		if self._popoverBase is None:
			self._popoverBase = self.geometry()
		self._popoverAnimating = True
		self._popoverMotion.close()
		self._popoverClock.start()
		return self

	def dismiss(self):
		"""Close for the user (Escape, a click outside): refused when not dismissible."""
		if not self._dismissible or not self.isVisible():
			return False
		self.hideAnimated()
		self.dismissed.emit()
		return True

	def advancePopover(self, milliseconds: float):
		self._popoverClock.stop()
		self._popoverClock.advance(milliseconds)

	def focusNextPrevChild(self, next):
		if self._presented and _trapFocus(self, bool(next)):
			return True
		return super().focusNextPrevChild(next)

	def keyPressEvent(self, event):
		if self._presented and event.key() == Qt.Key.Key_Escape:
			event.accept()
			self.dismiss()
			return
		super().keyPressEvent(event)

	def eventFilter(self, watched, event):
		if self._outsideFilter and self._presented and event.type() == QEvent.Type.MouseButtonPress and self.isVisible():
			if isinstance(watched, QWidget):
				node = watched
				while node is not None and node is not self:
					node = node.parentWidget()
				if node is None:
					self.dismiss()
		return super().eventFilter(watched, event)

	def hideEvent(self, event):
		self._popoverClock.stop()
		self._popoverAnimating = False
		self._unpresent()
		_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
		super().hideEvent(event)


class _GlassScrim(QWidget):
	"""A dimmer behind a modal sheet or dialog; clicking it asks the overlay to close."""

	dismissRequested = Signal()

	def __init__(self, parent=None, opacity=0.0):
		super().__init__(parent)
		self._opacity = max(0.0, min(1.0, float(opacity)))
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
		self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

	def opacity(self) -> float:
		return self._opacity

	def setOpacity(self, opacity: float):
		value = max(0.0, min(1.0, float(opacity)))
		if abs(value - self._opacity) > 1e-4:
			self._opacity = value
			self.update()

	def paintEvent(self, event):
		if self._opacity <= 0.001:
			return
		painter = QPainter(self)
		painter.fillRect(self.rect(), QColor(0, 0, 0, int(round(255 * 0.2 * self._opacity))))
		painter.end()

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self.dismissRequested.emit()
			event.accept()
			return
		super().mousePressEvent(event)


class GlassDialog(_GlassMixin, QDialog):
	"""A glass dialog. Frameless and translucent by default so its rounded corners show the window behind it."""

	def __init__(self, parent=None, title='', glass=DEFAULT_GLASS, radius=24, squircle=None, frameless=True,
				 dismissible=True, animated=True):
		super().__init__(parent)
		if frameless:
			self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setProperty('_glassSelfPaint', True)
		if title:
			self.setWindowTitle(title)
		self._dismissible = bool(dismissible)
		self._animated = bool(animated) and not motion.prefers_reduced_motion()
		self._dialogMotion = motion.DialogMotion()
		self._dialogClock = _MotionClock(self, self._dialogStep)
		self._dialogBase = None
		self._dialogAnimating = False
		self._closing = False
		self._scrimWidget = None
		self._outsideFilter = False
		self._scaleEffect = None
		self.configureGlass(glass, radius, squircle)

	def isDismissible(self) -> bool:
		return self._dismissible

	def setDismissible(self, dismissible: bool):
		self._dismissible = bool(dismissible)
		return self

	def dismissible(self) -> bool:
		return self._dismissible

	def dialogProgress(self) -> float:
		return self._dialogMotion.value

	def dialogScale(self) -> float:
		return self._dialogMotion.scale

	def scrimOpacity(self) -> float:
		return self._dialogMotion.scrim_opacity

	def scrimWidget(self):
		return self._scrimWidget

	def advanceDialog(self, milliseconds: float):
		self._dialogClock.stop()
		self._dialogClock.advance(milliseconds)

	def _set_scrim(self, opacity: float):
		widget = self._scrimWidget
		if widget is not None:
			widget.setOpacity(opacity)
			widget.show()
			widget.raise_()

	def _dialogStep(self, dt: float) -> bool:
		value = self._dialogMotion.step(dt)
		if not self._dialogAnimating:
			return False
		if self._closing and self._dialogMotion.gone:
			self._finish_close()
			return False
		base = self._dialogBase
		if base is not None:
			_set_overlay_effect(self, '_scaleEffect', self._dialogMotion.scale, 1.0)
			self.setWindowOpacity(max(0.0, min(1.0, self._dialogMotion.opacity)))
			self._set_scrim(self._dialogMotion.scrim_opacity)
		if self._dialogMotion.spring.settled:
			self._dialogAnimating = False
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			self.setWindowOpacity(1.0)
			self._dialogClock.stop()
			return False
		return True

	def dialogPaintRect(self) -> QRectF:
		"""The card face rect: scaled about the centre from 0.92 to 1 as the dialog opens or closes."""
		base = QRectF(self.rect())
		scale = self._dialogMotion.scale if self._dialogAnimating or self._dialogMotion.value not in (0.0, 1.0) else 1.0
		scale = max(0.5, min(1.1, scale))
		w, h = base.width() * scale, base.height() * scale
		return QRectF(base.center().x() - w / 2.0, base.center().y() - h / 2.0, w, h)

	def _finish_close(self):
		self._closing = False
		self._dialogAnimating = False
		self._dialogClock.stop()
		self._cleanup_overlay()
		_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
		self.setWindowOpacity(1.0)
		super().reject()

	def _cleanup_overlay(self):
		if self._scrimWidget is not None:
			self._scrimWidget.hide()
			self._scrimWidget.deleteLater()
			self._scrimWidget = None
		if self._outsideFilter:
			app = QApplication.instance()
			if app is not None:
				app.removeEventFilter(self)
			self._outsideFilter = False

	def showEvent(self, event):
		super().showEvent(event)
		self._closing = False
		self._dialogBase = self.geometry()
		if self._dialogMotion.spring.value > 0.0:
			self._dialogMotion.open(instant=True)
			self._animated = False
		if self._animated:
			self._dialogMotion.open()
			self._dialogAnimating = True
			_set_overlay_effect(self, '_scaleEffect', self._dialogMotion.scale, 1.0)
			self._dialogClock.start()
		else:
			self._dialogMotion.open(instant=True)
			self._dialogAnimating = False
			_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
			self.setWindowOpacity(1.0)
		parent = self.parentWidget()
		if parent is not None and self._scrimWidget is None:
			scrim = _GlassScrim(parent, 0.0)
			scrim.setGeometry(parent.rect())
			scrim.dismissRequested.connect(self._outside_dismiss)
			scrim.show()
			scrim.raise_()
			self._scrimWidget = scrim
			self._set_scrim(self._dialogMotion.scrim_opacity)
		app = QApplication.instance()
		if app is not None and not self._outsideFilter:
			app.installEventFilter(self)
			self._outsideFilter = True
		_initialFocus(self)

	def hideEvent(self, event):
		self._dialogClock.stop()
		self._dialogAnimating = False
		self._closing = False
		self._cleanup_overlay()
		_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
		self.setWindowOpacity(1.0)
		super().hideEvent(event)

	def _outside_dismiss(self):
		# a modal dialog (exec / setModal) waits for an answer; only a non-modal one closes on a click outside
		if self._dismissible and self.isVisible() and not self._closing and not self.isModal():
			self.reject()

	def eventFilter(self, watched, event):
		if self._outsideFilter and event.type() == QEvent.Type.MouseButtonPress and self.isVisible() and not self._closing:
			if self._dismissible and not self.isModal():
				target = watched
				if isinstance(target, QWidget):
					inside = target is self or self.isAncestorOf(target)
					if not inside and target.window() is not self:
						self.reject()
		return super().eventFilter(watched, event)

	def reject(self):
		if not self._dismissible:
			return
		if not self.isVisible() or not self._animated:
			self._cleanup_overlay()
			super().reject()
			return
		if self._closing:
			return
		if self._dialogBase is None:
			self._dialogBase = self.geometry()
		self._closing = True
		self._dialogAnimating = True
		self._dialogMotion.close()
		self._dialogClock.start()

	def closeEvent(self, event):
		self._dialogClock.stop()
		self._dialogAnimating = False
		self._closing = False
		self._cleanup_overlay()
		_set_overlay_effect(self, '_scaleEffect', 1.0, 1.0)
		self.setWindowOpacity(1.0)
		super().closeEvent(event)

	def close(self):
		return super().close()

	def dismiss(self):
		"""Ask the dialog to close: animated when visible, immediate otherwise."""
		self.reject()
		return self

	def keyPressEvent(self, event):
		if event.key() == Qt.Key.Key_Escape:
			event.accept()
			if self._dismissible:
				self.reject()
			return
		super().keyPressEvent(event)

	def paintEvent(self, event):
		painter = QPainter(self)
		style = self.style()
		if isinstance(style, GlassStyle):
			rect = QRectF(self.rect()) if self._scaleEffect is not None else self.dialogPaintRect()
			style.paintWidgetGlass(self, painter, rect)
		painter.end()
		super().paintEvent(event)


class GlassListRow(_PressGlassMixin, QFrame):
	"""A selectable row that shows a glass pill when selected. Emits `clicked` on a left click."""

	clicked = Signal()
	_rowSelection = True

	def __init__(self, parent=None, selected=False, glass=DEFAULT_GLASS, radius=8, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._rowGlass = _glassValue(glass)
		self._rowSquircle = squircle
		self._selected = bool(selected)
		self.setProperty('glassRadius', float(radius))
		if squircle is not None:
			self.setProperty('glassSquircle', bool(squircle))
		self.setProperty('glass', self._rowGlass if self._selected else 'off')
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self._initPress()
		_ensureStyle(self)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

	def isSelected(self) -> bool:
		return self._selected

	def paintEvent(self, event):
		super().paintEvent(event)
		if not self._selected and self.isEnabled() and self.underMouse():
			painter = QPainter(self)
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(_role('selection', _isDark(self)))
			rect = QRectF(self.rect())
			radius = min(float(self.property('glassRadius') or 8.0), 9.0)
			painter.drawRoundedRect(rect, radius, radius)
			painter.end()
		if self._keyboardFocus and self.isEnabled():
			painter = QPainter(self)
			painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
			focusHalo(painter, self, QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), min(float(self.property('glassRadius') or 8.0), 9.0))
			painter.end()

	def enterEvent(self, event):
		self.update()
		super().enterEvent(event)

	def leaveEvent(self, event):
		self.update()
		super().leaveEvent(event)

	def setSelected(self, selected: bool):
		selected = bool(selected)
		if selected == self._selected:
			return
		self._selected = selected
		self.setProperty('glass', self._rowGlass if self._selected else 'off')
		style = _ensureStyle(self)
		style.unpolish(self)
		style.polish(self)
		self.update()

	def setGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None):
		self._rowGlass = _glassValue(glass)
		if radius is not None:
			self.setProperty('glassRadius', float(radius))
		if squircle is not None:
			self.setProperty('glassSquircle', bool(squircle))
		if self._selected:
			self.setProperty('glass', self._rowGlass)
		style = _ensureStyle(self)
		style.unpolish(self)
		style.polish(self)
		self.update()
		return self

	def mouseReleaseEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self._pressUp()
			if self.isEnabled() and self.rect().contains(event.position().toPoint()):
				self.clicked.emit()
				event.accept()
				return
		super().mouseReleaseEvent(event)

	def keyPressEvent(self, event):
		if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.isEnabled():
			self._pressKeyDown(event)
			event.accept()
			return
		super().keyPressEvent(event)

	def keyReleaseEvent(self, event):
		if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.isEnabled():
			self._pressKeyUp(event)
			if not event.isAutoRepeat():
				self.clicked.emit()
			event.accept()
			return
		super().keyReleaseEvent(event)


class GlassSwitch(_GlassMixin, QAbstractButton):
	"""A glass track with a sliding knob. Drag, tap, a vertical swipe cancels, and position/colour/lift spring."""

	def __init__(self, parent=None, checked=False, glass=DEFAULT_GLASS, radius=None, squircle=None):
		super().__init__(parent)
		self.setCheckable(True)
		self.setFixedSize(52, 30)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self._switchPhysics = motion.SwitchPhysics(bool(checked), travel=14.0)
		self._switchNow = 0.0
		self._switchClock = _MotionClock(self, self._switchStep)
		self.setChecked(bool(checked))
		self.configureGlass(glass, radius if radius is not None else 15, squircle)

	def sizeHint(self) -> QSize:
		return QSize(52, 30)

	def _switchStep(self, dt: float):
		self._switchNow += dt * 1000.0
		self._switchPhysics.step(dt)
		self.update()
		return not (self._switchPhysics.position.settled and self._switchPhysics.color.settled
					and self._switchPhysics.lift.settled)

	def switchPosition(self) -> float:
		return self._switchPhysics.position.value

	def switchLift(self) -> float:
		return self._switchPhysics.lift.value

	def advanceSwitch(self, milliseconds: float):
		self._switchClock.stop()
		self._switchClock.advance(milliseconds)

	def setChecked(self, checked: bool):
		super().setChecked(bool(checked))
		physics = getattr(self, '_switchPhysics', None)
		if physics is not None and physics.gesture is None:
			physics.set_checked(bool(checked))

	def mousePressEvent(self, event):
		if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
			return
		box = self.rect()
		if self._switchPhysics.down(event.position().x(), event.position().y(), now=self._switchNow,
									pointer_id=1, width=box.width(), height=box.height(), left=0.0, top=0.0,
									enabled=True):
			self._switchClock.start()
			self.setDown(True)
			self.update()
		event.accept()

	def mouseMoveEvent(self, event):
		if self._switchPhysics.gesture is None:
			return
		result = self._switchPhysics.move(event.position().x(), event.position().y(), now=self._switchNow)
		self._switchClock.start()
		self.update()
		event.accept()

	def mouseReleaseEvent(self, event):
		if event.button() != Qt.MouseButton.LeftButton or self._switchPhysics.gesture is None:
			super().mouseReleaseEvent(event)
			return
		self.setDown(False)
		physics = self._switchPhysics
		was_checked = self.isChecked()
		result = physics.up(event.position().x(), event.position().y())
		self._switchClock.start()
		if result is not None and result != was_checked:
			super().setChecked(bool(result))
			self.clicked.emit()
		self.update()
		event.accept()

	def keyPressEvent(self, event):
		if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
			if not event.isAutoRepeat() and self.isEnabled():
				self._switchPhysics.lift.set(1.0)
				self._switchClock.start()
			event.accept()
			return
		super().keyPressEvent(event)

	def keyReleaseEvent(self, event):
		if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
			if event.isAutoRepeat():
				event.accept()
				return
			self._switchPhysics.lift.set(0.0)
			self._switchClock.start()
			if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.isEnabled():
				self.click()
			else:
				self._keyboardClick()
			event.accept()
			return
		super().keyReleaseEvent(event)

	def _keyboardClick(self):
		# QAbstractButton toggles on Space release itself when the base class sees the event; keep parity here.
		if self.isEnabled():
			self.click()

	def focusOutEvent(self, event):
		self._switchPhysics.lift.set(0.0)
		self._switchClock.start()
		super().focusOutEvent(event)

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		dark = isDark(self)
		dimmed(painter, self.isEnabled())
		w, h = self.width(), self.height()
		# The track leaves 3 px all round so the focus halo stays inside the widget.
		track = QRectF(3.0, 3.0, w - 6.0, h - 6.0)
		trackRadius = track.height() / 2.0
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(role('controlFillStrong', dark))
		painter.drawRoundedRect(track, trackRadius, trackRadius)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(role('separator', dark), 1.0))
		painter.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), trackRadius, trackRadius)
		painter.setPen(Qt.PenStyle.NoPen)
		fillAlpha = max(0.0, min(1.0, self._switchPhysics.fill))
		if fillAlpha > 0.001:
			painter.setBrush(withAlpha(accent(self, dark), fillAlpha))
			painter.drawRoundedRect(track, trackRadius, trackRadius)
		lift = max(0.0, min(1.0, self._switchPhysics.lift.value))
		# A capsule thumb: about 1.4x as wide as it is tall, growing a little while held.
		thumbH = track.height() - 4.0
		thumbW = round(thumbH * 1.4)
		grow = 1.0 + 0.16 * lift
		travel = track.width() - 4.0 - thumbW
		x = track.left() + 2.0 + self._switchPhysics.position.value * travel
		cx, cy = x + thumbW / 2.0, track.center().y()
		thumb = QRectF(cx - thumbW * grow / 2.0, cy - thumbH * grow / 2.0, thumbW * grow, thumbH * grow)
		raisedKnob(painter, thumb, dark, lens=lift)
		if self._keyboardFocus and self.isEnabled():
			focusHalo(painter, self, track, trackRadius)
		painter.end()


GlassToggle = GlassSwitch


class _SegmentBase(_GlassMixin, QWidget):
	"""Shared selection engine for the segmented control and tab bar: drag threshold, rest/drag springs, lens."""

	currentChanged = Signal(int)

	def __init__(self, tabs=(), current=0, parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None, *, size=None):
		super().__init__(parent)
		self._segments = [str(s) for s in tabs]
		n = len(self._segments)
		self._current = max(0, min(int(current), n - 1)) if n else 0
		self._hover = -1
		self._gesturePointer = None
		self._sizeSpec = size
		self.setMouseTracking(True)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setMinimumHeight(36)
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self._segmentPhysics = motion.SegmentPhysics(max(1, n), max(1.0, float(self.width()) / max(1, n)), self._current)
		self._segmentClock = _MotionClock(self, self._segmentStep)
		if size is not None:
			_apply_control_size(self, size)
		self.configureGlass(glass, radius, squircle)

	def segments(self):
		return list(self._segments)

	def count(self) -> int:
		return len(self._segments)

	def currentIndex(self) -> int:
		return self._current

	def currentText(self) -> str:
		if 0 <= self._current < len(self._segments):
			return self._segments[self._current]
		return ''

	def _slot(self) -> float:
		n = max(1, len(self._segments))
		return max(1.0, (self.width() - 8.0) / n)

	def _syncPhysics(self, instant: bool = True):
		n = max(1, len(self._segments))
		self._segmentPhysics.set_count(n, self._slot(), self._current, instant=instant)

	def setCurrentIndex(self, index: int):
		if not self._segments:
			return
		index = max(0, min(int(index), len(self._segments) - 1))
		if index == self._current:
			self._segmentPhysics.set_active(index)
			self._segmentClock.start()
			return
		self._current = index
		self._segmentPhysics.set_active(index)
		self._segmentClock.start()
		self.currentChanged.emit(index)
		self.update()

	def selectionPosition(self) -> float:
		return self._segmentPhysics.position

	def selectionLift(self) -> float:
		return self._segmentPhysics.lift_value

	def advanceSegments(self, milliseconds: float):
		self._segmentClock.stop()
		self._segmentClock.advance(milliseconds)

	def _segmentStep(self, dt: float) -> bool:
		self._segmentPhysics.step(dt)
		self.update()
		return not (self._segmentPhysics.x.settled and self._segmentPhysics.lift.settled)

	def resizeEvent(self, event):
		super().resizeEvent(event)
		if self._segmentPhysics.gesture is None:
			self._syncPhysics(instant=True)
		else:
			self._segmentPhysics.slot = self._slot()

	def sizeHint(self) -> QSize:
		metrics = self.fontMetrics()
		height = int(round(motion.sizeTokens(self._sizeSpec)[0])) if self._sizeSpec is not None else 36
		width = sum(max(74, metrics.horizontalAdvance(s) + 40) for s in self._segments) if self._segments else 160
		return QSize(width, height)

	def _indexAt(self, x: float) -> int:
		n = len(self._segments)
		if n < 1 or self.width() < 1:
			return -1
		return max(0, min(n - 1, int((x - 4.0) / self._slot())))

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton and self._segments and self.isEnabled():
			index = self._indexAt(event.position().x())
			if index >= 0:
				self.setFocus(Qt.FocusReason.MouseFocusReason)
				self._gesturePointer = 1
				self._segmentPhysics.down(index, event.position().x(), now=0.0)
				self._segmentClock.start()
				self.update()
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		if self._gesturePointer is not None:
			self._segmentPhysics.move(event.position().x())
			self._segmentClock.start()
			self.update()
			event.accept()
			return
		index = self._indexAt(event.position().x())
		if index != self._hover:
			self._hover = index
			self.update()
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		if self._gesturePointer is not None and event.button() == Qt.MouseButton.LeftButton:
			self._gesturePointer = None
			box = self.rect()
			near = box.top() - 24 <= event.position().y() <= box.bottom() + 24
			index = self._segmentPhysics.up(event.position().x(), near=near)
			self._segmentClock.start()
			if index is not None and index != self._current:
				self._current = index
				self.currentChanged.emit(index)
			self.update()
			event.accept()
			return
		super().mouseReleaseEvent(event)

	def leaveEvent(self, event):
		if self._hover != -1:
			self._hover = -1
			self.update()
		super().leaveEvent(event)

	def keyPressEvent(self, event):
		if self._segments and self.isEnabled():
			key = {Qt.Key.Key_Left: 'Left', Qt.Key.Key_Right: 'Right', Qt.Key.Key_Home: 'Home', Qt.Key.Key_End: 'End'}.get(event.key())
			if key is not None:
				index = self._segmentPhysics.keyboard(key, self._current)
				if index is not None:
					self.setCurrentIndex(index)
				event.accept()
				return
		super().keyPressEvent(event)

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		n = len(self._segments)
		if n < 1:
			painter.end()
			return
		dark = isDark(self)
		dimmed(painter, self.isEnabled())
		rect = QRectF(self.rect())
		height = rect.height()
		# The capsule track: a neutral fill over the glass.
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(role('controlFill', dark))
		painter.drawRoundedRect(rect, height / 2.0, height / 2.0)
		slot = self._slot()
		pos = self._segmentPhysics.position
		lift = max(0.0, min(1.0, self._segmentPhysics.lift_value))
		# The selection: a raised capsule that springs, drags and turns into a lens while held.
		thumbRect = QRectF(4.0 + pos + 1.0, 2.0, max(8.0, slot - 2.0), max(8.0, height - 4.0))
		sx, sy = self._segmentPhysics.lens_scale(thumbRect.width(), thumbRect.height())
		cx, cy = thumbRect.center().x(), thumbRect.center().y()
		thumbRect = QRectF(cx - thumbRect.width() * sx / 2.0, cy - thumbRect.height() * sy / 2.0,
						   thumbRect.width() * sx, thumbRect.height() * sy)
		radius = min(thumbRect.height() / 2.0, thumbRect.width() / 2.0)
		selectedLeft = 4.0 + self._current * slot
		# Hover and dividers sit under the selection; dividers hide next to it.
		for i in range(n):
			seg = QRectF(4.0 + i * slot, 0.0, slot, height)
			if i == self._hover and i != self._current and self.isEnabled():
				pill = seg.adjusted(1.0, 2.0, -1.0, -2.0)
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(role('controlFill', dark))
				painter.drawRoundedRect(pill, pill.height() / 2.0, pill.height() / 2.0)
			if i > 0 and i != self._current and i - 1 != self._current:
				painter.setPen(QPen(role('separator', dark), 1.0))
				painter.drawLine(QPointF(seg.left(), height * 0.28), QPointF(seg.left(), height * 0.72))
		# Labels: all in `label`, medium weight; the selected one travels with the selection. They are drawn into a
		# layer of their own so the selection, a bead of clear glass, can bend them.
		font = QFont(self.font())
		font.setWeight(QFont.Weight.Medium)
		dpr = float(painter.device().devicePixelRatioF() or 1.0)
		ink = QImage(max(1, int(round(rect.width() * dpr))), max(1, int(round(rect.height() * dpr))),
					 QImage.Format.Format_ARGB32_Premultiplied)
		ink.setDevicePixelRatio(dpr)
		ink.fill(Qt.GlobalColor.transparent)
		inkPainter = QPainter(ink)
		inkPainter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		inkPainter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
		inkPainter.setFont(font)
		inkPainter.setPen(role('label', dark))
		for i, label in enumerate(self._segments):
			seg = QRectF(4.0 + i * slot, 0.0, slot, height)
			offset = (pos - self._current * slot) if i == self._current else 0.0
			inkPainter.drawText(seg.translated(offset, 0.0), int(Qt.AlignmentFlag.AlignCenter), label)
		inkPainter.end()
		if not glassBead(self, painter, thumbRect, radius, dark, lift, ink, dpr):
			raisedKnob(painter, thumbRect, dark, lens=lift, radius=radius, faceAlpha=0.3 if dark else 1.0)
			painter.drawImage(rect.topLeft(), ink)
		if self._keyboardFocus and self.isEnabled():
			focusHalo(painter, self, rect.adjusted(1.5, 1.5, -1.5, -1.5), height / 2.0 - 1.5)
		painter.end()


class GlassSegmentedControl(_SegmentBase):
	"""A glass capsule containing equal-width text segments; the selected thumb springs, lifts and drags."""

	def __init__(self, segments=(), current=0, parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None, *,
				 size=None):
		super().__init__(segments, current, parent, glass, radius, squircle, size=size)


class GlassTabBar(_SegmentBase):
	"""A glass tab bar: one selected tab under a lens selection that springs, drags and lifts."""

	def __init__(self, tabs=(), current=0, parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None, *,
				 size=None):
		super().__init__(tabs, current, parent, glass, radius, squircle, size=size)

	def addTab(self, text: str) -> int:
		self._segments.append(str(text))
		self._segmentPhysics.count = len(self._segments)
		self._segmentPhysics.slot = self._slot()
		self._syncPhysics(instant=True)
		self.updateGeometry()
		self.update()
		return len(self._segments) - 1

	def insertTab(self, index: int, text: str) -> int:
		index = max(0, min(int(index), len(self._segments)))
		self._segments.insert(index, str(text))
		if index <= self._current and self._segments:
			self._current = min(len(self._segments) - 1, self._current + 1)
		self._syncPhysics(instant=True)
		self.update()
		return index

	def removeTab(self, index: int):
		if 0 <= index < len(self._segments):
			self._segments.pop(index)
			self._current = max(0, min(self._current, len(self._segments) - 1))
			self._syncPhysics(instant=True)
			self.update()

	def tabText(self, index: int) -> str:
		return self._segments[index] if 0 <= index < len(self._segments) else ''

	def setTabText(self, index: int, text: str):
		if 0 <= index < len(self._segments):
			self._segments[index] = str(text)
			self.update()

	def setCurrentIndex(self, index: int):
		super().setCurrentIndex(index)


class GlassStepper(_GlassMixin, QWidget):
	"""Two buttons on one glass capsule that step a number down or up; hold repeats after a pause."""

	valueChanged = Signal(object)

	def __init__(self, value=0, minimum=0, maximum=100, step=1, parent=None, glass=DEFAULT_GLASS, radius=None,
				 squircle=None, *, size=None):
		super().__init__(parent)
		self._min, self._max, self._step = float(minimum), float(maximum), float(step)
		self._value = max(self._min, min(self._max, float(value)))
		self._sizeSpec = size
		self._repeatTimer = QTimer(self)
		self._repeatTimer.setInterval(100)
		self._repeatTimer.timeout.connect(self._repeatStep)
		self._holdTimer = QTimer(self)
		self._holdTimer.setSingleShot(True)
		self._holdTimer.setInterval(450)
		self._holdTimer.timeout.connect(self._beginRepeat)
		self._repeatDirection = 0
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setMinimumHeight(32)
		if size is not None:
			_apply_control_size(self, size)
		self._press = motion.PressPhysics()
		self._pressNow = 0.0
		self._pressClock = _MotionClock(self, self._pressStep)
		self._dragDirection = 0
		self.setAccessibleDescription(f'Value {int(self._value) if float(self._value).is_integer() else self._value}')
		self.configureGlass(glass, radius, squircle)

	def _pressStep(self, dt: float) -> bool:
		self._pressNow += dt * 1000.0
		self._press.step(dt, now_ms=self._pressNow)
		self.update()
		return not self._press.settled

	def controlSize(self):
		return self._sizeSpec

	def setSize(self, size):
		self._sizeSpec = size
		_apply_control_size(self, size)
		self.updateGeometry()
		self.update()
		return self

	def value(self) -> float:
		return self._value

	def setValue(self, value):
		value = max(self._min, min(self._max, float(value)))
		if value != self._value:
			self._value = value
			self.setAccessibleDescription(f'Value {int(value) if float(value).is_integer() else value}')
			self.valueChanged.emit(int(value) if float(value).is_integer() else value)
			self.update()

	def minimum(self) -> float:
		return self._min

	def maximum(self) -> float:
		return self._max

	def singleStep(self) -> float:
		return self._step

	def setSingleStep(self, step: float):
		self._step = max(1e-9, float(step))
		self.update()
		return self

	def setStep(self, step: float):
		return self.setSingleStep(step)

	def setMinimum(self, minimum: float):
		self._min = float(minimum)
		self._max = max(self._max, self._min)
		self.setValue(self._value)
		return self

	def setMaximum(self, maximum: float):
		self._max = float(maximum)
		self._min = min(self._min, self._max)
		self.setValue(self._value)
		return self

	def setRange(self, minimum: float, maximum: float):
		self._min, self._max = float(minimum), float(maximum)
		if self._min > self._max:
			self._min, self._max = self._max, self._min
		self.setValue(self._value)
		return self

	def stepUp(self):
		self.increase()

	def stepDown(self):
		self.decrease()

	def stepBy(self, direction: int):
		places = len(str(self._step).split('.')[1]) if '.' in str(self._step) else 0
		next_value = round(self._value + int(direction) * self._step, places)
		self.setValue(next_value)

	def increase(self):
		self.stepBy(1)

	def decrease(self):
		self.stepBy(-1)

	def _zoneAt(self, x: float) -> int:
		return -1 if x < self.width() / 2.0 else 1

	def _beginRepeat(self):
		if self._repeatDirection:
			self._repeatTimer.start()

	def _repeatStep(self):
		if self._repeatDirection:
			self.stepBy(self._repeatDirection)

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
			direction = self._zoneAt(event.position().x())
			if direction:
				self._dragDirection = direction
				self.setFocus(Qt.FocusReason.MouseFocusReason)
				self._press.down(event.position().x(), event.position().y(), self.width(), self.height(),
								 enabled=True, pointer_id=1)
				self._pressClock.start()
				self.stepBy(direction)
				self._repeatDirection = direction
				self._holdTimer.start()
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseReleaseEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton and self._dragDirection:
			self._dragDirection = 0
			self._repeatDirection = 0
			self._holdTimer.stop()
			self._repeatTimer.stop()
			self._press.up()
			self._pressClock.start()
			event.accept()
			return
		super().mouseReleaseEvent(event)

	def keyPressEvent(self, event):
		if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
			self.decrease()
			event.accept()
			return
		if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
			self.increase()
			event.accept()
			return
		if event.key() == Qt.Key.Key_Home:
			self.setValue(self._min)
			event.accept()
			return
		if event.key() == Qt.Key.Key_End:
			self.setValue(self._max)
			event.accept()
			return
		super().keyPressEvent(event)

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		dark = isDark(self)
		dimmed(painter, self.isEnabled())
		rect = QRectF(self.rect())
		width, height = rect.width(), rect.height()
		# Two buttons with a hairline between them; the value sits between the glyphs, clear of the hairlines.
		pressed = self._dragDirection
		if pressed:
			half = QRectF(rect.left() if pressed < 0 else rect.center().x(), rect.top(), width / 2.0, height)
			painter.save()
			clip = QPainterPath()
			clip.addRoundedRect(rect, height / 2.0, height / 2.0)
			painter.setClipPath(clip)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(role('controlFill', dark))
			painter.drawRect(half)
			painter.restore()
		hairlines = (width / 3.0, width * 2.0 / 3.0)
		painter.setPen(QPen(role('separator', dark), 1.0))
		for x in hairlines:
			painter.drawLine(QPointF(x, height * 0.27), QPointF(x, height * 0.73))
		spentLow = self._value <= self._min
		spentHigh = self._value >= self._max
		cy = rect.center().y()
		s = 4.5
		for direction, cx in ((-1, width / 6.0), (1, width * 5.0 / 6.0)):
			color = role('label', dark)
			if (direction < 0 and spentLow) or (direction > 0 and spentHigh):
				color = role('tertiaryLabel', dark)
			painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
			painter.drawLine(QPointF(cx - s, cy), QPointF(cx + s, cy))
			if direction > 0:
				painter.drawLine(QPointF(cx, cy - s), QPointF(cx, cy + s))
		font = QFont(self.font())
		font.setWeight(QFont.Weight.Medium)
		painter.setFont(font)
		painter.setPen(role('label', dark))
		valueText = str(int(self._value) if float(self._value).is_integer() else self._value)
		painter.drawText(QRectF(width / 3.0, 0.0, width / 3.0, height), int(Qt.AlignmentFlag.AlignCenter), valueText)
		if self._keyboardFocus and self.isEnabled():
			focusHalo(painter, self, rect.adjusted(1.5, 1.5, -1.5, -1.5), height / 2.0 - 1.5)
		painter.end()


class GlassSpinner(_GlassMixin, QWidget):
	"""A glass disc with a rotating arc for activity/loading states."""

	def __init__(self, parent=None, size=28, glass=DEFAULT_GLASS, radius=None, squircle=False):
		super().__init__(parent)
		size = int(size)
		self.setFixedSize(size, size)
		self.setAccessibleName('Loading')
		self._angle = 0
		self._timer = QTimer(self)
		self._timer.setInterval(90)
		self._timer.timeout.connect(self.advance)
		self.setProperty('_glassSelfPaint', True)
		self.configureGlass(glass, radius if radius is not None else size / 2.0, squircle)

	def sizeHint(self) -> QSize:
		return QSize(self.width(), self.height())

	def isRunning(self) -> bool:
		return self._timer.isActive()

	def start(self, interval: int | None = None):
		if interval is not None:
			self._timer.setInterval(max(8, int(interval)))
		self._timer.start()

	def stop(self):
		self._timer.stop()

	def advance(self):
		self._angle = (self._angle + 45) % 360
		self.update()

	def spokes(self) -> list[float]:
		"""Alpha of each of the eight spokes (0..1), brightest at the head and fading behind it."""
		head = int(self._angle // 45) % 8
		return [max(0.14, 1.0 - ((head - i) % 8) / 7.0 * 0.86) for i in range(8)]

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		dimmed(painter, self.isEnabled())
		rect = QRectF(self.rect())
		cx, cy = rect.center().x(), rect.center().y()
		outer = min(rect.width(), rect.height()) / 2.0 - 1.0
		inner = outer * 0.42
		width = max(1.4, outer * 0.2)
		base = role('secondaryLabel', isDark(self))
		painter.setBrush(Qt.BrushStyle.NoBrush)
		for i, alpha in enumerate(self.spokes()):
			painter.save()
			painter.translate(cx, cy)
			painter.rotate(i * 45.0)
			painter.setPen(QPen(withAlpha(base, alpha * 1.3), width, Qt.PenStyle.SolidLine,
								Qt.PenCapStyle.RoundCap))
			painter.drawLine(QPointF(0.0, -inner), QPointF(0.0, -outer + width / 2.0))
			painter.restore()
		painter.end()


GlassActivityIndicator = GlassSpinner


class GlassBadge(_GlassMixin, QWidget):
	"""A compact capsule: a red count (white text) for numbers, neutral glass for short labels.

	`tone` is `'auto'` (digits, `+` and `99+` are counts), `'count'` or `'neutral'`.
	"""

	_rim = True

	def __init__(self, text='', parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None, tone='auto'):
		super().__init__(parent)
		self._text = str(text)
		self._tone = str(tone).casefold()
		if self._tone not in ('auto', 'count', 'neutral'):
			raise ValueError(f'badge tone {tone!r} is not auto, count or neutral')
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self.configureGlass(glass, radius, squircle)
		self._syncSize()

	def text(self) -> str:
		return self._text

	def setText(self, text: str):
		self._text = str(text)
		self._syncSize()
		self.update()

	def isCount(self) -> bool:
		if self._tone != 'auto':
			return self._tone == 'count'
		return bool(self._text) and all(ch.isdigit() or ch in '+,.' for ch in self._text)

	def _badgeFont(self) -> QFont:
		font = QFont(self.font())
		font.setPixelSize(11)
		font.setWeight(QFont.Weight.DemiBold)
		return font

	def _syncSize(self):
		self.setProperty('_flatPaint', self.isCount())
		metrics = QFontMetrics(self._badgeFont())
		if self.isCount():
			width = max(18, metrics.horizontalAdvance(self._text) + 12)
			height = 18
		else:
			width = max(22, metrics.horizontalAdvance(self._text) + 16)
			height = 20
		self.setFixedSize(width, height)

	def sizeHint(self) -> QSize:
		return QSize(self.width(), self.height())

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
		dark = _isDark(self)
		rect = QRectF(self.rect())
		plain = self.property('glass') in (None, False, '', 'off', 'none', 'false')
		if self.isCount() and not plain:
			fill = _role('red', dark)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(fill)
			painter.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
			rim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
			rim.setColorAt(0.0, QColor(255, 255, 255, 120))
			rim.setColorAt(0.5, QColor(255, 255, 255, 0))
			rim.setColorAt(1.0, QColor(0, 0, 0, 40))
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(QBrush(rim), 1.0))
			inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
			painter.drawRoundedRect(inner, inner.height() / 2.0, inner.height() / 2.0)
			painter.setPen(QColor(255, 255, 255))
		else:
			painter.setPen(_role('label', dark))
		painter.setFont(self._badgeFont())
		painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self._text)
		painter.end()


class GlassNotification(_GlassMixin, QFrame):
	"""A glass notification card with a title, optional message and close button."""

	dismissed = Signal()
	_rim = True

	def __init__(self, title, message='', parent=None, glass=DEFAULT_GLASS, radius=20, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(18, 14, 12, 14)
		layout.setSpacing(10)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(2)
		self.titleLabel = _textLabel(self, title, 13, QFont.Weight.DemiBold)
		textLayout.addWidget(self.titleLabel)
		self.messageLabel = _textLabel(self, message, 13, QFont.Weight.Normal, .6)
		self.messageLabel.setWordWrap(True)
		self.messageLabel.setVisible(bool(message))
		textLayout.addWidget(self.messageLabel)
		layout.addLayout(textLayout, 1)
		self.closeButton = GlassToolButton(self)
		self.closeButton.setIcon(_closeIcon(self))
		self.closeButton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
		self.closeButton.setFixedSize(24, 24)
		self.closeButton.setToolTip('Dismiss')
		self.closeButton.setAccessibleName('Dismiss')
		self.closeButton.setProperty('glassRadius', 12)
		self.closeButton.clicked.connect(self.dismiss)
		layout.addWidget(self.closeButton, 0, Qt.AlignmentFlag.AlignTop)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

	def dismiss(self):
		self.hide()
		self.dismissed.emit()


class GlassMediaControls(_GlassMixin, QWidget):
	"""A compact transport strip: previous, play/pause, next and a glass slider."""

	playToggled = Signal(bool)
	previousClicked = Signal()
	nextClicked = Signal()
	positionChanged = Signal(int)

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=22, squircle=None):
		super().__init__(parent)
		self.configureGlass(glass, radius, squircle)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(10, 8, 12, 8)
		layout.setSpacing(6)
		self.previousButton = self._button(QStyle.StandardPixmap.SP_MediaSkipBackward, 'Previous')
		self.playButton = self._button(QStyle.StandardPixmap.SP_MediaPlay, 'Play')
		self.playButton.setCheckable(True)
		self.playButton.toggled.connect(self._onPlayToggled)
		self.nextButton = self._button(QStyle.StandardPixmap.SP_MediaSkipForward, 'Next')
		self.previousButton.clicked.connect(self.previousClicked.emit)
		self.nextButton.clicked.connect(self.nextClicked.emit)
		layout.addWidget(self.previousButton)
		layout.addWidget(self.playButton)
		layout.addWidget(self.nextButton)
		self.slider = GlassSlider(Qt.Orientation.Horizontal, self)
		self.slider.setRange(0, 100)
		self.slider.setValue(0)
		self.slider.setMinimumWidth(140)
		self.slider.valueChanged.connect(self.positionChanged.emit)
		layout.addWidget(self.slider, 1)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

	def _button(self, pixmap, tooltip):
		button = GlassToolButton(self)
		button.setIcon(self.style().standardIcon(pixmap))
		button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
		button.setToolTip(tooltip)
		button.setAccessibleName(tooltip)
		button.setFixedSize(38, 34)
		button.setProperty('glassRadius', 17)
		return button

	def _onPlayToggled(self, playing: bool):
		icon = QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay
		self.playButton.setIcon(self.style().standardIcon(icon))
		self.playButton.setToolTip('Pause' if playing else 'Play')
		self.playButton.setAccessibleName('Pause' if playing else 'Play')
		self.playToggled.emit(playing)

	def sizeHint(self) -> QSize:
		return QSize(420, 52)


def _textLabel(parent, text, size=13, weight=QFont.Weight.Medium, alpha=1.0):
	"""A label in the `label` role, or `secondaryLabel` for the dimmer (alpha under 0.85) lines."""
	label = QLabel(str(text), parent)
	font = QFont(label.font())
	font.setPixelSize(int(size))
	font.setWeight(weight)
	label.setFont(font)
	color = _role('label' if alpha >= 0.85 else 'secondaryLabel', _isDark(parent))
	palette = label.palette()
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	label.setPalette(palette)
	return label


class GlassCard(_GlassMixin, QFrame):
	"""A glass card container with a padded vertical layout and an optional title."""

	_rim = True

	def __init__(self, parent=None, title='', glass=DEFAULT_GLASS, radius=22, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		self._body = QVBoxLayout(self)
		self._body.setContentsMargins(18, 16, 18, 16)
		self._body.setSpacing(10)
		self.titleLabel = None
		if title:
			self.setTitle(title)

	def setTitle(self, title: str):
		if self.titleLabel is None:
			self.titleLabel = _textLabel(self, title, 14, QFont.Weight.DemiBold)
			self._body.insertWidget(0, self.titleLabel)
		else:
			self.titleLabel.setText(str(title))
		return self

	def body(self) -> QVBoxLayout:
		return self._body

	def add(self, widget, *args, **kwargs):
		self._body.addWidget(widget, *args, **kwargs)
		return widget


class GlassSidebar(_GlassMixin, QFrame):
	"""A glass sidebar holding selectable glass rows with optional subtitle and badge."""

	currentChanged = Signal(int)
	collapsedChanged = Signal(bool)
	_rim = True

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=18, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.configureGlass(glass, radius, squircle)
		self._layout = QVBoxLayout(self)
		self._layout.setContentsMargins(8, 8, 8, 8)
		self._layout.setSpacing(2)
		self._rows = []
		self._current = -1
		self._collapsed = False
		self._collapsible = True
		self._expandedWidth = 0
		self._collapsedWidth = 52

	def rows(self):
		return list(self._rows)

	def currentIndex(self) -> int:
		return self._current

	def isCollapsed(self) -> bool:
		return self._collapsed

	def collapsed(self) -> bool:
		return self._collapsed

	def setCollapsible(self, collapsible: bool):
		self._collapsible = bool(collapsible)
		return self

	def setCollapsed(self, collapsed: bool):
		collapsed = bool(collapsed)
		if collapsed == self._collapsed or (collapsed and not self._collapsible):
			return self
		self._collapsed = collapsed
		if collapsed:
			self._expandedWidth = max(self.width(), self._collapsedWidth) if self.width() > self._collapsedWidth else 240
			for row in self._rows:
				row.hide()
			self.setFixedWidth(self._collapsedWidth)
		else:
			for row in self._rows:
				row.show()
			width = max(self._expandedWidth or 240, self._collapsedWidth)
			self.setMinimumWidth(0)
			self.setMaximumWidth(16777215)
			self.resize(width, self.height())
		self.collapsedChanged.emit(self._collapsed)
		self.update()
		return self

	def toggleCollapsed(self):
		return self.setCollapsed(not self._collapsed)

	def addRow(self, text, subtitle='', badge=None, selected=False):
		index = len(self._rows)
		row = GlassListRow(self, selected=False, radius=8)
		rowLayout = QHBoxLayout(row)
		rowLayout.setContentsMargins(10, 5 if not subtitle else 6, 8, 5 if not subtitle else 6)
		rowLayout.setSpacing(8)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(1)
		title = _textLabel(row, text, 13, QFont.Weight.Medium)
		textLayout.addWidget(title)
		if subtitle:
			detail = _textLabel(row, subtitle, 11, QFont.Weight.Normal, .6)
			textLayout.addWidget(detail)
		rowLayout.addLayout(textLayout, 1)
		if badge is not None:
			pill = GlassBadge(str(badge), row)
			rowLayout.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
		self._rows.append(row)
		row.clicked.connect(lambda i=index: self._rowClicked(i))
		row.installEventFilter(self)
		self._layout.addWidget(row)
		if self._collapsed:
			row.hide()
		if selected:
			self.setCurrentIndex(index)
		return row

	def _rowClicked(self, index: int):
		self.setCurrentIndex(index)
		if 0 <= index < len(self._rows):
			self._rows[index].setFocus(Qt.FocusReason.MouseFocusReason)

	def setCurrentIndex(self, index: int):
		if not self._rows:
			return
		index = max(0, min(int(index), len(self._rows) - 1))
		if index == self._current:
			return
		self._current = index
		for i, row in enumerate(self._rows):
			row.setSelected(i == index)
		self.currentChanged.emit(index)

	def setCurrentRow(self, index: int):
		self.setCurrentIndex(index)

	def _move_current(self, delta: int):
		if not self._rows:
			return
		self.setCurrentIndex((max(0, self._current) + delta) % len(self._rows))
		if 0 <= self._current < len(self._rows):
			self._rows[self._current].setFocus(Qt.FocusReason.TabFocusReason)

	def keyPressEvent(self, event):
		if event.key() == Qt.Key.Key_Down:
			self._move_current(1)
			event.accept()
			return
		if event.key() == Qt.Key.Key_Up:
			self._move_current(-1)
			event.accept()
			return
		if event.key() == Qt.Key.Key_Home:
			self.setCurrentIndex(0)
			event.accept()
			return
		if event.key() == Qt.Key.Key_End:
			self.setCurrentIndex(len(self._rows) - 1)
			event.accept()
			return
		if event.key() == Qt.Key.Key_Left:
			self.setCollapsed(True)
			event.accept()
			return
		if event.key() == Qt.Key.Key_Right:
			self.setCollapsed(False)
			event.accept()
			return
		super().keyPressEvent(event)

	def eventFilter(self, watched, event):
		if isinstance(watched, GlassListRow) and watched in self._rows and event.type() == QEvent.Type.KeyPress:
			key = event.key()
			if key == Qt.Key.Key_Down:
				self._move_current(1)
				return True
			if key == Qt.Key.Key_Up:
				self._move_current(-1)
				return True
			if key == Qt.Key.Key_Home:
				self.setCurrentIndex(0)
				return True
			if key == Qt.Key.Key_End:
				self.setCurrentIndex(len(self._rows) - 1)
				return True
			if key == Qt.Key.Key_Left:
				self.setCollapsed(True)
				return True
			if key == Qt.Key.Key_Right:
				self.setCollapsed(False)
				return True
		return super().eventFilter(watched, event)


class GlassSheet(_GlassMixin, QFrame):
	"""A glass sheet over its parent window: snaps between heights, drags with rubber banding, closes with a flick."""

	openChanged = Signal(bool)
	snapChanged = Signal(object)

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=28, squircle=None, *,
				 snap_points=(0.38, 0.72), active=None, dismissible=True, fade_from_index=None, gap=8,
				 animated=True):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._snapSpecs = list(snap_points or [0.5])
		self._activeRequest = active
		self._dismissible = bool(dismissible)
		self._fadeFromIndex = fade_from_index
		self._gap = float(gap)
		self._animated = bool(animated) and not motion.prefers_reduced_motion()
		self._sheetPhysics = None
		self._sheetClock = _MotionClock(self, self._sheetStep)
		self._sheetBase = QRect()
		self._sheetNow = 0.0
		self._sheetOpen = False
		self._sheetClosing = False
		self._scrimWidget = None
		self._returnFocus = None
		self._watched = []
		self._contentPress = False
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.configureGlass(glass, radius, squircle)
		if parent is not None:
			parent.installEventFilter(self)

	def snapPoints(self):
		return list(self._snapSpecs)

	def setSnapPoints(self, points):
		self._snapSpecs = list(points or [0.5])
		if self._sheetPhysics is not None and self.parentWidget() is not None:
			self._reflow()
		return self

	def activeIndex(self) -> int:
		return self._sheetPhysics.active if self._sheetPhysics is not None else 0

	def activeSnapPoint(self):
		if self._sheetPhysics is None:
			return None
		index = self._sheetPhysics.active
		return self._snapSpecs[index] if 0 <= index < len(self._snapSpecs) else None

	def setActiveIndex(self, index: int):
		if self._sheetPhysics is None:
			return
		self._sheetPhysics.set_active(int(index))
		self._sheetClock.start()
		self.snapChanged.emit(self.activeSnapPoint())
		return self

	def setActiveSnapPoint(self, point):
		if self._sheetPhysics is None:
			return self
		index = min(range(len(self._snapSpecs)), key=lambda i: abs(float(self._heightOf(self._snapSpecs[i])) - float(self._heightOf(point))))
		return self.setActiveIndex(index)

	def isOpen(self) -> bool:
		return self._sheetOpen

	def isDismissible(self) -> bool:
		return self._dismissible

	def setDismissible(self, dismissible: bool):
		self._dismissible = bool(dismissible)
		if self._sheetPhysics is not None:
			self._sheetPhysics.dismissible = self._dismissible
		return self

	def sheetPhysics(self):
		return self._sheetPhysics

	def scrimWidget(self):
		return self._scrimWidget

	def _heightOf(self, point) -> float:
		parent = self.parentWidget()
		container = float(parent.height() if parent is not None else self.height()) or 480.0
		if isinstance(point, str):
			text = point.strip().casefold()
			try:
				if text.endswith('px'):
					return max(1.0, float(text[:-2]))
				value = float(text)
			except ValueError:
				return container * 0.5
			return value * container if 0 < value <= 1 else value
		value = float(point)
		return value * container if 0 < value <= 1 else value

	def _updateLayout(self):
		parent = self.parentWidget()
		container = parent.rect() if parent is not None else QRect(0, 0, max(self.width(), 320), max(self.height(), 480))
		heights = [max(1.0, min(container.height() * 0.94, self._heightOf(point))) for point in self._snapSpecs]
		panel_h = max(heights)
		panel_top = container.height() - self._gap - panel_h
		self._sheetBase = QRect(int(self._gap), int(panel_top), max(1, container.width() - int(self._gap * 2)), int(panel_h))
		active = self._sheetPhysics.active if self._sheetPhysics is not None else None
		if active is None and self._activeRequest is not None:
			heights_px = [self._heightOf(point) for point in self._snapSpecs]
			active = min(range(len(heights_px)), key=lambda i: abs(heights_px[i] - self._heightOf(self._activeRequest)))
		if self._sheetPhysics is not None and len(self._sheetPhysics.rests) == len(heights):
			self._sheetPhysics.update_layout(heights, container.height(), panel_h, panel_top)
		else:
			self._sheetPhysics = motion.SheetPhysics(heights, container.height(), panel_h, panel_top, active=active,
													 dismissible=self._dismissible, fade_from_index=self._fadeFromIndex)
		return heights

	def _reflow(self):
		"""Lay the sheet out again for the parent's current size, keeping the active snap point and any drag."""
		parent = self.parentWidget()
		physics = self._sheetPhysics
		if parent is None or physics is None:
			return
		self._updateLayout()
		if self._scrimWidget is not None:
			self._scrimWidget.setGeometry(parent.rect())
		if self._sheetOpen and physics.drag is None and not self._sheetClosing:
			physics.spring.set(physics.rests[physics.active], instant=not self._animated)
			if self._animated:
				self._sheetClock.start()
		elif self._sheetClosing:
			physics.spring.set(physics.closed)
			self._sheetClock.start()
		self._applySheet()

	def _ensureScrim(self):
		parent = self.parentWidget()
		if parent is None:
			return
		if self._scrimWidget is None:
			scrim = _GlassScrim(parent, 0.0)
			scrim.setGeometry(parent.rect())
			scrim.dismissRequested.connect(self._scrimDismiss)
			scrim.show()
			self._scrimWidget = scrim
		else:
			self._scrimWidget.setGeometry(parent.rect())
		self._scrimWidget.raise_()
		self.raise_()

	def _scrimDismiss(self):
		if self._dismissible and self._sheetOpen:
			self.close()

	def _applySheet(self):
		physics = self._sheetPhysics
		if physics is None:
			return
		base = self._sheetBase
		y = base.top() + physics.value
		self.setGeometry(base.x(), int(round(y)), base.width(), base.height())
		if self._scrimWidget is not None:
			opacity = physics.scrim_opacity()
			self._scrimWidget.setOpacity(opacity)
			self._scrimWidget.setVisible(opacity > 0.001 or self._sheetOpen)

	def _sheetStep(self, dt: float) -> bool:
		physics = self._sheetPhysics
		if physics is None:
			return False
		self._sheetNow += dt * 1000.0
		physics.step(dt)
		self._applySheet()
		if self._sheetClosing and physics.gone:
			self._finishClose()
			return False
		if physics.spring.settled:
			self._sheetClock.stop()
			return False
		return True

	def open(self):
		parent = self.parentWidget()
		if parent is not None:
			self._updateLayout()
			self._ensureScrim()
		else:
			if self._sheetPhysics is None:
				self._updateLayout()
		if not self.isVisible():
			self._sheetPhysics.spring.set(self._sheetPhysics.closed, instant=True)
			self._returnFocus = QApplication.focusWidget()
		self._sheetOpen = True
		self._sheetClosing = False
		self._sheetPhysics.open(instant=not self._animated)
		if self._animated:
			self._sheetClock.start()
		self._applySheet()
		self.show()
		self.raise_()
		self.watchScrollAreas()
		self.setFocus(Qt.FocusReason.OtherFocusReason)
		self.openChanged.emit(True)
		return self

	def focusNextPrevChild(self, next):
		# a modal sheet keeps Tab inside itself (the window behind is not reachable)
		if self._sheetOpen and _trapFocus(self, bool(next)):
			return True
		return super().focusNextPrevChild(next)

	def watchScrollAreas(self):
		"""Let a scroll area inside hand a downward drag to the sheet while it sits at its top (content scroll wins otherwise)."""
		for area in self.findChildren(QAbstractScrollArea):
			if isinstance(area, (QScrollArea, QAbstractItemView)) and area.viewport() not in self._watched:
				area.viewport().installEventFilter(self)
				self._watched.append(area.viewport())
		return self

	def _sheetY(self, watched, event) -> tuple[float, float]:
		offset = watched.mapTo(self, QPoint(0, 0))
		return event.position().x() + offset.x(), event.position().y() + offset.y()

	def eventFilter(self, watched, event):
		kind = event.type()
		if watched is self.parentWidget():
			if kind in (QEvent.Type.Resize, QEvent.Type.Show):
				self._reflow()
			return False
		physics = self._sheetPhysics
		if physics is None or not self._sheetOpen or watched not in self._watched:
			return super().eventFilter(watched, event)
		area = watched.parentWidget()
		if kind == QEvent.Type.Wheel:
			physics.scrolled_at = self._sheetNow
		elif kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and not physics.leaving:
			x, y = self._sheetY(watched, event)
			bar = area.verticalScrollBar()
			physics.down(x, y, time_ms=self._sheetNow, scrolls=[bar.value() - bar.minimum()])
			self._contentPress = True
		elif kind == QEvent.Type.MouseMove and physics.drag is not None:
			x, y = self._sheetY(watched, event)
			if physics.move(y, time_ms=self._sheetNow) is not None:
				self._sheetClock.start()
				self._applySheet()
			if physics.drag is not None and physics.drag['held']:
				return True
		elif kind == QEvent.Type.MouseButtonRelease and physics.drag is not None:
			self._contentPress = False
			held = physics.drag['held']
			self._endDrag()
			return bool(held)
		return super().eventFilter(watched, event)

	def _endDrag(self):
		physics = self._sheetPhysics
		self.setCursor(Qt.CursorShape.ArrowCursor)
		result = physics.up(self._sheetNow)
		if result.get('closed'):
			self._sheetOpen = False
			self._sheetClosing = True
			if not self._animated:
				self._finishClose()
			else:
				self._sheetClock.start()
			self.openChanged.emit(False)
		else:
			if result.get('changed'):
				self.snapChanged.emit(self.activeSnapPoint())
			self._sheetClock.start()

	def close(self):
		if not self._dismissible:
			return False
		if not self.isVisible() or not self._sheetOpen:
			self.hide()
			return super().close()
		self._sheetOpen = False
		self._sheetClosing = True
		if not self._animated:
			self._finishClose()
		else:
			self._sheetPhysics.close()
			self._sheetClock.start()
		self.openChanged.emit(False)
		return True

	def dismiss(self):
		return self.close()

	def _finishClose(self):
		self._sheetClosing = False
		self._sheetClock.stop()
		self.hide()
		if self._scrimWidget is not None:
			self._scrimWidget.hide()
		target, self._returnFocus = self._returnFocus, None
		if target is not None:
			try:
				if target.isVisible():
					target.setFocus(Qt.FocusReason.OtherFocusReason)
			except RuntimeError:
				pass
		self.openChanged.emit(False)

	def advanceSheet(self, milliseconds: float):
		self._sheetClock.stop()
		self._sheetClock.advance(milliseconds)

	def mousePressEvent(self, event):
		if self._contentPress:
			# the press came up from a scroll area that already decided whether the sheet may follow it
			self._contentPress = False
			event.ignore()
			return
		if event.button() == Qt.MouseButton.LeftButton and self._sheetPhysics is not None:
			if not self._sheetPhysics.leaving:
				self._sheetPhysics.down(event.position().x(), event.position().y(), time_ms=self._sheetNow)
				self.setCursor(Qt.CursorShape.ClosedHandCursor)
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		physics = self._sheetPhysics
		if physics is not None and physics.drag is not None:
			result = physics.move(event.position().y(), time_ms=self._sheetNow)
			if result is not None:
				self._sheetClock.start()
				self._applySheet()
			event.accept()
			return
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		physics = self._sheetPhysics
		if physics is not None and physics.drag is not None:
			if event.button() == Qt.MouseButton.LeftButton:
				self._endDrag()
				event.accept()
				return
		super().mouseReleaseEvent(event)

	def keyPressEvent(self, event):
		if event.key() == Qt.Key.Key_Escape:
			if self._dismissible:
				self.close()
			event.accept()
			return
		if self._sheetPhysics is not None:
			if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
				step = 1 if event.key() == Qt.Key.Key_Up else -1
				index = max(0, min(len(self._sheetPhysics.rests) - 1, self._sheetPhysics.active + step))
				if index != self._sheetPhysics.active:
					self.setActiveIndex(index)
				event.accept()
				return
		super().keyPressEvent(event)

	def hideEvent(self, event):
		self._sheetClock.stop()
		if self._scrimWidget is not None:
			self._scrimWidget.hide()
		super().hideEvent(event)

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		text = self.palette().color(QPalette.ColorRole.Text)
		if not text.isValid():
			text = QColor('#ffffff')
		grabber = QColor(text)
		grabber.setAlpha(105)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(grabber)
		w = 36.0
		painter.drawRoundedRect(QRectF((self.width() - w) / 2.0, 8.0, w, 4.0), 2.0, 2.0)
		painter.end()


class GlassTooltip(_GlassMixin, QWidget):
	"""A glass tooltip window with a single text line."""

	_rim = True

	def __init__(self, text='', parent=None, glass=DEFAULT_GLASS, radius=10, squircle=None):
		super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.setProperty('_glassSelfPaint', True)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(10, 5, 10, 5)
		layout.setSpacing(0)
		self.label = _textLabel(self, text, 12, QFont.Weight.Normal)
		layout.addWidget(self.label)
		self.configureGlass(glass, radius, squircle)
		self.adjustSize()

	def text(self) -> str:
		return self.label.text()

	def setText(self, text: str):
		self.label.setText(str(text))
		self.adjustSize()
		self.update()
		return self

	def paintEvent(self, event):
		painter = QPainter(self)
		style = self.style()
		if isinstance(style, GlassStyle):
			style.paintWidgetGlass(self, painter)
		painter.end()
		super().paintEvent(event)

	def showAt(self, global_pos):
		self.adjustSize()
		self.move(global_pos)
		self.show()
		self.raise_()
		return self

	def showFor(self, anchor: QWidget, text=None, below=True, gap=8):
		if text is not None:
			self.setText(text)
		self.adjustSize()
		if below:
			top_left = anchor.mapToGlobal(QPoint(anchor.width() // 2 - self.width() // 2, anchor.height() + gap))
		else:
			top_left = anchor.mapToGlobal(QPoint(anchor.width() // 2 - self.width() // 2, -self.height() - gap))
		return self.showAt(top_left)


class GlassColorSwatch(_PressGlassMixin, QAbstractButton):
	"""A circular glass swatch filled with a colour; checkable for selection."""

	colorChanged = Signal(QColor)

	def __init__(self, color='#4aa8ff', parent=None, size=34, selected=False, glass=DEFAULT_GLASS, radius=None,
				 squircle=False):
		super().__init__(parent)
		self._color = QColor(color)
		self.setCheckable(True)
		self.setChecked(bool(selected))
		self.setFixedSize(max(MIN_HIT_TARGET, int(size)), max(MIN_HIT_TARGET, int(size)))
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setToolTip(self._color.name())
		self.setAccessibleName(f'Colour {self._color.name()}')
		self._initPress()
		self.configureGlass(glass, radius if radius is not None else size / 2.0, squircle)

	def color(self) -> QColor:
		return QColor(self._color)

	def setColor(self, color):
		candidate = QColor(color)
		if not candidate.isValid():
			raise ValueError(f'invalid colour {color!r}')
		self._color = candidate
		self.setToolTip(candidate.name())
		self.setAccessibleName(f'Colour {candidate.name()}')
		self.colorChanged.emit(self.color())
		self.update()
		return self

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		rect = QRectF(self.rect())
		sx, sy, tx, ty = self._pressPhysics.transform
		if abs(sx - 1.0) > 1e-5 or abs(sy - 1.0) > 1e-5 or abs(tx) > 1e-4 or abs(ty) > 1e-4:
			cx, cy = rect.center().x(), rect.center().y()
			painter.translate(cx + tx, cy + ty)
			painter.scale(sx, sy)
			painter.translate(-cx, -cy)
		inner = rect.adjusted(5.0, 5.0, -5.0, -5.0)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(self._color)
		painter.drawEllipse(inner)
		sheen = QLinearGradient(inner.topLeft(), inner.bottomRight())
		sheen.setColorAt(0.0, QColor(255, 255, 255, 105))
		sheen.setColorAt(0.45, QColor(255, 255, 255, 0))
		sheen.setColorAt(1.0, QColor(0, 0, 0, 55))
		painter.setBrush(sheen)
		painter.setPen(QPen(QColor(255, 255, 255, 80), 1.0))
		painter.drawEllipse(inner.adjusted(0.5, 0.5, -0.5, -0.5))
		if self.isChecked():
			ring = self.palette().color(QPalette.ColorRole.Highlight)
			if not ring.isValid():
				ring = QColor('#36c6ff')
			ring.setAlpha(235)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(ring, 2.2))
			painter.drawEllipse(rect.adjusted(2.0, 2.0, -2.0, -2.0))
		if self.hasFocus():
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(QColor(255, 255, 255, 210), 1.5))
			painter.drawEllipse(rect.adjusted(0.9, 0.9, -0.9, -0.9))
		painter.end()


class GlassSparkline(_GlassMixin, QWidget):
	"""A glass card with an area sparkline drawn from a list of values."""

	def __init__(self, values=(), parent=None, glass=DEFAULT_GLASS, radius=14, line_color=None, fill=True, dots=True,
				 squircle=None):
		super().__init__(parent)
		self._values = [float(v) for v in values]
		self._lineColor = QColor(line_color) if line_color is not None else None
		self._fill = bool(fill)
		self._dots = bool(dots)
		self.setMinimumHeight(56)
		self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
		self.configureGlass(glass, radius, squircle)

	def values(self):
		return list(self._values)

	def setValues(self, values):
		self._values = [float(v) for v in values]
		self.update()
		return self

	def setLineColor(self, color):
		self._lineColor = QColor(color) if color is not None else None
		self.update()
		return self

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		values = self._values
		rect = QRectF(self.rect()).adjusted(12.0, 10.0, -12.0, -10.0)
		if len(values) >= 2 and rect.width() >= 2.0 and rect.height() >= 2.0:
			low, high = min(values), max(values)
			span = high - low
			if span < 1e-9:
				span = 1.0
			else:
				low -= span * 0.12
				span = (high - low) + (high - low) * 0.12
			step = rect.width() / (len(values) - 1)
			points = []
			for i, value in enumerate(values):
				x = rect.left() + i * step
				y = rect.bottom() - ((value - low) / span) * rect.height()
				points.append(QPointF(x, y))
			line = self._lineColor
			if line is None:
				line = self.palette().color(QPalette.ColorRole.Highlight)
			if not line.isValid():
				line = QColor('#36c6ff')
			if self._fill:
				area = QPainterPath()
				area.moveTo(points[0].x(), rect.bottom())
				area.lineTo(points[0])
				for point in points[1:]:
					area.lineTo(point)
				area.lineTo(points[-1].x(), rect.bottom())
				area.closeSubpath()
				gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
				top = QColor(line)
				top.setAlpha(100)
				bottom = QColor(line)
				bottom.setAlpha(8)
				gradient.setColorAt(0.0, top)
				gradient.setColorAt(1.0, bottom)
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(gradient)
				painter.drawPath(area)
			path = QPainterPath()
			path.moveTo(points[0])
			for point in points[1:]:
				path.lineTo(point)
			pen_color = QColor(line)
			pen_color.setAlpha(245)
			painter.setPen(QPen(pen_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.drawPath(path)
			if self._dots:
				for point in (points[0], points[-1]):
					painter.setPen(QPen(QColor(255, 255, 255, 220), 1.4))
					painter.setBrush(line)
					painter.drawEllipse(point, 3.4, 3.4)
		painter.end()


class GlassStatTile(_GlassMixin, QFrame):
	"""A glass tile showing a label, big value, optional unit/note and optional sparkline."""

	def __init__(self, title, value='', unit='', subtitle='', values=None, parent=None, glass=DEFAULT_GLASS, radius=20,
				 squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		layout = QVBoxLayout(self)
		layout.setContentsMargins(16, 14, 16, 14)
		layout.setSpacing(3)
		self.titleLabel = _textLabel(self, title, 12, QFont.Weight.DemiBold, .72)
		layout.addWidget(self.titleLabel)
		valueRow = QHBoxLayout()
		valueRow.setContentsMargins(0, 0, 0, 0)
		valueRow.setSpacing(5)
		self.valueLabel = _textLabel(self, value, 27, QFont.Weight.Bold)
		valueRow.addWidget(self.valueLabel)
		self.unitLabel = _textLabel(self, unit, 12, QFont.Weight.Medium, .72)
		valueRow.addWidget(self.unitLabel, 0, Qt.AlignmentFlag.AlignBottom)
		valueRow.addStretch(1)
		layout.addLayout(valueRow)
		self.subtitleLabel = _textLabel(self, subtitle, 12, QFont.Weight.Medium, .68)
		self.subtitleLabel.setWordWrap(True)
		self.subtitleLabel.setVisible(bool(subtitle))
		layout.addWidget(self.subtitleLabel)
		self.sparkline = None
		self._values = None
		self._layout = layout
		if values is not None:
			self.setValues(values)

	def setValue(self, value, unit=None):
		self.valueLabel.setText(str(value))
		if unit is not None:
			self.unitLabel.setText(str(unit))

	def setSubtitle(self, subtitle):
		self.subtitleLabel.setText(str(subtitle))
		self.subtitleLabel.setVisible(bool(subtitle))

	def setValues(self, values):
		self._values = [float(v) for v in values]
		if self.sparkline is None:
			self.sparkline = GlassSparkline(self._values, self, glass='off', radius=0)
			self.sparkline.setFixedHeight(40)
			self._layout.addWidget(self.sparkline)
		else:
			self.sparkline.setValues(self._values)


class GlassWeatherTile(GlassStatTile):
	"""A stat tile shaped for a place and temperature with an optional condition line."""

	def __init__(self, place, temperature, condition='', values=None, parent=None, glass=DEFAULT_GLASS, radius=20,
				 squircle=None):
		super().__init__(place, temperature, '', condition, values, parent, glass, radius, squircle)


class GlassSettingsRow(_GlassMixin, QFrame):
	"""A settings row: title, optional detail and a trailing control.

	On its own it is a glass card; inside a `GlassSettingsGroup` it is a plain row of the group's inset list.
	"""

	_rim = True

	def __init__(self, title, detail='', control=None, parent=None, glass=DEFAULT_GLASS, radius=14, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._rowGlass = _glassValue(glass)
		self._grouped = False
		self.configureGlass(glass, radius, squircle)
		self._layout = QHBoxLayout(self)
		self._layout.setContentsMargins(16, 9, 14, 9)
		self._layout.setSpacing(12)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(1)
		self.titleLabel = _textLabel(self, title, 13, QFont.Weight.Normal)
		textLayout.addWidget(self.titleLabel)
		self.detailLabel = _textLabel(self, detail, 11, QFont.Weight.Normal, .6)
		self.detailLabel.setVisible(bool(detail))
		textLayout.addWidget(self.detailLabel)
		self._layout.addLayout(textLayout, 1)
		self.control = None
		if control is not None:
			self.setControl(control)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

	def isGrouped(self) -> bool:
		return self._grouped

	def setGrouped(self, grouped: bool):
		"""Drop the row's own glass face (a `GlassSettingsGroup` draws one face for all its rows)."""
		grouped = bool(grouped)
		if grouped == self._grouped:
			return self
		self._grouped = grouped
		self.setProperty('glass', 'off' if grouped else _glassValue(self._rowGlass))
		self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, not grouped)
		style = _ensureStyle(self)
		style.unpolish(self)
		style.polish(self)
		self.update()
		return self

	def setDetail(self, detail):
		self.detailLabel.setText(str(detail))
		self.detailLabel.setVisible(bool(detail))

	def setControl(self, control):
		if self.control is not None:
			self._layout.removeWidget(self.control)
			self.control.setParent(None)
		self.control = control
		if control is not None:
			if control.parentWidget() is None:
				control.setParent(self)
			self._layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
		return self


class _SettingsBody(_GlassMixin, QFrame):
	"""The rounded container of a settings group: one glass face, hairlines between the rows."""

	_rim = True

	def paintEvent(self, event):
		super().paintEvent(event)
		rows = [self.layout().itemAt(i).widget() for i in range(self.layout().count())]
		rows = [row for row in rows if row is not None and row.isVisible()]
		if len(rows) < 2:
			return
		painter = QPainter(self)
		painter.setPen(QPen(_role('separator', _isDark(self)), 1.0))
		for row in rows[:-1]:
			y = row.geometry().bottom() + 0.5
			margins = row.layout().contentsMargins() if row.layout() is not None else None
			left = row.geometry().left() + (margins.left() if margins is not None else 16)
			painter.drawLine(QPointF(left, y), QPointF(self.width() - 1.0, y))
		painter.end()


class GlassSettingsGroup(QWidget):
	"""A grouped inset list: an optional small header above one rounded container of settings rows.

		group = GlassSettingsGroup(parent, 'Appearance')
		group.addRow('Dark mode', 'Follow the system', GlassSwitch(checked=True))
		group.addRow('Accent', control=GlassComboBox())

	Rows are `GlassSettingsRow`s without a face of their own; hairline separators sit between them, inset from the
	left by the row padding.
	"""

	def __init__(self, parent=None, title='', glass=DEFAULT_GLASS, radius=14, squircle=None):
		super().__init__(parent)
		self._rows = []
		outer = QVBoxLayout(self)
		outer.setContentsMargins(0, 0, 0, 0)
		outer.setSpacing(6)
		self.headerLabel = _textLabel(self, title, 12, QFont.Weight.Medium, .6)
		self.headerLabel.setContentsMargins(16, 0, 0, 0)
		self.headerLabel.setVisible(bool(title))
		outer.addWidget(self.headerLabel)
		self._body = _SettingsBody(self)
		self._body.setFrameShape(QFrame.Shape.NoFrame)
		self._body.configureGlass(glass, radius, squircle)
		self._bodyLayout = QVBoxLayout(self._body)
		self._bodyLayout.setContentsMargins(0, 0, 0, 0)
		self._bodyLayout.setSpacing(0)
		outer.addWidget(self._body)
		outer.addStretch(1)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

	def setTitle(self, title: str):
		self.headerLabel.setText(str(title))
		self.headerLabel.setVisible(bool(title))
		return self

	def title(self) -> str:
		return self.headerLabel.text()

	def rows(self):
		return list(self._rows)

	def add(self, row: 'GlassSettingsRow'):
		row.setGrouped(True)
		row.setMinimumHeight(44)
		self._rows.append(row)
		self._bodyLayout.addWidget(row)
		self._body.update()
		return row

	def addRow(self, title, detail='', control=None) -> 'GlassSettingsRow':
		return self.add(GlassSettingsRow(title, detail, control, self._body))


class GlassToast(GlassNotification):
	"""A notification toast with an optional auto-dismiss timer."""

	def __init__(self, message, parent=None, title='', duration=3000, glass=DEFAULT_GLASS, radius=16, squircle=None):
		super().__init__(title or message, message if title else '', parent, glass, radius, squircle)
		self._duration = int(duration or 0)
		self._timer = QTimer(self)
		self._timer.setSingleShot(True)
		self._timer.timeout.connect(self.dismiss)

	def setDuration(self, duration: int):
		self._duration = int(duration or 0)
		if self._duration > 0 and self.isVisible():
			self._timer.start(self._duration)
		else:
			self._timer.stop()
		return self

	def showEvent(self, event):
		super().showEvent(event)
		if self._duration > 0 and not self._timer.isActive():
			self._timer.start(self._duration)

	def dismiss(self):
		self._timer.stop()
		super().dismiss()


GlassToggle = GlassSwitch
GlassActivityIndicator = GlassSpinner
GlassPill = GlassBadge
GlassContextMenu = GlassMenu
GlassModal = GlassDialog
GlassChart = GlassSparkline
