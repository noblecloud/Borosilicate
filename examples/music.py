"""A small glass music player: album art, transport controls, seek, volume, shuffle and a playlist.

    python examples/music.py            # window (GPU tier when available, CPU fallback)
    python examples/music.py --shot out.png
    python examples/music.py --cpu      # force the CPU glass faces
"""
import math
import sys

import _common as c
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QListWidgetItem, QWidget

W, H = 920, 600
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import GlassBadge, GlassListWidget, GlassPushButton, GlassSlider, GlassSwitch

TRACKS = [
	{'title': 'Golden Hour Static', 'artist': 'Violet Harbour', 'album': 'Low Tide Sessions · 2026', 'length': 222,
	 'colors': ('#2a1458', '#b0307a', '#ff7a4d')},
	{'title': 'Neon Tide', 'artist': 'Paper Satellites', 'album': 'Slow Dissolve · 2026', 'length': 198,
	 'colors': ('#082f49', '#0ea5e9', '#22d3ee')},
	{'title': 'Slow Dissolve', 'artist': 'Mara Vale', 'album': 'Afterglow · 2025', 'length': 244,
	 'colors': ('#3b0764', '#a855f7', '#f0abfc')},
	{'title': 'Paper Moon', 'artist': 'The Quiet Hours', 'album': 'Night Bus · 2024', 'length': 187,
	 'colors': ('#1e293b', '#64748b', '#f59e0b')},
]


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0b1020'), (.5, '#141b38'), (1, '#1c2a4a')])
	c.glow(p, 120, 100, 420, '#4b5cff', .36)
	c.glow(p, 800, 560, 440, '#ff4f9a', .24)
	c.glow(p, 520, 240, 360, '#22d3ee', .16)
	p.setPen(c.rgba('#ffffff', .05))
	for i in range(-14, 44):
		p.drawLine(i * 26, 0, i * 26 + 260, H)
	p.end()
	return img


def label(parent, text, x, y, w, h, size=14, weight=QFont.Weight.Medium, align=Qt.AlignmentFlag.AlignLeft,
		  alpha=1.0):
	item = QLabel(text, parent)
	item.setGeometry(x, y, w, h)
	font = QFont(item.font())
	font.setPixelSize(size)
	font.setWeight(weight)
	item.setFont(font)
	palette = item.palette()
	color = QColor('#f4f7ff')
	color.setAlphaF(alpha)
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	item.setPalette(palette)
	item.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
	item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	return item


class AlbumArt(QWidget):
	def __init__(self, parent=None):
		super().__init__(parent)
		self.track = 0
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

	def setTrack(self, index):
		self.track = index % len(TRACKS)
		self.update()

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
		rect = QRectF(self.rect())
		path = QPainterPath()
		path.addRoundedRect(rect, 32, 32)
		p.setClipPath(path)
		a, b, d = TRACKS[self.track]['colors']
		gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
		gradient.setColorAt(0.0, QColor(a))
		gradient.setColorAt(0.55, QColor(b))
		gradient.setColorAt(1.0, QColor(d))
		p.fillRect(rect, gradient)
		# a sun and horizon bars that shift with the track
		cx, cy = rect.center().x(), rect.top() + rect.height() * 0.42
		r = rect.width() * 0.24
		sun = QLinearGradient(cx, cy - r, cx, cy + r)
		sun.setColorAt(0.0, QColor('#fff1a8'))
		sun.setColorAt(1.0, QColor('#ff6a5c'))
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(sun)
		p.drawEllipse(QPointF(cx, cy), r, r)
		p.setBrush(QColor(a))
		for i in range(9):
			p.drawRect(QRectF(rect.left(), cy + r * 0.12 + i * r * 0.19, rect.width(), r * 0.07 + i * r * 0.012))
		# low ridge lines
		for k, alpha in ((0.0, 0.55), (0.18, 0.72), (0.34, 0.9)):
			ridge = QPainterPath()
			base = rect.top() + rect.height() * (0.66 + k)
			ridge.moveTo(rect.left(), rect.bottom())
			x = rect.left()
			while x <= rect.right() + 8:
				y = base + (rect.height() * 0.06) * math.sin(x / 34.0 + self.track * 1.7 + k * 5)
				ridge.lineTo(x, y)
				x += 8
			ridge.lineTo(rect.right(), rect.bottom())
			p.setBrush(QColor(a))
			p.setOpacity(alpha)
			p.drawPath(ridge)
		p.setOpacity(1.0)
		p.setClipping(False)
		p.setBrush(Qt.BrushStyle.NoBrush)
		p.setPen(QPen(QColor(255, 255, 255, 85), 1.4))
		p.drawRoundedRect(rect.adjusted(0.7, 0.7, -0.7, -0.7), 31.5, 31.5)
		p.end()


view = GlassSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(QRectF(18, 18, W - 36, H - 36),
			 {'style': 'liquid', 'look': 'thin', 'tint': '#0b1220', 'tint-amount': .34, 'blur': .025}, radius=40)
palette = view.palette()
for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
			 QPalette.ColorRole.PlaceholderText, QPalette.ColorRole.HighlightedText):
	palette.setColor(role, QColor('#f4f7ff'))
palette.setColor(QPalette.ColorRole.Highlight, QColor('#7cc4ff'))
view.setPalette(palette)

art = AlbumArt(view)
art.setGeometry(36, 36, 360, 360)

label(view, 'Playlist', 36, 404, 200, 24, 13, QFont.Weight.DemiBold, alpha=.7)
playlist = GlassListWidget(view, radius=16)
playlist.setGeometry(36, 432, 360, 140)
playlist.setSpacing(2)
playlist.setUniformItemSizes(True)
playlist.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
for track in TRACKS:
	item = QListWidgetItem(f"{track['title']}  ·  {track['artist']}")
	item.setSizeHint(QSize(0, 30))
	playlist.addItem(item)

x = 440
label(view, 'NOW PLAYING', x, 44, 300, 20, 12, QFont.Weight.DemiBold, alpha=.65)
title_label = label(view, TRACKS[0]['title'], x, 68, 440, 42, 30, QFont.Weight.Bold)
artist_label = label(view, TRACKS[0]['artist'], x, 112, 420, 26, 17, alpha=.86)
album_label = label(view, TRACKS[0]['album'], x, 140, 420, 22, 13, alpha=.58)

progress = GlassSlider(Qt.Orientation.Horizontal, view)
progress.setGeometry(x, 184, 440, 36)
progress.setRange(0, TRACKS[0]['length'])
progress.setValue(72)
now_label = label(view, '1:12', x, 224, 80, 20, 12, alpha=.62)
total_label = label(view, '3:42', x + 360, 224, 80, 20, 12, align=Qt.AlignmentFlag.AlignRight, alpha=.62)

def transport_icon(kind):
	pixmap = QPixmap(48, 48)
	pixmap.fill(Qt.GlobalColor.transparent)
	painter = QPainter(pixmap)
	painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
	painter.translate(24, 24)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor('#f4f7ff'))
	if kind == 'play':
		path = QPainterPath()
		path.moveTo(-7, -10)
		path.lineTo(10, 0)
		path.lineTo(-7, 10)
		path.closeSubpath()
		painter.drawPath(path)
	elif kind == 'pause':
		painter.drawRoundedRect(QRectF(-8, -10, 6, 20), 2, 2)
		painter.drawRoundedRect(QRectF(2, -10, 6, 20), 2, 2)
	elif kind == 'next':
		path = QPainterPath()
		path.moveTo(-10, -9)
		path.lineTo(3, 0)
		path.lineTo(-10, 9)
		path.closeSubpath()
		painter.drawPath(path)
		painter.drawRoundedRect(QRectF(5, -9, 4, 18), 1.6, 1.6)
	else:
		painter.scale(-1, 1)
		path = QPainterPath()
		path.moveTo(-10, -9)
		path.lineTo(3, 0)
		path.lineTo(-10, 9)
		path.closeSubpath()
		painter.drawPath(path)
		painter.drawRoundedRect(QRectF(5, -9, 4, 18), 1.6, 1.6)
	painter.end()
	return QIcon(pixmap)


prev_button = GlassPushButton(view, radius=24)
prev_button.setIcon(transport_icon('prev'))
prev_button.setIconSize(QSize(20, 20))
prev_button.setGeometry(x + 132, 252, 48, 48)
play_button = GlassPushButton(view, radius=28)
play_button.setIcon(transport_icon('play'))
play_button.setIconSize(QSize(22, 22))
play_button.setGeometry(x + 192, 248, 56, 56)
next_button = GlassPushButton(view, radius=24)
next_button.setIcon(transport_icon('next'))
next_button.setIconSize(QSize(20, 20))
next_button.setGeometry(x + 260, 252, 48, 48)

shuffle = GlassSwitch(view, checked=True)
shuffle.setGeometry(x, 326, 52, 30)
label(view, 'Shuffle', x + 64, 328, 100, 24, 13, alpha=.82)
repeat = GlassSwitch(view, checked=False)
repeat.setGeometry(x + 190, 326, 52, 30)
label(view, 'Repeat', x + 254, 328, 100, 24, 13, alpha=.82)

label(view, 'Volume', x, 396, 80, 24, 13, alpha=.76)
volume = GlassSlider(Qt.Orientation.Horizontal, view)
volume.setGeometry(x + 84, 388, 280, 36)
volume.setRange(0, 100)
volume.setValue(68)
volume_badge = GlassBadge('68%', view)
volume_badge.move(x + 382, 394)

state = {'index': 0, 'playing': False, 'syncing': False}


def fmt_time(seconds):
	seconds = max(0, int(seconds))
	return f'{seconds // 60}:{seconds % 60:02d}'


def sync_progress():
	state['syncing'] = True
	track = TRACKS[state['index']]
	progress.setRange(0, track['length'])
	progress.setValue(min(progress.value(), track['length']))
	now_label.setText(fmt_time(progress.value()))
	total_label.setText(fmt_time(track['length']))
	state['syncing'] = False


def select_track(index):
	state['index'] = index % len(TRACKS)
	track = TRACKS[state['index']]
	title_label.setText(track['title'])
	artist_label.setText(track['artist'])
	album_label.setText(track['album'])
	art.setTrack(state['index'])
	progress.blockSignals(True)
	progress.setRange(0, track['length'])
	progress.setValue(0)
	progress.blockSignals(False)
	playlist.blockSignals(True)
	playlist.setCurrentRow(state['index'])
	playlist.blockSignals(False)
	sync_progress()


def toggle_play():
	state['playing'] = not state['playing']
	play_button.setIcon(transport_icon('pause' if state['playing'] else 'play'))
	if state['playing']:
		timer.start()
	else:
		timer.stop()


def step_track(delta):
	select_track(state['index'] + delta)


def tick():
	if not state['playing']:
		return
	value = progress.value() + 1
	if value >= TRACKS[state['index']]['length']:
		step_track(1)
	else:
		progress.setValue(value)
		sync_progress()


def on_progress(value):
	if state['syncing']:
		return
	sync_progress()


def on_volume(value):
	volume_badge.setText(f'{int(value)}%')


timer = QTimer(view)
timer.setInterval(1000)
timer.timeout.connect(tick)
play_button.clicked.connect(toggle_play)
prev_button.clicked.connect(lambda: step_track(-1))
next_button.clicked.connect(lambda: step_track(1))
progress.valueChanged.connect(on_progress)
playlist.currentRowChanged.connect(lambda row: select_track(row) if row >= 0 else None)
volume.valueChanged.connect(on_volume)
select_track(0)
progress.setValue(72)
sync_progress()
state['playing'] = True
play_button.setIcon(transport_icon('pause'))
timer.start()
sys.exit(c.run(view, 'Music'))
