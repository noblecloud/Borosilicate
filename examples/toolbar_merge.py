"""A floating toolbar of round liquid buttons. With merge=True, buttons that sit close together melt into one blob
(a metaball: the smooth-min of their shapes). Drag a button away and it separates again.

Merging is a GPU-tier feature; the window uses it automatically. Needs an OpenGL 4.1 core context.

    python examples/toolbar_merge.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QRectF, QPointF, Qt
from PySide6.QtGui import QColor, QFont

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
from borosilicate import GlassView

D, GAP, Y = 92, 10, 560            # button diameter, gap (inside the merge distance), top
TOOLS = ['crop', 'wand', 'text', 'share', 'info']
ACTIVE = 1


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#10223f'), (.6, '#1c6e8c'), (1, '#f4b860')])
	c.glow(p, 300, 200, 420, '#4cd4c0', .6); c.glow(p, 950, 250, 420, '#ff8a5c', .55)
	# a "photo" being edited: layered dunes and a big sun, with bold lines to show the bending
	g = c.QLinearGradient(0, 150, 0, 520); g.setColorAt(0, QColor('#ffe9a8')); g.setColorAt(1, QColor('#ff9a6a'))
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(g); p.drawEllipse(QPointF(600, 330), 170, 170)
	c.mountains(p, W, 0, [(470, 60, '#1f5a73'), (540, 48, '#12384f'), (640, 40, '#0a1f30')], seed=11)
	p.setPen(c.rgba('#fff', .5))
	for x in range(0, W + 1, 60):
		p.drawLine(QPointF(x, 0), QPointF(x, H))
	for y in range(0, H + 1, 60):
		p.drawLine(QPointF(0, y), QPointF(W, y))
	p.end()
	return img


def paint(p):
	x0 = (W - (len(TOOLS) * D + (len(TOOLS) - 1) * GAP)) / 2 - 60
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(c.rgba('#fff', .22)); p.drawEllipse(QPointF(x0 + ACTIVE * (D + GAP) + D / 2, Y + D / 2), D / 2 - 8, D / 2 - 8)
	c.icon(p, 'plus', x0 + 5 * (D + GAP) + 50 + D / 2, Y + D / 2, 32, '#e6ffffff')
	for i, name in enumerate(TOOLS):
		c.icon(p, name, x0 + i * (D + GAP) + D / 2, Y + D / 2, 32, '#e6ffffff')
	c.text(p, W / 2, 110, 'Five round glass panes, 10 px apart, melt into one liquid shape', 20, QFont.Weight.DemiBold, align='c', w=W, alpha=.95)
	c.text(p, W / 2, 142, 'GlassView(merge=True, merge_distance=80)', 17, QFont.Weight.Medium, '#e8fff8', align='c', w=W, alpha=.75)


view = GlassView(merge=True, merge_distance=80)
view.resize(W, H)
view.setBackdrop(backdrop())
x0 = (W - (len(TOOLS) * D + (len(TOOLS) - 1) * GAP)) / 2 - 60
style = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.16, 'blur': 0.01}
for i in range(len(TOOLS)):
	view.addPane(QRectF(x0 + i * (D + GAP), Y, D, D), style, radius=D / 2, squircle=False)
view.addPane(QRectF(x0 + 5 * (D + GAP) + 80, Y, D, D), style, radius=D / 2, squircle=False)   # a 90 px gap: outside the 80 px merge distance, stays separate
# two more further up that does not merge, for contrast
view.addPane(QRectF(W / 2 - 60, 300, 120, 120), style, radius=60, squircle=False)
view.addPane(QRectF(W / 2 - 60 + 150, 330, 60, 60), style, radius=30, squircle=False)
view.setOverlay(paint)
sys.exit(c.run(view, 'Toolbar merge'))
