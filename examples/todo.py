"""A simple glass to-do app: add tasks, tick them off, filter and clear finished ones.

    python examples/todo.py            # window (GPU tier when available, CPU fallback)
    python examples/todo.py --shot out.png
    python examples/todo.py --cpu      # force the CPU glass faces
"""
import sys

import _common as c
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLabel, QListWidgetItem, QWidget

W, H = 480, 620
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import (GlassBadge, GlassCheckBox, GlassLineEdit, GlassListWidget, GlassPushButton,
								   GlassSegmentedControl)


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#dff7ff'), (.45, '#b9d7ff'), (1, '#d7c8ff')])
	c.glow(p, 60, 80, 360, '#7fe3ff', .75)
	c.glow(p, 430, 550, 420, '#ff9ad5', .45)
	c.glow(p, 260, 340, 300, '#ffffff', .35)
	p.setPen(c.rgba('#ffffff', .35))
	for i in range(-10, 36):
		p.drawLine(i * 28, 0, i * 28 + 240, H)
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
	color = QColor('#10233a')
	color.setAlphaF(alpha)
	palette.setColor(QPalette.ColorRole.WindowText, color)
	palette.setColor(QPalette.ColorRole.Text, color)
	item.setPalette(palette)
	item.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
	item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	return item


class TaskRow(QWidget):
	def __init__(self, text, done, on_toggle, parent=None):
		super().__init__(parent)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self._toggle = on_toggle
		layout = QHBoxLayout(self)
		layout.setContentsMargins(10, 4, 10, 4)
		layout.setSpacing(10)
		self.checkbox = GlassCheckBox('', self)
		self.checkbox.setFixedSize(26, 26)
		self.checkbox.setChecked(done)
		self.checkbox.toggled.connect(on_toggle)
		layout.addWidget(self.checkbox, 0, Qt.AlignmentFlag.AlignVCenter)
		self.text = QLabel(text, self)
		font = QFont(self.text.font())
		font.setPixelSize(14)
		font.setStrikeOut(bool(done))
		self.text.setFont(font)
		palette = self.text.palette()
		color = QColor('#10233a')
		color.setAlpha(115 if done else 255)
		palette.setColor(QPalette.ColorRole.WindowText, color)
		palette.setColor(QPalette.ColorRole.Text, color)
		self.text.setPalette(palette)
		self.text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		layout.addWidget(self.text, 1)

	def mouseReleaseEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton:
			self.checkbox.toggle()
			event.accept()
			return
		super().mouseReleaseEvent(event)


class TodoSurface(GlassSurface):
	pass


view = TodoSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(QRectF(16, 16, W - 32, H - 32),
			 {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': .20, 'blur': .02}, radius=38)
palette = view.palette()
for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
	palette.setColor(role, QColor('#10233a'))
palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(16, 35, 58, 120))
palette.setColor(QPalette.ColorRole.Highlight, QColor('#2f7cf6'))
view.setPalette(palette)

label(view, 'Tasks', 40, 34, 240, 44, 32, QFont.Weight.Bold)
label(view, 'Small things, kept in one place', 42, 76, 300, 22, 14, alpha=.68)
badge = GlassBadge('5 open', view)
badge.move(W - 40 - badge.width(), 40)

entry = GlassLineEdit(view)
entry.setPlaceholderText('Add a task')
entry.setTextMargins(14, 0, 14, 0)
entry.setGeometry(40, 114, 294, 40)
add_button = GlassPushButton('Add', view, variant='filled', tint='#2f7cf6')
add_button.setGeometry(344, 114, 96, 40)
font = QFont(add_button.font())
font.setPixelSize(14)
font.setWeight(QFont.Weight.DemiBold)
add_button.setFont(font)
add_palette = add_button.palette()
add_palette.setColor(QPalette.ColorRole.ButtonText, QColor('#ffffff'))
add_palette.setColor(QPalette.ColorRole.Text, QColor('#ffffff'))
add_button.setPalette(add_palette)

filters = GlassSegmentedControl(['All', 'Open', 'Done'], 0, view, radius=18)
filters.setGeometry(40, 170, 238, 36)
clear_button = GlassPushButton('Clear done', view, destructive=True, radius=18)
clear_button.setGeometry(290, 170, 150, 36)
font = QFont(clear_button.font())
font.setPixelSize(13)
clear_button.setFont(font)

listing = GlassListWidget(view, radius=16)
listing.setGeometry(40, 224, 400, 320)
listing.setSpacing(4)
listing.setUniformItemSizes(True)
listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
listing.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

status = label(view, '', 40, 560, 400, 24, 13, align=Qt.AlignmentFlag.AlignHCenter, alpha=.62)

tasks = [
	{'text': 'Review the launch notes', 'done': True},
	{'text': 'Send the glass kit to Claude', 'done': False},
	{'text': 'Add a screenshot to the README', 'done': False},
	{'text': 'Book the afternoon walk', 'done': False},
	{'text': 'Water the plants', 'done': False},
	{'text': 'Plan the weekend ride', 'done': False},
]
_refreshing = False


def update_counts():
	open_count = sum(1 for task in tasks if not task['done'])
	done_count = len(tasks) - open_count
	badge.setText(f'{open_count} open')
	status.setText(f'{len(tasks)} tasks  ·  {done_count} done')


def refresh():
	global _refreshing
	_refreshing = True
	listing.blockSignals(True)
	listing.clear()
	mode = filters.currentIndex()
	for index, task in enumerate(tasks):
		if mode == 1 and task['done']:
			continue
		if mode == 2 and not task['done']:
			continue
		item = QListWidgetItem()
		item.setData(Qt.ItemDataRole.UserRole, index)
		item.setSizeHint(QSize(0, 42))
		listing.addItem(item)
		row = TaskRow(task['text'], task['done'], lambda checked, i=index: toggle_task(i, checked))
		listing.setItemWidget(item, row)
	listing.blockSignals(False)
	_refreshing = False
	update_counts()


def toggle_task(index, checked):
	if _refreshing or not 0 <= index < len(tasks):
		return
	tasks[index]['done'] = bool(checked)
	QTimer.singleShot(0, refresh)


def add_task():
	text = entry.text().strip()
	if not text:
		return
	tasks.append({'text': text, 'done': False})
	entry.clear()
	if filters.currentIndex() == 2:
		filters.setCurrentIndex(0)
	refresh()
	entry.setFocus()


def clear_done():
	remaining = [task for task in tasks if not task['done']]
	if len(remaining) == len(tasks):
		return
	tasks[:] = remaining
	refresh()


entry.returnPressed.connect(add_task)
add_button.clicked.connect(add_task)
clear_button.clicked.connect(clear_done)
filters.currentChanged.connect(lambda _index: refresh())

refresh()
if listing.count():
	listing.setCurrentRow(-1)
sys.exit(c.run(view, 'Tasks'))
