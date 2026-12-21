"""Moving light: panes over a busy backdrop whose rim light moves with a scroll area or a fixed angle.

    python examples/moving_light.py            # window (GPU tier when available, CPU fallback)
    python examples/moving_light.py --shot out.png
    python examples/moving_light.py --cpu      # force the CPU glass faces

The top picker switches between two ways to move the light. In Fixed mode the light sits at 135 degrees; in Scroll
mode the lamp is bound to the scroll area's bars. The Smooth switch runs the light through a spring; turn it off
(or enable reduced motion) and it jumps straight to the target.
"""
import sys

import _common as c
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPalette
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QWidget

W, H = 1080, 760
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

DARK = '--dark' in sys.argv


def backdrop():
	img, p = c.canvas(W, H)
	if DARK:
		c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0d1230'), (.5, '#241a4d'), (1, '#0b2a3a')])
		c.glow(p, 150, 140, 420, '#5b3fd0', .85)
		c.glow(p, 900, 180, 400, '#ff4f9a', .55)
		c.glow(p, 560, 660, 520, '#22d3ee', .50)
		line = '#ffffff'
	else:
		c.vgrad(p, QRectF(0, 0, W, H), [(0, '#ffe7d1'), (.5, '#f6d4e6'), (1, '#cfe0ff')])
		c.glow(p, 140, 130, 400, '#ff9f7a', .85)
		c.glow(p, 920, 160, 420, '#b9a2ff', .80)
		c.glow(p, 560, 650, 520, '#7ed0e8', .80)
		line = '#ffffff'
	p.setPen(c.rgba(line, .22 if DARK else .38))
	for i in range(-20, 60):
		p.drawLine(i * 32, 0, i * 32 + 320, H)
	for i in range(-10, 34):
		p.drawLine(0, i * 32, W, i * 32 - 180)
	p.setPen(c.rgba(line, .55))
	for x, y, r in ((170, 250, 60), (820, 230, 82), (610, 600, 48), (980, 640, 34), (330, 590, 28)):
		p.setBrush(c.rgba('#ffffff', .18))
		p.drawEllipse(QPointF(x, y), r, r)
	# Big letters behind the glass make the lens distortion easy to see.
	p.setPen(c.rgba(line, .55 if DARK else .50))
	font = QFont('Inter')
	font.setPixelSize(190)
	font.setWeight(QFont.Weight.Black)
	p.setFont(font)
	p.drawText(QRectF(0, 220, W, 260), Qt.AlignmentFlag.AlignHCenter, 'LIGHT')
	p.end()
	return img


def label(parent, text, x, y, w, h, size=14, weight=QFont.Weight.Medium, alpha=1.0,
		  align=Qt.AlignmentFlag.AlignLeft):
	item = QLabel(text, parent)
	item.setGeometry(x, y, w, h)
	font = QFont(item.font())
	font.setPixelSize(size)
	font.setWeight(weight)
	item.setFont(font)
	palette = item.palette()
	color = QColor('#f4f7ff') if DARK else QColor('#10233a')
	color.setAlphaF(alpha)
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	item.setPalette(palette)
	item.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
	item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	return item


class MovingSurface(pyrex.GlassSurface):
	pass


view = MovingSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
palette = view.palette()
for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
	palette.setColor(role, QColor('#f4f7ff' if DARK else '#10233a'))
palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(244, 247, 255, 120) if DARK else QColor(16, 35, 58, 120))
palette.setColor(QPalette.ColorRole.Highlight, QColor('#3b82f6'))
view.setPalette(palette)

# Three free-floating lenses over the busy part of the backdrop, and a panel below for the controls.
view.addPane(QRectF(40, 132, 340, 260), {'style': 'liquid', 'look': 'thin'}, radius=48, name='left lens')
view.addPane(QRectF(398, 132, 260, 260), {'style': 'liquid'}, radius=64, name='round lens')
view.addPane(QRectF(676, 132, 364, 260), {'style': 'liquid', 'look': 'thin'}, radius=40, name='right lens')
view.addPane(QRectF(40, 420, 1000, 300), {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': .10},
			 radius=38, name='panel')

label(view, 'Moving light', 48, 36, 420, 42, 32, QFont.Weight.Bold)
label(view, 'Scroll moves the lamp; the rims and faces follow it.', 50, 76, 600, 22, 14, alpha=.72)

smooth = True
mode = pyrex.GlassSegmentedControl(['Fixed', 'Scroll'], 0, view, radius=18)
mode.setGeometry(W - 48 - 224, 34, 224, 36)

# A scroll area whose bars move the lamp in Scroll mode.
scroll = QScrollArea(view)
scroll.setGeometry(64, 448, 360, 244)
scroll.setFrameShape(QFrame.Shape.NoFrame)
scroll.setWidgetResizable(False)
scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
scroll.setStyleSheet('QScrollArea { background: transparent; border: none; } QScrollArea > QWidget > QWidget { background: transparent; }')
scroll.viewport().setAutoFillBackground(False)
scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
content = QWidget()
content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
content.setAutoFillBackground(False)
content.setFixedSize(620, 560)
rows = [
	'Chromatic dispersion', 'Rim light follows the lamp', 'Bevel bends the backdrop', 'Spring-smoothed motion',
	'Controls follow the light', 'Scroll bars drive the lamp', 'Reduced motion jumps', 'Normal map per shape',
	'Relight without rebuilding', 'Merged groups share one light', 'CPU and GPU agree', 'Glass all the way down',
]
for i, text in enumerate(rows):
	row = QWidget(content)
	row.setGeometry(8, 8 + i * 44, 590, 36)
	label(row, text, 16, 0, 560, 36, 13)
scroll.setWidget(content)

label(view, 'Two ways to move the light', 456, 454, 360, 26, 16, QFont.Weight.DemiBold)
paragraph = label(view, 'In Scroll mode the lamp is bound to the scroll bars: drag the vertical bar down, or the '
					   'horizontal bar across.',
				   456, 482, 548, 56, 13, alpha=.70)
paragraph.setWordWrap(True)
label(view, 'Smooth', 456, 554, 120, 26, 13)
smooth_switch = pyrex.GlassSwitch(view, checked=True)
smooth_switch.setGeometry(540, 552, 52, 30)
helper = label(view, 'Spring the light toward its target; off jumps straight there.', 610, 554, 380, 26, 12, alpha=.62)
helper.setWordWrap(True)


def apply_mode():
	if mode.currentIndex() == 1:
		apply_scroll_light()
	else:
		view.setLight(135, smooth=smooth)


def apply_scroll_light():
	if mode.currentIndex() != 1:
		return
	vbar = scroll.verticalScrollBar()
	hbar = scroll.horizontalScrollBar()
	v = vbar.value() / max(1, vbar.maximum())
	h = hbar.value() / max(1, hbar.maximum())
	# Vertical scroll sweeps the lamp left to right; horizontal scroll moves it top to bottom.
	lamp = QPointF(80 + v * (W - 160), 90 + h * (H - 180))
	view.setLight(lamp, smooth=smooth)


def on_smooth(checked):
	global smooth
	smooth = bool(checked)
	apply_mode()


mode.currentChanged.connect(lambda _index: apply_mode())
scroll.verticalScrollBar().valueChanged.connect(lambda _value: apply_scroll_light())
scroll.horizontalScrollBar().valueChanged.connect(lambda _value: apply_scroll_light())
smooth_switch.toggled.connect(on_smooth)

if '--shot' in sys.argv:
	# A deterministic still: lamp upper left over the lenses, light moving across the faces.
	view.setLight(135)
else:
	apply_mode()
	QTimer.singleShot(0, apply_scroll_light)

sys.exit(c.run(view, 'Moving light'))
