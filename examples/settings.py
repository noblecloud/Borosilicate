"""A settings sheet: a frosted sidebar next to a liquid-glass preferences panel, over a soft colour-field wallpaper.

    python examples/settings.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
from borosilicate import GlassView

SIDE = QRectF(70, 70, 280, 620)
SHEET = QRectF(380, 70, 750, 620)
items = [('wifi', 'Network'), ('bell', 'Notifications'), ('moon', 'Focus'), ('sun', 'Display'), ('lock', 'Privacy'), ('user', 'Accounts'), ('gear', 'General')]
ACTIVE = 3
rows = [('Appearance', None), ('Dark mode', True), ('True tone', True), ('Night shift', False)]


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#ffe3c2'), (.5, '#ffb6a0'), (1, '#c79bff')])
	for x, y, r, col, a in [(150, 120, 420, '#ff7e8a', .8), (1000, 120, 380, '#6fd0ff', .9), (650, 700, 520, '#7a5cff', .75),
	                        (60, 700, 340, '#ffd36b', .8), (1150, 640, 330, '#ff5fb0', .7)]:
		c.glow(p, x, y, r, col, a)
	p.setPen(c.rgba('#fff', .25))                      # fine stripes give the refraction something to bend
	for i in range(-20, 80):
		p.drawLine(QPointF(i * 22, 0), QPointF(i * 22 + 500, H))
	p.end()
	return img


def toggle(p, x, y, on):
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#34c759') if on else c.rgba('#000', .25))
	p.drawRoundedRect(QRectF(x, y - 15, 52, 30), 15, 15)
	p.setBrush(QColor('#fff')); p.drawEllipse(QPointF(x + (37 if on else 15), y), 12, 12)


def paint(p):
	c.text(p, SIDE.x() + 30, SIDE.y() + 46, 'Settings', 26, QFont.Weight.Bold, '#2b1840')
	for i, (ic, name) in enumerate(items):
		y = SIDE.y() + 116 + i * 62
		if i == ACTIVE:
			p.setPen(Qt.PenStyle.NoPen); p.setBrush(c.rgba('#ffffff', .5)); p.drawRoundedRect(QRectF(SIDE.x() + 14, y - 26, SIDE.width() - 28, 52), 18, 18)
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(['#4aa8ff', '#ff6b6b', '#8e6bff', '#ff9f43', '#3ccf91', '#8a8fa3', '#6c7a96'][i]))
		p.drawRoundedRect(QRectF(SIDE.x() + 30, y - 16, 32, 32), 9, 9)
		c.icon(p, ic, SIDE.x() + 46, y, 18)
		c.text(p, SIDE.x() + 78, y, name, 17, QFont.Weight.DemiBold if i == ACTIVE else QFont.Weight.Medium, '#2b1840')
	x = SHEET.x() + 44
	c.text(p, x, SHEET.y() + 52, 'Display', 32, QFont.Weight.Bold)
	c.text(p, x, SHEET.y() + 88, 'Brightness, appearance and colour', 15, alpha=.75)
	# brightness slider
	by = SHEET.y() + 160
	c.icon(p, 'sun', x + 12, by, 20, '#ccffffff')
	sx, sw = x + 44, SHEET.width() - 88 - 90
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(c.rgba('#fff', .35)); p.drawRoundedRect(QRectF(sx, by - 4, sw, 8), 4, 4)
	p.setBrush(QColor('#fff')); p.drawRoundedRect(QRectF(sx, by - 4, sw * .68, 8), 4, 4); p.drawEllipse(QPointF(sx + sw * .68, by), 13, 13)
	c.text(p, SHEET.right() - 44, by, '68%', 16, QFont.Weight.DemiBold, align='r')
	# appearance choices
	for i, (label, a, b) in enumerate([('Light', '#f4f6ff', '#c9d6ff'), ('Dark', '#3a3f5c', '#12142a'), ('Auto', '#c9d6ff', '#2a2e4f')]):
		cx = x + i * 231
		r = QRectF(cx, SHEET.y() + 215, 200, 120)
		g = c.QLinearGradient(r.topLeft(), r.bottomRight()); g.setColorAt(0, QColor(a)); g.setColorAt(1, QColor(b))
		p.setBrush(g)
		p.setPen(QPen(QColor('#fff'), 3) if i == 0 else Qt.PenStyle.NoPen)
		p.drawRoundedRect(r, 18, 18)
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c.rgba('#fff', .55)); p.drawRoundedRect(QRectF(cx + 16, r.y() + 16, 70, 10), 5, 5); p.drawRoundedRect(QRectF(cx + 16, r.y() + 36, 110, 8), 4, 4)
		c.text(p, r.center().x(), r.bottom() + 24, label, 15, QFont.Weight.DemiBold, align='c', w=200)
	# toggle rows
	for i, (label, on) in enumerate(rows[1:]):
		y = SHEET.y() + 420 + i * 62
		p.setPen(c.rgba('#fff', .25)); p.drawLine(QPointF(x, y - 31), QPointF(SHEET.right() - 44, y - 31))
		c.text(p, x, y, label, 18, QFont.Weight.Medium)
		toggle(p, SHEET.right() - 44 - 52, y, on)


view = GlassView(use_gpu=False)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(SIDE, {'style': 'frost', 'tint': '#ffffff', 'tint-amount': 0.25, 'blur': 0.12}, radius=36)
view.addPane(SHEET, {'style': 'liquid', 'look': 'thin', 'tint': '#2a1f5c', 'tint-amount': 0.34, 'blur': 0.03}, radius=36)
view.setOverlay(paint)
sys.exit(c.run(view, 'Settings'))
