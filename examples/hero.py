"""The website hero: one giant word behind lenses of glass that bend it (CPU tier, no merging).

    python examples/hero.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont

W, H = 1600, 900
app = c.app('--shot' in sys.argv)
from borosilicate import GlassView

CARD = QRectF(110, 575, 700, 240)
LENSES = [QRectF(225, 110, 230, 230), QRectF(715, 130, 210, 210), QRectF(1110, 150, 180, 180)]   # straddling letter edges
PILL = QRectF(1010, 700, 460, 84)


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0b1030'), (.55, '#33206b'), (1, '#0f3b5c')])
	for x, y, r, col, a in [(250, 160, 560, '#ff4fa0', .65), (1350, 120, 520, '#3fb5ff', .6), (800, 880, 640, '#7a4dff', .7), (1450, 800, 420, '#26e0b0', .45)]:
		c.glow(p, x, y, r, col, a)
	p.setPen(c.rgba('#fff', .20))
	for x in range(0, W + 1, 50):
		p.drawLine(QPointF(x, 0), QPointF(x, H))
	for y in range(0, H + 1, 50):
		p.drawLine(QPointF(0, y), QPointF(W, y))
	c.text(p, 800, 250, 'REFRACT', 250, QFont.Weight.Black, '#ffffff', align='c', alpha=.92, tracking=26)   # type for the lenses to bend
	p.end()
	return img


def paint(p):
	x = CARD.x() + 44
	c.text(p, x, CARD.y() + 62, 'Borosilicate', 54, QFont.Weight.Bold)
	c.text(p, x, CARD.y() + 116, 'Refractive glass panes for Qt: Snell refraction,', 21, alpha=.88)
	c.text(p, x, CARD.y() + 146, 'dispersion, frost and merging. GPU shader or CPU.', 21, alpha=.88)
	c.text(p, x, CARD.y() + 174, 'The generic for Pyrex — Py included.', 17, color='#ffd2ee', alpha=.86, italic=True)
	c.text(p, x, CARD.y() + 202, 'from borosilicate import GlassView', 18, QFont.Weight.Medium, '#9fe8ff', alpha=.95)
	for i, name in enumerate(('play', 'heart', 'search')):
		c.icon(p, name, PILL.x() + 80 + i * 150, PILL.center().y(), 28, '#f2ffffff')


view = GlassView(use_gpu=False)
view.resize(W, H)
view.setBackdrop(backdrop())
clear = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.05, 'blur': 0.004, 'depth': 0.30, 'dispersion': 0.8}
view.addPane(CARD, {'style': 'liquid', 'look': 'thin', 'tint': '#0b1030', 'tint-amount': 0.42, 'blur': 0.03}, radius=48)
for r in LENSES:
	view.addPane(r, clear, radius=r.width() / 2, squircle=False)
view.addPane(PILL, {'style': 'frost', 'tint': '#101840', 'tint-amount': .35, 'blur': .3}, radius=42)
view.setOverlay(paint)
sys.exit(c.run(view, 'Borosilicate'))
