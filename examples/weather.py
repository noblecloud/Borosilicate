"""A weather widget: big temperature, an hourly strip and a week outlook in glass over a painted evening sky.

    python examples/weather.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

MAIN = QRectF(60, 60, 520, 640)
HOURS = QRectF(620, 60, 520, 190)
WEEK = QRectF(620, 280, 520, 420)
hours = [('Now', 'cloud', 18), ('7 PM', 'cloud', 17), ('8 PM', 'rain', 15), ('9 PM', 'rain', 14), ('10 PM', 'moon', 13), ('11 PM', 'moon', 12)]
days = [('Tue', 'sun', 21, 12), ('Wed', 'cloud', 19, 11), ('Thu', 'rain', 15, 9), ('Fri', 'rain', 14, 8), ('Sat', 'cloud', 17, 9), ('Sun', 'sun', 20, 10)]


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0e2a5c'), (.45, '#4a63b0'), (.7, '#e7907a'), (1, '#ffcf8a')])
	for x, y, r, col, a in [(300, 520, 260, '#ffd9a0', .8), (950, 120, 300, '#7c5cff', .35)]:
		c.glow(p, x, y, r, col, a)
	import random
	rnd = random.Random(5)
	for _ in range(90):
		c.glow(p, rnd.uniform(0, W), rnd.uniform(0, 330), rnd.uniform(1, 2.6), '#ffffff', rnd.uniform(.3, .9))
	for (x, y, s, a) in [(180, 150, 1.5, .9), (700, 330, 1.2, .8), (1000, 240, 1.8, .7), (420, 430, 1.1, .7), (880, 520, 1.4, .8)]:
		for dx, dy, r in [(-60, 10, 55), (-10, -15, 75), (50, 5, 60), (110, 20, 45)]:
			c.glow(p, x + dx * s, y + dy * s, r * s, '#fff2f0', a * .5)
	c.mountains(p, W, 0, [(560, 60, '#6b4a8a'), (620, 50, '#40305f'), (690, 36, '#1d1633')], seed=3)
	p.end()
	return img


def paint(p):
	x, y = MAIN.x() + 44, MAIN.y()
	c.text(p, x, y + 58, 'Portland', 30, QFont.Weight.DemiBold)
	c.text(p, x, y + 92, 'Tuesday, 6:42 PM', 15, alpha=.75)
	c.icon(p, 'cloud', MAIN.right() - 70, y + 70, 54)
	c.text(p, x - 6, y + 260, '18°', 190, QFont.Weight.Thin)
	c.text(p, x, y + 400, 'Mostly cloudy', 28, QFont.Weight.DemiBold)
	c.text(p, x, y + 436, 'H 21°   L 12°   Feels like 17°', 16, alpha=.8)
	for i, (k, v) in enumerate([('Wind', '11 km/h'), ('Humidity', '64%'), ('UV', 'Low')]):
		cx = x + i * 150
		c.text(p, cx, y + 530, k.upper(), 12, QFont.Weight.DemiBold, alpha=.6, tracking=1.5)
		c.text(p, cx, y + 560, v, 21, QFont.Weight.DemiBold)
	c.text(p, HOURS.x() + 32, HOURS.y() + 34, 'HOURLY FORECAST', 12, QFont.Weight.DemiBold, alpha=.65, tracking=1.5)
	step = (HOURS.width() - 48) / len(hours)
	for i, (t, ic, d) in enumerate(hours):
		cx = HOURS.x() + 24 + step * (i + .5)
		c.text(p, cx, HOURS.y() + 82, t, 14, alpha=.8, align='c', w=step)
		c.icon(p, ic, cx, HOURS.y() + 122, 30)
		c.text(p, cx, HOURS.y() + 162, f'{d}°', 19, QFont.Weight.DemiBold, align='c', w=step)
	c.text(p, WEEK.x() + 32, WEEK.y() + 34, '6-DAY OUTLOOK', 12, QFont.Weight.DemiBold, alpha=.65, tracking=1.5)
	for i, (d, ic, hi, lo) in enumerate(days):
		ry = WEEK.y() + 90 + i * 56
		if i:
			p.setPen(c.rgba('#fff', .14)); p.drawLine(QPointF(WEEK.x() + 32, ry - 28), QPointF(WEEK.right() - 32, ry - 28))
		c.text(p, WEEK.x() + 32, ry, d, 18, QFont.Weight.DemiBold)
		c.icon(p, ic, WEEK.x() + 150, ry, 28)
		c.text(p, WEEK.x() + 205, ry, f'{lo}°', 17, alpha=.65)
		bx, bw = WEEK.x() + 255, 170
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(c.rgba('#fff', .2)); p.drawRoundedRect(QRectF(bx, ry - 3, bw, 6), 3, 3)
		a, b = (lo - 6) / 18, (hi - 6) / 18
		g = c.QLinearGradient(bx + a * bw, 0, bx + b * bw, 0); g.setColorAt(0, QColor('#7fd0ff')); g.setColorAt(1, QColor('#ffd06b'))
		p.setBrush(g); p.drawRoundedRect(QRectF(bx + a * bw, ry - 3, (b - a) * bw, 6), 3, 3)
		c.text(p, WEEK.right() - 32, ry, f'{hi}°', 17, QFont.Weight.DemiBold, align='r')


view = pyrex.GlassView(use_gpu=False)
view.resize(W, H)
view.setBackdrop(backdrop())
dusk = {'style': 'liquid', 'look': 'thin', 'tint': '#0e1a40', 'tint-amount': 0.30, 'blur': 0.02}
for r in (MAIN, HOURS, WEEK):
	view.addPane(r, dusk, radius=40)
view.setOverlay(paint)
sys.exit(c.run(view, 'Weather'))
