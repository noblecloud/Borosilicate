"""Borosilicate demo: a runnable showcase of the glass controls, containers, displays and an interactive glass lab.

    python -m borosilicate.demo
    python examples/demo.py --dark
    python examples/demo.py --cpu --shot out.png
    python examples/demo.py --section lab

One window shows a generated wallpaper (no image files), a glass sidebar with four sections and a status line naming
the renderer tier, the appearance, the rendering style and an interaction hint. `--dark` starts in the dark
appearance, `--cpu` forces the CPU tier, `--style NAME` picks a rendering style, `--shot PATH` renders a 2x PNG
offscreen and exits without raising a window, and `--section NAME` opens one section (`controls`, `containers`,
`displays` or `lab`).

The Controls, Containers and Displays pages are galleries of the public `borosilicate.controls` widgets over the
wallpaper; every visible control is live. The Glass lab page is a `GlassView` with draggable panes: pick a look, drag
panes, and tune blur, bevel, tint and merging from the panel. Panes and the chosen look are kept when the appearance,
rendering style or renderer tier is switched.

## Rendering styles

The sidebar's Style control (and `--style`) picks one material preset for both the window's `material` (sidebar,
cards, buttons) and its `field` (fields and segmented tracks). Every style has light and dark variants:

- **Borosilicate**: the current demo material — frosted light cards, dark lensed glass (the default).
- **System**: native desktop system glass from the measured regular, field and dark materials.
- **LevityDash**: the liquid card look LevityDash draws over its dashboards, with daylight and night values.
- **Bilal**: a tinted hybrid look — soft wash, restrained rim and gentle lensing.
- **Unzoid**: a clear, strongly lensed look with a wide bevel and lively colour split.
- **Prism**: a crystal-clear look with a pronounced prismatic fringe.
- **Frosted**: a soft frosted pane with a light wash and no lens.

The sidebar's `Tune…` button opens a popover with sliders for the active style's blur, bevel, bend, dispersion,
middle dispersion, tint amount, haze, shine, saturation and rim frost. Changes apply live to every glass control and
are kept per style across appearance and renderer switches; Reset restores the style's defaults. The lab's own pane
looks and sliders are separate and untouched by a style reset.
"""
from __future__ import annotations

import argparse
import dataclasses
import math
import os
import random
import sys

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPalette, QPen, QRadialGradient)
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from . import model
from .controls import (GLASS_DARK, GLASS_FIELD, GLASS_REGULAR, GlassBadge, GlassButtonCluster, GlassCard, GlassCheckBox,
                       GlassCircularButton, GlassColorSwatch, GlassComboBox, GlassDialog, GlassDisclosureButton,
                       GlassFlexiblePushButton, GlassHelpButton, GlassLineEdit, GlassListWidget, GlassMediaControls,
                       GlassMenu, GlassNotification, GlassPopover, GlassProgressBar, GlassPushButton,
                       GlassPushDisclosureButton, GlassRadioButton, GlassSearchField, GlassSegmentedControl, GlassSheet,
                       GlassSidebar, GlassSlider, GlassSmallSquarePair, GlassSparkline, GlassSpinner, GlassStatTile,
                       GlassStepper, GlassSwitch, GlassTabBar, GlassToast, GlassToolBar, GlassWeatherTile)
from ._ink import roundedPath
from .palette import role
from .widgets import GlassSurface, GlassView

WINDOW_W, WINDOW_H = 1280, 800
SIDEBAR_W = 236
SPACE_XS, SPACE_SM, SPACE_MD, SPACE_LG, SPACE_XL, SPACE_XXL = 4, 8, 12, 16, 24, 32
RADIUS_CARD = 22
RADIUS_INPUT = 14
RADIUS_PANEL = 22
LABEL_COLUMN = 68
UI_FONTS = ('Inter', 'Segoe UI', 'Roboto', 'Helvetica Neue', 'Helvetica', 'Noto Sans', 'Arial', 'DejaVu Sans', 'Liberation Sans')

#: Demo card/field glass: the kit's regular/dark materials with the middle colour split turned down so pale backdrops
#: never produce pastel banding in a card bevel.
DEMO_GLASS_LIGHT = {'style': 'frost', 'blur': 0.02, 'tint': '#ffffff', 'tint-amount': 0.20}
DEMO_GLASS_DARK = {'style': 'liquid', 'look': 'thin', 'tint': '#0e0e16', 'tint-amount': 0.35, 'blur': 0.0116, 'depth': 0.22,
                   'bend': 0.80, 'dispersion': 0.10, 'middle-dispersion': 0.15, 'saturate': 1.15, 'haze': 0.36, 'shine': 0.44}
DEMO_FIELD_LIGHT = {'style': 'frost', 'blur': 0.02, 'tint': '#ffffff', 'tint-amount': 0.20}

#: Rendering-style presets. Each entry has a short note and light/dark specs for the `material` (sidebar, cards,
#: buttons) and `field` (fields, segmented tracks). Keys use the model's spec names (`tint-amount`, `depth`, ...).
STYLE_PRESETS = {
	'Borosilicate': {
		'note': 'Current demo look: frosted light, dark lensed glass',
		'material': {'light': dict(DEMO_GLASS_LIGHT), 'dark': dict(DEMO_GLASS_DARK)},
		'field': {'light': dict(DEMO_FIELD_LIGHT), 'dark': dict(DEMO_GLASS_DARK)},
	},
	'System': {
		'note': 'Native desktop system glass from the measured materials',
		'material': {'light': dict(model.MATERIALS['regular']), 'dark': dict(model.MATERIALS['dark'])},
		'field': {'light': dict(model.MATERIALS['field']), 'dark': dict(model.MATERIALS['dark'])},
	},
	'LevityDash': {
		'note': 'The liquid card look LevityDash draws, day and night',
		'material': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#d7dee7', 'tint-amount': 0.45, 'blur': 0.030,
			          'depth': 0.15, 'bend': 1.0, 'dispersion': 0.45, 'middle-dispersion': 0.30, 'saturate': 1.30,
			          'haze': 0.45, 'shine': 0.80},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0f131b', 'tint-amount': 0.70, 'blur': 0.007,
			         'depth': 0.15, 'bend': 1.0, 'dispersion': 0.70, 'middle-dispersion': 0.35, 'saturate': 1.35,
			         'haze': 0.55, 'shine': 0.55},
		},
		'field': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#dfe6ee', 'tint-amount': 0.32, 'blur': 0.026,
			          'depth': 0.15, 'bend': 1.0, 'dispersion': 0.40, 'middle-dispersion': 0.25, 'saturate': 1.35,
			          'haze': 0.38, 'shine': 0.80},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#111722', 'tint-amount': 0.60, 'blur': 0.007,
			         'depth': 0.15, 'bend': 1.0, 'dispersion': 0.60, 'middle-dispersion': 0.30, 'saturate': 1.40,
			         'haze': 0.45, 'shine': 0.60},
		},
	},
	'Bilal': {
		'note': 'Tinted hybrid: soft wash, restrained rim and gentle lensing',
		'material': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#e8eef7', 'tint-amount': 0.24, 'blur': 0.018,
			          'depth': 0.17, 'bend': 0.85, 'dispersion': 0.42, 'middle-dispersion': 0.30, 'saturate': 1.32,
			          'haze': 0.24, 'shine': 0.95, 'blur-rim': 0.15},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0d1420', 'tint-amount': 0.44, 'blur': 0.016,
			         'depth': 0.19, 'bend': 0.90, 'dispersion': 0.50, 'middle-dispersion': 0.30, 'saturate': 1.28,
			         'haze': 0.34, 'shine': 0.80, 'blur-rim': 0.20},
		},
		'field': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#eef3fa', 'tint-amount': 0.26, 'blur': 0.014,
			         'depth': 0.15, 'bend': 0.80, 'dispersion': 0.35, 'middle-dispersion': 0.20, 'saturate': 1.35,
			         'haze': 0.20, 'shine': 0.90, 'blur-rim': 0.12},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#101826', 'tint-amount': 0.40, 'blur': 0.014,
			         'depth': 0.16, 'bend': 0.85, 'dispersion': 0.42, 'middle-dispersion': 0.20, 'saturate': 1.30,
			         'haze': 0.28, 'shine': 0.75, 'blur-rim': 0.16},
		},
	},
	'Unzoid': {
		'note': 'Clear, strongly lensed: wide bevel and lively colour split',
		'material': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.10, 'blur': 0.004,
			          'depth': 0.28, 'bend': 1.0, 'dispersion': 0.90, 'middle-dispersion': 0.55, 'saturate': 1.50,
			          'haze': 0.06, 'shine': 1.15},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0c1018', 'tint-amount': 0.18, 'blur': 0.004,
			         'depth': 0.30, 'bend': 1.0, 'dispersion': 1.00, 'middle-dispersion': 0.60, 'saturate': 1.50,
			         'haze': 0.12, 'shine': 1.00},
		},
		'field': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.12, 'blur': 0.003,
			          'depth': 0.22, 'bend': 1.0, 'dispersion': 0.75, 'middle-dispersion': 0.45, 'saturate': 1.50,
			          'haze': 0.05, 'shine': 1.05},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0d111a', 'tint-amount': 0.20, 'blur': 0.003,
			         'depth': 0.24, 'bend': 1.0, 'dispersion': 0.85, 'middle-dispersion': 0.50, 'saturate': 1.50,
			         'haze': 0.10, 'shine': 0.95},
		},
	},
	'Prism': {
		'note': 'Crystal clear with a pronounced prismatic fringe',
		'material': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#f5f9ff', 'tint-amount': 0.08, 'blur': 0.002,
			          'depth': 0.22, 'bend': 1.0, 'dispersion': 1.25, 'middle-dispersion': 0.75, 'saturate': 1.35,
			          'haze': 0.04, 'shine': 1.30},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0b0e16', 'tint-amount': 0.16, 'blur': 0.002,
			         'depth': 0.24, 'bend': 1.0, 'dispersion': 1.15, 'middle-dispersion': 0.70, 'saturate': 1.35,
			         'haze': 0.08, 'shine': 1.15},
		},
		'field': {
			'light': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.10, 'blur': 0.002,
			          'depth': 0.18, 'bend': 1.0, 'dispersion': 1.00, 'middle-dispersion': 0.55, 'saturate': 1.35,
			          'haze': 0.04, 'shine': 1.20},
			'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0c1019', 'tint-amount': 0.18, 'blur': 0.002,
			         'depth': 0.20, 'bend': 1.0, 'dispersion': 0.95, 'middle-dispersion': 0.50, 'saturate': 1.35,
			         'haze': 0.08, 'shine': 1.05},
		},
	},
	'Frosted': {
		'note': 'Soft frosted pane with a light wash and no lens',
		'material': {
			'light': {'style': 'frost', 'blur': 0.055, 'tint': '#ffffff', 'tint-amount': 0.28, 'shine': 0.85},
			'dark': {'style': 'frost', 'blur': 0.050, 'tint': '#12141c', 'tint-amount': 0.42, 'shine': 0.65},
		},
		'field': {
			'light': {'style': 'frost', 'blur': 0.040, 'tint': '#ffffff', 'tint-amount': 0.24, 'shine': 0.80},
			'dark': {'style': 'frost', 'blur': 0.038, 'tint': '#12141c', 'tint-amount': 0.38, 'shine': 0.60},
		},
	},
}
STYLE_NAMES = tuple(STYLE_PRESETS)
STYLE_ALIASES = {
	'default': 'Borosilicate', 'current': 'Borosilicate', 'native': 'System', 'system-glass': 'System',
	'systemglass': 'System', 'desktop': 'System', 'levity': 'LevityDash', 'levity-dash': 'LevityDash',
	'ld': 'LevityDash', 'bilal-gursen': 'Bilal', 'bilalgursen': 'Bilal', 'unzoid-liquid': 'Unzoid',
	'prism-clear': 'Prism', 'crystal': 'Prism', 'frost': 'Frosted', 'mr-fruit': 'Frosted',
	'mrfruitdude': 'Frosted',
}

#: (spec key, label, low, high, step, format, liquid only) for the Tune popover sliders. Ranges are the model's
#: accepted values (the lab and playground ranges); every value is clamped to them. `blur-rim` is the GPU rim frost.
STYLE_PARAMS = (
	('blur', 'Blur', 0.0, 0.06, 0.001, '{:.3f}', False),
	('depth', 'Bevel', 0.02, 0.35, 0.01, '{:.2f}', True),
	('bend', 'Bend', 0.0, 1.0, 0.02, '{:.2f}', True),
	('dispersion', 'Dispersion', 0.0, 1.5, 0.02, '{:.2f}', True),
	('middle-dispersion', 'Mid disp', 0.0, 2.0, 0.05, '{:.2f}', True),
	('tint-amount', 'Tint', 0.0, 1.0, 0.01, '{:.2f}', False),
	('haze', 'Haze', 0.0, 1.0, 0.01, '{:.2f}', True),
	('shine', 'Shine', 0.0, 1.5, 0.05, '{:.2f}', False),
	('saturate', 'Saturate', 0.5, 2.0, 0.05, '{:.2f}', True),
	('blur-rim', 'Rim frost', 0.0, 1.0, 0.02, '{:.2f}', False),
)
STYLE_PARAM_KEYS = tuple(item[0] for item in STYLE_PARAMS)
STYLE_PARAM_BY_KEY = {item[0]: item for item in STYLE_PARAMS}
STYLE_PARAM_FIELDS = {'blur': 'blur', 'depth': 'depth', 'bend': 'bend', 'dispersion': 'dispersion',
                      'middle-dispersion': 'middleDispersion', 'tint-amount': 'tintAmount', 'haze': 'haze',
                      'shine': 'shine', 'saturate': 'saturate', 'blur-rim': 'blurRim'}

#: (key, title, subtitle) for each section, in sidebar order.
SECTIONS = (
	('controls', 'Controls', 'Buttons, fields and pickers'),
	('containers', 'Containers', 'Cards, rows, menus and overlays'),
	('displays', 'Displays', 'Tiles, charts and media'),
	('lab', 'Glass lab', 'Drag glass panes over the wallpaper'),
)
SECTION_KEYS = tuple(item[0] for item in SECTIONS)
SECTION_TITLES = {key: (title, subtitle) for key, title, subtitle in SECTIONS}
SECTION_ALIASES = {'overview': 'controls', 'glass-lab': 'lab', 'glasslab': 'lab', 'glass': 'lab'}
HINTS = {
	'controls': 'Click buttons, type in fields and drag sliders',
	'containers': 'Open the popover, menu, dialog, sheet and toast',
	'displays': 'Press play or shuffle the sample data',
	'lab': 'Drag panes to move them; click a pane to select it',
}

#: The looks the lab offers: name -> (glass spec, radius (None: half the short side), squircle).
LAB_LOOKS = {
	'thin': ({'style': 'liquid', 'look': 'thin', 'depth': 0.16, 'zoom': 1.12, 'dispersion': 0.22, 'middle-dispersion': 0.15, 'saturate': 1.12, 'shine': 1.0, 'haze': 0.05, 'tint-amount': 0.04, 'blur': 0.0}, 44.0, True),
	'liquid': ({'style': 'liquid', 'depth': 0.32, 'zoom': 1.12, 'dispersion': 0.22, 'middle-dispersion': 0.15, 'saturate': 1.12, 'haze': 0.3, 'tint-amount': 0.14}, 44.0, True),
	'frost': ({'style': 'frost', 'blur': 0.02, 'tint-amount': 0.12}, 32.0, False),
	'metaball': ({'style': 'liquid', 'look': 'thin', 'depth': 0.16, 'zoom': 1.12, 'dispersion': 0.22, 'middle-dispersion': 0.15, 'saturate': 1.12, 'shine': 1.0, 'haze': 0.05, 'tint-amount': 0.04, 'blur': 0.0}, None, True),
}
LAB_LOOK_NAMES = ('Thin', 'Liquid', 'Frost', 'Metaball')
LAB_LOOK_KEYS = ('thin', 'liquid', 'frost', 'metaball')
#: (state key, label, low, high, step, format) for the lab sliders.
LAB_SLIDERS = (
	('blur', 'Blur', 0.0, 0.06, 0.001, '{:.3f}'),
	('depth', 'Bevel', 0.02, 0.35, 0.01, '{:.2f}'),
	('tint', 'Tint', 0.0, 0.6, 0.01, '{:.2f}'),
)

WEATHER_VALUES = (15.2, 15.8, 16.4, 17.1, 18.0, 18.6, 19.2, 19.0, 18.4, 17.8, 17.1, 16.5, 16.0, 15.7)
WIND_VALUES = (7.0, 8.2, 9.4, 8.8, 10.1, 11.6, 12.0, 11.2, 10.4, 9.6, 8.9, 8.1, 7.6, 7.2)
HUMIDITY_VALUES = (70, 69, 68, 67, 66, 65, 64, 63, 64, 65, 66, 65, 64, 63)
TRACKS = (('Golden Hour Static', 222), ('Neon Tide', 198), ('Slow Dissolve', 244), ('Paper Moon', 187))


def normalize_section(name):
	"""Map a `--section` value (or alias) to one of the four section keys; raise ValueError for anything else."""
	text = str(name or '').strip().casefold().replace('_', '-').replace(' ', '-')
	text = SECTION_ALIASES.get(text, text)
	if text not in SECTION_KEYS:
		raise ValueError(f'unknown section {name!r}; choose one of {", ".join(SECTION_KEYS)}')
	return text


def section_arg(value):
	"""argparse type for `--section`."""
	try:
		return normalize_section(value)
	except ValueError as error:
		raise argparse.ArgumentTypeError(str(error)) from None


def normalize_style(name):
	"""Map a style name or alias to one of `STYLE_NAMES`; raise ValueError for anything else."""
	text = str(name or '').strip().casefold().replace('_', '-').replace(' ', '-')
	for label in STYLE_NAMES:
		if label.casefold() == text:
			return label
	alias = STYLE_ALIASES.get(text)
	if alias is not None:
		return alias
	text = text.replace('-', '')
	for label in STYLE_NAMES:
		if label.casefold().replace('-', '') == text:
			return label
	raise ValueError(f'unknown style {name!r}; choose one of {", ".join(STYLE_NAMES)}')


def style_arg(value):
	"""argparse type for `--style`."""
	try:
		return normalize_style(value)
	except ValueError as error:
		raise argparse.ArgumentTypeError(str(error)) from None


def make_palette(dark):
	"""The window palette for an appearance: the controls read their ink tone from its text colour."""
	palette = QPalette()
	window = QColor(28, 28, 34) if dark else QColor(244, 244, 247)
	label = role('label', dark)
	for part in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
		palette.setColor(part, label)
	for part in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
		palette.setColor(part, window)
	palette.setColor(QPalette.ColorRole.PlaceholderText, role('secondaryLabel', dark))
	palette.setColor(QPalette.ColorRole.Highlight, role('accent', dark))
	palette.setColor(QPalette.ColorRole.HighlightedText, QColor('#ffffff'))
	return palette


# --- generated wallpaper -----------------------------------------------------------------------------------------

def _rgba(color, alpha=1.0):
	value = QColor(color)
	value.setAlphaF(alpha)
	return value


def _glow(painter, cx, cy, radius, color, alpha):
	gradient = QRadialGradient(QPointF(cx, cy), radius)
	gradient.setColorAt(0.0, _rgba(color, alpha))
	gradient.setColorAt(0.45, _rgba(color, alpha * 0.45))
	gradient.setColorAt(1.0, _rgba(color, 0.0))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(gradient)
	painter.drawEllipse(QPointF(cx, cy), radius, radius)


def generate_wallpaper(w, h, dark):
	"""A clean studio backdrop as a 2x QImage: gradient, two low glows, a drafting grid, three arcs, a wordmark and a vignette."""
	w, h = max(16, int(w)), max(16, int(h))
	image = QImage(w * 2, h * 2, QImage.Format.Format_ARGB32_Premultiplied)
	image.fill(QColor('#0b0d10') if dark else QColor('#eae4d9'))
	painter = QPainter(image)
	painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
	painter.scale(2, 2)
	gradient = QLinearGradient(0, 0, 0, h)
	stops = [(0.0, '#0b0d10'), (0.55, '#0e1116'), (1.0, '#12161c')] if dark else [(0.0, '#ebe5da'), (0.55, '#e3dcd0'), (1.0, '#d9d2c5')]
	for stop, color in stops:
		gradient.setColorAt(stop, QColor(color))
	painter.fillRect(QRectF(0, 0, w, h), gradient)
	if dark:
		_glow(painter, w * 0.14, h * 0.10, max(w, h) * 0.64, '#2f7f9c', 0.18)
		_glow(painter, w * 0.88, h * 0.92, max(w, h) * 0.58, '#b0703f', 0.14)
	else:
		_glow(painter, w * 0.12, h * 0.08, max(w, h) * 0.68, '#c6d8e8', 0.28)
		_glow(painter, w * 0.90, h * 0.94, max(w, h) * 0.60, '#d8d0c2', 0.24)
	# clean drafting grid: 16 px minor lines, stronger 80 px majors
	minor, major_every = 16.0, 5
	ink = QColor(255, 255, 255) if dark else QColor(24, 30, 40)
	minor_color = _rgba(ink, 0.075 if dark else 0.075)
	major_color = _rgba(ink, 0.14 if dark else 0.14)
	pen_minor = QPen(minor_color, 0.5)
	pen_major = QPen(major_color, 0.75)
	index = 0
	while index * minor <= w:
		x = index * minor
		painter.setPen(pen_major if index % major_every == 0 else pen_minor)
		painter.drawLine(QPointF(x, 0), QPointF(x, h))
		index += 1
	index = 0
	while index * minor <= h:
		y = index * minor
		painter.setPen(pen_major if index % major_every == 0 else pen_minor)
		painter.drawLine(QPointF(0, y), QPointF(w, y))
		index += 1
	# three large thin concentric arcs, mostly off-canvas, for the glass to bend
	unit = min(w, h) / 800.0
	arcs = ((w * 0.86, h * 0.10, (260, 450, 660), 120.0, 250.0, 0.16),
	        (w * 0.02, h * 0.98, (300, 530), 280.0, 200.0, 0.12))
	for cx, cy, radii, start_angle, span, strength in arcs:
		for radius in radii:
			r = radius * unit
			rect = QRectF(cx - r, cy - r, r * 2, r * 2)
			painter.setBrush(Qt.BrushStyle.NoBrush)
			painter.setPen(QPen(_rgba(ink, strength), 0.8))
			painter.drawArc(rect, int(start_angle * 16), int(span * 16))
	# oversized quiet wordmark, low opacity
	word_font = QFont()
	word_font.setPixelSize(max(48, int(min(w, h) * 0.19)))
	word_font.setWeight(QFont.Weight.Bold)
	word_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(4.0, min(w, h) * 0.012))
	painter.setFont(word_font)
	painter.setPen(_rgba(ink, 0.05 if dark else 0.055))
	painter.drawText(QRectF(0, h * 0.38, w, h * 0.24), int(Qt.AlignmentFlag.AlignCenter), 'BOROSILICATE')
	# soft vignette
	vignette = QRadialGradient(QPointF(w * 0.5, h * 0.46), max(w, h) * 0.80)
	vignette.setColorAt(0.0, QColor(0, 0, 0, 0))
	vignette.setColorAt(0.58, QColor(0, 0, 0, 0))
	vignette.setColorAt(1.0, QColor(0, 0, 0, 90) if dark else QColor(36, 44, 58, 24))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(vignette)
	painter.drawRect(QRectF(0, 0, w, h))
	painter.end()
	return image


def _ensure_ui_font():
	"""Give the app a real UI font family so Qt never falls back to a missing 'Sans Serif'."""
	app = QApplication.instance()
	if app is None:
		return
	families = QFontDatabase.families()
	lower = {name.casefold(): name for name in families}
	current = app.font().family()
	if current and current.casefold() not in ('sans serif', 'sans-serif') and current in families:
		return
	chosen = None
	for name in UI_FONTS:
		if name in families:
			chosen = name
			break
		if name.casefold() in lower:
			chosen = lower[name.casefold()]
			break
	if chosen is None:
		chosen = families[0] if families else 'Arial'
	font = QFont(chosen)
	font.setPixelSize(13)
	app.setFont(font)


# --- small layout helpers ----------------------------------------------------------------------------------------

def make_label(parent, text, size=13, weight=QFont.Weight.Medium, kind='label', dark=False, wrap=False, alpha=1.0):
	"""A plain label in a palette role (no glass face); `alpha` scales the role's own alpha."""
	label = QLabel(str(text), parent)
	font = QFont(label.font())
	font.setPixelSize(int(size))
	font.setWeight(weight)
	label.setFont(font)
	palette = label.palette()
	for part in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
		color = role(kind, dark)
		color.setAlphaF(max(0.0, min(1.0, color.alphaF() * alpha)))
		palette.setColor(part, color)
	label.setPalette(palette)
	label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
	if wrap:
		label.setWordWrap(True)
	return label


def hrow(*widgets, spacing=8, margins=(0, 0, 0, 0)):
	"""A horizontal row; pass None for an expanding stretch."""
	box = QWidget()
	layout = QHBoxLayout(box)
	layout.setContentsMargins(*margins)
	layout.setSpacing(int(spacing))
	for widget in widgets:
		if widget is None:
			layout.addStretch(1)
		else:
			layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
	return box


def form_row(dark, caption, *widgets, spacing=8, label_width=LABEL_COLUMN):
	"""A labelled control row: a fixed caption column keeps every row aligned on the same grid."""
	box = QWidget()
	layout = QHBoxLayout(box)
	layout.setContentsMargins(0, 0, 0, 0)
	layout.setSpacing(int(spacing))
	label = make_label(box, caption, 12, QFont.Weight.Medium, 'label', dark=dark, alpha=0.74)
	label.setFixedWidth(label_width)
	label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
	layout.addWidget(label, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
	for widget in widgets:
		if widget is None:
			layout.addStretch(1)
		else:
			layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
	layout.addStretch(1)
	return box


def set_placeholder(field, dark):
	"""Give a field a readable placeholder colour instead of the kit's faint tertiary role."""
	palette = field.palette()
	color = role('label', dark)
	color.setAlphaF(0.62)
	palette.setColor(QPalette.ColorRole.PlaceholderText, color)
	field.setPalette(palette)


def default_lab_panes():
	"""The lab's starting panes: thin, liquid and frost cards plus three round metaball panes close together."""
	entries = [
		{'rect': [40, 48, 216, 156], 'look': 'liquid', 'radius': 44.0, 'squircle': True},
		{'rect': [288, 60, 200, 172], 'look': 'thin', 'radius': 44.0, 'squircle': True},
		{'rect': [40, 232, 232, 140], 'look': 'frost', 'radius': 32.0, 'squircle': False},
		{'rect': [296, 288, 320, 150], 'look': 'thin', 'radius': 60.0, 'squircle': True},
		{'rect': [56, 440, 140, 140], 'look': 'metaball', 'radius': 70.0, 'squircle': True},
		{'rect': [200, 464, 108, 108], 'look': 'metaball', 'radius': 54.0, 'squircle': True},
		{'rect': [128, 532, 88, 88], 'look': 'metaball', 'radius': 44.0, 'squircle': True},
	]
	for entry in entries:
		entry.update({'blur': None, 'depth': None, 'tint': None})
	return entries


class LabCanvas(GlassView):
	"""The lab's glass canvas: a `GlassView` whose panes can be selected and dragged."""

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.lab_panes = []
		self.on_select = None

	def mousePressEvent(self, event):
		if event.button() == Qt.MouseButton.LeftButton and self.on_select is not None:
			pane = self._paneAt(event.position())
			if pane in self.lab_panes:
				self.on_select(self.lab_panes.index(pane))
		super().mousePressEvent(event)


class LabPage(QWidget):
	"""The interactive Glass lab: a draggable `GlassView` on the left and its control panel on the right."""

	def __init__(self, window, parent=None):
		super().__init__(parent)
		self.win = window
		self.dark = window.dark
		self.material = window.material
		self.field = window.field
		self.setPalette(make_palette(self.dark))
		self.state = window.lab_state()
		self.panes = []
		self._syncing = False
		layout = QHBoxLayout(self)
		layout.setContentsMargins(0, 0, 0, 0)
		layout.setSpacing(12)
		self.canvas = LabCanvas(use_gpu=window.use_gpu, interactive=True)
		self.canvas.setPalette(make_palette(self.dark))
		self.canvas.on_select = self.select_pane
		layout.addWidget(self.canvas, 1)
		self.panel_surface = GlassSurface(use_gpu=window.use_gpu)
		self.panel_surface.setPalette(make_palette(self.dark))
		self.panel_surface.setFixedWidth(300)
		panel_layout = QVBoxLayout(self.panel_surface)
		panel_layout.setContentsMargins(6, 6, 6, 6)
		panel_layout.setSpacing(0)
		self.panel = GlassCard(self.panel_surface, title='Glass lab', glass=self.material, radius=22)
		self.panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
		panel_layout.addWidget(self.panel, 0, Qt.AlignmentFlag.AlignTop)
		layout.addWidget(self.panel_surface, 0)
		self.surface = self.canvas
		self.extra_surfaces = [self.panel_surface]
		self._build_panel()
		self._create_panes()
		self.canvas.paneMoved.connect(self._pane_moved)
		self.canvas.setOverlay(self._paint_overlay)
		self._sync_from_state()

	# --- pane state -----------------------------------------------------------------------------------------------

	def _spec_for(self, entry):
		base = LAB_LOOKS[entry['look']][0]
		spec = dict(base)
		if entry.get('blur') is not None:
			spec['blur'] = float(entry['blur'])
		if entry.get('depth') is not None:
			spec['depth'] = float(entry['depth'])
		if entry.get('tint') is not None:
			spec['tint-amount'] = float(entry['tint'])
		if not getattr(self, 'dark', False):
			# Pale panes need a little more body over the light studio paper; dark keeps the transparent looks.
			spec.setdefault('tint', '#ffffff')
			spec['tint-amount'] = max(float(spec.get('tint-amount', 0.0)), 0.20)
			spec['shine'] = max(float(spec.get('shine', 1.0)), 1.10)
		return spec

	def _create_panes(self):
		if not self.state.get('panes'):
			self.state['panes'] = default_lab_panes()
			self.state['selected'] = 0
		for entry in self.state['panes']:
			self._add_pane_from_entry(entry)
		if self.state.get('merge') and self.canvas.gpu_active:
			self.canvas.merge = True

	def _add_pane_from_entry(self, entry):
		rect = entry['rect']
		radius = entry.get('radius')
		if radius is None:
			radius = min(rect[2], rect[3]) / 2.0
		pane = self.canvas.addPane(QRectF(*rect), model.decode(self._spec_for(entry)), float(radius), bool(entry.get('squircle', True)))
		self.panes.append(pane)
		self.canvas.lab_panes.append(pane)
		return pane

	def _selected(self):
		index = int(self.state.get('selected', 0) or 0)
		return index if 0 <= index < len(self.panes) else -1

	def _pane_moved(self, pane):
		if pane in self.panes:
			index = self.panes.index(pane)
			self.state['panes'][index]['rect'] = [pane.rect.x(), pane.rect.y(), pane.rect.width(), pane.rect.height()]
			self._repaint_overlay()

	def _repaint_overlay(self):
		overlay = getattr(self.canvas, '_overlay', None)
		if overlay is not None:
			overlay.update()

	def _paint_overlay(self, painter):
		index = self._selected()
		if index < 0:
			return
		pane = self.panes[index]
		entry = self.state['panes'][index]
		rect = pane.rect.adjusted(-2, -2, 2, 2)
		radius = min(pane.radius, min(rect.width(), rect.height()) / 2.0) + 2
		pen = QPen(role('accent', self.dark), 2.0)
		pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
		painter.setPen(pen)
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.drawPath(roundedPath(rect, radius, pane.squircle))
		font = QFont(painter.font())
		font.setPixelSize(11)
		font.setWeight(QFont.Weight.DemiBold)
		painter.setFont(font)
		painter.setPen(role('label', self.dark))
		label = f'{entry["look"]} · {int(round(pane.rect.width()))} × {int(round(pane.rect.height()))}'
		painter.drawText(QPointF(rect.x() + 2, max(12.0, rect.y() - 7)), label)

	# --- panel ----------------------------------------------------------------------------------------------------

	def _build_panel(self):
		body = self.panel.body()
		self.selected_label = make_label(self.panel, 'Click a pane to select it', 11, QFont.Weight.Normal, 'label', dark=self.dark, alpha=0.74)
		body.addWidget(self.selected_label)
		body.addWidget(make_label(self.panel, 'Look', 11, QFont.Weight.DemiBold, 'label', dark=self.dark, alpha=0.72))
		self.look_seg = GlassSegmentedControl(list(LAB_LOOK_NAMES), 0, self.panel, glass=self.field, size='sm')
		self.look_seg.setFixedHeight(28)
		self.look_seg.currentChanged.connect(self._look_changed)
		body.addWidget(self.look_seg)
		self.sliders = {}
		for key, title, low, high, step, fmt in LAB_SLIDERS:
			row = QWidget(self.panel)
			layout = QHBoxLayout(row)
			layout.setContentsMargins(0, 0, 0, 0)
			layout.setSpacing(6)
			name = make_label(row, title, 12, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.68)
			name.setFixedWidth(42)
			layout.addWidget(name)
			slider = GlassSlider(Qt.Orientation.Horizontal, row, glass=self.material)
			slider.setRange(0, int(round((high - low) / step)))
			slider.setFixedHeight(28)
			layout.addWidget(slider, 1)
			value = make_label(row, '', 11, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.68)
			value.setFixedWidth(36)
			value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
			layout.addWidget(value)
			slider.valueChanged.connect(lambda v, k=key: self._slider_changed(k, v))
			self.sliders[key] = (slider, value, low, step, fmt)
			body.addWidget(row)
		self.merge_switch = GlassSwitch(self.panel, checked=False, glass=self.material)
		self.merge_switch.toggled.connect(self._merge_changed)
		body.addWidget(hrow(make_label(self.panel, 'Merge nearby', 12, QFont.Weight.Medium, 'label', dark=self.dark), None, self.merge_switch))
		self.merge_note = make_label(self.panel, '', 11, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74)
		body.addWidget(self.merge_note)
		body.addWidget(make_label(self.panel, 'Renderer', 11, QFont.Weight.DemiBold, 'label', dark=self.dark, alpha=0.72))
		self.renderer_seg = GlassSegmentedControl(['GPU', 'CPU'], 0, self.panel, glass=self.field, size='sm')
		self.renderer_seg.setFixedHeight(28)
		self.renderer_seg.currentChanged.connect(self._renderer_changed)
		body.addWidget(self.renderer_seg)
		self.renderer_note = make_label(self.panel, '', 11, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74)
		body.addWidget(self.renderer_note)
		add_button = GlassPushButton('Add pane', self.panel, glass=self.material, size='sm')
		remove_button = GlassPushButton('Remove', self.panel, glass=self.material, size='sm')
		reset_button = GlassPushButton('Reset', self.panel, glass=self.material, size='sm')
		add_button.clicked.connect(self._add_pane)
		remove_button.clicked.connect(self._remove_pane)
		reset_button.clicked.connect(self._reset_panes)
		self.remove_button = remove_button
		self.reset_button = reset_button
		body.addWidget(hrow(add_button, remove_button, reset_button, spacing=6))
		body.addWidget(make_label(self.panel, 'Drag a pane to move it. Click one to select it, then change its look or shape.', 11, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		body.addStretch(1)

	def _sync_from_state(self):
		self._syncing = True
		try:
			index = self._selected()
			has = index >= 0
			self.look_seg.setEnabled(has)
			if has:
				pane = self.panes[index]
				entry = self.state['panes'][index]
				self.selected_label.setText(f'{entry["look"].capitalize()} pane · {int(round(pane.rect.width()))} × {int(round(pane.rect.height()))}')
				self.look_seg.blockSignals(True)
				self.look_seg.setCurrentIndex(LAB_LOOK_KEYS.index(entry['look']))
				self.look_seg.blockSignals(False)
				values = {'blur': pane.style.blur, 'depth': pane.style.depth, 'tint': pane.style.tintAmount}
				frost = pane.style.style == 'frost'
				for key, (slider, label, low, step, fmt) in self.sliders.items():
					value = values[key]
					slider.blockSignals(True)
					slider.setValue(int(round((value - low) / step)))
					slider.blockSignals(False)
					label.setText(fmt.format(value))
					slider.setEnabled(not (key == 'depth' and frost))
			else:
				self.selected_label.setText('Click a pane to select it')
				for slider, label, low, step, fmt in self.sliders.values():
					slider.setEnabled(False)
			gpu = self.canvas.gpu_active
			self.merge_switch.blockSignals(True)
			self.merge_switch.setChecked(bool(self.state.get('merge')) and gpu)
			self.merge_switch.blockSignals(False)
			self.merge_switch.setEnabled(gpu)
			self.merge_note.setText('Nearby liquid panes join into one shape.' if gpu else 'Merge needs the GPU tier; the CPU tier draws each pane on its own.')
			self.renderer_seg.setEnabled(self.win.gpu_available)
			current = 0 if (self.win.use_gpu and gpu) else 1
			self.renderer_seg.blockSignals(True)
			self.renderer_seg.setCurrentIndex(current)
			self.renderer_seg.blockSignals(False)
			if not self.win.gpu_available:
				self.renderer_note.setText('The GPU tier is not available here.')
			elif self.win.use_gpu and not gpu:
				self.renderer_note.setText('The GPU tier could not start; using the CPU tier.')
			else:
				self.renderer_note.setText('Switch tiers to compare the renderers.')
			self.remove_button.setEnabled(has and len(self.panes) > 1)
			self.reset_button.setEnabled(len(self.panes) > 0)
		finally:
			self._syncing = False
		self._repaint_overlay()

	def select_pane(self, index):
		if self._syncing or not (0 <= index < len(self.panes)):
			return
		self.state['selected'] = index
		self._sync_from_state()

	def _look_changed(self, index):
		if self._syncing:
			return
		selected = self._selected()
		if selected < 0:
			return
		name = LAB_LOOK_KEYS[index]
		entry = self.state['panes'][selected]
		rect = entry['rect']
		_, radius, squircle = LAB_LOOKS[name]
		entry['look'] = name
		entry['radius'] = float(radius) if radius is not None else min(rect[2], rect[3]) / 2.0
		entry['squircle'] = bool(squircle)
		entry['blur'] = entry['depth'] = entry['tint'] = None
		pane = self.panes[selected]
		pane.setStyle(model.decode(self._spec_for(entry)))
		pane.setRadius(entry['radius'])
		pane.setSquircle(entry['squircle'])
		self._sync_from_state()

	def _slider_changed(self, key, raw):
		if self._syncing:
			return
		selected = self._selected()
		if selected < 0:
			return
		slider, label, low, step, fmt = self.sliders[key]
		value = round(low + raw * step, 4)
		entry = self.state['panes'][selected]
		entry[key] = value
		field = {'blur': 'blur', 'depth': 'depth', 'tint': 'tintAmount'}[key]
		pane = self.panes[selected]
		pane.setStyle(dataclasses.replace(pane.style, **{field: value}))
		label.setText(fmt.format(value))
		self._repaint_overlay()

	def _merge_changed(self, on):
		if self._syncing:
			return
		self.state['merge'] = bool(on)
		if self.canvas.gpu_active:
			self.canvas.merge = bool(on)

	def _renderer_changed(self, index):
		if self._syncing:
			return
		want = index == 0
		if want != self.win.use_gpu:
			self.win.request_gpu(want)

	def _add_pane(self):
		name = LAB_LOOK_KEYS[self.look_seg.currentIndex()]
		count = len(self.state['panes'])
		w, h = (128, 128) if name == 'metaball' else (200, 136)
		span_x = max(1, self.canvas.width() - w - 80)
		span_y = max(1, self.canvas.height() - h - 80)
		x = 40 + (count * 47) % span_x
		y = 48 + (count * 59) % span_y
		radius, squircle = LAB_LOOKS[name][1], LAB_LOOKS[name][2]
		entry = {'rect': [float(x), float(y), float(w), float(h)], 'look': name,
		         'radius': float(radius) if radius is not None else min(w, h) / 2.0, 'squircle': bool(squircle),
		         'blur': None, 'depth': None, 'tint': None}
		self.state['panes'].append(entry)
		self._add_pane_from_entry(entry)
		self.state['selected'] = len(self.panes) - 1
		self._sync_from_state()

	def _remove_pane(self):
		selected = self._selected()
		if selected < 0 or len(self.panes) <= 1:
			return
		pane = self.panes.pop(selected)
		self.canvas.removePane(pane)
		if pane in self.canvas.lab_panes:
			self.canvas.lab_panes.remove(pane)
		self.state['panes'].pop(selected)
		self.state['selected'] = min(selected, len(self.panes) - 1)
		self._sync_from_state()

	def _reset_panes(self):
		for pane in list(self.panes):
			self.canvas.removePane(pane)
		self.panes.clear()
		self.canvas.lab_panes.clear()
		self.state['panes'] = default_lab_panes()
		self.state['selected'] = 0
		for entry in self.state['panes']:
			self._add_pane_from_entry(entry)
		self._sync_from_state()


# --- the window --------------------------------------------------------------------------------------------------

class DemoWindow(QWidget):
	"""The Borosilicate demo window: sidebar navigation, four pages and a status line."""

	def __init__(self, dark=False, use_gpu=True, section='controls', style='Borosilicate', parent=None):
		_ensure_ui_font()
		super().__init__(parent)
		self.dark = bool(dark)
		self.use_gpu = bool(use_gpu)
		self.section = normalize_section(section)
		self.style = normalize_style(style)
		self._style_params = {}
		self._wallpaper = None
		self._shell = None
		self._lab_state = None
		self._pages = {}
		self._surfaces = []
		self._syncing = False
		self._toast = None
		self._popover = None
		self._tune_popover = None
		self._tune_sliders = {}
		self._glass_bindings = []
		self._tuning = False
		self._menu = None
		self._dialog = None
		self._sheet = None
		self._gpu_available = self._probe_gpu()
		self._root_layout = QVBoxLayout(self)
		self._root_layout.setContentsMargins(0, 0, 0, 0)
		self._root_layout.setSpacing(0)
		self.setWindowTitle('Borosilicate demo')
		self.setMinimumSize(1120, 720)
		self.resize(WINDOW_W, WINDOW_H)
		self._build()

	@staticmethod
	def _probe_gpu():
		"""Whether a GPU tier can start in this process (it may still fall back for a particular view)."""
		try:
			from PySide6.QtGui import QGuiApplication
			if QGuiApplication.platformName() in ('offscreen', 'minimal'):
				return False
			probe = GlassView(use_gpu=True)
			tier = probe.gpu_tier
			probe.deleteLater()
			return tier != 'cpu'
		except Exception:  # noqa: BLE001 - no GPU: the CPU tier carries on
			return False

	@property
	def material(self):
		preset = STYLE_PRESETS[self.style]
		spec = preset['material']['dark' if self.dark else 'light']
		return self._with_style_params(spec)

	@property
	def field(self):
		preset = STYLE_PRESETS[self.style]
		spec = preset['field']['dark' if self.dark else 'light']
		return self._with_style_params(spec)

	def _with_style_params(self, spec):
		overrides = self._style_params.get(self.style)
		result = dict(spec)
		if overrides:
			result.update(overrides)
		return result

	def style_params(self):
		"""The active style's effective material parameters, keyed by their spec names."""
		decoded = model.decode(self.material)
		return {key: getattr(decoded, STYLE_PARAM_FIELDS[key]) for key in STYLE_PARAM_KEYS}

	@property
	def gpu_available(self):
		return self._gpu_available

	def lab_state(self):
		"""The lab's pane state, kept across theme and renderer rebuilds."""
		if self._lab_state is None:
			self._lab_state = {'panes': default_lab_panes(), 'selected': 0, 'merge': bool(self._gpu_available)}
		return self._lab_state

	# --- build ----------------------------------------------------------------------------------------------------

	def _build(self):
		self._close_overlays()
		if self._shell is not None:
			self._root_layout.removeWidget(self._shell)
			self._shell.setParent(None)
			self._shell.deleteLater()
			self._shell = None
		self._pages = {}
		self._surfaces = []
		self._sidebar_rows = []
		palette = make_palette(self.dark)
		self.setPalette(palette)
		self._wallpaper = generate_wallpaper(self.width(), self.height(), self.dark)
		shell = QWidget(self)
		shell.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		shell.setAutoFillBackground(False)
		shell.setPalette(palette)
		self._shell = shell
		self._root_layout.addWidget(shell)
		root = QHBoxLayout(shell)
		root.setContentsMargins(16, 16, 16, 24)
		root.setSpacing(16)
		# sidebar surface + sidebar
		side_surface = GlassSurface(use_gpu=self.use_gpu)
		side_surface.setPalette(palette)
		side_surface.setFixedWidth(SIDEBAR_W)
		self._side_surface = side_surface
		self._surfaces.append(side_surface)
		root.addWidget(side_surface)
		side_box = QVBoxLayout(side_surface)
		side_box.setContentsMargins(0, 0, 0, 0)
		side_box.setSpacing(0)
		sidebar = GlassSidebar(side_surface, glass=self.material, radius=22)
		sidebar.setPalette(palette)
		side_box.addWidget(sidebar)
		self._sidebar = sidebar
		sl = sidebar.layout()
		sl.setContentsMargins(12, 14, 12, 16)
		sl.setSpacing(2)
		sl.addWidget(make_label(sidebar, 'Borosilicate', 18, QFont.Weight.DemiBold, 'label', dark=self.dark))
		sl.addWidget(make_label(sidebar, 'Glass for Qt', 11, QFont.Weight.Normal, 'label', dark=self.dark, alpha=0.74))
		sl.addSpacing(16)
		for key, title, subtitle in SECTIONS:
			row = sidebar.addRow(title, subtitle, selected=(key == self.section))
			labels = row.findChildren(QLabel)
			if len(labels) >= 2:
				self._sidebar_rows.append((row, labels[0], labels[1]))
		sl.addSpacing(8)
		sl.addStretch(1)
		sl.addWidget(make_label(sidebar, 'Style', 11, QFont.Weight.DemiBold, 'label', dark=self.dark, alpha=0.74))
		style_combo = GlassComboBox(sidebar, glass=self.field, radius=RADIUS_INPUT, size='sm')
		style_combo.addItems(list(STYLE_NAMES))
		style_combo.setCurrentText(self.style)
		style_combo.setFixedWidth(196)
		style_combo.setToolTip('Rendering style for the demo glass')
		style_combo.currentTextChanged.connect(self._style_changed)
		self._style_combo = style_combo
		sl.addWidget(style_combo)
		tune_button = GlassPushButton('Tune…', sidebar, glass=self.material, size='sm')
		tune_button.setFixedWidth(196)
		tune_button.setToolTip('Adjust the active style’s material parameters')
		tune_button.clicked.connect(self._toggle_tune_popover)
		self._tune_button = tune_button
		sl.addWidget(tune_button)
		sl.addSpacing(8)
		sl.addWidget(make_label(sidebar, 'Appearance', 11, QFont.Weight.DemiBold, 'label', dark=self.dark, alpha=0.74))
		theme = GlassSegmentedControl(['Light', 'Dark'], 1 if self.dark else 0, sidebar, glass=self.field, size='sm')
		theme.setFixedSize(196, 28)
		theme.currentChanged.connect(self._theme_changed)
		self._theme_seg = theme
		sl.addWidget(theme)
		sl.addSpacing(8)
		sidebar.currentChanged.connect(self._sidebar_changed)
		# content column
		right = QVBoxLayout()
		right.setSpacing(10)
		header = QHBoxLayout()
		header.setContentsMargins(4, 0, 4, 0)
		titles = QVBoxLayout()
		titles.setSpacing(0)
		self._title_label = make_label(shell, '', 26, QFont.Weight.Bold, 'label', dark=self.dark)
		self._subtitle_label = make_label(shell, '', 13, QFont.Weight.Normal, 'label', dark=self.dark, alpha=0.68)
		titles.addWidget(self._title_label)
		titles.addWidget(self._subtitle_label)
		header.addLayout(titles)
		header.addStretch(1)
		right.addLayout(header)
		stack = QStackedWidget(shell)
		stack.setPalette(palette)
		stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self._stack = stack
		right.addWidget(stack, 1)
		for builder in (self._build_controls_page, self._build_containers_page, self._build_displays_page, self._build_lab_page):
			page = builder()
			page.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
			key = getattr(page, 'section_key', None)
			if key is None:
				key = SECTION_KEYS[len(self._pages)]
			self._pages[key] = page
			stack.addWidget(page)
			self._surfaces.append(page.surface)
			for surface in getattr(page, 'extra_surfaces', ()):
				self._surfaces.append(surface)
		status = make_label(shell, '', 12, QFont.Weight.Medium, 'label', dark=self.dark)
		self._status_label = status
		right.addWidget(status)
		root.addLayout(right, 1)
		self._syncing = True
		stack.setCurrentWidget(self._pages[self.section])
		self._sidebar.blockSignals(True)
		self._sidebar.setCurrentIndex(SECTION_KEYS.index(self.section))
		self._sidebar.blockSignals(False)
		self._syncing = False
		self._style_sidebar_rows()
		self._update_header()
		self._update_status()
		self._collect_glass_bindings()
		QTimer.singleShot(0, self._sync_backdrops)

	def _style_sidebar_rows(self):
		"""Selected rows use the full label colour so their subtitle stays legible over the selection pill."""
		label = role('label', self.dark)
		quiet = role('label', self.dark)
		quiet.setAlphaF(0.68)
		for row, title, detail in self._sidebar_rows:
			selected = row.isSelected()
			for widget, color in ((title, label), (detail, label if selected else quiet)):
				palette = widget.palette()
				for part in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
					palette.setColor(part, color)
				widget.setPalette(palette)
				widget.update()

	def _page_shell(self, key):
		page = QWidget()
		page.section_key = key
		page.setPalette(make_palette(self.dark))
		layout = QVBoxLayout(page)
		layout.setContentsMargins(0, 0, 0, 0)
		layout.setSpacing(0)
		surface = GlassSurface(use_gpu=self.use_gpu)
		surface.setPalette(make_palette(self.dark))
		layout.addWidget(surface)
		page.surface = surface
		return page, surface

	def _section_label(self, parent, text):
		return make_label(parent, text, 13, QFont.Weight.DemiBold, 'label', dark=self.dark, alpha=0.90)

	def _btn(self, text, parent, **kwargs):
		kwargs.setdefault('glass', self.material)
		button = GlassPushButton(text, parent, **kwargs)
		button.clicked.connect(lambda checked=False, name=text: self.notify(f'{name} pressed'))
		return button

	def _plain_btn(self, text, parent, **kwargs):
		kwargs.setdefault('glass', self.material)
		return GlassPushButton(text, parent, **kwargs)

	# --- Controls page --------------------------------------------------------------------------------------------

	def _build_controls_page(self):
		page, surface = self._page_shell('controls')
		outer = QVBoxLayout(surface)
		outer.setContentsMargins(SPACE_LG, SPACE_MD, SPACE_LG, SPACE_MD)
		outer.setSpacing(SPACE_SM)
		cols = QHBoxLayout()
		cols.setSpacing(SPACE_XL)
		outer.addLayout(cols, 1)
		left = QVBoxLayout()
		left.setSpacing(SPACE_MD)
		cols.addLayout(left, 1)
		right = QVBoxLayout()
		right.setSpacing(SPACE_MD)
		cols.addLayout(right, 1)
		# buttons
		left.addWidget(self._section_label(surface, 'Buttons'))
		left.addWidget(form_row(self.dark, 'Sizes',
		                        self._btn('Mini', surface, size='mini'), self._btn('Small', surface, size='sm'),
		                        self._btn('Medium', surface, size='md'), self._btn('Large', surface, size='lg'),
		                        self._btn('Extra', surface, size='xl'), spacing=SPACE_XS + 2))
		loading = GlassPushButton('Loading', surface, glass=self.material, loading=True, size='sm')
		left.addWidget(form_row(self.dark, 'Variants',
		                        self._btn('Glass', surface, size='sm'), self._btn('Filled', surface, size='sm', variant='filled'),
		                        self._btn('Destructive', surface, size='sm', destructive=True), loading, spacing=SPACE_XS + 2))
		left.addWidget(form_row(self.dark, 'Styles',
		                        self._btn('Borderless', surface, size='sm', buttonStyle='borderless'),
		                        self._btn('Plain', surface, size='sm', buttonStyle='plain'),
		                        self._btn('Link', surface, size='sm', buttonStyle='link'),
		                        self._btn('Accessory', surface, size='sm', buttonStyle='accessoryBar'),
		                        self._btn('Toolbar', surface, size='sm', buttonStyle='toolbar'), spacing=SPACE_XS + 2))
		help_button = GlassHelpButton(surface, glass=self.material)
		disclosure = GlassDisclosureButton(surface, glass=self.material)
		disclosure.setCheckable(True)
		disclosure.setAccessibleName('Disclosure')
		disclosure.setToolTip('Disclosure')
		push_disclosure = GlassPushDisclosureButton(surface, glass=self.material)
		push_disclosure.setAccessibleName('Push disclosure')
		push_disclosure.setToolTip('Push disclosure')
		circle = GlassCircularButton('+', surface, glass=self.material)
		pair = GlassSmallSquarePair(surface, glass=self.material)
		flex = GlassFlexiblePushButton('Two-line\nlabel', surface, glass=self.material)
		for widget, name in ((help_button, 'Help'), (disclosure, 'Disclosure'), (push_disclosure, 'Push disclosure'),
		                     (circle, 'Circle'), (pair.firstButton, 'Plus'), (pair.secondButton, 'Minus'), (flex, 'Flexible')):
			widget.clicked.connect(lambda checked=False, label=name: self.notify(f'{label} pressed'))
		left.addWidget(form_row(self.dark, 'Shapes',
		                        self._btn('Rounded', surface, size='sm', shape='rounded'),
		                        self._btn('Capsule', surface, size='sm', shape='capsule'),
		                        self._btn('Auto', surface, size='lg', shape='automatic'), circle, help_button, spacing=SPACE_XS + 2))
		left.addWidget(form_row(self.dark, 'Disclosure', disclosure, push_disclosure, pair, spacing=SPACE_SM))
		tint_button = self._btn('Tinted', surface, size='sm', tint=role('orange', self.dark).name(), tintProminence='secondary')
		tint_palette = tint_button.palette()
		for part in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
			tint_palette.setColor(part, role('label', self.dark))
		tint_button.setPalette(tint_palette)
		primary_button = self._btn('Primary', surface, size='sm', tint='#0a5fc4' if self.dark else '#004f9e', tintProminence='primary')
		disabled = self._plain_btn('Disabled', surface, size='sm')
		disabled.setEnabled(False)
		left.addWidget(form_row(self.dark, 'Actions', flex, tint_button, primary_button, disabled, spacing=SPACE_XS + 2))
		cluster = GlassButtonCluster(surface, glass=self.material, radius=18)
		for text in ('Copy', 'Share', 'More'):
			button = cluster.addButton(text=text)
			button.clicked.connect(lambda checked=False, name=text: self.notify(f'{name} pressed'))
		left.addWidget(form_row(self.dark, 'Cluster', cluster))
		# fields
		left.addSpacing(SPACE_XS)
		left.addWidget(self._section_label(surface, 'Text & fields'))
		search = GlassSearchField(surface, glass=self.field, radius=RADIUS_INPUT)
		search.setPlaceholderText('Search controls')
		search.setFixedWidth(260)
		set_placeholder(search, self.dark)
		search.returnPressed.connect(lambda: self.notify(f'Search: {search.text() or "empty"}'))
		left.addWidget(form_row(self.dark, 'Search', search))
		name = GlassLineEdit(surface, glass=self.field, radius=RADIUS_INPUT)
		name.setPlaceholderText('Type a name')
		name.setFixedWidth(160)
		set_placeholder(name, self.dark)
		name.returnPressed.connect(lambda: self.notify(f'Name: {name.text() or "empty"}'))
		combo = GlassComboBox(surface, glass=self.field, radius=RADIUS_INPUT)
		combo.addItems(['Small', 'Medium', 'Large'])
		combo.setCurrentIndex(1)
		combo.setFixedWidth(120)
		combo.currentTextChanged.connect(lambda text: self.notify(f'Size: {text}'))
		left.addWidget(form_row(self.dark, 'Fields', name, combo, spacing=SPACE_SM))
		left.addSpacing(SPACE_XS)
		left.addWidget(make_label(surface, 'Radii: cards 22 · controls capsule · fields 14\nSpacing: 4 / 8 / 12 / 16 / 24 / 32', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		left.addStretch(1)
		# toggles and values
		right.addWidget(self._section_label(surface, 'Toggles & values'))
		wifi = GlassSwitch(surface, checked=True, glass=self.material)
		wifi.toggled.connect(lambda on: self.notify(f'Wi-Fi {"on" if on else "off"}'))
		bluetooth = GlassSwitch(surface, checked=False, glass=self.material)
		bluetooth.toggled.connect(lambda on: self.notify(f'Bluetooth {"on" if on else "off"}'))
		right.addWidget(form_row(self.dark, 'Switches', wifi,
		                         make_label(surface, 'Wi-Fi', 13, QFont.Weight.Medium, 'label', dark=self.dark),
		                         bluetooth, make_label(surface, 'Bluetooth', 13, QFont.Weight.Medium, 'label', dark=self.dark),
		                         spacing=SPACE_SM))
		reduce_motion = GlassCheckBox('Reduce motion', surface, glass=self.material)
		reduce_motion.setChecked(True)
		reduce_motion.toggled.connect(lambda on: self.notify(f'Reduce motion {"on" if on else "off"}'))
		show_grid = GlassCheckBox('Show grid', surface, glass=self.material)
		show_grid.toggled.connect(lambda on: self.notify(f'Show grid {"on" if on else "off"}'))
		right.addWidget(form_row(self.dark, 'Checks', reduce_motion, show_grid, spacing=SPACE_LG))
		automatic = GlassRadioButton('Automatic', surface, glass=self.material)
		automatic.setChecked(True)
		manual = GlassRadioButton('Manual', surface, glass=self.material)
		automatic.toggled.connect(lambda on: on and self.notify('Mode: Automatic'))
		manual.toggled.connect(lambda on: on and self.notify('Mode: Manual'))
		right.addWidget(form_row(self.dark, 'Radios', automatic, manual, spacing=SPACE_LG))
		volume = GlassSlider(Qt.Orientation.Horizontal, surface, glass=self.material)
		volume.setRange(0, 100)
		volume.setValue(64)
		volume.setFixedWidth(260)
		volume_value = make_label(surface, '64', 12, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.74)
		volume_value.setFixedWidth(30)
		volume.valueChanged.connect(lambda value: volume_value.setText(str(value)))
		right.addWidget(form_row(self.dark, 'Volume', volume, volume_value, spacing=SPACE_SM))
		stepper = GlassStepper(3, 0, 12, 1, surface, glass=self.material)
		stepper.setFixedSize(96, 32)
		stepper_value = make_label(surface, '3 s', 12, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.74)
		stepper.valueChanged.connect(lambda value: stepper_value.setText(f'{int(value)} s'))
		right.addWidget(form_row(self.dark, 'Stepper', stepper, stepper_value, spacing=SPACE_SM))
		segments = GlassSegmentedControl(['Day', 'Week', 'Month'], 1, surface, glass=self.material, size='sm')
		segments.setFixedSize(220, 28)
		segments.currentChanged.connect(lambda index: self.notify(f'Range: {segments.segments()[index]}'))
		right.addWidget(form_row(self.dark, 'Segments', segments))
		tabs = GlassTabBar(['Overview', 'Details', 'More'], 0, surface, glass=self.material, size='sm')
		tabs.setFixedSize(240, 28)
		tabs.currentChanged.connect(lambda index: self.notify(f'Tab: {tabs.segments()[index]}'))
		right.addWidget(form_row(self.dark, 'Tabs', tabs))
		right.addStretch(1)
		right.addWidget(make_label(surface, 'Every control is a live Qt widget: click, type, drag and tab through them.', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.85))
		return page

	# --- Containers page ------------------------------------------------------------------------------------------

	def _build_containers_page(self):
		page, surface = self._page_shell('containers')
		outer = QVBoxLayout(surface)
		outer.setContentsMargins(18, 10, 18, 10)
		outer.setSpacing(10)
		cols = QHBoxLayout()
		cols.setSpacing(20)
		outer.addLayout(cols, 1)
		left = QVBoxLayout()
		left.setSpacing(10)
		cols.addLayout(left, 1)
		right = QVBoxLayout()
		right.setSpacing(10)
		cols.addLayout(right, 1)
		# card
		card = GlassCard(surface, title='GlassCard', glass=self.material, radius=22)
		card.add(make_label(card, 'A padded glass card with a title, a body layout and add().', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		card.add(hrow(self._btn('Action', card, size='sm'), self._btn('Secondary', card, size='sm')))
		left.addWidget(card)
		# list rows
		left.addWidget(self._section_label(surface, 'List rows'))
		listing = GlassListWidget(surface, glass=self.material, radius=16)
		listing.setFixedHeight(126)
		for text in ('General', 'Appearance', 'Sound', 'Privacy'):
			listing.addItem(text)
		listing.setCurrentRow(1)
		listing.itemClicked.connect(lambda item: self.notify(f'Row: {item.text()}'))
		left.addWidget(listing)
		# toolbar
		left.addWidget(self._section_label(surface, 'Toolbar'))
		bar = GlassToolBar(surface, glass=self.material, radius=16)
		bar.setFixedHeight(48)
		bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
		bar.addTitle('Files', '3 items')
		group = bar.addButtonGroup()
		for text in ('New', 'Open', 'Save'):
			button = group.addButton(text=text)
			button.clicked.connect(lambda checked=False, name=text: self.notify(f'Toolbar: {name}'))
		bar.addSpacer()
		bar.addLabel('Ready')
		left.addWidget(bar)
		left.addStretch(1)
		# popover & menu
		pop_card = GlassCard(surface, title='Popover & menu', glass=self.material, radius=22)
		pop_button = self._plain_btn('Open popover', pop_card)
		menu_button = self._plain_btn('Open menu', pop_card)
		pop_button.clicked.connect(lambda: self._show_popover(surface, pop_button))
		menu_button.clicked.connect(lambda: self._show_menu(surface, menu_button))
		pop_card.add(hrow(pop_button, menu_button))
		right.addWidget(pop_card)
		# dialog & sheet
		dialog_card = GlassCard(surface, title='Dialog & sheet', glass=self.material, radius=22)
		dialog_button = self._plain_btn('Open dialog', dialog_card)
		sheet_button = self._plain_btn('Open sheet', dialog_card)
		dialog_button.clicked.connect(lambda: self._show_dialog(surface))
		sheet_button.clicked.connect(lambda: self._show_sheet(surface))
		dialog_card.add(hrow(dialog_button, sheet_button))
		right.addWidget(dialog_card)
		# progress & activity
		progress_card = GlassCard(surface, title='Progress & activity', glass=self.material, radius=22)
		bar1 = GlassProgressBar(progress_card, glass=self.material, radius=6)
		bar1.setRange(0, 100)
		bar1.setValue(64)
		bar1.setTextVisible(False)
		bar1.setFixedSize(190, 12)
		progress_card.add(hrow(bar1, make_label(progress_card, '64%', 12, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.68), spacing=10))
		bar2 = GlassProgressBar(progress_card, glass=self.material, radius=6)
		bar2.setRange(0, 0)
		bar2.setTextVisible(False)
		bar2.setFixedSize(150, 12)
		bar2.setIndeterminate(True)
		spinner = GlassSpinner(progress_card, size=22, glass=self.material)
		spinner.start()
		progress_card.add(hrow(bar2, spinner, make_label(progress_card, 'Syncing', 12, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.68), spacing=10))
		swatches = []
		for index, name in enumerate(('accent', 'purple', 'pink', 'orange', 'green')):
			swatch = GlassColorSwatch(role(name, self.dark), progress_card, size=22, selected=(index == 0), glass='off')
			swatch.setAccessibleName(f'{name.capitalize()} accent')
			swatch.clicked.connect(lambda checked=False, k=index: self._pick_swatch(swatches, k))
			swatches.append(swatch)
		badges = [GlassBadge('3', progress_card, glass=self.material), GlassBadge('New', progress_card, glass=self.material, tone='neutral')]
		progress_card.add(hrow(badges[0], badges[1], None, *swatches, spacing=8))
		right.addWidget(progress_card)
		# notifications
		note_card = GlassCard(surface, title='Notifications', glass=self.material, radius=22)
		note = GlassNotification('Backup complete', 'Your files are up to date.', note_card, glass='off', radius=12)
		message_palette = note.messageLabel.palette()
		message_color = role('label', self.dark)
		message_color.setAlphaF(0.66)
		for part in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
			message_palette.setColor(part, message_color)
		note.messageLabel.setPalette(message_palette)
		note_card.add(note)
		toast_button = self._plain_btn('Show toast', note_card)
		toast_button.clicked.connect(lambda: self.notify('Toast: everything is up to date'))
		restore_button = self._plain_btn('Restore note', note_card)
		restore_button.clicked.connect(lambda: note.show())
		note_card.add(hrow(toast_button, restore_button))
		right.addWidget(note_card)
		right.addStretch(1)
		return page

	def _pick_swatch(self, swatches, index):
		for i, swatch in enumerate(swatches):
			swatch.setChecked(i == index)
		self.notify(f'Swatch {index + 1} selected')

	def _show_popover(self, surface, anchor):
		self._close_popover()
		pop = GlassPopover(surface, glass=self.material, radius=18)
		pop.setFixedSize(268, 164)
		layout = QVBoxLayout(pop)
		layout.setContentsMargins(18, 16, 18, 16)
		layout.setSpacing(8)
		layout.addWidget(make_label(pop, 'Quick actions', 14, QFont.Weight.DemiBold, 'label', dark=self.dark))
		layout.addWidget(make_label(pop, 'A glass popover anchored under its button. Click outside or press Escape to close.', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		layout.addStretch(1)
		confirm = self._plain_btn('Confirm', pop, size='sm')
		dismiss = self._plain_btn('Dismiss', pop, size='sm')
		confirm.clicked.connect(lambda: (self.notify('Popover confirmed'), pop.hideAnimated()))
		dismiss.clicked.connect(pop.hideAnimated)
		layout.addWidget(hrow(confirm, dismiss))
		pos = anchor.mapTo(surface, QPoint(0, anchor.height() + 8))
		x = max(10, min(pos.x(), surface.width() - pop.width() - 10))
		y = max(10, min(pos.y(), surface.height() - pop.height() - 10))
		pop.move(x, y)
		pop.showAnimated()
		self._popover = pop

	def _close_popover(self):
		if self._popover is not None:
			try:
				self._popover.hideAnimated()
				self._popover.deleteLater()
			except RuntimeError:
				pass
			self._popover = None

	def _show_menu(self, surface, anchor):
		if self._menu is not None:
			try:
				self._menu.close()
				self._menu.deleteLater()
			except RuntimeError:
				pass
		menu = GlassMenu(surface, glass=self.material, radius=14)
		for text in ('New window', 'Duplicate', 'Rename'):
			action = menu.addAction(text)
			action.triggered.connect(lambda checked=False, name=text: self.notify(f'Menu: {name}'))
		menu.addSeparator()
		action = menu.addAction('Close')
		action.triggered.connect(lambda: self.notify('Menu: Close'))
		menu.setTrigger(anchor)
		menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height() + 6)))
		self._menu = menu

	def _show_dialog(self, surface):
		self._close_dialog()
		dialog = GlassDialog(self, title='Glass dialog', glass=self.material, radius=24)
		dialog.setFixedSize(372, 206)
		layout = QVBoxLayout(dialog)
		layout.setContentsMargins(24, 22, 24, 20)
		layout.setSpacing(10)
		layout.addWidget(make_label(dialog, 'Save changes?', 17, QFont.Weight.DemiBold, 'label', dark=self.dark))
		layout.addWidget(make_label(dialog, 'A glass dialog swells from 0.92 to 1 with a scrim behind it. Escape or a click outside dismisses it.', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		layout.addStretch(1)
		cancel = self._plain_btn('Cancel', dialog)
		save = self._plain_btn('Save', dialog, variant='filled')
		cancel.clicked.connect(dialog.reject)
		save.clicked.connect(lambda: (dialog.accept(), self.notify('Changes saved')))
		layout.addWidget(hrow(cancel, None, save))
		geo = self.frameGeometry()
		dialog.move(geo.center().x() - dialog.width() // 2, geo.center().y() - dialog.height() // 2)
		dialog.show()
		self._dialog = dialog

	def _close_dialog(self):
		if self._dialog is not None:
			try:
				self._dialog.close()
				self._dialog.deleteLater()
			except RuntimeError:
				pass
			self._dialog = None

	def _show_sheet(self, surface):
		self._close_sheet()
		sheet = GlassSheet(surface, glass=self.material, radius=28, snap_points=(0.42, 0.72), active=0.42)
		layout = QVBoxLayout(sheet)
		layout.setContentsMargins(22, 18, 22, 18)
		layout.setSpacing(10)
		layout.addWidget(make_label(sheet, 'Quick settings', 16, QFont.Weight.DemiBold, 'label', dark=self.dark))
		layout.addWidget(make_label(sheet, 'Drag the sheet down to dismiss it, or press Escape.', 12, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.74))
		sync = GlassSwitch(sheet, checked=True, glass=self.material)
		sync.toggled.connect(lambda on: self.notify(f'Sync {"on" if on else "off"}'))
		layout.addWidget(hrow(make_label(sheet, 'Sync automatically', 13, QFont.Weight.Medium, 'label', dark=self.dark), None, sync))
		volume = GlassSlider(Qt.Orientation.Horizontal, sheet, glass=self.material)
		volume.setRange(0, 100)
		volume.setValue(58)
		layout.addWidget(hrow(make_label(sheet, 'Volume', 13, QFont.Weight.Medium, 'label', dark=self.dark), volume, spacing=8))
		layout.addStretch(1)
		done = self._plain_btn('Done', sheet, variant='filled')
		done.clicked.connect(sheet.close)
		layout.addWidget(hrow(None, done))
		sheet.open()
		self._sheet = sheet

	def _close_sheet(self):
		if self._sheet is not None:
			try:
				self._sheet.close()
				self._sheet.deleteLater()
			except RuntimeError:
				pass
			self._sheet = None

	# --- Displays page --------------------------------------------------------------------------------------------

	def _build_displays_page(self):
		page, surface = self._page_shell('displays')
		outer = QVBoxLayout(surface)
		outer.setContentsMargins(18, 12, 18, 12)
		outer.setSpacing(14)
		top = QHBoxLayout()
		top.setSpacing(14)
		outer.addLayout(top)
		self._weather = GlassWeatherTile('Half Moon Bay', '18°', 'Partly cloudy', values=WEATHER_VALUES, parent=surface, glass=self.material, radius=22)
		self._wind = GlassStatTile('Wind', '12', 'km/h', 'Gusting 19', values=WIND_VALUES, parent=surface, glass=self.material, radius=22)
		self._humidity = GlassStatTile('Humidity', '64', '%', 'Comfortable', values=HUMIDITY_VALUES, parent=surface, glass=self.material, radius=22)
		for tile in (self._weather, self._wind, self._humidity):
			tile.setFixedHeight(186)
		top.addWidget(self._weather, 3)
		top.addWidget(self._wind, 2)
		top.addWidget(self._humidity, 2)
		bottom = QHBoxLayout()
		bottom.setSpacing(14)
		outer.addLayout(bottom, 1)
		chart = GlassCard(surface, title='Hourly temperature', glass=self.material, radius=22)
		shuffle = self._plain_btn('Shuffle', chart, size='sm')
		shuffle.clicked.connect(self._shuffle_data)
		chart.add(hrow(make_label(chart, 'Last 12 hours', 12, QFont.Weight.Normal, 'label', dark=self.dark, alpha=0.68), None, shuffle))
		self._sparkline = GlassSparkline(WEATHER_VALUES, chart, glass='off', radius=0)
		self._sparkline.setFixedHeight(120)
		chart.add(self._sparkline)
		bottom.addWidget(chart, 3)
		media = GlassCard(surface, title='Media', glass=self.material, radius=22)
		self._track_label = make_label(media, TRACKS[0][0], 14, QFont.Weight.DemiBold, 'label', dark=self.dark)
		self._media = GlassMediaControls(media, glass='off', radius=18)
		self._media.slider.hide()
		self._media.setFixedSize(156, 48)
		self._scrubber = GlassSlider(Qt.Orientation.Horizontal, media, glass=self.material)
		self._scrubber.setRange(0, TRACKS[0][1])
		self._scrubber.setFixedHeight(28)
		self._time_label = make_label(media, '0:00 / 3:42', 11, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.68)
		self._media.playToggled.connect(self._media_play)
		self._media.previousClicked.connect(lambda: self._media_step(-1))
		self._media.nextClicked.connect(lambda: self._media_step(1))
		self._scrubber.valueChanged.connect(self._media_position)
		media.add(self._track_label)
		media.add(hrow(None, self._media, None))
		media.add(self._scrubber)
		media.add(self._time_label)
		bottom.addWidget(media, 2)
		self._media_index = 0
		self._media_playing = False
		self._media_timer = QTimer(media)
		self._media_timer.setInterval(200)
		self._media_timer.timeout.connect(self._media_tick)
		self._shuffle_seed = 0
		self._set_media_track(0)
		outer.addStretch(1)
		return page

	def _shuffle_data(self):
		self._shuffle_seed += 1
		rnd = random.Random(4100 + self._shuffle_seed)
		temps = [round(14 + rnd.uniform(-2, 5) + 3 * math.sin(i / 2.0 + self._shuffle_seed), 1) for i in range(14)]
		winds = [round(7 + rnd.uniform(0, 5) + 2 * math.sin(i / 2.3 + self._shuffle_seed), 1) for i in range(14)]
		humidity = [round(60 + rnd.uniform(0, 10) + 4 * math.cos(i / 2.6 + self._shuffle_seed), 1) for i in range(14)]
		self._sparkline.setValues(temps)
		self._wind.setValues(winds)
		self._humidity.setValues(humidity)
		self._weather.setValues(temps)
		self._wind.setValue(str(round(8 + rnd.uniform(0, 8))))
		self._humidity.setValue(str(round(52 + rnd.uniform(0, 16))))
		self.notify('Sample data shuffled')

	def _set_media_track(self, index):
		index = index % len(TRACKS)
		self._media_index = index
		title, length = TRACKS[index]
		self._track_label.setText(title)
		slider = self._scrubber
		slider.blockSignals(True)
		slider.setRange(0, length)
		slider.setValue(0)
		slider.blockSignals(False)
		self._update_media_time()

	def _update_media_time(self):
		position = self._scrubber.value()
		total = TRACKS[self._media_index][1]
		self._time_label.setText(f'{position // 60}:{position % 60:02d} / {total // 60}:{total % 60:02d}')

	def _media_position(self, value):
		self._update_media_time()

	def _media_play(self, playing):
		self._media_playing = bool(playing)
		if playing:
			self._media_timer.start()
		else:
			self._media_timer.stop()

	def _media_tick(self):
		if not self._media_playing:
			return
		value = self._scrubber.value() + 1
		if value >= self._scrubber.maximum():
			self._media_step(1)
		else:
			self._scrubber.setValue(value)

	def _media_step(self, delta):
		self._set_media_track(self._media_index + delta)

	# --- Lab page -------------------------------------------------------------------------------------------------

	def _build_lab_page(self):
		page = LabPage(self)
		page.section_key = 'lab'
		return page

	# --- navigation, theme and status -----------------------------------------------------------------------------

	def _theme_changed(self, index):
		if self._syncing:
			return
		want = bool(index)
		if want != self.dark:
			QTimer.singleShot(0, lambda value=want: self.set_dark(value))

	def _sidebar_changed(self, index):
		if self._syncing:
			return
		key = SECTION_KEYS[index]
		if key != self.section:
			self._activate(key, from_sidebar=True)

	def _activate(self, key, from_sidebar=False):
		self.section = key
		if self._stack is not None and key in self._pages:
			self._stack.setCurrentWidget(self._pages[key])
			if not from_sidebar and self._sidebar is not None:
				self._syncing = True
				self._sidebar.setCurrentIndex(SECTION_KEYS.index(key))
				self._syncing = False
		self._style_sidebar_rows()
		self._clear_toast()
		self._update_header()
		self._update_status()
		QTimer.singleShot(0, self._sync_backdrops)

	def set_section(self, name):
		"""Open a section by name (accepts the same aliases as `--section`)."""
		self._activate(normalize_section(name))

	def set_dark(self, dark):
		"""Switch the light/dark appearance, keeping the section, style and the lab panes."""
		dark = bool(dark)
		if dark == self.dark:
			return
		self.dark = dark
		self._build()

	# --- rendering style and tune panel --------------------------------------------------------------------------

	def _style_changed(self, text):
		if self._syncing:
			return
		try:
			style = normalize_style(text)
		except ValueError:
			return
		if style != self.style:
			QTimer.singleShot(0, lambda value=style: self.set_style(value))

	def set_style(self, name):
		"""Switch the rendering style, keeping the section, appearance, renderer tier and lab panes."""
		style = normalize_style(name)
		if style == self.style:
			return
		self.style = style
		self._build()

	def _collect_glass_bindings(self):
		"""Record every glass widget and whether it follows the window's `material` or `field`."""
		self._glass_bindings = []
		if self._shell is None:
			return
		material, field = self.material, self.field
		for widget in self._shell.findChildren(QWidget):
			if not callable(getattr(widget, 'setGlass', None)):
				continue
			try:
				prop = widget.property('glass')
			except RuntimeError:
				continue
			if prop in (None, '', 'off', 'none', 'false', False):
				continue
			if isinstance(prop, dict):
				role = 'field' if prop == field and prop != material else 'material'
			elif isinstance(prop, str):
				role = 'field' if prop.casefold() == 'field' else 'material'
			else:
				continue
			self._glass_bindings.append((widget, role))

	def _bind_glass(self, widget, role):
		self._glass_bindings.append((widget, role))

	def _apply_style_specs(self):
		"""Push the active style (with tuned parameters) to every bound glass control, live."""
		material, field = self.material, self.field
		for widget, role in list(self._glass_bindings):
			try:
				spec = field if role == 'field' else material
				if widget.property('glass') != spec:
					widget.setGlass(spec)
			except RuntimeError:
				continue
		for surface in self._surfaces:
			try:
				surface.update()
			except RuntimeError:
				continue

	def set_style_param(self, key, value):
		"""Set one material parameter on the active style (clamped to its valid range); returns the clamped value."""
		if key not in STYLE_PARAM_BY_KEY:
			raise ValueError(f'unknown style parameter {key!r}; choose one of {", ".join(STYLE_PARAM_KEYS)}')
		_, _, low, high, _, _, _ = STYLE_PARAM_BY_KEY[key]
		try:
			number = float(value)
		except (TypeError, ValueError) as error:
			raise ValueError(f'style parameter {key!r} must be a number, not {value!r}') from error
		if not math.isfinite(number):
			raise ValueError(f'style parameter {key!r} must be finite, not {value!r}')
		number = max(low, min(high, number))
		preset = STYLE_PRESETS[self.style]
		base = preset['material']['dark' if self.dark else 'light']
		default = getattr(model.decode(base), STYLE_PARAM_FIELDS[key])
		overrides = self._style_params.setdefault(self.style, {})
		if abs(number - default) < 1e-9:
			overrides.pop(key, None)
		else:
			overrides[key] = round(number, 4)
		if not overrides:
			self._style_params.pop(self.style, None)
		self._apply_style_specs()
		return number

	def reset_style_params(self):
		"""Restore the active style's default material parameters; lab panes and their looks are untouched."""
		self._style_params.pop(self.style, None)
		self._apply_style_specs()
		self._sync_tune_sliders()

	def _toggle_tune_popover(self):
		pop = getattr(self, '_tune_popover', None)
		visible = False
		if pop is not None:
			try:
				visible = pop.isVisible()
			except RuntimeError:
				visible = False
			self._close_tune_popover()
		if visible:
			return
		self._show_tune_popover()

	def _show_tune_popover(self):
		page = self._stack.currentWidget() if getattr(self, '_stack', None) is not None else None
		surface = getattr(page, 'surface', None)
		if surface is None:
			return
		pop = GlassPopover(surface, glass=self.material, radius=18)
		pop.setFixedSize(320, 452)
		layout = QVBoxLayout(pop)
		layout.setContentsMargins(16, 12, 16, 12)
		layout.setSpacing(2)
		layout.addWidget(make_label(pop, f'Tune · {self.style}', 14, QFont.Weight.DemiBold, 'label', dark=self.dark))
		layout.addWidget(make_label(pop, STYLE_PRESETS[self.style]['note'], 11, QFont.Weight.Normal, 'label',
		                            dark=self.dark, wrap=True, alpha=0.72))
		layout.addSpacing(4)
		liquid = model.decode(self.material).style == 'liquid'
		self._tune_sliders = {}
		for key, title, low, high, step, fmt, liquid_only in STYLE_PARAMS:
			row = QWidget(pop)
			row_layout = QHBoxLayout(row)
			row_layout.setContentsMargins(0, 0, 0, 0)
			row_layout.setSpacing(6)
			name = make_label(row, title, 11, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.76)
			name.setFixedWidth(78)
			row_layout.addWidget(name)
			slider = GlassSlider(Qt.Orientation.Horizontal, row, glass=self.material)
			slider.setRange(0, int(round((high - low) / step)))
			slider.setFixedHeight(24)
			slider.setAccessibleName(title)
			row_layout.addWidget(slider, 1)
			value = make_label(row, '', 10, QFont.Weight.Medium, 'label', dark=self.dark, alpha=0.76)
			value.setFixedWidth(40)
			value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
			row_layout.addWidget(value)
			slider.valueChanged.connect(lambda raw, k=key: self._tune_changed(k, raw))
			if liquid_only and not liquid:
				slider.setEnabled(False)
			self._tune_sliders[key] = (slider, value, low, step, fmt)
			layout.addWidget(row)
			self._bind_glass(slider, 'material')
		if not liquid:
			layout.addWidget(make_label(pop, 'Liquid-only sliders apply when the active material is liquid.',
			                            10, QFont.Weight.Normal, 'label', dark=self.dark, wrap=True, alpha=0.66))
		layout.addSpacing(4)
		reset = GlassPushButton('Reset', pop, glass=self.material, size='sm')
		done = GlassPushButton('Done', pop, glass=self.material, size='sm')
		reset.clicked.connect(self.reset_style_params)
		done.clicked.connect(pop.hideAnimated)
		layout.addWidget(hrow(reset, None, done, spacing=6))
		for widget in (pop, reset, done):
			self._bind_glass(widget, 'material')
		self._tune_popover = pop
		self._sync_tune_sliders()
		anchor = getattr(self, '_tune_button', None)
		if anchor is not None:
			pos = surface.mapFrom(self, anchor.mapTo(self, QPoint(anchor.width() + 8, 0)))
		else:
			pos = QPoint(10, 100)
		x = max(10, min(pos.x(), surface.width() - pop.width() - 10))
		y = max(10, min(pos.y() - 24, surface.height() - pop.height() - 10))
		pop.move(x, y)
		pop.showAnimated()

	def _close_tune_popover(self):
		pop = getattr(self, '_tune_popover', None)
		self._tune_popover = None
		self._tune_sliders = {}
		if pop is not None:
			try:
				pop.hideAnimated()
				pop.deleteLater()
			except RuntimeError:
				pass

	def _sync_tune_sliders(self):
		if not getattr(self, '_tune_sliders', None):
			return
		decoded = model.decode(self.material)
		self._tuning = True
		try:
			for key, (slider, label, low, step, fmt) in self._tune_sliders.items():
				value = getattr(decoded, STYLE_PARAM_FIELDS[key])
				slider.blockSignals(True)
				slider.setValue(max(0, min(slider.maximum(), int(round((value - low) / step)))))
				slider.blockSignals(False)
				label.setText(fmt.format(value))
		finally:
			self._tuning = False

	def _tune_changed(self, key, raw):
		if self._tuning:
			return
		entry = self._tune_sliders.get(key)
		if entry is None:
			return
		_, label, low, step, fmt = entry
		value = self.set_style_param(key, low + raw * step)
		label.setText(fmt.format(value))

	def request_gpu(self, use_gpu):
		"""Ask for a renderer tier after the current signal handler returns."""
		QTimer.singleShot(0, lambda value=bool(use_gpu): self.set_gpu(value))

	def set_gpu(self, use_gpu):
		"""Switch between the GPU and CPU tiers, keeping the section and the lab panes."""
		use_gpu = bool(use_gpu)
		if use_gpu and not self._gpu_available:
			return
		if use_gpu == self.use_gpu:
			return
		self.use_gpu = use_gpu
		self._build()

	def _update_header(self):
		title, subtitle = SECTION_TITLES[self.section]
		if getattr(self, '_title_label', None) is not None:
			self._title_label.setText(title)
			self._subtitle_label.setText(subtitle)

	def _update_status(self):
		if getattr(self, '_status_label', None) is None:
			return
		page = self._stack.currentWidget() if self._stack is not None else None
		surface = getattr(page, 'surface', None)
		tier = getattr(surface, 'gpu_tier', 'cpu')
		if tier == 'rhi':
			engine = ['GPU', 'RHI']
		elif tier == 'opengl':
			engine = ['GPU', 'OpenGL']
		else:
			kernel = {'rust': 'Rust kernel', 'c': 'C kernel'}.get(model.native.backend(), 'numpy')
			engine = ['CPU', kernel]
			if self.use_gpu and self._gpu_available:
				engine[-1] += ' (GPU fallback)'
		appearance = 'Dark' if self.dark else 'Light'
		parts = ['Engine: ' + '  ·  '.join(engine), f'Appearance: {appearance}', f'Style: {self.style}', HINTS[self.section]]
		self._status_label.setText('  ·  '.join(parts))

	# --- toast and backdrops --------------------------------------------------------------------------------------

	def notify(self, text):
		"""Show a short toast on the current page."""
		page = self._stack.currentWidget() if self._stack is not None else None
		surface = getattr(page, 'surface', None) or getattr(self, '_side_surface', None)
		if surface is None:
			return
		self._clear_toast()
		toast = GlassToast(str(text), surface, duration=2200, glass=self.material, radius=16)
		toast.setFixedWidth(280)
		toast.adjustSize()
		toast.move(max(12, surface.width() - toast.width() - 16), max(12, surface.height() - toast.height() - 16))
		toast.show()
		toast.raise_()
		self._toast = toast

	def _clear_toast(self):
		if self._toast is not None:
			try:
				self._toast.hide()
				self._toast.deleteLater()
			except RuntimeError:
				pass
			self._toast = None

	def _close_overlays(self):
		timer = getattr(self, '_media_timer', None)
		if timer is not None:
			try:
				timer.stop()
			except RuntimeError:
				pass
		self._close_popover()
		self._close_tune_popover()
		self._close_dialog()
		self._close_sheet()
		if self._menu is not None:
			try:
				self._menu.close()
				self._menu.deleteLater()
			except RuntimeError:
				pass
			self._menu = None
		self._clear_toast()

	def _sync_backdrops(self):
		"""Crop the window wallpaper under each glass surface, so the surfaces show the same picture as the window."""
		if self._wallpaper is None or self._wallpaper.isNull():
			return
		scale = 2
		wall_w, wall_h = self._wallpaper.width(), self._wallpaper.height()
		for surface in list(self._surfaces):
			try:
				if surface is None or surface.width() < 2 or surface.height() < 2:
					continue
				pos = surface.mapTo(self, QPoint(0, 0))
				x = max(0, int(round(pos.x() * scale)))
				y = max(0, int(round(pos.y() * scale)))
				if x >= wall_w or y >= wall_h:
					continue
				w = max(1, min(wall_w - x, int(round(surface.width() * scale))))
				h = max(1, min(wall_h - y, int(round(surface.height() * scale))))
				crop = self._wallpaper.copy(QRect(x, y, w, h))
				if not crop.isNull():
					surface.setBackdrop(crop)
			except RuntimeError:
				continue

	# --- Qt events ------------------------------------------------------------------------------------------------

	def paintEvent(self, event):
		painter = QPainter(self)
		if self._wallpaper is not None and not self._wallpaper.isNull():
			painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
			painter.drawImage(QRectF(self.rect()), self._wallpaper)
		painter.end()

	def resizeEvent(self, event):
		super().resizeEvent(event)
		if self._shell is None:
			return
		self._wallpaper = generate_wallpaper(self.width(), self.height(), self.dark)
		QTimer.singleShot(0, self._sync_backdrops)
		self.update()

	def showEvent(self, event):
		super().showEvent(event)
		QTimer.singleShot(0, self._after_show)

	def _after_show(self):
		self._sync_backdrops()
		self._update_status()

	def grabImage(self, scale=2.0):
		"""Render the window to a QImage `scale` times its logical size (offscreen screenshots)."""
		app = QApplication.instance()
		if app is not None:
			for _ in range(6):
				app.processEvents()
		self._sync_backdrops()
		if app is not None:
			for _ in range(4):
				app.processEvents()
		image = self.grab().toImage()
		want = (round(self.width() * scale), round(self.height() * scale))
		if (image.width(), image.height()) != want:
			image = image.scaled(*want, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		image.setDevicePixelRatio(1.0)
		return image


# --- CLI ---------------------------------------------------------------------------------------------------------

def build_parser():
	parser = argparse.ArgumentParser(prog='borosilicate-demo', description='Borosilicate showcase: glass controls, containers, displays and an interactive glass lab.')
	parser.add_argument('--dark', action='store_true', help='start in the dark appearance')
	parser.add_argument('--cpu', action='store_true', help='use the CPU tier')
	parser.add_argument('--shot', metavar='PATH', help='render a 2x PNG offscreen and exit without raising a window')
	parser.add_argument('--section', metavar='NAME', type=section_arg, default='controls',
	                    help='section to open: controls, containers, displays or lab (default: controls)')
	parser.add_argument('--style', metavar='NAME', type=style_arg, default='Borosilicate',
	                    help='rendering style: ' + ', '.join(STYLE_NAMES) + ' (default: Borosilicate)')
	return parser


def main(argv=None):
	args = build_parser().parse_args(argv)
	if args.shot:
		os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
		os.environ.setdefault('QT_SCALE_FACTOR', '2')
	app = QApplication.instance() or QApplication(sys.argv[:1])
	from PySide6.QtGui import QGuiApplication
	use_gpu = (not args.cpu) and QGuiApplication.platformName() not in ('offscreen', 'minimal')
	window = DemoWindow(dark=args.dark, use_gpu=use_gpu, section=args.section, style=args.style)
	if args.shot:
		window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
		window.show()
		image = window.grabImage(2.0)
		image.save(args.shot, 'PNG')
		print('wrote', args.shot)
		window.close()
		return 0
	window.show()
	return app.exec()


if __name__ == '__main__':
	sys.exit(main())
