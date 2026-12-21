"""Drag glass drops together and apart. With merge=True, nearby liquid panes melt into one blob: their neck grows
from zero over a short spring as they meet and thins to a break as they separate. Reduced motion snaps instead.

Merging is a GPU-tier feature; the window uses it automatically. Needs an OpenGL 4.1 core context or RHI (Metal on
macOS).

    python examples/toolbar_merge.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

D, GAP, Y = 92, 10, 560            # toolbar button diameter, gap (inside the merge distance), top
TOOLS = ['crop', 'wand', 'text', 'share', 'info']
#: Two larger round drops that start bridged (30 px gap) so one can be dragged apart and back together.
PAIR_D, PAIR_Y = 130, 250
PAIR_X = [420, 580]


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#10223f'), (.6, '#1c6e8c'), (1, '#f4b860')])
	c.glow(p, 300, 200, 420, '#4cd4c0', .6)
	c.glow(p, 950, 250, 420, '#ff8a5c', .55)
	# a "photo" being edited: layered dunes and a big sun, with bold lines to show the bending
	g = c.QLinearGradient(0, 150, 0, 520)
	g.setColorAt(0, QColor('#ffe9a8'))
	g.setColorAt(1, QColor('#ff9a6a'))
	p.setPen(Qt.PenStyle.NoPen)
	p.setBrush(g)
	p.drawEllipse(QPointF(600, 330), 170, 170)
	c.mountains(p, W, 0, [(470, 60, '#1f5a73'), (540, 48, '#12384f'), (640, 40, '#0a1f30')], seed=11)
	p.setPen(c.rgba('#fff', .5))
	for x in range(0, W + 1, 60):
		p.drawLine(QPointF(x, 0), QPointF(x, H))
	for y in range(0, H + 1, 60):
		p.drawLine(QPointF(0, y), QPointF(W, y))
	p.end()
	return img


def paint(p):
	x0 = (W - (len(TOOLS) * D + (len(TOOLS) - 1) * GAP)) / 2
	for i, name in enumerate(TOOLS):
		cx = x0 + i * (D + GAP) + D / 2
		c.icon(p, name, cx, Y + D / 2, 32, '#e6ffffff')
		if i == 1:
			p.setPen(Qt.PenStyle.NoPen)
			p.setBrush(c.rgba('#fff', .18))
			p.drawEllipse(QPointF(cx, Y + D / 2), D / 2 - 8, D / 2 - 8)
	c.text(p, W / 2, 86, 'Drag the drops together and apart', 22, QFont.Weight.DemiBold, align='c', w=W, alpha=.96)
	c.text(p, W / 2, 120, 'GlassView(merge=True, merge_distance=80) — the neck grows on a spring when they meet and thins to a break when they separate',
	       15, QFont.Weight.Medium, '#e8fff8', align='c', w=W, alpha=.78)
	c.text(p, W / 2, 492, 'Two drops, 30 px apart: one blob. Drag either away to thin the neck; bring them back to grow it again.',
	       14, QFont.Weight.Medium, '#e8fff8', align='c', w=W, alpha=.74)
	c.text(p, W / 2, 692, 'Five 92 px buttons, 10 px apart, melt into one toolbar blob — drag any button apart.',
	       14, QFont.Weight.Medium, '#e8fff8', align='c', w=W, alpha=.74)


view = pyrex.GlassView(merge=True, merge_distance=80)
view.resize(W, H)
view.setBackdrop(backdrop())
style = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.16, 'blur': 0.01}
x0 = (W - (len(TOOLS) * D + (len(TOOLS) - 1) * GAP)) / 2
for i in range(len(TOOLS)):
	view.addPane(QRectF(x0 + i * (D + GAP), Y, D, D), style, radius=D / 2, squircle=False)
for x in PAIR_X:
	view.addPane(QRectF(x, PAIR_Y, PAIR_D, PAIR_D), style, radius=PAIR_D / 2, squircle=False)
view.setOverlay(paint)
# Keep the example from taking focus from whatever the user is doing.
view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
view.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
sys.exit(c.run(view, 'Drag drops together and apart'))
