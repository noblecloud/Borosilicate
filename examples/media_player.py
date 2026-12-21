"""A now-playing screen: a glass card with transport controls over generated album art.

    python examples/media_player.py            # window
    python examples/media_player.py --shot out.png
"""
import sys
import _common as c
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainterPath

W, H = 1200, 760
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

CARD = QRectF(170, 150, 860, 460)
ART = QRectF(CARD.x() + 40, CARD.y() + 40, 380, 380)
CY = CARD.y() + 370
PLAY = QRectF(810 - 40, CY - 40, 80, 80)
SKIP = [QRectF(700 - 30, CY - 30, 60, 60), QRectF(920 - 30, CY - 30, 60, 60)]


def sunset(p, r: QRectF, round_=0):
	"""The 'album art': a banded sun over a ridge, drawn twice (huge as the backdrop, small on the card)."""
	p.save()
	clip = QPainterPath(); clip.addRoundedRect(r, round_, round_); p.setClipPath(clip)
	p.translate(r.topLeft()); k = r.width() / 400.0; p.scale(k, k)
	c.vgrad(p, QRectF(0, 0, 400, 400), [(0, '#2a1458'), (.45, '#b0307a'), (.72, '#ff7a4d'), (1, '#ffc25a')])
	p.setPen(Qt.PenStyle.NoPen)
	g = c.QLinearGradient(0, 90, 0, 290); g.setColorAt(0, QColor('#fff1a8')); g.setColorAt(1, QColor('#ff6a5c'))
	sun = QPainterPath(); sun.addEllipse(200 - 105, 185 - 105, 210, 210)
	cut = QPainterPath()
	for i in range(8):
		cut.addRect(60, 205 + i * 17, 280, 3 + i * 1.6)
	p.setBrush(g); p.drawPath(sun.subtracted(cut))
	c.mountains(p, 400, 0, [(300, 40, '#4b1a6b'), (335, 30, '#2b0f4a'), (370, 22, '#150727')], seed=4)
	p.restore()


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#1d0f4e'), (.5, '#9c2c7e'), (.8, '#ff7a4d'), (1, '#ffc25a')])
	c.glow(p, 160, 150, 420, '#00c2ff', .35); c.glow(p, 1000, 700, 400, '#ff2d95', .4)
	g = c.QLinearGradient(0, 110, 0, 410); g.setColorAt(0, QColor('#fff1a8')); g.setColorAt(1, QColor('#ff5c7c'))
	sun = QPainterPath(); sun.addEllipse(c.QPointF(950, 270), 170, 170)
	cut = QPainterPath()
	for i in range(9):
		cut.addRect(700, 290 + i * 20, 500, 3 + i * 2)
	p.setPen(Qt.PenStyle.NoPen); p.setBrush(g); p.drawPath(sun.subtracted(cut))
	c.mountains(p, W, 0, [(520, 70, '#5a1d73'), (590, 50, '#34104f'), (660, 40, '#180828')], seed=7)
	p.end()
	return img


def paint(p):
	sunset(p, ART, 28)
	x = CARD.x() + 460
	c.text(p, x, CARD.y() + 70, 'NOW PLAYING', 12, QFont.Weight.DemiBold, alpha=.7, tracking=2)
	c.text(p, x, CARD.y() + 116, 'Golden Hour Static', 34, QFont.Weight.Bold)
	c.text(p, x, CARD.y() + 156, 'Violet Harbour', 19, alpha=.8)
	c.text(p, x, CARD.y() + 184, 'Low Tide Sessions · 2026', 14, alpha=.55)
	c.icon(p, 'heart', CARD.right() - 50, CARD.y() + 70, 24, '#ff7aa8')
	# progress bar
	bx, bw, by = x, 360, CARD.y() + 252
	p.setPen(Qt.PenStyle.NoPen)
	p.setBrush(c.rgba('#fff', .28)); p.drawRoundedRect(QRectF(bx, by - 3, bw, 6), 3, 3)
	p.setBrush(QColor('#fff')); p.drawRoundedRect(QRectF(bx, by - 3, bw * .42, 6), 3, 3)
	p.drawEllipse(c.QPointF(bx + bw * .42, by), 8, 8)
	c.text(p, bx, by + 24, '1:32', 13, alpha=.7); c.text(p, bx + bw, by + 24, '3:41', 13, alpha=.7, align='r')
	# transport (the buttons are small glass panes of their own, drawn beneath this overlay)
	c.icon(p, 'prev', SKIP[0].center().x(), SKIP[0].center().y(), 26)
	c.icon(p, 'pause', PLAY.center().x(), PLAY.center().y(), 34)
	c.icon(p, 'next', SKIP[1].center().x(), SKIP[1].center().y(), 26)
	c.icon(p, 'shuffle', bx + 6, CY, 20, '#b3ffffff')
	c.icon(p, 'volume', bx + bw - 6, CY, 20, '#b3ffffff')
	# up next pill
	c.text(p, 600, 678, 'Up next   Neon Tide  ·  Paper Satellites  ·  Slow Dissolve', 15, alpha=.8, align='c')


view = pyrex.GlassView(use_gpu=False)
view.resize(W, H)
view.setBackdrop(backdrop())
style = {'style': 'liquid', 'look': 'thin', 'tint': '#1a0b3a', 'tint-amount': 0.22, 'blur': 0.02}
view.addPane(CARD, style, radius=44, name='card')
for r in (PLAY, *SKIP):
	view.addPane(r, {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.12}, radius=r.width() / 2, squircle=False)
view.addPane(QRectF(330, 646, 540, 64), {'style': 'frost', 'tint': '#1a0b3a', 'tint-amount': .3, 'blur': .25}, radius=32)
view.setOverlay(paint)
sys.exit(c.run(view, 'Now playing'))
