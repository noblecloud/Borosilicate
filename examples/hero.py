"""The website hero: one giant word behind drops of glass that bend it, some of them melting together (merge=True,
so the merged drops need a GPU tier; the CPU tier draws every drop on its own).

    python examples/hero.py [--shot out.png]
"""
import math
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont

W, H = 1600, 900
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

CARD = QRectF(110, 575, 700, 240)
LENSES = [QRectF(225, 110, 230, 230), QRectF(715, 130, 210, 210), QRectF(1110, 150, 180, 180)]   # straddling letter edges
PARALLAX_MARGIN = 40   # extra backdrop rows (logical px) for the scroll parallax layer


def _ball(cx, cy, r):
	return QRectF(cx - r, cy - r, 2 * r, 2 * r)


def _beside(rect, r, degrees, gap):
	"""A ball of radius `r` beside a round `rect`, `gap` px of clear space between their edges, toward `degrees`
	(screen angle, 0 = right, 90 = down)."""
	a = math.radians(degrees)
	d = rect.width() / 2 + r + gap
	return _ball(rect.center().x() + d * math.cos(a), rect.center().y() + d * math.sin(a), r)


# Drops close enough to melt into the lenses or into each other (merge distance 40; gaps under ~15 px bridge).
MID = _ball(1020, 560, 68)
DROPS = [
	_beside(LENSES[0], 34, 135, 8),            # pulling off the first lens, bottom left
	_beside(LENSES[1], 26, 62, 5),             # a bead on the second lens
	_beside(LENSES[2], 44, 20, 10),            # the third lens budding to the right
	MID, _beside(MID, 42, -20, 9),             # a pair splitting in the open band
	_ball(470, 520, 30), _ball(518, 548, 18),  # two small beads touching
]
# Loose drops that stay apart.
LOOSE = [_ball(78, 505, 44), _ball(1500, 470, 56), _ball(610, 70, 30), _ball(1395, 610, 22)]
PILL = QRectF(1010, 700, 460, 84)


def backdrop(margin=0):
	img, p = c.canvas(W, H + 2 * margin)
	if margin:
		p.fillRect(QRectF(0, 0, W, margin), QColor('#0b1030'))
		p.fillRect(QRectF(0, margin + H, W, margin), QColor('#0f3b5c'))
	p.save()
	p.translate(0, margin)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0b1030'), (.55, '#33206b'), (1, '#0f3b5c')])
	for x, y, r, col, a in [(250, 160, 560, '#ff4fa0', .65), (1350, 120, 520, '#3fb5ff', .6), (800, 880, 640, '#7a4dff', .7), (1450, 800, 420, '#26e0b0', .45)]:
		c.glow(p, x, y, r, col, a)
	p.setPen(c.rgba('#fff', .20))
	for x in range(0, W + 1, 50):
		p.drawLine(QPointF(x, -margin), QPointF(x, H + margin))
	for y in range(0, H + 1, 50):
		p.drawLine(QPointF(0, y), QPointF(W, y))
	c.text(p, 800, 250, 'REFRACT', 250, QFont.Weight.Black, '#ffffff', align='c', alpha=.92, tracking=26)   # type for the lenses to bend
	p.restore()
	p.end()
	return img


def paint(p):
	x = CARD.x() + 44
	c.text(p, x, CARD.y() + 62, 'Borosilicate', 54, QFont.Weight.Bold)
	c.text(p, x, CARD.y() + 116, 'Refractive glass panes for Qt: Snell refraction,', 21, alpha=.88)
	c.text(p, x, CARD.y() + 146, 'dispersion, frost and merging. GPU shader or CPU.', 21, alpha=.88)
	c.text(p, x, CARD.y() + 174, 'Generic for Pyrex — Py included.', 17, color='#ffd2ee', alpha=.86, italic=True)
	c.text(p, x, CARD.y() + 202, 'import borosilicate as pyrex', 18, QFont.Weight.Medium, '#9fe8ff', alpha=.95)
	for i, name in enumerate(('play', 'heart', 'search')):
		c.icon(p, name, PILL.x() + 80 + i * 150, PILL.center().y(), 28, '#f2ffffff')


def build_view():
	view = pyrex.GlassView(merge=True, merge_distance=40)
	view.resize(W, H)
	view.setBackdrop(backdrop())
	clear = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.05, 'blur': 0.004, 'depth': 0.30, 'dispersion': 0.8}
	view.addPane(CARD, {'style': 'liquid', 'look': 'thin', 'tint': '#0b1030', 'tint-amount': 0.42, 'blur': 0.03}, radius=48)
	for r in LENSES + DROPS + LOOSE:
		view.addPane(r, clear, radius=r.width() / 2, squircle=False)
	view.addPane(PILL, {'style': 'frost', 'tint': '#101840', 'tint-amount': .35, 'blur': .3}, radius=42)
	view.setOverlay(paint)
	return view


if __name__ == '__main__':
	view = build_view()
	view.exportBackdrop = lambda: backdrop(PARALLAX_MARGIN)
	sys.exit(c.run(view, 'Borosilicate'))
