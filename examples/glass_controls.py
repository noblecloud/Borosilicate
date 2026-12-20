"""The glass controls in a settings window: the screenshot a native desktop app would put in its docs.

One window floats on a soft wallpaper with a notification in the screen corner. The window has an inset glass
sidebar (search, account, sections with coloured icons, a count badge), a toolbar of floating glass buttons and the
page title, and one settings column: an account card with a prominent button, then grouped inset lists (segmented
control, accent swatches, pop-up button, progress bar, switch, checkbox, radio buttons, slider, stepper).

	python examples/glass_controls.py            # window (GPU tier when available, CPU fallback)
	python examples/glass_controls.py --dark     # dark wallpaper and dark appearance
	python examples/glass_controls.py --shot out.png
	python examples/glass_controls.py --menu --shot out.png   # with the pop-up button's menu open
	python examples/glass_controls.py --cpu      # force the CPU glass faces

Layout: a 4 px grid. Group headers sit on the rows' text edge (16 px in). The window is inset 8 px around the sidebar (outer radius 24 = sidebar radius 16 + 8). Row
controls are 28 px tall, toolbar items 32. Every row control ends on the group's right inset; the page title, the
account card and the groups share one left edge. Gaps: 6 px from a group header to its list, 28 px between groups.
"""
import math
import sys

MENU = '--menu' in sys.argv
if MENU:
	sys.argv.remove('--menu')

import _common as c
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

W, H = 1440, 900
DARK = '--dark' in sys.argv
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import (GLASS_DARK, GLASS_FIELD, GLASS_REGULAR, GlassCheckBox, GlassColorSwatch, GlassComboBox,
								   GlassNotification, GlassProgressBar, GlassPushButton, GlassRadioButton,
								   GlassSearchField, GlassSegmentedControl, GlassSettingsGroup, GlassSettingsRow,
								   GlassSidebar, GlassSlider, GlassStepper, GlassSwitch, GlassToolButton)
from borosilicate.palette import role

MATERIAL = GLASS_DARK if DARK else GLASS_REGULAR
FIELD = GLASS_DARK if DARK else GLASS_FIELD

# geometry, logical px
WIN = QRectF(200, 96, 1040, 760)     # the window
RADIUS = 24                          # = SIDE_RADIUS + inset
SIDE = QRectF(208, 104, 232, 744)    # inset glass sidebar
SIDE_RADIUS = 16
COL = QRectF(472, 104, 736, 744)     # content column: 32 px from the sidebar and from the window's right edge
BAR_H = 48                           # toolbar band at the top of the column
NOTE = QRectF(1080, 16, 344, 64)     # notification in the screen corner
CONTROL_H = 28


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
	"""The wallpaper with the window baked in: a soft shadow outside, a blurred, washed fill inside (lighter wash
	under the sidebar so its glass shows the desktop) and the contact shadows of the floating pieces."""
	out = QImage(wp)
	rect = WIN

	def shadow(q):
		q.setPen(Qt.PenStyle.NoPen)
		q.setBrush(QColor(0, 0, 0, 150 if DARK else 60))
		q.drawRoundedRect(rect.translated(0, 18), RADIUS, RADIUS)
	sh = softLayer(shadow, 12)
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
	blurred = out.scaled(W // 16, H // 16, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	blurred = blurred.scaled(W * 2, H * 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	p.scale(2, 2)
	window = QPainterPath()
	window.addRoundedRect(rect, RADIUS, RADIUS)
	side = QPainterPath()
	side.addRoundedRect(SIDE, SIDE_RADIUS, SIDE_RADIUS)
	p.setClipPath(window)
	p.drawImage(QRectF(0, 0, W, H), blurred)
	p.setClipPath(window.subtracted(side))
	p.fillRect(QRectF(0, 0, W, H), QColor(30, 30, 34, 228) if DARK else QColor(250, 250, 252, 222))
	p.setClipPath(side)
	p.fillRect(QRectF(0, 0, W, H), QColor(30, 30, 34, 90) if DARK else QColor(255, 255, 255, 70))
	p.setClipping(False)
	p.setBrush(Qt.BrushStyle.NoBrush)
	p.setPen(QPen(c.rgba('#ffffff', .14 if DARK else .9), 1))
	p.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), RADIUS, RADIUS)
	p.setPen(QPen(QColor(0, 0, 0, 90 if DARK else 22), 1))
	p.drawRoundedRect(rect.adjusted(-.5, -.5, .5, .5), RADIUS + 1, RADIUS + 1)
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


def setFont(label, size, weight):
	font = QFont(label.font())
	font.setPixelSize(size)
	font.setWeight(weight)
	label.setFont(font)


def holder(*widgets, spacing=8):
	box = QWidget()
	h = QHBoxLayout(box)
	h.setContentsMargins(0, 0, 0, 0)
	h.setSpacing(spacing)
	for w in widgets:
		h.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
	return box


def drawGlyph(p, name, s, color):
	"""A small line glyph centred in an s x s box (p is translated to the box centre)."""
	pen = QPen(color, s * .09)
	pen.setCapStyle(Qt.PenCapStyle.RoundCap)
	pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
	p.setPen(pen)
	p.setBrush(Qt.BrushStyle.NoBrush)
	u = s / 20
	if name == 'gear':
		p.drawEllipse(QPointF(0, 0), 3.2 * u, 3.2 * u)
		for i in range(8):
			a = i * math.tau / 8
			p.drawLine(QPointF(math.cos(a) * 5.6 * u, math.sin(a) * 5.6 * u), QPointF(math.cos(a) * 7.4 * u, math.sin(a) * 7.4 * u))
		p.drawEllipse(QPointF(0, 0), 5.6 * u, 5.6 * u)
	elif name == 'appearance':
		p.drawEllipse(QPointF(0, 0), 6.5 * u, 6.5 * u)
		half = QPainterPath()
		half.moveTo(0, -6.5 * u)
		half.arcTo(QRectF(-6.5 * u, -6.5 * u, 13 * u, 13 * u), 90, 180)
		half.closeSubpath()
		p.setBrush(color)
		p.drawPath(half)
	elif name == 'cloud':
		path = QPainterPath(QPointF(-6 * u, 4.5 * u))
		path.arcTo(QRectF(-9 * u, -2 * u, 6.5 * u, 6.5 * u), 270, -180)
		path.arcTo(QRectF(-4.5 * u, -6.5 * u, 9 * u, 9 * u), 160, -150)
		path.arcTo(QRectF(2.5 * u, -1.5 * u, 6 * u, 6 * u), 90, -180)
		path.closeSubpath()
		p.drawPath(path)
	elif name == 'sound':
		c.icon(p, 'volume', 0, 0, s * .95, color.name(QColor.NameFormat.HexArgb))
	elif name == 'bell':
		path = QPainterPath(QPointF(-6 * u, 4 * u))
		path.lineTo(-4.5 * u, 2 * u)
		path.lineTo(-4.5 * u, -1.5 * u)
		path.cubicTo(-4.5 * u, -7 * u, 4.5 * u, -7 * u, 4.5 * u, -1.5 * u)
		path.lineTo(4.5 * u, 2 * u)
		path.lineTo(6 * u, 4 * u)
		path.closeSubpath()
		p.drawPath(path)
		p.drawLine(QPointF(-1.6 * u, 6.6 * u), QPointF(1.6 * u, 6.6 * u))
	elif name == 'lock':
		p.drawRoundedRect(QRectF(-5.5 * u, -1 * u, 11 * u, 8 * u), 1.8 * u, 1.8 * u)
		arc = QPainterPath(QPointF(-3.4 * u, -1 * u))
		arc.lineTo(-3.4 * u, -3 * u)
		arc.arcTo(QRectF(-3.4 * u, -6.6 * u, 6.8 * u, 7.2 * u), 180, -180)
		arc.lineTo(3.4 * u, -1 * u)
		p.drawPath(arc)
	elif name == 'update':
		p.drawArc(QRectF(-6 * u, -6 * u, 12 * u, 12 * u), 60 * 16, 300 * 16)
		p.drawLine(QPointF(0, -3.5 * u), QPointF(0, 3 * u))
		p.drawLine(QPointF(-2.6 * u, .6 * u), QPointF(0, 3.2 * u))
		p.drawLine(QPointF(2.6 * u, .6 * u), QPointF(0, 3.2 * u))
	elif name == 'speaker-low' or name == 'speaker-high':
		body = QPainterPath(QPointF(-7 * u, -2.2 * u))
		body.lineTo(-4 * u, -2.2 * u)
		body.lineTo(-.5 * u, -5.5 * u)
		body.lineTo(-.5 * u, 5.5 * u)
		body.lineTo(-4 * u, 2.2 * u)
		body.lineTo(-7 * u, 2.2 * u)
		body.closeSubpath()
		p.setBrush(color)
		p.drawPath(body)
		p.setBrush(Qt.BrushStyle.NoBrush)
		p.drawArc(QRectF(-1.5 * u, -3 * u, 6 * u, 6 * u), -50 * 16, 100 * 16)
		if name == 'speaker-high':
			p.drawArc(QRectF(-2.5 * u, -6.5 * u, 13 * u, 13 * u), -50 * 16, 100 * 16)


class Glyph(QWidget):
	"""A glyph on its own, in a secondary colour (the speaker ends of the volume slider)."""

	def __init__(self, name, size=16, kind='secondaryLabel', parent=None):
		super().__init__(parent)
		self._name, self._kind = name, kind
		self.setFixedSize(size, size)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		p.translate(self.width() / 2, self.height() / 2)
		drawGlyph(p, self._name, self.width(), role(self._kind, DARK))
		p.end()


class Tile(QWidget):
	"""A sidebar icon: a white glyph on a small coloured rounded square."""

	def __init__(self, name, color, size=20, parent=None):
		super().__init__(parent)
		self._name, self._color = name, QColor(color)
		self.setFixedSize(size, size)
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

	def paintEvent(self, event):
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		s = self.width()
		top, bottom = QColor(self._color).lighter(112), QColor(self._color)
		from PySide6.QtGui import QLinearGradient
		g = QLinearGradient(0, 0, 0, s)
		g.setColorAt(0, top)
		g.setColorAt(1, bottom)
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(g)
		p.drawRoundedRect(QRectF(0, 0, s, s), s * .26, s * .26)
		p.translate(s / 2, s / 2)
		drawGlyph(p, self._name, s * .78, QColor('#ffffff'))
		p.end()


class Avatar(QWidget):
	def __init__(self, initials, size, parent=None):
		super().__init__(parent)
		self._initials = initials
		self.setFixedSize(size, size)

	def paintEvent(self, event):
		from PySide6.QtGui import QLinearGradient
		p = QPainter(self)
		p.setRenderHint(QPainter.RenderHint.Antialiasing)
		s = self.width()
		g = QLinearGradient(0, 0, 0, s)
		g.setColorAt(0, QColor('#a0a7b4'))
		g.setColorAt(1, QColor('#6f7686'))
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(g)
		p.drawEllipse(QRectF(0, 0, s, s))
		font = QFont(self.font())
		font.setPixelSize(round(s * .38))
		font.setWeight(QFont.Weight.DemiBold)
		p.setFont(font)
		p.setPen(QColor('#ffffff'))
		p.drawText(QRectF(0, 0, s, s), int(Qt.AlignmentFlag.AlignCenter), self._initials)
		p.end()


def glyphIcon(name, size=16):
	dpr = 2
	pm = QPixmap(size * dpr, size * dpr)
	pm.setDevicePixelRatio(dpr)
	pm.fill(Qt.GlobalColor.transparent)
	p = QPainter(pm)
	p.setRenderHint(QPainter.RenderHint.Antialiasing)
	p.translate(size / 2, size / 2)
	if name == 'back':
		p.scale(-1, 1)
	pen = QPen(role('label', DARK), 1.8)
	pen.setCapStyle(Qt.PenCapStyle.RoundCap)
	pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
	p.setPen(pen)
	p.drawPolyline([QPointF(-2.5, -5.5), QPointF(3, 0), QPointF(-2.5, 5.5)])
	p.end()
	return QIcon(pm)


def row(group, title, detail='', control=None, height=None):
	r = group.addRow(title, detail, control)
	r.setFixedHeight(height or (52 if detail else 44))
	return r


# --- the window ---------------------------------------------------------------------------------------------------

view = GlassSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.setFixedSize(W, H)   # the backdrop is drawn for this size; the system must not shrink the window
view.setPalette(app.palette())

# sidebar: search, account, sections
sidebar = GlassSidebar(view, glass=MATERIAL, radius=SIDE_RADIUS)
sidebar.setGeometry(SIDE.toRect())
sl = sidebar.layout()
sl.setContentsMargins(10, 12, 10, 12)
sl.setSpacing(2)
find = GlassSearchField(sidebar, glass=FIELD)
find.setPlaceholderText('Search')
find.setFixedHeight(CONTROL_H)
sl.addWidget(find)
sl.addSpacing(12)
SECTIONS = [('Alex Morgan', 'Account', None, None),
			(None, None, None, None),
			('General', '', 'gear', '#8e8e93'),
			('Appearance', '', 'appearance', '#1c1c1e'),
			('Sync', '', 'cloud', '#2f8cff'),
			('Sound', '', 'sound', '#ff375f'),
			('Notifications', '', 'bell', '#ff453a'),
			(None, None, None, None),
			('Privacy', '', 'lock', '#5e5ce6'),
			('Updates', '', 'update', '#8e8e93')]
for name, sub, glyph, color in SECTIONS:
	if name is None:
		sl.addSpacing(10)
		continue
	r = sidebar.addRow(name, subtitle=sub, badge='1' if name == 'Updates' else None, selected=(name == 'General'))
	lay = r.layout()
	if glyph is None:
		lay.insertWidget(0, Avatar('AM', 32, r), 0, Qt.AlignmentFlag.AlignVCenter)
		lay.setSpacing(10)
		lay.setContentsMargins(8, 6, 8, 6)
	else:
		lay.insertWidget(0, Tile(glyph, color, 20, r), 0, Qt.AlignmentFlag.AlignVCenter)
		lay.setContentsMargins(8, 4, 8, 4)
		r.setFixedHeight(32)
sl.addStretch(1)

# toolbar: floating glass buttons and the page title, no bar behind them
bar = QWidget(view)
bar.setGeometry(QRectF(COL.x(), COL.y(), COL.width(), BAR_H).toRect())
bl = QHBoxLayout(bar)
bl.setContentsMargins(0, 8, 0, 8)
bl.setSpacing(8)
navs = []
for name in ('back', 'forward'):
	b = GlassToolButton(bar, glass=MATERIAL)
	b.setIcon(glyphIcon(name))
	b.setIconSize(QSize(16, 16))
	b.setFixedSize(32, 32)
	b.setProperty('glassRadius', 16)
	b.setAccessibleName('Back' if name == 'back' else 'Forward')
	navs.append(b)
	bl.addWidget(b)
navs[1].setEnabled(False)
bl.addSpacing(8)
title = text(bar, 'General', 17, QFont.Weight.DemiBold)
bl.addWidget(title)
bl.addStretch(1)

# the settings column
page = QWidget(view)
page.setGeometry(QRectF(COL.x(), COL.y() + BAR_H + 16, COL.width(), COL.height() - BAR_H - 16).toRect())
pv = QVBoxLayout(page)
pv.setContentsMargins(0, 0, 0, 0)
pv.setSpacing(28)


def group(title=''):
	g = GlassSettingsGroup(page, title, glass=MATERIAL)
	g.layout().setSpacing(6)
	g.layout().takeAt(g.layout().count() - 1)   # no trailing stretch: the column sets the rhythm
	header = g.headerLabel
	setFont(header, 13, QFont.Weight.DemiBold)
	pal = header.palette()
	for r in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
		pal.setColor(r, role('label', DARK))
	header.setPalette(pal)
	header.setContentsMargins(16, 0, 0, 0)   # on the rows' text edge
	pv.addWidget(g)
	return g


# account card
account = group()
manage = GlassPushButton('Manage Account…', glass=MATERIAL, variant='filled')
manage.setFixedHeight(CONTROL_H)
card = row(account, 'Alex Morgan', 'alex@example.com', manage, height=72)
card.layout().insertWidget(0, Avatar('AM', 44, card), 0, Qt.AlignmentFlag.AlignVCenter)
card.layout().setSpacing(12)
setFont(card.titleLabel, 15, QFont.Weight.DemiBold)
setFont(card.detailLabel, 12, QFont.Weight.Normal)
for label in (card.titleLabel, card.detailLabel):
	label.setSizePolicy(label.sizePolicy().horizontalPolicy(), label.sizePolicy().Policy.Fixed)
card.layout().itemAt(1).layout().insertStretch(0, 1)
card.layout().itemAt(1).layout().addStretch(1)

# appearance
appearance = group('Appearance')
theme = GlassSegmentedControl(['Light', 'Dark', 'Auto'], 1 if DARK else 0, glass=MATERIAL)
theme.setFixedSize(192, CONTROL_H)
row(appearance, 'Theme', 'Windows and controls follow this', theme)
swatches = []
for i, name in enumerate(('accent', 'purple', 'pink', 'orange', 'yellow', 'green')):
	sw = GlassColorSwatch(role(name, DARK), size=20, selected=(i == 0), glass='off')
	sw.setAccessibleName(f'{name.capitalize()} accent')
	swatches.append(sw)
	sw.clicked.connect(lambda _=False, k=i: [s.setChecked(j == k) for j, s in enumerate(swatches)])
row(appearance, 'Accent colour', '', holder(*swatches, spacing=10))
size = GlassComboBox(glass=FIELD)
size.addItems(['Small', 'Medium', 'Large'])
size.setCurrentIndex(1)
size.setFixedSize(120, CONTROL_H)
row(appearance, 'Sidebar icon size', '', size)

# sync
sync = group('Sync')
storage = GlassProgressBar(glass=MATERIAL)
storage.setValue(68)
storage.setTextVisible(False)
storage.setFixedWidth(160)
row(sync, 'Storage', '68 GB of 100 GB used', storage)
row(sync, 'Sync automatically', 'Keep your devices up to date in the background', GlassSwitch(checked=True, glass=MATERIAL))
attach = GlassCheckBox('Include attachments', glass=MATERIAL)
attach.setChecked(True)
attachRow = row(sync, '', '', None)
attachRow.titleLabel.hide()
attachRow.layout().insertWidget(0, attach, 1, Qt.AlignmentFlag.AlignVCenter)
newest, ask = GlassRadioButton('Keep newest', glass=MATERIAL), GlassRadioButton('Ask each time', glass=MATERIAL)
newest.setChecked(True)
row(sync, 'When versions conflict', '', holder(newest, ask, spacing=20))

# sound
sound = group('Sound')
volume = GlassSlider(Qt.Orientation.Horizontal, glass=MATERIAL)
volume.setValue(62)
volume.setFixedWidth(180)
volume.setAccessibleName('Volume')
row(sound, 'Volume', '', holder(Glyph('speaker-low', 16), volume, Glyph('speaker-high', 16), spacing=8))
fade = GlassStepper(3, 0, 12, 1, glass=MATERIAL)
fade.setFixedSize(92, CONTROL_H)
row(sound, 'Crossfade', '', holder(fade, text(None, 'seconds', 13, QFont.Weight.Normal, 'secondaryLabel'), spacing=8))
pv.addStretch(1)

# notification, in the screen corner
note = GlassNotification('Backup complete', 'Your 2,431 photos are safe.', view, glass=MATERIAL, radius=18)
note.setGeometry(NOTE.toRect())

view.setBackdrop(withWindow(wallpaper(), [(SIDE, SIDE_RADIUS, 10, 2, .07, .30), (NOTE, 18, 18, 6, .14, .45)]))
print(f'glass tier: {view.gpu_tier}' + (f' ({view._gpu_failure})' if view._gpu_failure else ''))


def finish():
	"""Grab the view; with --menu, open the pop-up button's menu and composite it (it is a top-level window)."""
	for _ in range(6):
		app.processEvents()
	if not MENU:
		return view.grabImage(2.0)
	size.showPopup()
	for _ in range(8):
		app.processEvents()
	menu = size.popupMenu()
	menu.advanceMenu(1000)   # settle the open spring
	# a headless screen is smaller than the view, so the menu was clamped: put it where it opens on a real screen,
	# the chosen row over the button, its text on the button's text
	if not menu.geometry().intersects(size.rect().translated(size.mapToGlobal(QPoint(0, 0)))):
		menu.move(size.mapToGlobal(QPoint(-33, (CONTROL_H - menu.height()) // 2)))
		app.processEvents()
	for _ in range(4):
		app.processEvents()
	image = view.grabImage(2.0)
	origin = view.mapToGlobal(QPoint(0, 0))
	p = QPainter(image)
	p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
	shot = menu.grab().toImage()
	shot.setDevicePixelRatio(1.0)
	sz = (round(menu.width() * 2), round(menu.height() * 2))
	shot = shot.scaled(*sz, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	at = menu.mapToGlobal(QPoint(0, 0)) - origin
	box = QRectF(at.x() * 2, at.y() * 2, sz[0], sz[1])
	p.save()
	p.scale(2, 2)
	drawShadow(p, QRectF(at.x(), at.y(), menu.width(), menu.height()), 12, 20, 8, .18, .5)
	p.restore()
	behind = QImage(image).copy(box.toRect()).scaled(max(1, sz[0] // 8), max(1, sz[1] // 8), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	behind = behind.scaled(*sz, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	clip = QPainterPath()
	clip.addRoundedRect(box.adjusted(1, 1, -1, -1), 24, 24)
	p.save()
	p.setClipPath(clip)
	p.drawImage(box.topLeft(), behind)
	p.fillRect(box, QColor(20, 20, 28, 150) if DARK else QColor(255, 255, 255, 150))
	p.restore()
	p.drawImage(box.topLeft(), shot)
	p.end()
	return image


opts = c.parse()
view.setWindowTitle('Glass controls')
if opts.shot:
	view.show()
	finish().save(opts.shot, 'PNG')
	print('wrote', opts.shot)
	sys.exit(0)
view.show()
sys.exit(app.exec())
