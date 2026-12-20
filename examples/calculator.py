"""A simple glass calculator: a display and a four-column keypad with keyboard support.

    python examples/calculator.py            # window (GPU tier when available, CPU fallback)
    python examples/calculator.py --shot out.png
    python examples/calculator.py --cpu      # force the CPU glass faces
"""
import math
import sys

import _common as c
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QLabel

W, H = 420, 640
app = c.app('--shot' in sys.argv)
from borosilicate import GlassSurface
from borosilicate.controls import GlassPushButton


def backdrop():
	img, p = c.canvas(W, H)
	c.vgrad(p, QRectF(0, 0, W, H), [(0, '#0b1020'), (.55, '#141b38'), (1, '#1c2a4a')])
	c.glow(p, 80, 90, 330, '#3b6dff', .38)
	c.glow(p, 380, 560, 360, '#ff5c8a', .22)
	p.setPen(c.rgba('#ffffff', .05))
	for i in range(-12, 40):
		p.drawLine(i * 24, 0, i * 24 + 260, H)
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


class CalculatorSurface(GlassSurface):
	def keyPressEvent(self, event):
		key = event.key()
		text = event.text()
		if text.isdigit():
			app_window.press(text)
		elif text == '.':
			app_window.press('.')
		elif text in ('+', '-', '*', '/', '%'):
			app_window.press({'+': '+', '-': '−', '*': '×', '/': '÷', '%': '%'}[text])
		elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Equal):
			app_window.press('=')
		elif key == Qt.Key.Key_Backspace:
			app_window.press('Del')
		elif key == Qt.Key.Key_Escape:
			app_window.press('AC')
		else:
			super().keyPressEvent(event)


class Calculator:
	def __init__(self, view):
		self.view = view
		self.current = '0'
		self.accumulator = None
		self.operator = None
		self.start_new = True
		self.error = False
		self.expression = ''
		self.display = label(view, '0', 36, 76, W - 72, 92, 58, QFont.Weight.DemiBold,
							 Qt.AlignmentFlag.AlignRight, 0.98)
		self.expr = label(view, '', 36, 40, W - 72, 26, 14, QFont.Weight.Medium,
						  Qt.AlignmentFlag.AlignRight, 0.58)

	def refresh(self):
		self.display.setText(self.current)
		self.expr.setText(self.expression)

	def press(self, key):
		if key == 'AC':
			self.current, self.accumulator, self.operator = '0', None, None
			self.start_new, self.error, self.expression = True, False, ''
		elif key == 'Del':
			if self.error:
				self.press('AC')
			else:
				self.current = self.current[:-1]
				if self.current in ('', '-'):
					self.current = '0'
		elif key == '±':
			if not self.error:
				value = -float(self.current)
				self.current = '0' if value == 0 else self.fmt(value)
				self.start_new = False
		elif key == '%':
			if not self.error:
				self.current = self.fmt(float(self.current) / 100.0)
				self.start_new = False
		elif key == '.':
			if self.error:
				self.press('AC')
			if self.start_new:
				self.current, self.start_new = '0.', False
			elif '.' not in self.current:
				self.current += '.'
		elif key.isdigit():
			if self.error:
				self.press('AC')
			if self.start_new:
				self.current, self.start_new = key, False
			elif self.current == '0':
				self.current = key
			else:
				self.current += key
		elif key in ('+', '−', '×', '÷'):
			if self.error:
				return
			if self.operator is not None and not self.start_new:
				self.calculate()
			if not self.error:
				self.accumulator = float(self.current)
				self.operator = key
				self.start_new = True
				self.expression = f'{self.fmt(self.accumulator)} {key}'
		elif key == '=':
			if self.error or self.operator is None:
				return
			left = self.accumulator
			right = float(self.current)
			op = self.operator
			result = self.apply(left, op, right)
			if result is None:
				self.current, self.error = 'Error', True
				self.expression = f'{self.fmt(left)} {op} {self.fmt(right)} ='
				self.accumulator, self.operator, self.start_new = None, None, True
			else:
				self.current = self.fmt(result)
				self.expression = f'{self.fmt(left)} {op} {self.fmt(right)} ='
				self.accumulator, self.operator, self.start_new = None, None, True
		self.refresh()

	def apply(self, left, op, right):
		if op == '+':
			return left + right
		if op == '−':
			return left - right
		if op == '×':
			return left * right
		if op == '÷':
			return None if right == 0 else left / right
		return right

	def calculate(self):
		result = self.apply(self.accumulator, self.operator, float(self.current))
		if result is None:
			self.current, self.error = 'Error', True
			self.accumulator, self.operator, self.start_new = None, None, True
		else:
			self.current = self.fmt(result)
			self.accumulator = result
			self.start_new = True

	@staticmethod
	def fmt(value):
		if not math.isfinite(value):
			return 'Error'
		if abs(value) >= 1e12:
			return f'{value:.6e}'
		text = f'{value:.10g}'
		return '0' if text == '-0' else text


view = CalculatorSurface(interactive=False, use_gpu='--cpu' not in sys.argv)
view.resize(W, H)
view.setBackdrop(backdrop())
view.addPane(QRectF(16, 16, W - 32, H - 32),
			 {'style': 'liquid', 'look': 'thin', 'tint': '#0b1220', 'tint-amount': .34, 'blur': .025}, radius=38)
palette = view.palette()
for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
			 QPalette.ColorRole.PlaceholderText, QPalette.ColorRole.HighlightedText):
	palette.setColor(role, QColor('#f4f7ff'))
palette.setColor(QPalette.ColorRole.Highlight, QColor('#3b82f6'))
view.setPalette(palette)
app_window = Calculator(view)

# keypad: 4 columns x 5 rows
KEYS = [
	['AC', '±', '%', '÷'],
	['7', '8', '9', '×'],
	['4', '5', '6', '−'],
	['1', '2', '3', '+'],
	['0', '.', 'Del', '='],
]
LEFT, TOP, GAP = 34, 204, 10
BTN_W = (W - LEFT * 2 - GAP * 3) // 4
BTN_H = 66
for row, keys in enumerate(KEYS):
	for col, key in enumerate(keys):
		button = GlassPushButton(key, view, radius=18, destructive=(key == 'AC'))
		if key in ('÷', '×', '−', '+'):
			button.setTint('#6db8ff')
		if key == '=':
			button.setVariant('filled')
			button.setTint('#3b82f6')
		button.setGeometry(LEFT + col * (BTN_W + GAP), TOP + row * (BTN_H + GAP), BTN_W, BTN_H)
		font = QFont(button.font())
		font.setPixelSize(21)
		font.setWeight(QFont.Weight.DemiBold)
		button.setFont(font)
		button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
		button.clicked.connect(lambda _=False, k=key: app_window.press(k))
view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
view.setFocus()
sys.exit(c.run(view, 'Calculator'))
