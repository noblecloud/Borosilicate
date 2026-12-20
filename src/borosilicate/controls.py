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

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGroupBox,
							   QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QProgressBar, QPushButton,
							   QRadioButton, QSizePolicy, QSlider, QStyle, QTabWidget, QToolBar, QToolButton,
							   QVBoxLayout, QWidget)

from .style import GlassStyle

__all__ = ('DEFAULT_GLASS', 'GlassPushButton', 'GlassToolButton', 'GlassLineEdit', 'GlassSearchField', 'GlassComboBox',
           'GlassCheckBox', 'GlassRadioButton', 'GlassSlider', 'GlassProgressBar', 'GlassTabWidget', 'GlassMenu',
           'GlassContextMenu', 'GlassPopover', 'GlassDialog', 'GlassModal', 'GlassToolBar', 'GlassGroupBox',
           'GlassListWidget', 'GlassListRow', 'GlassSidebar', 'GlassSwitch', 'GlassToggle', 'GlassSegmentedControl',
           'GlassSpinner', 'GlassActivityIndicator', 'GlassBadge', 'GlassPill', 'GlassNotification', 'GlassToast',
           'GlassMediaControls', 'GlassCard', 'GlassTooltip', 'GlassSettingsRow', 'GlassColorSwatch',
           'GlassSparkline', 'GlassChart', 'GlassStatTile', 'GlassWeatherTile')

#: Default spec for wrapper controls: clear thin glass.
DEFAULT_GLASS = {'style': 'liquid', 'look': 'thin'}

_LOCAL_STYLE: GlassStyle | None = None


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
    size = 18
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = widget.palette().color(QPalette.ColorRole.Text)
    if not color.isValid():
        color = QColor('#1d1238')
    painter.setPen(QPen(color, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(4.8, 4.8), QPointF(13.2, 13.2))
    painter.drawLine(QPointF(13.2, 4.8), QPointF(4.8, 13.2))
    painter.end()
    return QIcon(pixmap)


class _GlassMixin:
	def configureGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None):
		_configure(self, glass, radius, squircle)
		return self

	def setGlass(self, glass=DEFAULT_GLASS, radius=None, squircle=None):
		_reapply(self, glass, radius, squircle)
		return self


# --- standard widgets ---------------------------------------------------------------------------------------------

class GlassPushButton(_GlassMixin, QPushButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassToolButton(_GlassMixin, QToolButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassLineEdit(_GlassMixin, QLineEdit):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)

	def sizeHint(self) -> QSize:
		hint = super().sizeHint()
		return QSize(max(hint.width(), 180), max(hint.height(), 36))


class GlassSearchField(_GlassMixin, QLineEdit):
	"""A glass line edit with a leading magnifier, placeholder and a clear button."""

	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		if not self.placeholderText():
			self.setPlaceholderText('Search')
		self.setClearButtonEnabled(True)
		self.setTextMargins(34, 0, 2, 0)
		self.configureGlass(glass, radius, squircle)

	def sizeHint(self) -> QSize:
		hint = super().sizeHint()
		return QSize(max(hint.width(), 240), max(hint.height(), 36))

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		color = self.palette().color(QPalette.ColorRole.PlaceholderText)
		if not color.isValid():
			color = self.palette().color(QPalette.ColorRole.Text)
		if not self.isEnabled():
			color.setAlpha(110)
		else:
			color.setAlpha(190)
		pen = QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
		painter.setPen(pen)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		cx, cy = 17.0, self.height() / 2.0
		s = 5.2
		painter.drawEllipse(QRectF(cx - s, cy - s - 0.8, 2 * s, 2 * s))
		painter.drawLine(QRectF(cx + s * 0.65, cy + s * 0.65 - 0.8, 2.6, 2.2).topLeft(),
						 QRectF(cx + s * 0.65, cy + s * 0.65 - 0.8, 2.6, 2.2).bottomRight())
		painter.end()


class GlassComboBox(_GlassMixin, QComboBox):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassCheckBox(_GlassMixin, QCheckBox):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassRadioButton(_GlassMixin, QRadioButton):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassSlider(_GlassMixin, QSlider):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


class GlassProgressBar(_GlassMixin, QProgressBar):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=None, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)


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
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=14, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.configureGlass(glass, radius, squircle)


class GlassToolBar(_GlassMixin, QToolBar):
	def __init__(self, *args, glass=DEFAULT_GLASS, radius=16, squircle=None, **kwargs):
		super().__init__(*args, **kwargs)
		self.configureGlass(glass, radius, squircle)

	def _styleToolButton(self, child):
		if isinstance(child, QToolButton) and child.property('glass') in (None, False, '', 'off', 'none', 'false'):
			child.setProperty('glass', _glassValue(self.property('glass')))
			raw_radius = self.property('glassRadius')
			if raw_radius not in (None, ''):
				try:
					child.setProperty('glassRadius', max(8.0, min(14.0, float(raw_radius) * 0.6)))
				except (TypeError, ValueError):
					pass
			_ensureStyle(child)
			child.update()

	def childEvent(self, event):
		super().childEvent(event)
		if event.type() == QEvent.Type.ChildAdded:
			self._styleToolButton(event.child())

	def addAction(self, *args, **kwargs):
		result = super().addAction(*args, **kwargs)
		for child in self.findChildren(QToolButton):
			self._styleToolButton(child)
		return result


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
	"""An in-window glass panel usable as a popover or small modal card."""

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=20, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)


class GlassDialog(_GlassMixin, QDialog):
	"""A glass dialog. Frameless and translucent by default so its rounded corners show the window behind it."""

	def __init__(self, parent=None, title='', glass=DEFAULT_GLASS, radius=24, squircle=None, frameless=True):
		super().__init__(parent)
		if frameless:
			self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setProperty('_glassSelfPaint', True)
		if title:
			self.setWindowTitle(title)
		self.configureGlass(glass, radius, squircle)

	def paintEvent(self, event):
		painter = QPainter(self)
		style = self.style()
		if isinstance(style, GlassStyle):
			style.paintWidgetGlass(self, painter)
		painter.end()
		super().paintEvent(event)


class GlassListRow(_GlassMixin, QFrame):
	"""A selectable row that shows a glass pill when selected. Emits `clicked` on a left click."""

	clicked = Signal()

	def __init__(self, parent=None, selected=False, glass=DEFAULT_GLASS, radius=12, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._rowGlass = _glassValue(glass)
		self._rowSquircle = squircle
		self._selected = bool(selected)
		self.setProperty('glassRadius', float(radius))
		if squircle is not None:
			self.setProperty('glassSquircle', bool(squircle))
		self.setProperty('glass', self._rowGlass if self._selected else 'off')
		_ensureStyle(self)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

	def isSelected(self) -> bool:
		return self._selected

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
		if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
			self.clicked.emit()
			event.accept()
			return
		super().mouseReleaseEvent(event)


class GlassSwitch(_GlassMixin, QAbstractButton):
	"""A glass track with a sliding knob. Checkable, toggled(bool) works like any button."""

	def __init__(self, parent=None, checked=False, glass=DEFAULT_GLASS, radius=None, squircle=None):
		super().__init__(parent)
		self.setCheckable(True)
		self.setChecked(bool(checked))
		self.setFixedSize(52, 30)
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self.configureGlass(glass, radius if radius is not None else 15, squircle)

	def sizeHint(self) -> QSize:
		return QSize(52, 30)

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		w, h = self.width(), self.height()
		if self.isChecked():
			tint = self.palette().color(QPalette.ColorRole.Highlight)
			if not tint.isValid():
				tint = QColor('#36c6ff')
			tint.setAlpha(125)
		else:
			tint = QColor(18, 20, 30, 105)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(tint)
		painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0), h / 2.0 - 1.0, h / 2.0 - 1.0)
		d = max(12.0, h - 6.0)
		x = w - d - 3.0 if self.isChecked() else 3.0
		y = (h - d) / 2.0
		if self.isDown():
			y += 0.6
		shadow = QColor(0, 0, 0, 70)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(shadow)
		painter.drawEllipse(QRectF(x, y + 1.6, d, d))
		gradient = QLinearGradient(x, y, x, y + d)
		gradient.setColorAt(0.0, QColor(255, 255, 255, 255))
		gradient.setColorAt(1.0, QColor(226, 232, 240, 255))
		painter.setBrush(gradient)
		painter.setPen(QPen(QColor(255, 255, 255, 150), 1.0))
		painter.drawEllipse(QRectF(x, y, d, d))
		if self.hasFocus():
			ring = self.palette().color(QPalette.ColorRole.Highlight)
			ring.setAlpha(220)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(ring, 1.8))
			painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.2, 1.2, -1.2, -1.2), h / 2.0, h / 2.0)
		painter.end()


GlassToggle = GlassSwitch


class GlassSegmentedControl(_GlassMixin, QWidget):
	"""A glass capsule containing equal-width text segments; one segment is the raised glass pill."""

	currentChanged = Signal(int)

	def __init__(self, segments=(), current=0, parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None):
		super().__init__(parent)
		self._segments = [str(s) for s in segments]
		n = len(self._segments)
		self._current = max(0, min(int(current), n - 1)) if n else 0
		self._hover = -1
		self.setMouseTracking(True)
		self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
		self.setMinimumHeight(36)
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self.configureGlass(glass, radius, squircle)

	def segments(self):
		return list(self._segments)

	def currentIndex(self) -> int:
		return self._current

	def setCurrentIndex(self, index: int):
		if not self._segments:
			return
		index = max(0, min(int(index), len(self._segments) - 1))
		if index == self._current:
			return
		self._current = index
		self.currentChanged.emit(index)
		self.update()

	def sizeHint(self) -> QSize:
		metrics = self.fontMetrics()
		width = sum(max(74, metrics.horizontalAdvance(s) + 40) for s in self._segments) if self._segments else 160
		return QSize(width, 36)

	def _indexAt(self, x: float) -> int:
		n = len(self._segments)
		if n < 1 or self.width() < 1:
			return -1
		return max(0, min(n - 1, int(x / (self.width() / n))))

	def paintEvent(self, event):
		super().paintEvent(event)
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		n = len(self._segments)
		if n < 1:
			painter.end()
			return
		rect = QRectF(self.rect())
		segW = rect.width() / n
		accent = self.palette().color(QPalette.ColorRole.Text)
		if not accent.isValid():
			accent = QColor('#ffffff')
		for i, label in enumerate(self._segments):
			seg = QRectF(i * segW, 0.0, segW, rect.height())
			pill = seg.adjusted(3.0, 3.0, -3.0, -3.0)
			radius = min(pill.height() / 2.0, pill.width() / 2.0)
			if i == self._current:
				painter.setPen(QPen(QColor(255, 255, 255, 160), 1.0))
				painter.setBrush(QColor(255, 255, 255, 78))
				painter.drawRoundedRect(pill, radius, radius)
			elif i == self._hover:
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(QColor(255, 255, 255, 34))
				painter.drawRoundedRect(pill, radius, radius)
			if i > 0 and i - 1 != self._current and i != self._current:
				divider = QColor(255, 255, 255, 90)
				painter.setPen(QPen(divider, 1.0))
				painter.drawLine(QRectF(seg.left(), 9.0, 0.0, rect.height() - 18.0).topLeft(),
								 QRectF(seg.left(), 9.0, 0.0, rect.height() - 18.0).bottomLeft())
			font = QFont(self.font())
			font.setWeight(QFont.Weight.DemiBold if i == self._current else QFont.Weight.Medium)
			painter.setFont(font)
			color = QColor(accent)
			color.setAlpha(255 if i == self._current else 185)
			painter.setPen(color)
			painter.drawText(seg, int(Qt.AlignmentFlag.AlignCenter), label)
		if self.hasFocus():
			ring = self.palette().color(QPalette.ColorRole.Highlight)
			ring.setAlpha(220)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(ring, 1.8))
			painter.drawRoundedRect(rect.adjusted(1.2, 1.2, -1.2, -1.2), rect.height() / 2.0, rect.height() / 2.0)
		painter.end()

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			index = self._indexAt(event.position().x())
			if index >= 0:
				self.setCurrentIndex(index)
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		index = self._indexAt(event.position().x())
		if index != self._hover:
			self._hover = index
			self.update()
		super().mouseMoveEvent(event)

	def leaveEvent(self, event):
		if self._hover != -1:
			self._hover = -1
			self.update()
		super().leaveEvent(event)

	def keyPressEvent(self, event):
		if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self._segments:
			step = -1 if event.key() == Qt.Key.Key_Left else 1
			self.setCurrentIndex((self._current + step) % len(self._segments))
			event.accept()
			return
		super().keyPressEvent(event)


class GlassSpinner(_GlassMixin, QWidget):
	"""A glass disc with a rotating arc for activity/loading states."""

	def __init__(self, parent=None, size=28, glass=DEFAULT_GLASS, radius=None, squircle=False):
		super().__init__(parent)
		size = int(size)
		self.setFixedSize(size, size)
		self._angle = 0
		self._timer = QTimer(self)
		self._timer.setInterval(40)
		self._timer.timeout.connect(self.advance)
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
		self._angle = (self._angle + 12) % 360
		self.update()

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		r = QRectF(self.rect()).adjusted(4.0, 4.0, -4.0, -4.0)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		track = self.palette().color(QPalette.ColorRole.Text)
		track.setAlpha(65)
		arc = self.palette().color(QPalette.ColorRole.Highlight)
		if not arc.isValid():
			arc = QColor(255, 255, 255)
		arc.setAlpha(235)
		painter.setPen(QPen(track, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
		painter.drawEllipse(r)
		painter.setPen(QPen(arc, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
		painter.drawArc(r, int(self._angle * 16), int(-100 * 16))
		painter.end()


GlassActivityIndicator = GlassSpinner


class GlassBadge(_GlassMixin, QWidget):
	"""A compact glass capsule for counts or short labels."""

	def __init__(self, text='', parent=None, glass=DEFAULT_GLASS, radius=None, squircle=None):
		super().__init__(parent)
		self._text = str(text)
		self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
		self.configureGlass(glass, radius, squircle)
		self._syncSize()

	def text(self) -> str:
		return self._text

	def setText(self, text: str):
		self._text = str(text)
		self._syncSize()
		self.update()

	def _syncSize(self):
		metrics = self.fontMetrics()
		width = max(22, metrics.horizontalAdvance(self._text) + 16)
		height = max(20, metrics.height() + 6)
		self.setFixedSize(width, height)

	def sizeHint(self) -> QSize:
		return QSize(self.width(), self.height())

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		font = QFont(self.font())
		font.setWeight(QFont.Weight.DemiBold)
		painter.setFont(font)
		color = self.palette().color(QPalette.ColorRole.Text)
		painter.setPen(color)
		painter.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), self._text)
		painter.end()


class GlassNotification(_GlassMixin, QFrame):
	"""A glass notification card with a title, optional message and close button."""

	dismissed = Signal()

	def __init__(self, title, message='', parent=None, glass=DEFAULT_GLASS, radius=18, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(16, 12, 12, 12)
		layout.setSpacing(10)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(2)
		self.titleLabel = QLabel(str(title), self)
		titleFont = QFont(self.titleLabel.font())
		titleFont.setWeight(QFont.Weight.DemiBold)
		self.titleLabel.setFont(titleFont)
		textLayout.addWidget(self.titleLabel)
		self.messageLabel = QLabel(str(message), self)
		self.messageLabel.setWordWrap(True)
		self.messageLabel.setVisible(bool(message))
		textLayout.addWidget(self.messageLabel)
		layout.addLayout(textLayout, 1)
		self.closeButton = GlassToolButton(self)
		self.closeButton.setIcon(_closeIcon(self))
		self.closeButton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
		self.closeButton.setFixedSize(28, 28)
		self.closeButton.setProperty('glassRadius', 14)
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
		button.setFixedSize(38, 34)
		button.setProperty('glassRadius', 17)
		return button

	def _onPlayToggled(self, playing: bool):
		icon = QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay
		self.playButton.setIcon(self.style().standardIcon(icon))
		self.playButton.setToolTip('Pause' if playing else 'Play')
		self.playToggled.emit(playing)

	def sizeHint(self) -> QSize:
		return QSize(420, 52)


def _textLabel(parent, text, size=13, weight=QFont.Weight.Medium, alpha=1.0):
	label = QLabel(str(text), parent)
	font = QFont(label.font())
	font.setPixelSize(int(size))
	font.setWeight(weight)
	label.setFont(font)
	palette = label.palette()
	color = palette.color(QPalette.ColorRole.Text)
	color.setAlphaF(max(0.0, min(1.0, float(alpha))))
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	label.setPalette(palette)
	return label


class GlassCard(_GlassMixin, QFrame):
	"""A glass card container with a padded vertical layout and an optional title."""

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
			self.titleLabel = _textLabel(self, title, 15, QFont.Weight.DemiBold)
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

	def __init__(self, parent=None, glass=DEFAULT_GLASS, radius=20, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		self._layout = QVBoxLayout(self)
		self._layout.setContentsMargins(10, 10, 10, 10)
		self._layout.setSpacing(6)
		self._rows = []
		self._current = -1

	def rows(self):
		return list(self._rows)

	def currentIndex(self) -> int:
		return self._current

	def addRow(self, text, subtitle='', badge=None, selected=False):
		index = len(self._rows)
		row = GlassListRow(self, selected=False, radius=12)
		rowLayout = QHBoxLayout(row)
		rowLayout.setContentsMargins(12, 8, 12, 8)
		rowLayout.setSpacing(10)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(1)
		title = _textLabel(row, text, 14, QFont.Weight.DemiBold)
		textLayout.addWidget(title)
		if subtitle:
			detail = _textLabel(row, subtitle, 12, QFont.Weight.Medium, .68)
			textLayout.addWidget(detail)
		rowLayout.addLayout(textLayout, 1)
		if badge is not None:
			pill = GlassBadge(str(badge), row)
			rowLayout.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
		self._rows.append(row)
		row.clicked.connect(lambda i=index: self.setCurrentIndex(i))
		self._layout.addWidget(row)
		if selected:
			self.setCurrentIndex(index)
		return row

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


class GlassTooltip(_GlassMixin, QWidget):
	"""A glass tooltip window with a single text line."""

	def __init__(self, text='', parent=None, glass=DEFAULT_GLASS, radius=10, squircle=None):
		super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.setProperty('_glassSelfPaint', True)
		layout = QHBoxLayout(self)
		layout.setContentsMargins(12, 7, 12, 7)
		layout.setSpacing(0)
		self.label = _textLabel(self, text, 12, QFont.Weight.Medium)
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


class GlassColorSwatch(_GlassMixin, QAbstractButton):
	"""A circular glass swatch filled with a colour; checkable for selection."""

	colorChanged = Signal(QColor)

	def __init__(self, color='#4aa8ff', parent=None, size=34, selected=False, glass=DEFAULT_GLASS, radius=None,
				 squircle=False):
		super().__init__(parent)
		self._color = QColor(color)
		self.setCheckable(True)
		self.setChecked(bool(selected))
		self.setFixedSize(int(size), int(size))
		self.setCursor(Qt.CursorShape.PointingHandCursor)
		self.setToolTip(self._color.name())
		self.configureGlass(glass, radius if radius is not None else size / 2.0, squircle)

	def color(self) -> QColor:
		return QColor(self._color)

	def setColor(self, color):
		candidate = QColor(color)
		if not candidate.isValid():
			raise ValueError(f'invalid colour {color!r}')
		self._color = candidate
		self.setToolTip(candidate.name())
		self.colorChanged.emit(self.color())
		self.update()
		return self

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		rect = QRectF(self.rect())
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
	"""A glass settings row with a title, optional detail and a trailing control."""

	def __init__(self, title, detail='', control=None, parent=None, glass=DEFAULT_GLASS, radius=14, squircle=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self.configureGlass(glass, radius, squircle)
		self._layout = QHBoxLayout(self)
		self._layout.setContentsMargins(14, 10, 12, 10)
		self._layout.setSpacing(12)
		textLayout = QVBoxLayout()
		textLayout.setContentsMargins(0, 0, 0, 0)
		textLayout.setSpacing(1)
		self.titleLabel = _textLabel(self, title, 14, QFont.Weight.DemiBold)
		textLayout.addWidget(self.titleLabel)
		self.detailLabel = _textLabel(self, detail, 12, QFont.Weight.Medium, .66)
		self.detailLabel.setVisible(bool(detail))
		textLayout.addWidget(self.detailLabel)
		self._layout.addLayout(textLayout, 1)
		self.control = None
		if control is not None:
			self.setControl(control)
		self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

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
