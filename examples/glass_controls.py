"""The glass UI kit over a colourful glass backdrop: buttons, inputs, pickers, sliders, switches, segmented
control, tabs, sidebar, lists, settings rows, colour swatches, cards, sparkline, weather/stat tiles, badge,
spinner, notification, toast, media strip, toolbar, tooltip, popover, menu and dialog.

	python examples/glass_controls.py            # window (GPU tier when available, CPU fallback)
	python examples/glass_controls.py --shot out.png
	python examples/glass_controls.py --cpu      # force the CPU glass faces
"""
import sys

import _common as c
from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

W, H = 1360, 1340
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import (GLASS_CLEAR, GLASS_DARK, GLASS_FIELD, GLASS_REGULAR, GlassBadge, GlassCard,
								   GlassCheckBox, GlassColorSwatch, GlassComboBox, GlassDialog, GlassGroupBox,
								   GlassLineEdit, GlassListWidget, GlassMediaControls, GlassMenu, GlassNotification,
								   GlassPopover, GlassProgressBar, GlassPushButton, GlassRadioButton, GlassSearchField,
								   GlassSegmentedControl, GlassSettingsRow, GlassSheet, GlassSidebar, GlassSlider,
								   GlassSparkline, GlassSpinner, GlassStatTile, GlassStepper, GlassSwitch, GlassTabBar,
								   GlassTabWidget, GlassToast, GlassToolBar, GlassToolButton, GlassTooltip,
								   GlassWeatherTile)

PANE = {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.10, 'blur': 0.025}
INK = QColor('#1d1238')


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#ffd9a8'), (.26, '#ff9ab8'), (.52, '#b491ff'), (.76, '#74bcff'),
								   (1, '#75f0d2')])
	c.glow(p, 170, 150, 440, '#fff2a8', .85)
	c.glow(p, 1180, 130, 420, '#ff6fb5', .55)
	c.glow(p, 680, 1020, 580, '#5b8cff', .60)
	c.glow(p, 1250, 960, 400, '#ffb04a', .55)
	p.setPen(c.rgba('#ffffff', .30))
	for i in range(-25, 96):
		p.drawLine(QPoint(i * 34, 0), QPoint(i * 34 + 440, H))
	p.setPen(Qt.PenStyle.NoPen)
	for i in range(0, W + 64, 64):
		p.setBrush(c.rgba('#ff4f9a' if (i // 64) % 2 == 0 else '#1bb8ff', .20))
		p.drawEllipse(c.QPointF(i + 32, 502), 24, 24)
	p.end()
	return img


def label(parent, text, x, y, w=600, h=26, size=15, weight=QFont.Weight.DemiBold, alpha=1.0):
	item = QLabel(text, parent)
	item.setGeometry(x, y, w, h)
	font = QFont(item.font())
	font.setPixelSize(size)
	font.setWeight(weight)
	item.setFont(font)
	palette = item.palette()
	color = QColor(INK)
	color.setAlphaF(max(0.0, min(1.0, alpha)))
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	item.setPalette(palette)
	item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	return item


view = GlassSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(QRectF(40, 112, 1280, 152), PANE, radius=28, name='inputs')
view.addPane(QRectF(40, 282, 620, 248), PANE, radius=28, name='selection')
view.addPane(QRectF(680, 282, 640, 248), PANE, radius=28, name='tabs')
view.addPane(QRectF(40, 550, 620, 220), PANE, radius=28, name='rows')
view.addPane(QRectF(680, 550, 640, 220), PANE, radius=28, name='tiles')
view.addPane(QRectF(40, 790, 620, 250), PANE, radius=28, name='cards')
view.addPane(QRectF(680, 790, 640, 250), PANE, radius=28, name='settings')
view.addPane(QRectF(40, 1058, 1280, 134), PANE, radius=28, name='media')
view.addPane(QRectF(40, 1204, 1280, 108), PANE, radius=28, name='motion')

label(view, 'Glass controls', 48, 32, size=32, weight=QFont.Weight.Bold)
label(view, 'A reusable glass UI kit for Qt: inputs, pickers, switches, sliders, tabs, rows, tiles, cards and more',
	  51, 74, w=780, size=15, weight=QFont.Weight.Medium, alpha=.82)

popover = GlassPopover(view, radius=22)
popover.setGeometry(902, 22, 410, 80)
popLayout = QVBoxLayout(popover)
popLayout.setContentsMargins(14, 10, 14, 10)
popLayout.setSpacing(4)
popLayout.addWidget(label(popover, 'Glass popover', 0, 0, w=300, h=20, size=13))
popLayout.addWidget(GlassSearchField(popover))

# inputs and buttons
label(view, 'Buttons, fields and pickers', 64, 128)
button = GlassPushButton('Open', view)
button.setGeometry(64, 160, 120, 40)
share = GlassPushButton('Share', view)
share.setGeometry(196, 160, 120, 40)
tool = GlassToolButton(view)
tool.setText('Tool')
tool.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
tool.setGeometry(328, 160, 86, 40)
edit = GlassLineEdit(view)
edit.setPlaceholderText('Project name')
edit.setGeometry(444, 160, 200, 40)
search = GlassSearchField(view)
search.setGeometry(656, 160, 260, 40)
combo = GlassComboBox(view)
combo.addItems(['Thin glass', 'Frosted', 'Clear'])
combo.setGeometry(928, 160, 170, 40)
toggle = GlassSwitch(view, checked=True)
toggle.setGeometry(1110, 165, 52, 30)
badge = GlassBadge('9+', view)
badge.move(1176, 168)
badge.raise_()

# selection and values
label(view, 'Selection and values', 64, 298)
checkA = GlassCheckBox('Sync', view)
checkA.setGeometry(64, 332, 110, 32)
checkA.setChecked(True)
checkB = GlassCheckBox('Offline', view)
checkB.setGeometry(180, 332, 120, 32)
radioA = GlassRadioButton('Compact', view)
radioA.setGeometry(320, 332, 115, 32)
radioA.setChecked(True)
radioB = GlassRadioButton('Detailed', view)
radioB.setGeometry(444, 332, 120, 32)
slider = GlassSlider(Qt.Orientation.Horizontal, view)
slider.setGeometry(64, 384, 280, 36)
slider.setValue(64)
progress = GlassProgressBar(view)
progress.setGeometry(360, 388, 196, 28)
progress.setValue(68)
spinner = GlassSpinner(view, 30)
spinner.move(574, 387)
spinner.start()
segmented = GlassSegmentedControl(['Day', 'Week', 'Month'], 1, view)
segmented.setGeometry(64, 442, 300, 36)
switch2 = GlassSwitch(view, checked=False)
switch2.setGeometry(400, 445, 52, 30)
label(view, 'Quiet mode', 462, 448, w=120, h=24, size=14, weight=QFont.Weight.Medium)
label(view, 'Accent', 64, 496, w=70, h=20, size=13, weight=QFont.Weight.Medium, alpha=.72)
for i, color in enumerate(('#4aa8ff', '#ff6b8a', '#8e6bff', '#30d6a0', '#ffb347')):
	swatch = GlassColorSwatch(color, view, selected=(i == 0))
	swatch.move(132 + i * 44, 488)

# tabs and one settings row
label(view, 'Tabs and settings rows', 704, 298)
tabs = GlassTabWidget(view)
tabs.setGeometry(704, 326, 592, 118)
for name in ('General', 'Sound', 'Display'):
	page = QWidget()
	tabs.addTab(page, name)
	layout = QVBoxLayout(page)
	layout.setContentsMargins(16, 8, 16, 8)
	layout.setSpacing(4)
	layout.addWidget(QLabel(name + ' options', page))
	layout.addWidget(GlassSlider(Qt.Orientation.Horizontal, page))
settingsRow = GlassSettingsRow('Reduce motion', 'Use shorter transitions', GlassSwitch(view, checked=True), view)
settingsRow.setGeometry(704, 452, 592, 60)

# sidebar and list
label(view, 'Sidebar and list rows', 64, 566)
sidebar = GlassSidebar(view, radius=18)
sidebar.setGeometry(60, 594, 300, 164)
sidebar.addRow('Inbox', '12 conversations', badge='3', selected=True)
sidebar.addRow('Drafts', '4 saved')
sidebar.addRow('Sent', 'Last week')
listing = GlassListWidget(view)
listing.setGeometry(380, 594, 256, 164)
for name in ('Inbox', 'Drafts', 'Sent', 'Archive'):
	listing.addItem(name)
	listing.item(listing.count() - 1).setSizeHint(QSize(0, 30))
listing.setCurrentRow(1)

# weather and stat tiles
label(view, 'Weather and stat tiles', 704, 566)
weather = GlassWeatherTile('Reykjavik', '4°', 'Light rain · feels like 1°', values=[3, 2, 4, 5, 4, 6, 5], parent=view)
weather.setGeometry(704, 594, 270, 156)
stat = GlassStatTile('Wind', '18', 'km/h', 'Gusts up to 31 km/h', values=[12, 16, 14, 18, 21, 17, 19], parent=view)
stat.setGeometry(990, 594, 306, 156)

# cards and sparkline
label(view, 'Glass cards and sparkline', 64, 806)
card = GlassCard(view, 'Glass card', radius=20)
card.setGeometry(60, 832, 280, 184)
cardText = label(card, 'A reusable padded glass container for text or controls.', 0, 0, w=240, h=48,
				 size=13, weight=QFont.Weight.Medium, alpha=.8)
cardText.setWordWrap(True)
cardText.setMinimumHeight(46)
card.body().addWidget(cardText)
card.body().addWidget(GlassBadge('Kit', card), 0, Qt.AlignmentFlag.AlignLeft)
spark = GlassSparkline([12, 15, 14, 19, 22, 20, 26], view, radius=20)
spark.setGeometry(360, 832, 276, 184)
label(spark, 'Seven day trend', 16, 16, w=220, h=22, size=13, weight=QFont.Weight.DemiBold, alpha=.78)
label(spark, '22°', 16, 40, w=160, h=42, size=28, weight=QFont.Weight.Bold)

# settings rows, notifications, toast and popups
label(view, 'Settings, notifications, menu and dialog', 704, 806)
rowSync = GlassSettingsRow('Sync', 'Keep devices aligned', GlassSwitch(view, checked=True), view)
rowSync.setGeometry(704, 832, 292, 56)
rowAppear = GlassSettingsRow('Appearance', 'Choose a surface tone', GlassComboBox(view), view)
rowAppear.control.addItems(['Light', 'Dark', 'Auto'])
rowAppear.setGeometry(704, 896, 292, 56)
rowTip = GlassSettingsRow('Tooltip', 'Hover or click the button', None, view)
rowTip.setGeometry(704, 960, 292, 56)
notification = GlassNotification('Update ready', 'A new build is waiting to install.', view)
notification.setGeometry(1016, 832, 280, 78)
toast = GlassToast('Settings saved', view, duration=0)
toast.setGeometry(1016, 918, 280, 62)
menuButton = GlassPushButton('Menu', view)
menuButton.setGeometry(1016, 992, 86, 34)
dialogButton = GlassPushButton('Dialog', view)
dialogButton.setGeometry(1108, 992, 94, 34)
tooltipButton = GlassPushButton('Tooltip', view)
tooltipButton.setGeometry(1208, 992, 88, 34)
rowTip.setControl(tooltipButton)


# media controls, toolbar and group box
label(view, 'Media controls, toolbar and group box', 64, 1074)
media = GlassMediaControls(view)
media.setGeometry(64, 1102, 420, 54)
media.slider.setValue(42)
toolbar = GlassToolBar(view)
toolbar.setGeometry(500, 1104, 330, 50)
for name in ('Open', 'Save', 'Share'):
    toolbar.addAction(name)
group = GlassGroupBox('Group box', view)
group.setGeometry(850, 1102, 240, 76)
groupLayout = QVBoxLayout(group)
groupLayout.setContentsMargins(16, 20, 16, 8)
groupLayout.addWidget(GlassCheckBox('Nested glass', group))

# faithful motion states: sizes, variants, loading, stepper, tab bar, indeterminate progress and sheet trigger
label(view, 'Motion and faithful states', 64, 1218)
small_button = GlassPushButton('Small', view, size='sm')
small_button.setGeometry(64, 1246, 78, 28)
medium_button = GlassPushButton('Medium', view, size='md')
medium_button.setGeometry(152, 1244, 94, 32)
large_button = GlassPushButton('Large', view, size='lg', variant='filled')
large_button.setGeometry(256, 1240, 104, 40)
delete_button = GlassPushButton('Delete', view, destructive=True, size='md')
delete_button.setGeometry(370, 1244, 92, 32)
busy_button = GlassPushButton('Saving', view, loading=True, size='md')
busy_button.setGeometry(472, 1244, 100, 32)
stepper = GlassStepper(3, 0, 10, 1, view, size='md')
stepper.setGeometry(584, 1244, 108, 32)
tabs_bar = GlassTabBar(['All', 'Favourites', 'Recent'], 0, view, radius=19)
tabs_bar.setGeometry(706, 1242, 250, 36)
indeterminate = GlassProgressBar(view)
indeterminate.setRange(0, 0)
indeterminate.setGeometry(972, 1246, 150, 24)
label(view, 'Loading', 972, 1222, w=100, h=18, size=12, weight=QFont.Weight.Medium, alpha=.72)
sheet_button = GlassPushButton('Sheet', view, size='sm')
sheet_button.setGeometry(1136, 1246, 76, 28)
sheet_holder = {}


def show_sheet():
    existing = sheet_holder.get('sheet')
    if existing is not None:
        existing.close()
    sheet = GlassSheet(view, snap_points=(0.35, 0.6), active=0)
    sheet.open()
    view._demoSheet = sheet


def show_menu(global_pos=None):
	menu = GlassMenu(view)
	menu.addAction('Copy')
	menu.addAction('Paste')
	menu.addSeparator()
	menu.addAction('Select all')
	menu.addAction('Deselect')
	if global_pos is None:
		global_pos = menuButton.mapToGlobal(QPoint(0, menuButton.height() + 6))
	menu.popup(global_pos)
	view._demoMenu = menu


def show_dialog():
	dialog = GlassDialog(view, 'Glass dialog', radius=24)
	dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
	layout = QVBoxLayout(dialog)
	layout.setContentsMargins(24, 24, 24, 24)
	layout.setSpacing(10)
	title = QLabel('A glass dialog', dialog)
	font = QFont(title.font())
	font.setPixelSize(19)
	font.setWeight(QFont.Weight.DemiBold)
	title.setFont(font)
	layout.addWidget(title)
	layout.addWidget(GlassSearchField(dialog))
	layout.addWidget(GlassCheckBox('Keep this setting', dialog))
	layout.addWidget(GlassSegmentedControl(['Cancel', 'Save'], 0, dialog))
	dialog.resize(380, 240)
	dialog.show()
	view._demoDialog = dialog


def show_tooltip():
	tip = GlassTooltip('Glass tooltips sit on the same face', view, radius=10)
	tip.showFor(tooltipButton, below=False, gap=6)
	view._demoTip = tip


menuButton.clicked.connect(lambda: show_menu())
menuButton.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
menuButton.customContextMenuRequested.connect(lambda pos: show_menu(menuButton.mapToGlobal(pos)))
dialogButton.clicked.connect(show_dialog)
tooltipButton.clicked.connect(show_tooltip)
sheet_button.clicked.connect(show_sheet)
print(f'glass tier: {view.gpu_tier}' + (f' ({view._gpu_failure})' if view._gpu_failure else ''))
sys.exit(c.run(view, 'Glass controls'))
