"""Shared helpers for the examples: app boot, `--shot`, procedural backdrops and a few icons.

Nothing here is Borosilicate API; it keeps each example short. Backdrops are drawn with QPainter, so no image files
are needed.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QApplication

FONT = 'Inter'


def run(view, title: str, argv=None) -> int:
	"""Show `view`, or with `--shot PATH` write a 2x PNG and exit. `--cpu` forces the CPU tier."""
	return _run(view, title, argv)


def parse(argv=None):
	ap = argparse.ArgumentParser()
	ap.add_argument('--shot', metavar='PATH', help='render a PNG at 2x and exit')
	ap.add_argument('--cpu', action='store_true', help='use the CPU tier (the default for --shot, except merge)')
	ap.add_argument('--dark', action='store_true', help='dark wallpaper and dark appearance (examples that support it)')
	return ap.parse_args(argv)


def app(shot: bool):
	if shot:
		os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
		os.environ.setdefault('QT_SCALE_FACTOR', '2')
	return QApplication.instance() or QApplication(sys.argv[:1])


def _run(view, title, argv=None):
	o = parse(argv)
	view.setWindowTitle(title)
	if o.shot:
		view.grabImage(2.0).save(o.shot, 'PNG')
		print('wrote', o.shot)
		return 0
	view.show()
	return QApplication.instance().exec()


def font(size: float, weight=QFont.Weight.Medium, family=FONT) -> QFont:
	f = QFont(family)
	f.setPixelSize(int(round(size)))
	f.setWeight(weight)
	return f


def text(p: QPainter, x, y, s, size=14, weight=QFont.Weight.Medium, color='#fff', align='l', w=0, alpha=1.0,
         tracking=0.0, italic=False):
	"""Draw `s` with its baseline-centre at y (centre line), left/centre/right aligned at x (box width w)."""
	f = font(size, weight)
	f.setItalic(bool(italic))
	if tracking:
		f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
	p.setFont(f)
	c = QColor(color)
	c.setAlphaF(alpha * c.alphaF())
	p.setPen(c)
	flag = {'l': Qt.AlignmentFlag.AlignLeft, 'c': Qt.AlignmentFlag.AlignHCenter, 'r': Qt.AlignmentFlag.AlignRight}[align]
	h = size * 2
	if align == 'l':
		rect = QRectF(x, y - h / 2, w or 2000, h)
	elif align == 'c':
		rect = QRectF(x - (w or 2000) / 2, y - h / 2, w or 2000, h)
	else:
		rect = QRectF(x - (w or 2000), y - h / 2, w or 2000, h)
	p.drawText(rect, int(flag | Qt.AlignmentFlag.AlignVCenter), s)


def rgba(c, a=1.0):
	c = QColor(c)
	c.setAlphaF(a)
	return c


# --- backdrops ----------------------------------------------------------------------------------------------------

def canvas(w, h, scale=2):
	"""A QImage `scale` times the logical size and a painter on it (logical coordinates)."""
	img = QImage(int(w * scale), int(h * scale), QImage.Format.Format_ARGB32_Premultiplied)
	img.fill(Qt.GlobalColor.black)
	p = QPainter(img)
	p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
	p.scale(scale, scale)
	return img, p


def vgrad(p, rect, stops):
	g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
	for t, c in stops:
		g.setColorAt(t, QColor(c))
	p.fillRect(rect, g)


def glow(p, cx, cy, r, color, alpha=1.0):
	g = QRadialGradient(QPointF(cx, cy), r)
	c = QColor(color)
	c.setAlphaF(alpha)
	g.setColorAt(0, c)
	c2 = QColor(color)
	c2.setAlphaF(0)
	g.setColorAt(1, c2)
	p.setPen(Qt.PenStyle.NoPen)
	p.setBrush(g)
	p.drawEllipse(QPointF(cx, cy), r, r)


def blobs(w, h, base, spots, seed=0, scale=2):
	"""Soft colour blobs on a gradient: spots = [(x, y, r, colour, alpha)] as shares of the size."""
	img, p = canvas(w, h, scale)
	vgrad(p, QRectF(0, 0, w, h), base)
	for x, y, r, c, a in spots:
		glow(p, x * w, y * h, r * max(w, h), c, a)
	p.end()
	return img


def mountains(p, w, y0, layers, seed=1):
	"""Stylised ridge lines: layers = [(base y, amplitude, colour)] drawn back to front over width w."""
	rnd = random.Random(seed)
	for base, amp, col in layers:
		ph = [rnd.uniform(0, 6.28) for _ in range(4)]
		path = QPainterPath(QPointF(0, 2000))
		x = 0.0
		while x <= w + 8:
			y = base + amp * (0.5 * math.sin(x / 190 + ph[0]) + 0.3 * math.sin(x / 71 + ph[1]) + 0.2 * math.sin(x / 33 + ph[2]))
			path.lineTo(x, y)
			x += 8
		path.lineTo(w, 2000)
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(QColor(col))
		p.drawPath(path)


# --- icons (all drawn, none borrowed) -----------------------------------------------------------------------------

def _pen(p, color, width):
	p.setPen(QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	p.setBrush(Qt.BrushStyle.NoBrush)


def icon(p, name, cx, cy, s=20, color='#fff'):
	"""Draw a simple icon centred at (cx, cy) in a box of size s."""
	p.save()
	p.translate(cx, cy)
	k = s / 24.0
	p.scale(k, k)
	c = QColor(color)
	if name in ('play', 'pause', 'next', 'prev'):
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(c)
		tri = lambda x0, x1: p.drawPath(_rounded_tri(x0, x1))
		if name == 'play':
			tri(-6, 8)
		elif name == 'pause':
			p.drawRoundedRect(QRectF(-7, -9, 5, 18), 1.6, 1.6)
			p.drawRoundedRect(QRectF(2, -9, 5, 18), 1.6, 1.6)
		elif name == 'next':
			tri(-10, 2)
			p.drawRoundedRect(QRectF(5, -8, 3.4, 16), 1.5, 1.5)
		else:
			p.scale(-1, 1)
			tri(-10, 2)
			p.drawRoundedRect(QRectF(5, -8, 3.4, 16), 1.5, 1.5)
	elif name == 'heart':
		_pen(p, c, 2)
		path = QPainterPath(QPointF(0, 9))
		path.cubicTo(-14, -1, -8, -11, 0, -4)
		path.cubicTo(8, -11, 14, -1, 0, 9)
		p.drawPath(path)
	elif name == 'shuffle':
		_pen(p, c, 2)
		p.drawLine(QPointF(-9, 5), QPointF(-4, 5)); p.drawLine(QPointF(4, -5), QPointF(9, -5))
		path = QPainterPath(QPointF(-9, -5)); path.cubicTo(-1, -5, -1, 5, 6, 5); p.drawPath(path)
		p.drawLine(QPointF(4, 8), QPointF(7.5, 5)); p.drawLine(QPointF(4, 2), QPointF(7.5, 5))
	elif name == 'volume':
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
		path = QPainterPath(QPointF(-10, -3)); path.lineTo(-5, -3); path.lineTo(1, -8); path.lineTo(1, 8); path.lineTo(-5, 3); path.lineTo(-10, 3); path.closeSubpath()
		p.drawPath(path)
		_pen(p, c, 2)
		p.drawArc(QRectF(-3, -6, 12, 12), -50 * 16, 100 * 16); p.drawArc(QRectF(-3, -10, 20, 20), -50 * 16, 100 * 16)
	elif name == 'search':
		_pen(p, c, 2.2); p.drawEllipse(QPointF(-2, -2), 7, 7); p.drawLine(QPointF(3, 3), QPointF(9, 9))
	elif name in ('plus', 'minus', 'close'):
		_pen(p, c, 2.4)
		if name == 'close':
			p.rotate(45)
		p.drawLine(QPointF(-8, 0), QPointF(8, 0))
		if name != 'minus':
			p.drawLine(QPointF(0, -8), QPointF(0, 8))
	elif name == 'chevron':
		_pen(p, c, 2.4); p.drawPolyline([QPointF(-3, -7), QPointF(4, 0), QPointF(-3, 7)])
	elif name == 'wifi':
		_pen(p, c, 2.2)
		for r in (4, 9, 14):
			p.drawArc(QRectF(-r, -r + 6, 2 * r, 2 * r), 45 * 16, 90 * 16)
		p.setBrush(c); p.drawEllipse(QPointF(0, 6), 1.6, 1.6)
	elif name == 'moon':
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
		a = QPainterPath(); a.addEllipse(QPointF(0, 0), 9, 9)
		b = QPainterPath(); b.addEllipse(QPointF(5, -4), 8, 8)
		p.drawPath(a.subtracted(b))
	elif name == 'sun':
		_pen(p, c, 2.2); p.drawEllipse(QPointF(0, 0), 5, 5)
		for i in range(8):
			p.save(); p.rotate(i * 45); p.drawLine(QPointF(0, -8.5), QPointF(0, -11)); p.restore()
	elif name == 'cloud':
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
		parts = []
		for fn in (lambda q: q.addRoundedRect(QRectF(-11, -1, 22, 9), 4.5, 4.5), lambda q: q.addEllipse(QPointF(-3, -2), 6, 6),
		           lambda q: q.addEllipse(QPointF(4, 0), 5, 5)):
			q = QPainterPath(); fn(q); parts.append(q)
		path = parts[0].united(parts[1]).united(parts[2])
		p.drawPath(path)
	elif name == 'rain':
		icon(p, 'cloud', 0, -3, 24, color)
		_pen(p, c, 2)
		for dx in (-6, 0, 6):
			p.drawLine(QPointF(dx, 8), QPointF(dx - 2, 12))
	elif name == 'bell':
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
		path = QPainterPath(QPointF(-8, 6)); path.cubicTo(-6, 4, -6, -2, -5, -5); path.cubicTo(-3, -10, 3, -10, 5, -5)
		path.cubicTo(6, -2, 6, 4, 8, 6); path.closeSubpath(); p.drawPath(path); p.drawEllipse(QPointF(0, 9), 2.2, 2)
	elif name == 'user':
		_pen(p, c, 2.2); p.drawEllipse(QPointF(0, -4), 4.5, 4.5); p.drawArc(QRectF(-9, 3, 18, 16), 20 * 16, 140 * 16)
	elif name == 'lock':
		_pen(p, c, 2.2); p.drawRoundedRect(QRectF(-7, -1, 14, 10), 2.5, 2.5); p.drawArc(QRectF(-4.5, -9, 9, 12), 0, 180 * 16)
	elif name == 'gear':
		_pen(p, c, 2.2); p.drawEllipse(QPointF(0, 0), 4, 4)
		for i in range(8):
			p.save(); p.rotate(i * 45); p.drawLine(QPointF(0, -7), QPointF(0, -10)); p.restore()
	elif name == 'grid':
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
		for x in (-8, 1):
			for y in (-8, 1):
				p.drawRoundedRect(QRectF(x, y, 7, 7), 2, 2)
	elif name == 'share':
		_pen(p, c, 2.2); p.drawLine(QPointF(0, -9), QPointF(0, 4)); p.drawPolyline([QPointF(-4, -5), QPointF(0, -9), QPointF(4, -5)])
		p.drawPolyline([QPointF(-8, 1), QPointF(-8, 9), QPointF(8, 9), QPointF(8, 1)])
	elif name == 'info':
		_pen(p, c, 2.2); p.drawEllipse(QPointF(0, 0), 10, 10); p.drawLine(QPointF(0, -1), QPointF(0, 5)); p.drawPoint(QPointF(0, -5))
	elif name == 'text':
		p.setPen(c); p.setFont(font(20, QFont.Weight.Bold)); p.drawText(QRectF(-12, -12, 24, 24), int(Qt.AlignmentFlag.AlignCenter), 'Aa')
	elif name == 'crop':
		_pen(p, c, 2.2); p.drawPolyline([QPointF(-4, -10), QPointF(-4, 4), QPointF(10, 4)]); p.drawPolyline([QPointF(-10, -4), QPointF(4, -4), QPointF(4, 10)])
	elif name == 'wand':
		_pen(p, c, 2.4); p.drawLine(QPointF(-9, 9), QPointF(4, -4)); p.drawLine(QPointF(6, -10), QPointF(6, -5)); p.drawLine(QPointF(3.5, -7.5), QPointF(8.5, -7.5))
	p.restore()


def _rounded_tri(x0, x1):
	h = 9
	path = QPainterPath()
	path.moveTo(x0, -h); path.lineTo(x1, 0); path.lineTo(x0, h); path.closeSubpath()
	stroker = __import__('PySide6.QtGui', fromlist=['QPainterPathStroker']).QPainterPathStroker()
	stroker.setWidth(3); stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
	return path.united(stroker.createStroke(path))
