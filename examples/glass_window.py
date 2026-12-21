"""A small glass top-level window with a few controls.

The window asks the OS compositor for a blurred backdrop (Windows 11 DWM, Wayland ext-background-effect-v1 or KDE
X11) and paints Borosilicate's tint wash, rim, sheen and hairline over it. Where no compositor path is available it
is an opaque window with a painted backdrop (the image below, or the built-in grid) and logs why.

	python examples/glass_window.py
	python examples/glass_window.py --dark
	python examples/glass_window.py --shot out.png      # offscreen 2x PNG, opaque painted fallback
"""
import sys

DARK = '--dark' in sys.argv
import _common as c
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

W, H = 760, 460
app = c.app('--shot' in sys.argv)
import borosilicate as pyrex

role = pyrex.palette.role


def setPalette():
	pal = QPalette()
	window = QColor(28, 28, 34) if DARK else QColor(244, 244, 247)
	label = role('label', DARK)
	for r in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
		pal.setColor(r, label)
	for r in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
		pal.setColor(r, window)
	pal.setColor(QPalette.ColorRole.PlaceholderText, role('secondaryLabel', DARK))
	pal.setColor(QPalette.ColorRole.Highlight, role('accent', DARK))
	pal.setColor(QPalette.ColorRole.HighlightedText, QColor('#ffffff'))
	app.setPalette(pal)


setPalette()


def wallpaper():
	"""A soft colour field with stripes, shown if the window falls back to a painted backdrop."""
	img, p = c.canvas(W, H)
	if DARK:
		base = [(0, '#161a3a'), (.55, '#2a1c4e'), (1, '#10263a')]
		spots = [(180, 120, 360, '#5b3fd0', .8), (620, 140, 340, '#d2428f', .65), (420, 430, 420, '#1f9bb8', .7)]
	else:
		base = [(0, '#ffe7d1'), (.5, '#f6d4e6'), (1, '#cfe0ff')]
		spots = [(160, 100, 360, '#ff9f7a', .8), (620, 120, 340, '#b9a2ff', .75), (380, 440, 440, '#7ed0e8', .7)]
	c.vgrad(p, QRectF(0, 0, W, H), base)
	for x, y, r, col, a in spots:
		c.glow(p, x, y, r, col, a)
	p.setPen(c.rgba('#ffffff', .18))
	for i in range(-12, 36):
		p.drawLine(i * 28, 0, i * 28 + 180, H)
	p.end()
	return img


win = pyrex.GlassWindow(material='acrylic', tint='#ffffff', radius=24)
win.setWindowTitle('Glass window')
win.resize(W, H)
win.setBackdrop(wallpaper())
# A window the harness may show must not take keyboard focus or activate itself.
win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
win.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)

layout = QVBoxLayout(win)
layout.setContentsMargins(32, 28, 32, 28)
layout.setSpacing(14)

title = QLabel('Glass window')
title.setFont(c.font(24, QFont.Weight.Bold))
layout.addWidget(title)
subtitle = QLabel('Native desktop glass, level 1: the compositor blurs what is behind this window.')
subtitle.setFont(c.font(13, QFont.Weight.Normal))
layout.addWidget(subtitle)

search_row = QHBoxLayout()
search_row.setSpacing(10)
search = pyrex.GlassSearchField(win)
search.setPlaceholderText('Search')
search.setFixedHeight(32)
search_row.addWidget(search, 1)
action = pyrex.GlassPushButton('Continue', win, variant='filled')
action.setFixedHeight(32)
search_row.addWidget(action)
layout.addLayout(search_row)

mode_row = QHBoxLayout()
mode_row.setSpacing(12)
mode_label = QLabel('Mode')
mode_label.setFont(c.font(13, QFont.Weight.Medium))
mode_row.addWidget(mode_label)
mode = pyrex.GlassSegmentedControl(['Acrylic', 'Mica', 'None'], 0, win)
mode.setFixedSize(216, 28)
mode_row.addWidget(mode)
mode_row.addStretch(1)
layout.addLayout(mode_row)

toggle_row = QHBoxLayout()
toggle_row.setSpacing(12)
toggle_label = QLabel('Blur behind')
toggle_label.setFont(c.font(13, QFont.Weight.Medium))
toggle_row.addWidget(toggle_label)
toggle = pyrex.GlassSwitch(checked=True, glass='regular')
toggle_row.addWidget(toggle)
toggle_row.addSpacing(16)
volume_label = QLabel('Volume')
volume_label.setFont(c.font(13, QFont.Weight.Medium))
toggle_row.addWidget(volume_label)
volume = pyrex.GlassSlider(Qt.Orientation.Horizontal, win)
volume.setRange(0, 100)
volume.setValue(64)
volume.setFixedWidth(170)
toggle_row.addWidget(volume)
toggle_row.addStretch(1)
layout.addLayout(toggle_row)
layout.addStretch(1)

hint = QLabel('Opaque painted fallback when no compositor path is available.')
hint.setFont(c.font(12, QFont.Weight.Normal))
hint.setWordWrap(True)
layout.addWidget(hint)


def run():
	opts = c.parse()
	if opts.shot:
		image = win.grabImage(2.0)
		image.save(opts.shot, 'PNG')
		print('wrote', opts.shot)
		print(f'backdrop mode: {win.backdropMode} ({win.backdropReason})')
		win.close()
		return 0
	win.show()
	print(f'backdrop mode: {win.backdropMode} ({win.backdropReason})')
	return app.exec()


if __name__ == '__main__':
	sys.exit(run())
