"""Semantic colours for the glass controls: label levels, separators, fills, accent and status colours, light and dark.

Controls paint with roles, never raw hex values, so the kit reads as one system and follows the appearance. Every
role has a light and a dark value; `isDark(widget)` decides which applies (a `dark` material, or a dark window
palette). The accent comes from the palette's `Highlight` role when the application has set one, else `accent`.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

__all__ = ('ROLES', 'role', 'accent', 'isDark', 'withAlpha')

#: role -> (light, dark) as `#rrggbbaa` (alpha last).
ROLES = {
	# text
	'label': ('#000000d9', '#ffffffd9'),
	'secondaryLabel': ('#00000080', '#ffffff8c'),
	'tertiaryLabel': ('#00000040', '#ffffff40'),
	'quaternaryLabel': ('#0000001a', '#ffffff1a'),
	# lines and fills
	'separator': ('#0000001a', '#ffffff1a'),
	'controlFill': ('#0000000d', '#ffffff14'),
	'controlFillStrong': ('#0000002b', '#ffffff29'),
	'track': ('#00000014', '#ffffff1f'),
	'selection': ('#0000000f', '#ffffff1a'),
	'knob': ('#ffffffff', '#f2f2f7ff'),
	'shadow': ('#00000024', '#00000066'),
	# accent and status
	'accent': ('#0088ffff', '#0091ffff'),
	'green': ('#34c759ff', '#30d158ff'),
	'red': ('#ff383cff', '#ff4245ff'),
	'orange': ('#ff8d28ff', '#ff9230ff'),
	'yellow': ('#ffcc00ff', '#ffd600ff'),
	'purple': ('#cb30e0ff', '#db34f2ff'),
	'pink': ('#ff2d55ff', '#ff375fff'),
	'teal': ('#00c3d0ff', '#00d2e0ff'),
}


def _parse(text: str) -> QColor:
	text = text.lstrip('#')
	return QColor(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), int(text[6:8], 16))


def isDark(widget=None, glass=None, *, adaptive: bool = True) -> bool:
	"""True for a `dark` material, or for a widget whose window colour is dark.

	When `adaptive` is on and the widget has a resolved adaptive tone (`GlassStyle` sets `_adaptiveActive` and
	`_adaptiveTone`), that tone decides instead of the window palette; an explicit `dark` material still wins.
	"""
	name = glass if isinstance(glass, str) else getattr(widget, 'glass', None) if widget is not None else None
	if isinstance(name, str) and name.casefold() == 'dark':
		return True
	if adaptive and widget is not None and getattr(widget, '_adaptiveActive', False):
		tone = getattr(widget, '_adaptiveTone', None)
		if tone in ('light', 'dark'):
			return tone == 'dark'
	if widget is not None:
		try:
			palette = widget.palette()
			# the text colour decides: an application that sets dark text on a system dark window wants the light
			# appearance (inherited palette colours do not count as set on a child, so the text is read directly)
			text = palette.color(QPalette.ColorRole.WindowText).lightness()
			window = palette.color(QPalette.ColorRole.Window).lightness()
			if text < 100:
				return False
			if text > 170:
				return True
			return window < 110
		except Exception:  # noqa: BLE001 - not a widget: light
			return False
	return False


def role(name: str, dark: bool = False) -> QColor:
	"""A fresh `QColor` for a role; `dark` picks the dark value."""
	light_value, dark_value = ROLES[name]
	return _parse(dark_value if dark else light_value)


def accent(widget=None, dark: bool | None = None) -> QColor:
	"""The accent colour: the palette's `Highlight` when the application set one, else the `accent` role."""
	if dark is None:
		dark = isDark(widget)
	if widget is not None:
		try:
			palette = widget.palette()
			if palette.isBrushSet(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight):
				color = palette.color(QPalette.ColorRole.Highlight)
				if color.isValid():
					return QColor(color)
		except Exception:  # noqa: BLE001
			pass
	return role('accent', dark)


def withAlpha(color: QColor, alpha: float) -> QColor:
	"""A copy of `color` with its alpha multiplied by `alpha` (0..1)."""
	out = QColor(color)
	out.setAlphaF(max(0.0, min(1.0, color.alphaF() * float(alpha))))
	return out
