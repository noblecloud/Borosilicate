"""A photo viewer: a painted landscape, a glass caption bar and a glass thumbnail strip.

    python examples/photo_viewer.py [--shot out.png]
"""
import sys
import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
from borosilicate import GlassView

CAPTION = QRectF(60, 60, 470, 130)
STRIP = QRectF(250, 624, 700, 112)
BTNS = [QRectF(W - 60 - 64 * 3 - 20, 64, 56, 56), QRectF(W - 60 - 64 * 2 - 20, 64, 56, 56), QRectF(W - 60 - 64 - 20, 64, 56, 56)]
PALETTES = [('#ff9a62', '#2e3e6e', '#0d1830'), ('#9fe3d0', '#1f5c6b', '#0b2630'), ('#ffd77a', '#a8456b', '#2a0f2e'),
            ('#e8f0ff', '#5d7fb8', '#131c34'), ('#ff7a7a', '#6e2d5e', '#1b0b24')]


def scene(p, r: QRectF, pal, seed=2, detail=True):
	"""One landscape: sky, sun, ridges, a lake with a reflection, and pines."""
	hi, mid, lo = pal
	p.save(); clip = QPainterPath(); clip.addRect(r); p.setClipPath(clip)
	p.translate(r.topLeft()); k = r.width() / 1200.0; p.scale(k, k)
	h = r.height() / k
	c.vgrad(p, QRectF(0, 0, 1200, h), [(0, lo), (.5, mid), (.62, hi), (1, lo)])
	c.glow(p, 780, h * .46, 330, hi, .9)
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#fff6dc')); p.drawEllipse(QPointF(780, h * .46), 46, 46)
	c.mountains(p, 1200, 0, [(h * .52, 70, mid), (h * .58, 55, lo)], seed=seed)
	# lake: a darkened, flipped wash
	lake = QRectF(0, h * .66, 1200, h * .34)
	c.vgrad(p, lake, [(0, c.rgba(mid, .0).name(QColor.NameFormat.HexArgb)), (.12, c.rgba(hi, .55).name(QColor.NameFormat.HexArgb)), (1, c.rgba(lo, .95).name(QColor.NameFormat.HexArgb))])
	p.setPen(QPen(c.rgba('#fff', .14), 2))
	for i in range(14):
		yy = lake.y() + 14 + i * i * 2.3
		p.drawLine(QPointF(600 + 30 * i - 300, yy), QPointF(960 - 20 * i + 300, yy))
	if detail:
		p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(lo).darker(200))
		for x, s, base in [(70, .9, .84), (150, .6, .83), (230, .45, .82), (1120, .95, .85), (1040, .65, .83), (975, .45, .82)]:
			y0 = h * base
			p.drawRect(QRectF(x - 4 * s, y0 - 10, 8 * s, 40 * s))
			for lvl in range(5):
				w = (62 - lvl * 11) * s
				tier = QPainterPath(QPointF(x - w, y0)); tier.lineTo(x, y0 - 70 * s); tier.lineTo(x + w, y0); tier.closeSubpath()
				p.drawPath(tier); y0 -= 52 * s
	p.restore()


def backdrop():
	img, p = c.canvas(W, H)
	scene(p, QRectF(0, 0, W, H), PALETTES[0])
	p.end()
	return img


def paint(p):
	c.text(p, CAPTION.x() + 34, CAPTION.y() + 44, 'Last light, Loch Veyne', 25, QFont.Weight.Bold)
	c.text(p, CAPTION.x() + 34, CAPTION.y() + 80, 'Scotland · 14 Oct 2026 · 18:42', 15, alpha=.8)
	c.text(p, CAPTION.x() + 34, CAPTION.y() + 106, '24 mm  ·  f/8  ·  1/125 s  ·  ISO 100', 13, alpha=.6)
	for r, name in zip(BTNS, ('heart', 'share', 'info')):
		c.icon(p, name, r.center().x(), r.center().y(), 24, '#f2ffffff')
	step = 130
	x0 = STRIP.center().x() - step * 2.5 + 6
	for i, pal in enumerate(PALETTES):
		r = QRectF(x0 + i * step, STRIP.y() + 16, step - 14, STRIP.height() - 32)
		path = QPainterPath(); path.addRoundedRect(r, 16, 16)
		p.save(); p.setClipPath(path); scene(p, r, pal, seed=i + 2, detail=False); p.restore()
		if i == 0:
			p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor('#fff'), 3)); p.drawRoundedRect(r, 16, 16)
		else:
			p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(0, 0, 0, 55)); p.drawRoundedRect(r, 16, 16)
	c.text(p, W / 2, 596, '1 of 5', 14, QFont.Weight.DemiBold, align='c', w=200, alpha=.9)


view = GlassView(use_gpu=False)
view.resize(W, H)
view.setBackdrop(backdrop())
bar = {'style': 'liquid', 'look': 'thin', 'tint': '#0a1226', 'tint-amount': 0.30, 'blur': 0.02}
view.addPane(CAPTION, bar, radius=36)
view.addPane(STRIP, bar, radius=40)
for r in BTNS:
	view.addPane(r, bar, radius=28, squircle=False)
view.setOverlay(paint)
sys.exit(c.run(view, 'Photo viewer'))
