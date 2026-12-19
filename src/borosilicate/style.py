"""Experimental style/QSS integration: `GlassStyle`, a `QProxyStyle` that paints glass behind widgets.

Mark a widget with a dynamic property `glass` holding a glass spec (a string or mapping, as `borosilicate.decode`
takes) and install the style::

    app.setStyle(GlassStyle())
    card = MyCard()                       # a child of a painted parent
    card.setProperty('glass', 'liquid')

When Qt asks the style to paint the widget's background through `QStyle.PE_Widget` -- plain `QWidget` / `QFrame`
widgets do when `WA_StyledBackground` is set (the style's `polish` sets it for widgets that have `glass`) -- the style
captures the parent behind the widget (hiding the widget for the grab), builds a glass face with the CPU tier and draws
it in place of the base style's background. The widget's content and children are drawn on top as usual.

Style sheets can select those widgets on the property, e.g. ``*[glass="liquid"] QLabel { color: white; }``; the glass
background itself comes from the property plus this style, because Qt style sheets cannot add an effect or run a
shader. Two optional dynamic properties tune it per widget: `glassRadius` (float, default the style's `radius`) and
`glassSquircle` (bool, default the style's `squircle`).

Notes and limits (experimental):

* Install the style on the application (`app.setStyle(GlassStyle())`) when style sheets are in use. Setting the style
  on one widget under a parent style sheet is not supported: Qt's style proxy stacking breaks there.
* Only widgets whose background goes through the style's `PE_Widget` hook are painted with glass. `QWidget` and
  `QFrame` do when `WA_StyledBackground` is set (the style's `polish` sets it for widgets that have `glass`; put the
  property on before the widget is shown) or a style sheet paints the background; controls that draw their own
  background in their own primitives (`QLabel`, `QPushButton`, `QLineEdit`, ...) do not, so use a glass container
  behind them.
* A top-level widget (a menu, popup or toolbar window) has no parent to capture; it is painted normally.
* The parent is grabbed and the face rebuilt on every repaint of the widget, so this is for static panels, not
  per-frame animation. Use `GlassView` (GPU) or `GlassEffect` with a fixed backdrop image instead.
"""
from __future__ import annotations

import warnings

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtWidgets import QProxyStyle, QStyle, QWidget

from . import model
from .widgets import arrayToImage, imageToArray

__all__ = ('GlassStyle',)

_GLASS_OFF = (None, False, '', 'off', 'none', 'false')


class GlassStyle(QProxyStyle):
	"""A `QProxyStyle` that paints a glass face behind widgets whose dynamic property `glass` is set.

	Args:
		base: optional base style (default: the application style, as `QProxyStyle()` uses).
		radius: default corner radius in logical pixels for glass widgets (default 16).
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
		self._drawing = False

	def polish(self, widget):
		super().polish(widget)
		if isinstance(widget, QWidget) and widget.property('glass') not in _GLASS_OFF:
			widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

	def drawPrimitive(self, element, option, painter, widget=None):
		if element == QStyle.PrimitiveElement.PE_Widget and widget is not None and not self._drawing:
			self._drawing = True   # a nested grab must not recurse into another glass widget's background
			try:
				handled = self._drawGlass(widget, painter)
			finally:
				self._drawing = False
			if handled:
				return
		return super().drawPrimitive(element, option, painter, widget)

	def _warnOnce(self, key: str, message: str):
		if key not in self._warned:
			self._warned.add(key)
			warnings.warn(message, RuntimeWarning, stacklevel=4)

	def _drawGlass(self, widget: QWidget, painter) -> bool:
		spec = widget.property('glass')
		if spec in _GLASS_OFF:
			return False
		try:
			glass = model.decode(spec)
		except (TypeError, ValueError) as error:
			self._warnOnce(f'decode:{error}', f'GlassStyle: widget {widget.objectName() or type(widget).__name__!r} has an '
			                                    f'invalid glass property ({error}); painting normally')
			return False
		if glass is None:
			return False
		parent = widget.parentWidget()
		if parent is None or widget.width() < 1 or widget.height() < 1:
			return False
		try:
			dpr = float(painter.device().devicePixelRatioF())
		except Exception:  # noqa: BLE001 - fall back to the widget's own ratio
			dpr = float(widget.devicePixelRatioF() or 1.0)
		if not dpr > 0:
			dpr = 1.0
		was = widget.isVisible()
		widget.setVisible(False)
		try:
			grabbed = parent.grab(QRect(widget.pos(), widget.size()))
		finally:
			if was:
				widget.setVisible(True)
		image = grabbed.toImage()
		w, h = max(1, int(round(widget.width() * dpr))), max(1, int(round(widget.height() * dpr)))
		if image.width() != w or image.height() != h:
			image = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		radius = widget.property('glassRadius')
		radius = self.radius if radius in (None, '') else float(radius)
		squircle = widget.property('glassSquircle')
		squircle = self.squircle if squircle in (None, '') else bool(squircle)
		face = model.render(imageToArray(image), 0, 0, w, h, radius * dpr, glass, squircle)
		painter.save()
		painter.drawImage(QRectF(0.0, 0.0, widget.width(), widget.height()), arrayToImage(face))
		painter.restore()
		return True
