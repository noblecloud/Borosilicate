"""The glass controls as a believable desktop app: a settings window inset in a soft wallpaper.

The window has a floating glass sidebar, a glass toolbar (back and forward, title, view control, share, search),
and a settings pane of grouped inset sections (segmented control, accent swatches, switches with descriptions,
checkbox, radios, slider with labelled ends, labelled progress bar, stepper, pop-up button, text field and a
button row) above a row of tiles (weather, stat, sparkline). Floating overlays show the overlay glass: a
notification, a media-player capsule, a tooltip under a toolbar button and an open context menu.

	python examples/glass_controls.py            # window (GPU tier when available, CPU fallback)
	python examples/glass_controls.py --dark     # dark wallpaper and dark appearance
	python examples/glass_controls.py --shot out.png
	python examples/glass_controls.py --cpu      # force the CPU glass faces

The inset sections (`Group`) are built here out of plain widgets; the kit has no grouped list container yet. Menus
and tooltips are top-level windows, so `--shot` grabs them separately and composites them into the PNG.
"""
import math
import sys

import _common as c
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

W, H = 1440, 900
DARK = '--dark' in sys.argv
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import (GLASS_DARK, GLASS_FIELD, GLASS_REGULAR, GlassCheckBox, GlassColorSwatch, GlassComboBox,
								   GlassLineEdit, GlassMediaControls, GlassMenu, GlassNotification, GlassPopover,
								   GlassProgressBar, GlassPushButton, GlassRadioButton, GlassSearchField,
								   GlassSegmentedControl, GlassSidebar, GlassSlider, GlassSparkline, GlassStatTile,
								   GlassStepper, GlassSwitch, GlassToolBar, GlassToolButton, GlassTooltip,
								   GlassWeatherTile)
from borosilicate.palette import role

MATERIAL = GLASS_DARK if DARK else GLASS_REGULAR
FIELD = GLASS_DARK if DARK else GLASS_FIELD
WIN = QRectF(48, 92, 1344, 784)      # the app window in the wallpaper
SIDE = QRectF(58, 102, 236, 764)     # the floating sidebar, inset 10 px
BAR = QRectF(310, 102, 1072, 56)     # the toolbar, inset 10 px from the window's right edge
PANE = QRectF(310, 176, 1072, 690)   # the settings pane: 16 px side margins, columns 32 px apart
NOTE = QRectF(1040, 16, 344, 66)
PLAYER = QRectF(516, 768, 660, 64)   # centred in the content area (310 to 1382)
RADIUS = 26


def setPalette():
	pal = QPalette()
	window = QColor(28, 28, 34) if DARK else QColor(244, 244, 247)
	label = role('label', DARK)
	for r in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
		pal.setColor(r, label)
	pal.setColor(QPalette.ColorRole.Window, window)
	pal.setColor(QPalette.ColorRole.Base, window)
	pal.setColor(QPalette.ColorRole.Button, window)
	pal.setColor(QPalette.ColorRole.PlaceholderText, role('secondaryLabel', DARK))
	pal.setColor(QPalette.ColorRole.Highlight, role('accent', DARK))
	pal.setColor(QPalette.ColorRole.HighlightedText, QColor('#ffffff'))
	app.setPalette(pal)


setPalette()


# --- wallpaper ----------------------------------------------------------------------------------------------------

def softLayer(draw, shrink):
	"""A full-size layer drawn at 1/shrink size and scaled back up smoothly: big soft edges."""
	small = QImage(W * 2 // shrink, H * 2 // shrink, QImage.Format.Format_ARGB32_Premultiplied)
	small.fill(Qt.GlobalColor.transparent)
	p = QPainter(small)
	p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
	p.scale(2.0 / shrink, 2.0 / shrink)
	draw(p)
	p.end()
	return small.scaled(W * 2, H * 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def blobPath(cx, cy, rx, ry, wobble, phase=0.0):
	path = QPainterPath()
	n = 48
	for i in range(n + 1):
		a = i / n * math.tau
		k = 1 + wobble[0] * math.sin(2 * a + phase) + wobble[1] * math.sin(3 * a + phase * 1.7)
		pt = QPointF(cx + rx * k * math.cos(a), cy + ry * k * math.sin(a))
		path.moveTo(pt) if i == 0 else path.lineTo(pt)
	path.closeSubpath()
	return path


def wallpaper():
	img, p = c.canvas(W, H)
	if DARK:
		base = [(0, '#161a3a'), (.55, '#2a1c4e'), (1, '#10263a')]
		shapes = [(260, 260, 520, 330, '#5b3fd0', .85, 0.3), (1180, 220, 480, 300, '#d2428f', .70, 1.1),
				  (760, 780, 700, 300, '#1f9bb8', .75, 2.0), (80, 800, 380, 260, '#7a35c9', .70, 0.6)]
		glows = [(1250, 760, 420, '#ff8a5c', .30), (300, 700, 380, '#3d7bff', .30)]
	else:
		base = [(0, '#ffe7d1'), (.5, '#f6d4e6'), (1, '#cfe0ff')]
		shapes = [(250, 200, 560, 340, '#ff9f7a', .85, 0.3), (1200, 180, 520, 320, '#b9a2ff', .80, 1.1),
				  (720, 800, 760, 300, '#7ed0e8', .80, 2.0), (120, 520, 360, 420, '#ff9a8a', .85, 0.6),
				  (1340, 760, 380, 260, '#ff8fb8', .65, 1.5)]
		glows = [(700, 380, 520, '#fff6d8', .55)]
	c.vgrad(p, QRectF(0, 0, W, H), base)
	p.end()
	wp = QImage(img)

	def draw(q):
		q.setPen(Qt.PenStyle.NoPen)
		for cx, cy, rx, ry, col, alpha, ph in shapes:
			q.setBrush(c.rgba(col, alpha))
			q.drawPath(blobPath(cx, cy, rx, ry, (.10, .06), ph))
		for cx, cy, r, col, alpha in glows:
			c.glow(q, cx, cy, r, col, alpha)
	layer = softLayer(draw, 6)
	q = QPainter(wp)
	q.drawImage(0, 0, layer)
	q.end()
	return wp


def shadowImage(w, h, radius, blur, alpha):
	"""A blurred rounded-rect shadow at 2x: the shape is (w, h) logical px and the image has 2 * blur of margin on each side."""
	pad = int(blur * 2)
	img = QImage((int(w) + 2 * pad) * 2, (int(h) + 2 * pad) * 2, QImage.Format.Format_ARGB32_Premultiplied)
	img.fill(Qt.GlobalColor.transparent)
	q = QPainter(img)
	q.setRenderHint(QPainter.RenderHint.Antialiasing)
	q.setPen(Qt.PenStyle.NoPen)
	q.setBrush(QColor(0, 0, 0))
	q.drawRoundedRect(QRectF(pad * 2, pad * 2, w * 2, h * 2), radius * 2, radius * 2)
	q.end()
	f = max(2, int(blur))
	for k in (f, max(2, f // 2)):
		small = img.scaled(max(1, img.width() // k), max(1, img.height() // k), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		img = small.scaled(img.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	out = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
	out.fill(Qt.GlobalColor.transparent)
	q = QPainter(out)
	q.setOpacity(alpha)
	q.drawImage(0, 0, img)
	q.end()
	return out


def drawShadow(p, rect, radius, blur, dy, light, dark):
	"""Paint a soft contact shadow for `rect` (logical px, p is in logical px) with the shape itself cut out."""
	img = shadowImage(rect.width(), rect.height(), radius, blur, dark if DARK else light)
	pad = int(blur * 2)
	p.save()
	p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
	hole = QPainterPath()
	hole.addRect(QRectF(rect.adjusted(-pad * 2, -pad * 2, pad * 2, pad * 2 + dy + 8)))
	shape = QPainterPath()
	shape.addRoundedRect(rect, radius, radius)
	p.setClipPath(hole.subtracted(shape))
	p.drawImage(QRectF(rect.x() - pad, rect.y() - pad + dy, img.width() / 2, img.height() / 2), img)
	p.restore()


def withWindow(wp, pieces=()):
	"""The wallpaper with the window baked in: a soft shadow outside it, a blurred, washed fill inside and the shadows of the floating pieces."""
	out = QImage(wp)
	rect = WIN
	round_ = QPainterPath()
	round_.addRoundedRect(rect, RADIUS, RADIUS)

	def shadow(q):
		q.setPen(Qt.PenStyle.NoPen)
		q.setBrush(QColor(0, 0, 0, 150 if DARK else 56))
		q.drawRoundedRect(rect.translated(0, 22), RADIUS, RADIUS)
	sh = softLayer(shadow, 14)
	sh = sh.scaled(W // 2, H // 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	sh = sh.scaled(W * 2, H * 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	p = QPainter(out)
	p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
	p.save()
	outside = QPainterPath()
	outside.addRect(QRectF(0, 0, W * 2, H * 2))
	scaled = QPainterPath()
	scaled.addRoundedRect(QRectF(rect.x() * 2, rect.y() * 2, rect.width() * 2, rect.height() * 2), RADIUS * 2, RADIUS * 2)
	p.setClipPath(outside.subtracted(scaled))
	p.drawImage(0, 0, sh)
	p.restore()
	blurred = out.scaled(W // 12, H // 12, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	blurred = blurred.scaled(W * 2, H * 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	p.scale(2, 2)
	p.setClipPath(round_)
	p.drawImage(QRectF(0, 0, W, H), blurred)
	p.fillRect(QRectF(0, 0, W, H), QColor(12, 12, 18, 150) if DARK else QColor(255, 255, 255, 140))
	p.setClipping(False)
	p.setBrush(Qt.BrushStyle.NoBrush)
	p.setPen(QPen(c.rgba('#ffffff', .16 if DARK else .85), 1))
	p.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), RADIUS, RADIUS)
	for rect_, radius_, blur_, dy_, light_, dark_ in pieces:
		drawShadow(p, rect_, radius_, blur_, dy_, light_, dark_)
	p.end()
	return out


# --- small helpers ------------------------------------------------------------------------------------------------

def text(parent, s, size=13, weight=QFont.Weight.Normal, kind='label'):
	item = QLabel(s, parent)
	font = QFont(item.font())
	font.setPixelSize(size)
	font.setWeight(weight)
	item.setFont(font)
	pal = item.palette()
	for r in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
		pal.setColor(r, role(kind, DARK))
	item.setPalette(pal)
	item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	return item


def glyph(name, size=18, flip=False):
	dpr = 2
	pm = QPixmap(size * dpr, size * dpr)
	pm.setDevicePixelRatio(dpr)
	pm.fill(Qt.GlobalColor.transparent)
	p = QPainter(pm)
	p.setRenderHint(QPainter.RenderHint.Antialiasing)
	if flip:
		p.translate(size, 0)
		p.scale(-1, 1)
	c.icon(p, name, size / 2, size / 2, size * .8, role('label', DARK).name(QColor.NameFormat.HexArgb))
	p.end()
	return QIcon(pm)


def toolButton(parent, name, flip=False):
	b = GlassToolButton(parent, glass=MATERIAL)
	b.setIcon(glyph(name, 18, flip))
	b.setIconSize(QSize(18, 18))
	b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
	b.setFixedSize(40, 34)
	b.setProperty('glassRadius', 17)
	return b


class Group(QFrame):
	"""An inset list: one rounded container, rows with a title and detail on the left and a control on the right,
	hairline separators between rows."""

	def __init__(self, parent=None):
		super().__init__(parent)
		self.setFrameShape(QFrame.Shape.NoFrame)
		self._v = QVBoxLayout(self)
		self._v.setContentsMargins(0, 4, 0, 4)
		self._v.setSpacing(0)
		self._rows = 0

	def addRow(self, title, detail='', control=None, height=None):
		if self._rows:
			self._v.addWidget(Separator(self))
		self._rows += 1
		row = QWidget(self)
		row.setFixedHeight(height or (56 if detail else 48))
		h = QHBoxLayout(row)
		h.setContentsMargins(16, 0, 16, 0)
		h.setSpacing(14)
		col = QVBoxLayout()
		col.setContentsMargins(0, 0, 0, 0)
		col.setSpacing(1)
		col.addStretch(1)
		col.addWidget(text(row, title, 13, QFont.Weight.Medium))
		if detail:
			col.addWidget(text(row, detail, 11, QFont.Weight.Normal, 'secondaryLabel'))
		col.addStretch(1)
		h.addLayout(col, 1)
		if control is not None:
			h.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
		self._v.addWidget(row)
		return row

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
		p.setPen(QPen(role('separator', DARK), 1))
		p.setBrush(role('controlFill', DARK) if DARK else QColor(255, 255, 255, 150))
		p.drawRoundedRect(rect, 14, 14)
		p.end()


class Separator(QWidget):
	def __init__(self, parent):
		super().__init__(parent)
		self.setFixedHeight(1)

	def paintEvent(self, event):
		p = QPainter(self)
		p.setPen(role('separator', DARK))
		p.drawLine(16, 0, self.width() - 16, 0)
		p.end()


def section(title, group):
	box = QWidget()
	v = QVBoxLayout(box)
	v.setContentsMargins(0, 0, 0, 0)
	v.setSpacing(8)
	header = text(box, title, 12, QFont.Weight.DemiBold, 'secondaryLabel')
	header.setContentsMargins(16, 0, 0, 0)
	v.addWidget(header)
	v.addWidget(group)
	return box


def holder(*widgets, spacing=8):
	box = QWidget()
	h = QHBoxLayout(box)
	h.setContentsMargins(0, 0, 0, 0)
	h.setSpacing(spacing)
	for w in widgets:
		h.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
	return box


# --- the window ---------------------------------------------------------------------------------------------------

view = GlassSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
# fixed: the layout, the baked shadows and the window wash are drawn for this size, so the system must not shrink it
view.setFixedSize(W, H)
view.setPalette(app.palette())

# sidebar
sidebar = GlassSidebar(view, glass=MATERIAL, radius=18)
sidebar.setGeometry(SIDE.toRect())
sl = sidebar.layout()
sl.setContentsMargins(10, 18, 10, 14)
sl.setSpacing(2)
head = text(sidebar, 'Favourites', 11, QFont.Weight.DemiBold, 'secondaryLabel')
head.setContentsMargins(10, 8, 0, 4)
sl.addWidget(head)
for i, (name, badge) in enumerate((('Inbox', '3'), ('Drafts', None), ('Sent', None), ('Archive', None))):
	sidebar.addRow(name, badge=badge, selected=(i == 0))
head = text(sidebar, 'Tags', 11, QFont.Weight.DemiBold, 'secondaryLabel')
head.setContentsMargins(10, 18, 0, 4)
sl.addWidget(head)
for name in ('Work', 'Travel', 'Receipts'):
	sidebar.addRow(name)
sl.addStretch(1)
for line, size, weight, kind in (('Alex Morgan', 13, QFont.Weight.Medium, 'label'), ('Signed in', 11, QFont.Weight.Normal, 'secondaryLabel')):
	item = text(sidebar, line, size, weight, kind)
	item.setContentsMargins(10, 0, 0, 0)
	sl.addWidget(item)

# toolbar
bar = GlassToolBar(view, glass=MATERIAL, radius=18)
bar.setMovable(False)
bar.setGeometry(BAR.toRect())
bar.layout().setContentsMargins(10, 0, 10, 0)
bar.layout().setSpacing(8)
back = toolButton(bar, 'chevron', flip=True)
forward = toolButton(bar, 'chevron')
back.setFixedSize(36, 34)
forward.setFixedSize(36, 34)
bar.addWidget(back)
bar.addWidget(forward)
bar.addTitle('Preferences').setMinimumWidth(120)
bar.addSpacer()
views = GlassSegmentedControl(['List', 'Columns', 'Gallery'], 0, bar, glass=MATERIAL)
views.setFixedSize(250, 34)
bar.addWidget(views)
share = toolButton(bar, 'share')
bar.addWidget(share)
search = GlassSearchField(bar, glass=FIELD)
search.setPlaceholderText('Search')
search.setFixedSize(190, 34)
bar.addWidget(search)

# content
pane = QWidget(view)
pane.setGeometry(PANE.toRect())
grid = QHBoxLayout(pane)
grid.setContentsMargins(16, 0, 16, 0)
grid.setSpacing(32)


def column():
	box = QVBoxLayout()
	box.setSpacing(24)
	return box


left, right = column(), column()

# appearance
appearance = Group()
theme = GlassSegmentedControl(['Light', 'Dark', 'Auto'], 1 if DARK else 0, appearance, glass=MATERIAL)
theme.setFixedSize(210, 32)
appearance.addRow('Theme', 'Windows and controls follow this', theme)
swatches = []
for i, name in enumerate(('accent', 'purple', 'pink', 'orange', 'green')):
	sw = GlassColorSwatch(role(name, DARK), appearance, size=24, selected=(i == 0), glass=MATERIAL)
	swatches.append(sw)
	sw.clicked.connect(lambda _=False, k=i: [s.setChecked(j == k) for j, s in enumerate(swatches)])
appearance.addRow('Accent colour', '', holder(*swatches, spacing=10))
left.addWidget(section('Appearance', appearance))

# sync
sync = Group()
sync.addRow('Sync automatically', 'Keep your devices up to date in the background', GlassSwitch(sync, checked=True, glass=MATERIAL))
sync.addRow('Use mobile data', 'Allow syncing when no Wi-Fi is available', GlassSwitch(sync, checked=False, glass=MATERIAL))
attach = GlassCheckBox('Attachments', sync, glass=MATERIAL)
attach.setChecked(True)
sync.addRow('Include', '', attach, height=44)
keepNewest, askMe = GlassRadioButton('Keep newest', sync, glass=MATERIAL), GlassRadioButton('Ask me', sync, glass=MATERIAL)
keepNewest.setChecked(True)
sync.addRow('When there is a conflict', '', holder(keepNewest, askMe, spacing=18), height=44)
left.addWidget(section('Sync', sync))
left.addStretch(1)

# playback
playback = Group()
volume = GlassSlider(Qt.Orientation.Horizontal, playback, glass=MATERIAL)
volume.setValue(62)
volume.setFixedWidth(150)
playback.addRow('Volume', '', holder(text(playback, 'Quiet', 11, QFont.Weight.Normal, 'secondaryLabel'), volume,
									  text(playback, 'Loud', 11, QFont.Weight.Normal, 'secondaryLabel'), spacing=10))
buffer = GlassProgressBar(playback, glass=MATERIAL)
buffer.setValue(68)
buffer.setTextVisible(False)
buffer.setFixedWidth(150)
playback.addRow('Buffering', 'Next track is downloading', holder(buffer, text(playback, '68%', 12, QFont.Weight.Medium, 'secondaryLabel')))
stepper = GlassStepper(3, 0, 12, 1, playback, glass=MATERIAL)
stepper.setFixedSize(92, 30)
fadeLabel = text(playback, '3 seconds', 12, QFont.Weight.Medium, 'secondaryLabel')
fadeLabel.setMinimumWidth(64)
fadeLabel.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
stepper.valueChanged.connect(lambda v: fadeLabel.setText(f'{int(v)} seconds'))
playback.addRow('Crossfade', '', holder(fadeLabel, stepper, spacing=10))
output = GlassComboBox(playback, glass=FIELD)
output.addItems(['Built-in speakers', 'Headphones', 'Studio monitors'])
output.setFixedSize(176, 32)
playback.addRow('Output', '', output)
right.addWidget(section('Playback', playback))

# profile
profile = Group()
name = GlassLineEdit(profile, glass=FIELD)
name.setPlaceholderText('Your name')
name.setText('Alex Morgan')
name.setFixedSize(220, 32)
profile.addRow('Display name', '', name)
right.addWidget(section('Profile', profile))
buttons = QWidget()
bl = QHBoxLayout(buttons)
bl.setContentsMargins(0, 0, 0, 0)
bl.setSpacing(10)
delete = GlassPushButton('Delete account', buttons, glass=MATERIAL, destructive=True)
cancel = GlassPushButton('Cancel', buttons, glass=MATERIAL)
save = GlassPushButton('Save changes', buttons, glass=MATERIAL, variant='filled')
for b in (delete, cancel, save):
	b.setFixedHeight(32)
	b.setMinimumWidth(96)
bl.addWidget(delete)
bl.addStretch(1)
bl.addWidget(cancel)
bl.addWidget(save)
right.addWidget(buttons)
right.addStretch(1)

grid.addLayout(left, 1)
grid.addLayout(right, 1)

# tiles
tiles = QWidget(view)
tiles.setGeometry(326, 600, 1040, 136)
tl = QHBoxLayout(tiles)
tl.setContentsMargins(0, 0, 0, 0)
tl.setSpacing(16)
weather = GlassWeatherTile('Reykjavik', '4°', 'Light rain, feels like 1°', values=[3, 2, 4, 5, 4, 6, 5], parent=tiles, glass=MATERIAL)
stat = GlassStatTile('Wind', '18', 'km/h', 'Gusts up to 31 km/h', values=[12, 16, 14, 18, 21, 17, 19], parent=tiles, glass=MATERIAL)
trend = GlassSparkline([12, 15, 14, 19, 22, 20, 26], tiles, glass=MATERIAL, radius=20)
text(trend, 'Seven day trend', 12, QFont.Weight.DemiBold, 'secondaryLabel').move(16, 14)
text(trend, '+8%', 24, QFont.Weight.Bold).move(16, 32)
for t in (weather, stat, trend):
	t.setFixedHeight(136)
	tl.addWidget(t, 1)

# floating overlays
note = GlassNotification('Backup complete', 'Your 2,431 photos are safe.', view, glass=MATERIAL, radius=20)
note.setGeometry(NOTE.toRect())
player = GlassPopover(view, glass=MATERIAL, radius=30)
player.setGeometry(PLAYER.toRect())
pl = QHBoxLayout(player)
pl.setContentsMargins(12, 8, 14, 8)
pl.setSpacing(12)


class Art(QWidget):
	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		path = QPainterPath()
		path.addRoundedRect(QRectF(self.rect()), 12, 12)
		p.setClipPath(path)
		c.vgrad(p, QRectF(self.rect()), [(0, '#ffb26b'), (.6, '#ff5d8f'), (1, '#6b4bff')])
		p.end()


art = Art(player)
art.setFixedSize(46, 46)
pl.addWidget(art)
meta = QVBoxLayout()
meta.setSpacing(1)
meta.addStretch(1)
meta.addWidget(text(player, 'Golden Hour Static', 13, QFont.Weight.DemiBold))
meta.addWidget(text(player, 'Violet Harbour', 12, QFont.Weight.Normal, 'secondaryLabel'))
meta.addStretch(1)
pl.addLayout(meta)
pl.addStretch(1)
media = GlassMediaControls(player, glass='off')
media.slider.setValue(42)
media.setMinimumWidth(330)
pl.addWidget(media)

# the backdrop: wallpaper, window and the shadows of the floating pieces, from the real widget geometries
tl.activate()
shadows = [(SIDE, 18, 16, 3, .10, .35)]
for t in (weather, stat, trend):
	shadows.append((QRectF(t.mapTo(view, QPoint(0, 0)), QSize(t.width(), t.height())), 20, 10, 3, .08, .30))
shadows += [(NOTE, 20, 20, 8, .16, .45), (PLAYER, 30, 20, 6, .14, .42)]
view.setBackdrop(withWindow(wallpaper(), shadows))

# tooltip and context menu (top-level windows)
tip = GlassTooltip('Share this page', view, glass=MATERIAL)
menu = GlassMenu(view, glass=MATERIAL)
for label_ in ('Mark as read', 'Move to archive', 'Copy link'):
	menu.addAction(label_)
menu.addSeparator()
menu.addAction('Delete')
menu.setMinimumWidth(168)


def showTip():
	tip.showFor(share, below=True, gap=8)


def showMenu(pos=None):
	menu.popup(pos or pane.mapToGlobal(QPoint(540, 340)))


print(f'glass tier: {view.gpu_tier}' + (f' ({view._gpu_failure})' if view._gpu_failure else ''))


def finish():
	"""Grab the view, then composite the top-level tooltip and menu into the image."""
	showTip()
	drafts = sidebar._rows[1]
	pointer = drafts.mapTo(view, QPoint(86, drafts.height() // 2))
	where = view.mapToGlobal(pointer + QPoint(6, 6))
	showMenu(where)
	menu.move(where)
	for _ in range(6):
		app.processEvents()
	image = view.grabImage(2.0)
	origin = view.mapToGlobal(QPoint(0, 0))
	p = QPainter(image)
	p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
	base = QImage(image)
	for top, radius in ((tip, 10), (menu, 14)):
		shot = top.grab().toImage()
		shot.setDevicePixelRatio(1.0)
		size = (round(top.width() * 2), round(top.height() * 2))
		shot = shot.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		at = top.mapToGlobal(QPoint(0, 0)) - origin
		box = QRectF(at.x() * 2, at.y() * 2, size[0], size[1])
		p.save()
		p.scale(2, 2)
		drawShadow(p, QRectF(at.x(), at.y(), top.width(), top.height()), radius, 12 if top is tip else 24, 4 if top is tip else 10, .16 if top is tip else .22, .40 if top is tip else .50)
		p.restore()
		behind = base.copy(box.toRect()).scaled(max(1, size[0] // 8), max(1, size[1] // 8), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		behind = behind.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		clip = QPainterPath()
		clip.addRoundedRect(box.adjusted(1, 1, -1, -1), radius * 2, radius * 2)
		p.save()
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		p.setClipPath(clip)
		p.drawImage(box.topLeft(), behind)
		p.fillRect(box, QColor(20, 20, 28, 150) if DARK else QColor(255, 255, 255, 150))
		p.restore()
		p.drawImage(at.x() * 2, at.y() * 2, shot)
	p.end()
	return image


opts = c.parse()
view.setWindowTitle('Glass controls')
if opts.shot:
	view.show()
	finish().save(opts.shot, 'PNG')
	print('wrote', opts.shot)
	sys.exit(0)
view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
view.customContextMenuRequested.connect(lambda pos: showMenu(view.mapToGlobal(pos)))
share.clicked.connect(showTip)
view.show()
sys.exit(app.exec())
