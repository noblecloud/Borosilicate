"""Small painters shared by the selection and value controls: a soft contact shadow, the keyboard focus halo, a
raised knob and a check mark. Colours come from `palette` roles; nothing here knows about a particular widget."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QConicalGradient, QColor, QLinearGradient, QPainter, QPainterPath, QPen

from .palette import accent, isDark, role, withAlpha

__all__ = ('softShadow', 'focusHalo', 'raisedKnob', 'checkPath', 'dimmed', 'roundedPath', 'specularRim')


def roundedPath(rect: QRectF, radius: float, squircle: bool = False, steps: int = 24) -> QPainterPath:
	"""The outline the glass face is cut to (`model.roundedRectDistance`), so a rim, hairline or halo drawn on it
	lies exactly on the face's edge. A squircle corner is the superellipse |x|^4 + |y|^4 = R^4 with R = 1.25 radius
	(capped at half the short side); a radius of half the short side or more is a plain circle or capsule."""
	r = QRectF(rect)
	short = min(r.width(), r.height())
	radius = max(0.0, min(float(radius), short / 2.0))
	path = QPainterPath()
	if not squircle or radius <= 0.0 or radius >= short / 2.0 - 1e-6:
		path.addRoundedRect(r, radius, radius)
		return path
	R = min(radius * 1.25, short / 2.0)
	corners = ((r.right() - R, r.top() + R, 1, -1, 0.0), (r.right() - R, r.bottom() - R, 1, 1, 0.0),
			   (r.left() + R, r.bottom() - R, -1, 1, 0.0), (r.left() + R, r.top() + R, -1, -1, 0.0))
	first = True
	# clockwise from the top edge: each corner runs from its vertical tangent point to its horizontal one or back
	order = ((0, False), (1, True), (2, False), (3, True))
	for (cx, cy, sx, sy, _), (_, flip) in zip(corners, order):
		for i in range(steps + 1):
			t = (i / steps) * (math.pi / 2.0)
			if flip:
				t = math.pi / 2.0 - t
			# t = 0 sits on the horizontal edge (top/bottom), t = pi/2 on the vertical edge
			px = cx + sx * R * math.sin(t) ** 0.5
			py = cy + sy * R * math.cos(t) ** 0.5
			if first:
				path.moveTo(px, py)
				first = False
			else:
				path.lineTo(px, py)
	path.closeSubpath()
	return path


def specularRim(painter: QPainter, rect: QRectF, radius: float, strength: float = 1.0, light: float = 135.0,
				squircle: bool = False):
	"""The rim of a piece of liquid glass: a hairline that catches the light where the edge faces it (`light`, degrees,
	counter-clockwise from 3 o'clock; 135 is the top left) and again, weaker, on the opposite side where the light
	leaves the glass; dim between."""
	r = QRectF(rect).adjusted(0.6, 0.6, -0.6, -0.6)
	gradient = QConicalGradient(r.center(), light)
	a = lambda v: QColor(255, 255, 255, int(max(0.0, min(1.0, v * strength)) * 255))
	for stop, value in ((0.0, 0.95), (0.08, 0.7), (0.2, 0.16), (0.32, 0.1), (0.5, 0.55), (0.58, 0.35), (0.7, 0.1),
						(0.86, 0.16), (0.94, 0.7), (1.0, 0.95)):
		gradient.setColorAt(stop, a(value))
	painter.save()
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.setPen(QPen(QBrush(gradient), 1.2))
	painter.drawPath(roundedPath(r, max(0.0, radius - 0.6), squircle))
	painter.restore()


def dimmed(painter: QPainter, enabled: bool, level: float = 0.4):
	"""Paint the rest of a control at disabled opacity."""
	if not enabled:
		painter.setOpacity(painter.opacity() * level)


def softShadow(painter: QPainter, rect: QRectF, radius: float, color: QColor, blur: float = 8.0, dy: float = 2.0,
			   strength: float = 1.0):
	"""A blurred-looking contact shadow made of a few nested translucent rounded rects (no offscreen buffers)."""
	steps = 6
	painter.save()
	painter.setPen(Qt.PenStyle.NoPen)
	for i in range(steps):
		t = i / (steps - 1)
		grow = blur * 0.5 * (1.0 - t)
		shade = withAlpha(color, strength * (0.22 + 0.1 * t) / steps * 3.0)
		r = QRectF(rect).translated(0.0, dy).adjusted(-grow, -grow, grow, grow)
		rad = min(radius + grow, r.width() / 2.0, r.height() / 2.0)
		painter.setBrush(shade)
		painter.drawRoundedRect(r, rad, rad)
	painter.restore()


def focusHalo(painter: QPainter, widget, rect: QRectF, radius: float):
	"""A 3 px accent halo just outside `rect`, following its corner radius."""
	color = withAlpha(accent(widget), 0.5)
	r = QRectF(rect).adjusted(-1.5, -1.5, 1.5, 1.5)
	painter.save()
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.setPen(QPen(color, 3.0))
	rad = min(radius + 1.5, r.width() / 2.0, r.height() / 2.0)
	painter.drawRoundedRect(r, rad, rad)
	painter.restore()


def raisedKnob(painter: QPainter, rect: QRectF, dark: bool, lens: float = 0.0, radius: float | None = None,
			   faceAlpha: float = 1.0):
	"""A white capsule knob with a soft shadow and a hairline edge; `lens` (0..1) turns the face clear.

	Returns nothing; with `lens` at 1 only a faint rim and a sheen are left, so the glass lens drawn by the caller
	shows through."""
	rad = min(rect.width(), rect.height()) / 2.0 if radius is None else radius
	lens = max(0.0, min(1.0, lens))
	solid = (1.0 - 0.82 * lens) * faceAlpha
	softShadow(painter, rect, rad, role('shadow', dark), blur=8.0, dy=2.0, strength=1.5 * solid)
	top = withAlpha(role('knob', dark), solid)
	bottom = QColor(top)
	bottom = bottom.darker(106 if not dark else 112)
	bottom.setAlphaF(top.alphaF())
	gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
	gradient.setColorAt(0.0, top)
	gradient.setColorAt(1.0, bottom)
	painter.save()
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.setBrush(gradient)
	painter.setPen(QPen(withAlpha(role('tertiaryLabel', dark), 0.55 * (1.0 - 0.3 * lens)), 0.5))
	painter.drawRoundedRect(rect.adjusted(0.25, 0.25, -0.25, -0.25), rad, rad)
	if lens > 0.01:
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QColor(255, 255, 255, int(34 * lens)))
		painter.drawRoundedRect(rect, rad, rad)
		rim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
		rim.setColorAt(0.0, QColor(255, 255, 255, int(210 * lens)))
		rim.setColorAt(0.5, QColor(255, 255, 255, int(70 * lens)))
		rim.setColorAt(1.0, QColor(255, 255, 255, int(120 * lens)))
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.setPen(QPen(rim, 1.2))
		painter.drawRoundedRect(rect.adjusted(0.9, 0.9, -0.9, -0.9), rad, rad)
	painter.restore()


def checkPath(rect: QRectF, mixed: bool = False) -> QPainterPath:
	"""The check mark (or the mixed dash) centred in `rect`."""
	cx, cy = rect.center().x(), rect.center().y()
	s = min(rect.width(), rect.height())
	path = QPainterPath()
	if mixed:
		path.moveTo(cx - s * 0.23, cy)
		path.lineTo(cx + s * 0.23, cy)
	else:
		path.moveTo(cx - s * 0.24, cy + s * 0.01)
		path.lineTo(cx - s * 0.06, cy + s * 0.20)
		path.lineTo(cx + s * 0.26, cy - s * 0.20)
	return path
