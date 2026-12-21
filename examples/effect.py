"""GlassEffect (QGraphicsEffect) on ordinary widgets: glass cards over a painted window.

    python examples/effect.py [--shot out.png]

Shows the three backdrops: 'behind' (captures the parent window behind the card), a QImage (a fixed picture), and
'self' (the widget's own painting becomes the glass ground). The cards paint their text on a transparent background so
`content=True` can draw it on top of the glass.
"""
import sys

import _common as c
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QPainter

W, H = 960, 600
shot = '--shot' in sys.argv
app = c.app(shot)

from PySide6.QtWidgets import QWidget
import borosilicate as pyrex


def backdrop():
	return c.blobs(W, H, [(0, '#0b1030'), (.55, '#33206b'), (1, '#0f3b5c')],
	                [(250, 160, 560, '#ff4fa0', .65), (760, 120, 420, '#3fb5ff', .6), (520, 520, 460, '#26e0b0', .45)])


class Window(QWidget):
	def __init__(self):
		super().__init__()
		self.backdrop = backdrop()

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
		p.drawImage(QRectF(0, 0, self.width(), self.height()), self.backdrop)
		p.end()


class Card(QWidget):
	"""Text and icons on a transparent background: the GlassEffect draws the glass, then these pixels on top."""

	def __init__(self, title, lines, parent=None):
		super().__init__(parent)
		self.title, self.lines = title, lines

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
		x, y = 28, 48
		c.text(p, x, y, self.title, 24, QFont.Weight.Bold)
		for i, line in enumerate(self.lines):
			c.text(p, x, y + 36 + i * 25, line, 14, color='#ffffff', alpha=.86)
		for i, name in enumerate(('play', 'heart', 'search')):
			c.icon(p, name, x + 14 + i * 52, self.height() - 34, 22, '#e8ffffff')
		p.end()


class Swatch(QWidget):
	"""Its own opaque painting is the ground for backdrop='self'."""

	def paintEvent(self, event):
		p = QPainter(self)
		p.fillRect(self.rect(), QColor('#26e0b0'))
		p.fillRect(0, 0, self.width(), self.height() // 2, QColor('#3fb5ff'))
		p.fillRect(self.width() // 3, 0, 24, self.height(), QColor('#ff4fa0'))
		c.text(p, 24, self.height() - 30, 'self', 20, QFont.Weight.Bold)
		p.end()


win = Window()
win.resize(W, H)

card = Card('Refracted', ['GlassEffect(backdrop="behind")', 'grabs the parent window behind the card', 'and bends it on the CPU tier.'], win)
card.setGeometry(70, 80, 430, 210)
pyrex.GlassEffect({'style': 'liquid', 'look': 'thin', 'tint': '#0b1030', 'tint-amount': .25, 'blur': .01},
            radius=28, backdrop='behind', content=True, target=card)

pane = Card('Frosted', ['GlassEffect(backdrop=image)', 'uses a fixed picture as the ground,', 'stretched to the widget.'], win)
pane.setGeometry(540, 330, 350, 190)
pyrex.GlassEffect({'style': 'frost', 'tint': '#101840', 'tint-amount': .35, 'blur': .12},
            radius=24, backdrop=win.backdrop, content=True, target=pane)

swatch = Swatch(win)
swatch.setGeometry(560, 60, 310, 190)
pyrex.GlassEffect({'style': 'liquid', 'look': 'thin'}, radius=28, target=swatch)

if shot:
	win.show()
	for _ in range(4):
		app.processEvents()
	path = sys.argv[sys.argv.index('--shot') + 1]
	win.grab().save(path, 'PNG')
	print('wrote', path)
	sys.exit(0)
win.show()
sys.exit(app.exec())
