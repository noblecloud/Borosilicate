"""The controls strip on the website's home page: a few real controls on one glass card, in the site's colours.

    python tools/site_controls.py --shot site/assets/examples/controls.png
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'examples'))
import _common as c
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPalette

W, H = 1100, 300
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

ACCENT = '#7b61ff'


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0c0f1f'), (1, '#161a36')])
	c.glow(p, 160, 40, 420, '#7a4dff', .45)
	c.glow(p, 980, 60, 380, '#0aa5c9', .38)
	c.glow(p, 620, 360, 340, '#ff4f9a', .22)
	p.end()
	return img


view = pyrex.GlassSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(QRectF(32, 32, W - 64, H - 64),
			 {'style': 'liquid', 'look': 'thin', 'tint': '#0c0f1f', 'tint-amount': .3, 'blur': .02}, radius=32)
palette = view.palette()
for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
			 QPalette.ColorRole.PlaceholderText, QPalette.ColorRole.HighlightedText):
	palette.setColor(role, QColor('#e8eaf6'))
palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
view.setPalette(palette)


def font(widget, size=14, weight=QFont.Weight.Medium):
	f = QFont(widget.font())
	f.setPixelSize(size)
	f.setWeight(weight)
	widget.setFont(f)


X, ROW1, ROW2, GAP = 80, 84, 172, 24
search = pyrex.GlassSearchField(view)
search.setPlaceholderText('Search')
search.setGeometry(X, ROW1, 300, 44)
mode = pyrex.GlassSegmentedControl(['Day', 'Week', 'Month'], 1, view)
mode.setGeometry(X + 300 + GAP, ROW1 + 2, 264, 40)
switch = pyrex.GlassSwitch(view, checked=True)
switch.move(W - X - switch.sizeHint().width(), ROW1 + 7)

level = pyrex.GlassSlider(Qt.Orientation.Horizontal, view)
level.setValue(62)
level.setGeometry(X, ROW2 + 8, 300, 28)
cancel = pyrex.GlassPushButton('Cancel', view)
cancel.setGeometry(W - X - 132 - 16 - 132, ROW2, 132, 44)
save = pyrex.GlassPushButton('Save', view, variant='filled', tint=ACCENT)
save.setGeometry(W - X - 132, ROW2, 132, 44)
for widget in (search, mode, cancel, save):
	font(widget, 15)
for widget in view.findChildren(pyrex.GlassPushButton):
	widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
view.setFocus()
sys.exit(c.run(view, 'Controls'))
