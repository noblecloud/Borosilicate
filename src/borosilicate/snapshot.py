"""Headless snapshot and inspect tool for Borosilicate windows.

`borosilicate-snapshot SCRIPT.py OUT.png` runs an example or app script, waits for
its windows to settle (springs and GPU faces), and saves the view at `--scale`
(default 2). `--inspect` writes a JSON file beside the PNG with every glass pane
and visible control, and `--crop NAME` writes a 4x crop around a named widget or
pane. The tier that actually drew the image and any fallback reason are printed
and recorded in the JSON.

The script runs in a child process with a small QApplication.exec hook; the
example's own `--shot` path is not required. Qt picks the platform for the host
OS; on Linux without a display it uses xvfb-run when available, otherwise the
offscreen platform (CPU tier).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

__all__ = ('main',)

_CONFIG_ENV = 'BOROSILICATE_SNAPSHOT_CONFIG'
_XVFB_ENV = 'BOROSILICATE_SNAPSHOT_XVFB'
_OFF_SPECS = (None, False, '', 'off', 'none', 'false')


def _json_safe(value):
	"""Convert Qt/floats to plain JSON values without importing Qt at module level."""
	if value is None or isinstance(value, (bool, int, str)):
		return value
	if isinstance(value, float):
		return round(value, 4)
	if isinstance(value, dict):
		return {str(k): _json_safe(v) for k, v in value.items()}
	if isinstance(value, (list, tuple)):
		return [_json_safe(v) for v in value]
	name = getattr(value, 'name', None)
	if callable(name):
		try:
			hexname = value.name(getattr(value, 'NameFormat', None)) if hasattr(value, 'NameFormat') else value.name()
			return str(hexname)
		except Exception:
			pass
	for attr in ('value', 'text'):
		member = getattr(value, attr, None)
		if callable(member):
			try:
				return _json_safe(member())
			except Exception:
				pass
	return str(value)


def _rect_dict(x: float, y: float, w: float, h: float) -> dict:
	return {'x': round(float(x), 4), 'y': round(float(y), 4),
	        'width': round(float(w), 4), 'height': round(float(h), 4)}


def _rect_value(rect, x: float | None = None, y: float | None = None, w: float | None = None, h: float | None = None) -> dict:
	if x is None:
		x = rect.x()
	if y is None:
		y = rect.y()
	if w is None:
		w = rect.width()
	if h is None:
		h = rect.height()
	return _rect_dict(x, y, w, h)


def _parse_size(text: str | None) -> tuple[int, int] | None:
	if not text:
		return None
	match = re.fullmatch(r'\s*(\d+)\s*[xX]\s*(\d+)\s*', str(text))
	if not match:
		raise ValueError(f'size must be WxH, e.g. 900x600 (got {text!r})')
	w, h = int(match.group(1)), int(match.group(2))
	if w < 1 or h < 1:
		raise ValueError(f'size must be positive (got {text!r})')
	return w, h


# --- inspection data ----------------------------------------------------------------------------------------------

def _merge_groups(panes, merge: bool, merge_distance: float, tier: str):
	"""Mirror the GPU merge grouping: consecutive, matching liquid panes within mergeDistance.

	Returns (per-pane group id or None, list of {'id', 'panes'}).
	"""
	result = [None] * len(panes)
	groups = []
	if not merge or float(merge_distance) <= 0.0 or tier == 'cpu':
		return result, groups
	try:
		from .gpu import mergeGroups
	except Exception:
		return result, groups

	visible = [(i, p) for i, p in enumerate(panes) if getattr(p, 'visible', True)]
	run = []
	run_key = None
	next_id = 0

	def key_of(pane):
		style = getattr(pane, 'style', None)
		if style is None or getattr(style, 'style', None) != 'liquid':
			return None
		try:
			return style.key()
		except Exception:
			return None

	def flush():
		nonlocal run, run_key, next_id
		if not run:
			return
		rects = []
		for _, pane in run:
			r = pane.rect
			rects.append((float(r.x()), float(r.y()), float(r.width()), float(r.height())))
		components = mergeGroups(rects, float(merge_distance)) if len(run) > 1 else [[0]]
		for comp in components:
			comp = sorted(comp)
			if len(comp) < 2:
				continue
			gid = next_id
			next_id += 1
			for j in comp:
				result[run[j][0]] = gid
			groups.append({'id': gid, 'panes': [run[j][0] for j in comp]})
		run = []
		run_key = None

	for item in visible:
		pane = item[1]
		key = key_of(pane)
		if key is not None and run and key != run_key:
			flush()
		if key is not None:
			if not run:
				run_key = key
			run.append(item)
		else:
			flush()
	flush()
	return result, groups


def _is_control(widget, view) -> bool:
	if widget is None or widget is view:
		return False
	try:
		if not widget.isVisible():
			return False
	except RuntimeError:
		return False
	cls = type(widget)
	name = cls.__name__
	module = getattr(cls, '__module__', '') or ''
	try:
		glass = widget.property('glass')
	except Exception:
		glass = None
	has_glass = glass not in _OFF_SPECS
	try:
		from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox,
		                               QComboBox, QDialogButtonBox, QGroupBox, QLineEdit, QMenu, QProgressBar,
		                               QScrollBar, QTabBar, QToolBar)
		if isinstance(widget, (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox,
		                       QDialogButtonBox, QGroupBox, QLineEdit, QMenu, QProgressBar, QScrollBar, QTabBar,
		                       QToolBar)):
			return True
	except Exception:
		pass
	if module.startswith('borosilicate.controls'):
		if not name.startswith('_') or has_glass:
			return True
	return has_glass


def _material_info(widget) -> dict:
	try:
		raw = widget.property('glass')
	except Exception:
		raw = None
	if raw in _OFF_SPECS:
		return {'material': 'off', 'style': None, 'glass': _json_safe(raw)}
	style_name = None
	try:
		from . import model
		if isinstance(raw, str):
			decoded = model.decode(raw)
			material = raw
		elif isinstance(raw, dict):
			decoded = model.decode(raw)
			material = raw.get('material') or raw.get('look') or raw.get('style') or 'custom'
		elif hasattr(raw, 'style'):
			decoded = raw
			material = getattr(raw, 'style', 'custom')
		else:
			decoded = model.decode(raw)
			material = 'custom'
		style_name = getattr(decoded, 'style', None) if decoded is not None else None
	except Exception:
		material = raw if isinstance(raw, str) else 'custom'
	return {'material': _json_safe(material), 'style': style_name, 'glass': _json_safe(raw)}


def _widget_text(widget) -> str | None:
	try:
		if hasattr(widget, 'text') and callable(widget.text):
			text = widget.text()
			if isinstance(text, str) and text:
				return text
	except Exception:
		pass
	return None


def _control_value(widget):
	try:
		from PySide6.QtWidgets import QComboBox, QLineEdit
		if isinstance(widget, QLineEdit):
			return widget.text()
		if isinstance(widget, QComboBox):
			return widget.currentText()
	except Exception:
		pass
	value = getattr(widget, 'value', None)
	if callable(value):
		try:
			return _json_safe(value())
		except Exception:
			pass
	current = getattr(widget, 'currentIndex', None)
	if callable(current):
		try:
			return int(current())
		except Exception:
			pass
	try:
		from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QProgressBar
		if isinstance(widget, (QAbstractSlider, QAbstractSpinBox, QProgressBar)):
			return widget.value()
	except Exception:
		pass
	return None


def inspect_target(target, *, requested_tier: str, scale: float, image) -> tuple[dict, list]:
	"""Build the inspect dictionary for a GlassView (or plain window) and a crop target list."""
	from PySide6.QtCore import QPoint
	from PySide6.QtWidgets import QApplication, QWidget

	is_view = hasattr(target, 'panes') and hasattr(target, 'gpu_tier')
	panes = list(target.panes) if is_view else []
	tier = target.gpu_tier if is_view else 'cpu'
	platform = QApplication.instance().platformName() if QApplication.instance() is not None else ''
	failure = getattr(target, '_gpu_failure', None) if is_view else None
	fallback_reason = None
	if is_view:
		if tier == 'cpu':
			if requested_tier in ('rhi', 'opengl'):
				fallback_reason = failure or (
					'the offscreen Qt platform has no GPU tier' if platform.lower() in ('offscreen', 'minimal')
					else f'{requested_tier} tier unavailable; fell back to cpu')
			elif requested_tier == 'auto':
				if failure:
					fallback_reason = str(failure)
				elif not getattr(target, '_use_gpu', True) or getattr(target, '_gpu_tier_request', None) == 'cpu':
					fallback_reason = 'GPU disabled by the script (use_gpu=False or gpu_tier=\'cpu\')'
				elif platform.lower() in ('offscreen', 'minimal'):
					fallback_reason = 'the offscreen Qt platform has no GPU tier'
				else:
					fallback_reason = 'no GPU tier could start'
		elif failure:
			fallback_reason = str(failure)
	else:
		if requested_tier in ('rhi', 'opengl'):
			fallback_reason = 'the script has no GlassView; captured a plain window on the CPU tier'
		elif requested_tier == 'auto' and platform.lower() in ('offscreen', 'minimal'):
			fallback_reason = 'the offscreen Qt platform has no GPU tier'

	try:
		view_origin = target.mapToGlobal(QPoint(0, 0))
	except Exception:
		view_origin = QPoint(0, 0)

	def source_rect(widget) -> dict:
		try:
			pos = widget.mapToGlobal(QPoint(0, 0)) - view_origin
		except Exception:
			pos = QPoint(0, 0)
		return _rect_dict(pos.x(), pos.y(), widget.width(), widget.height())

	# --- panes, hosted faces and merge groups ---
	pane_records = []
	pane_index = {}
	host_by_widget = {}
	if is_view:
		host_faces = getattr(target, '_hostFaces', {}) or {}
	else:
		host_faces = {}
	for key, entry in host_faces.items():
		try:
			widget = entry.get('widget')
			pane = entry.get('pane')
			if widget is None or pane is None:
				continue
			host_by_widget.setdefault(id(widget), []).append(entry)
		except Exception:
			pass
	for i, pane in enumerate(panes):
		pane_index[id(pane)] = i
		style = getattr(pane, 'style', None)
		rec = {
			'index': i,
			'name': str(getattr(pane, 'name', '') or ''),
			'rect': _rect_value(pane.rect),
			'style': getattr(style, 'style', None),
			'radius': round(float(getattr(pane, 'radius', 0.0)), 4),
			'squircle': bool(getattr(pane, 'squircle', False)),
			'visible': bool(getattr(pane, 'visible', True)),
			'hosted': False,
			'merged_group': None,
		}
		if hasattr(pane, 'style') and hasattr(pane.style, 'key') and hasattr(pane.style, 'style'):
			rec['tint_amount'] = round(float(getattr(pane.style, 'tintAmount', 0.0)), 4)
		pane_records.append(rec)
	for widget_id, entries in host_by_widget.items():
		for entry in entries:
			pane = entry.get('pane')
			idx = pane_index.get(id(pane))
			if idx is None:
				continue
			rec = pane_records[idx]
			rec['hosted'] = True
			rec['slot'] = _json_safe(entry.get('slot'))
			try:
				rec['widget'] = type(entry.get('widget')).__name__
			except Exception:
				pass
	merged_ids, merged_groups = _merge_groups(
		panes, bool(getattr(target, '_merge', False)), float(getattr(target, '_mergeDistance', 80.0)), tier)
	for i, rec in enumerate(pane_records):
		rec['merged_group'] = merged_ids[i]
	for group in merged_groups:
		rects = [pane_records[i]['rect'] for i in group['panes']]
		if rects:
			x0 = min(r['x'] for r in rects)
			y0 = min(r['y'] for r in rects)
			x1 = max(r['x'] + r['width'] for r in rects)
			y1 = max(r['y'] + r['height'] for r in rects)
			group['rect'] = _rect_dict(x0, y0, x1 - x0, y1 - y0)

	# --- visible controls (widgets) ---
	controls = []
	crop_targets = []
	if is_view:
		pane_targets = list(enumerate(panes))
		for idx, pane in pane_targets:
			name = str(getattr(pane, 'name', '') or '')
			aliases = [name] if name else []
			aliases.extend([f'pane:{idx}', f'pane{idx}'])
			info = pane_records[idx]
			crop_targets.append({'kind': 'pane', 'aliases': aliases, 'rect': pane.rect, 'data': info})
	else:
		pane_targets = []

	app = QApplication.instance()
	all_widgets = list(app.allWidgets()) if app is not None else []
	for widget in all_widgets:
		try:
			if not _is_control(widget, target):
				continue
		except RuntimeError:
			continue
		cls = type(widget)
		material = _material_info(widget)
		text = _widget_text(widget)
		entry_faces = []
		entries = host_by_widget.get(id(widget), []) if is_view else []
		pane_list = []
		for face in entries:
			pane = face.get('pane')
			idx = pane_index.get(id(pane))
			if idx is None:
				continue
			pane_rec = pane_records[idx]
			face_rec = {
				'slot': _json_safe(face.get('slot')),
				'rect': pane_rec['rect'],
				'style': pane_rec['style'],
				'radius': pane_rec['radius'],
				'material': material['material'],
				'pane': idx,
			}
			entry_faces.append(face_rec)
			pane_list.append(idx)
		checked = False
		pressed = False
		enabled = bool(widget.isEnabled())
		try:
			checked = bool(widget.isChecked())
		except Exception:
			checked = False
		try:
			pressed = bool(widget.isDown())
		except Exception:
			pressed = bool(widget.property('pressed')) if hasattr(widget, 'property') else False
		try:
			focused = bool(widget.hasFocus())
		except Exception:
			focused = False
		value = _control_value(widget)
		text_info = text
		if text_info is None:
			try:
				getter = getattr(widget, 'currentText', None)
				if callable(getter):
					text_info = str(getter())
			except Exception:
				text_info = None
		state = {
			'checked': checked,
			'pressed': pressed,
			'focused': focused,
			'value': value,
			'enabled': enabled,
		}
		try:
			state['hovered'] = bool(widget.underMouse())
		except Exception:
			state['hovered'] = False
		rec = {
			'class': cls.__name__,
			'widget': cls.__name__,
			'module': getattr(cls, '__module__', ''),
			'object_name': widget.objectName(),
			'accessible_name': widget.accessibleName() if hasattr(widget, 'accessibleName') else '',
			'text': text_info,
			'placeholder': widget.placeholderText() if hasattr(widget, 'placeholderText') else '',
			'tooltip': widget.toolTip() if hasattr(widget, 'toolTip') else '',
			'rect': source_rect(widget),
			'material': material['material'],
			'material_spec': material['glass'],
			'style': material['style'],
			'hosted': bool(entry_faces),
			'faces': entry_faces,
			'panes': pane_list,
			'state': state,
		}
		controls.append(rec)
		aliases = []
		for candidate in (rec['object_name'], rec['accessible_name'], rec['text'], rec['class']):
			if isinstance(candidate, str) and candidate.strip():
				aliases.append(candidate)
		if rec['placeholder']:
			aliases.append(rec['placeholder'])
		crop_targets.append({
			'kind': 'control',
			'aliases': aliases,
			'rect': None,
			'widget': widget,
			'data': rec,
		})

	controls.sort(key=lambda c: (c['rect']['y'], c['rect']['x'], c['class']))
	data = {
		'platform': platform,
		'tier': tier,
		'requested_tier': requested_tier,
		'fallback_reason': fallback_reason,
		'scale': scale,
		'size': {'width': round(float(target.width()), 4), 'height': round(float(target.height()), 4)},
		'image': {'width': int(image.width()), 'height': int(image.height())},
		'merge': bool(getattr(target, '_merge', False)),
		'merge_distance': round(float(getattr(target, '_mergeDistance', 0.0)), 4),
		'panes': pane_records,
		'merged_groups': merged_groups,
		'controls': controls,
	}
	if not is_view:
		data['target'] = {'class': type(target).__name__, 'object_name': target.objectName()}
	return data, crop_targets


# --- crop ----------------------------------------------------------------------------------------------------------

def _slug(name: str) -> str:
	slug = re.sub(r'[^0-9A-Za-z._-]+', '-', name.strip()).strip('-.')
	return slug or 'crop'


def _find_crop_target(name: str, targets: list):
	needle = str(name).strip()
	if not needle:
		raise ValueError('crop name is empty')
	norm = needle.casefold()
	exact = []
	for target in targets:
		for alias in target['aliases']:
			if alias and str(alias).casefold() == norm:
				exact.append(target)
				break
	if len(exact) == 1:
		return exact[0]
	if len(exact) > 1:
		# Prefer panes when a pane and a widget share a name; otherwise the first match is fine.
		panes = [t for t in exact if t['kind'] == 'pane']
		if len(panes) == 1:
			return panes[0]
		return exact[0]
	partial = []
	for target in targets:
		for alias in target['aliases']:
			if alias and norm in str(alias).casefold():
				partial.append(target)
				break
	if len(partial) == 1:
		return partial[0]
	if partial:
		choices = []
		for target in partial[:8]:
			label = target['aliases'][0] if target['aliases'] else target['kind']
			choices.append(f'{label} ({type(target.get("widget")).__name__ if target.get("widget") is not None else target["kind"]})')
		raise ValueError(f'crop name {name!r} is ambiguous: {", ".join(choices)}')
	available = []
	for target in targets:
		label = target['aliases'][0] if target['aliases'] else target['kind']
		if label:
			available.append(label)
	raise ValueError(f'no widget or pane named {name!r}; known names: ' + ', '.join(sorted(set(available))[:40]))


def _crop_rect(target, view_or_window):
	rect = target.get('rect')
	if rect is None:
		widget = target.get('widget')
		if widget is None:
			raise ValueError('crop target has no rectangle')
		from PySide6.QtCore import QPoint
		try:
			origin = view_or_window.mapToGlobal(QPoint(0, 0))
			pos = widget.mapToGlobal(QPoint(0, 0)) - origin
		except Exception:
			pos = QPoint(0, 0)
		return pos.x(), pos.y(), widget.width(), widget.height()
	# rect may be a QRectF/QRect from a pane or a JSON rect dict from a control.
	if isinstance(rect, dict):
		return rect['x'], rect['y'], rect['width'], rect['height']
	return rect.x(), rect.y(), rect.width(), rect.height()


def _write_crop(image, target, name: str, out_path: Path, scale: float, target_widget) -> Path:
	x, y, w, h = _crop_rect(target, target_widget)
	img_w, img_h = image.width(), image.height()
	x0 = max(0, int(round(float(x) * scale)))
	y0 = max(0, int(round(float(y) * scale)))
	x1 = min(img_w, int(round((float(x) + float(w)) * scale)))
	y1 = min(img_h, int(round((float(y) + float(h)) * scale)))
	if x1 <= x0 or y1 <= y0:
		raise ValueError(f'crop target {name!r} is outside the captured image')
	crop = image.copy(x0, y0, x1 - x0, y1 - y0)
	from PySide6.QtCore import Qt
	crop = crop.scaled(max(1, crop.width() * 4), max(1, crop.height() * 4),
	                   Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
	slug = _slug(name)
	path = out_path.with_name(f'{out_path.stem}-crop-{slug}.png')
	crop.save(str(path), 'PNG')
	return path


# --- child process: run the script and capture ----------------------------------------------------------------

def _pump(app, seconds: float):
	from PySide6.QtCore import QEventLoop
	from PySide6.QtTest import QTest
	end = time.monotonic() + max(0.0, seconds)
	while time.monotonic() < end:
		app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
		QTest.qWait(8)


def _active_clocks() -> int:
	"""Count control motion clocks that are still ticking (spinner/progress timers are not clocks)."""
	from PySide6.QtWidgets import QApplication, QWidget
	app = QApplication.instance()
	if app is None:
		return 0
	count = 0
	for widget in app.allWidgets():
		try:
			for attr, clock in vars(widget).items():
				if not attr.endswith('Clock') or clock is None:
					continue
				if hasattr(clock, 'isActive') and callable(clock.isActive) and clock.isActive():
					count += 1
		except Exception:
			continue
	return count


def _gpu_ready(view) -> bool:
	try:
		if view.gpu_tier == 'cpu':
			return True
		gl = getattr(view, '_gl', None)
		if gl is None:
			return not view.gpu_active
		if not getattr(gl, 'ok', True):
			return False
		frames = getattr(gl, 'frames', None)
		if frames is not None:
			try:
				if len(frames) == 0:
					return False
			except Exception:
				pass
		return True
	except RuntimeError:
		return True


def _alive(widget) -> bool:
	try:
		return widget is not None and widget.isVisible() and widget.width() > 0 and widget.height() > 0
	except RuntimeError:
		return False


def _choose_target(views):
	from PySide6.QtWidgets import QApplication, QWidget
	live_views = [v for v in views if _alive(v)]
	if live_views:
		return max(live_views, key=lambda v: v.width() * v.height())
	# Plain QWidget apps (GlassEffect, custom windows) have no GlassView.
	app = QApplication.instance()
	if app is None:
		return None
	candidates = []
	for widget in app.allWidgets():
		try:
			if widget.isWindow() and _alive(widget):
				candidates.append(widget)
		except RuntimeError:
			continue
	if candidates:
		return max(candidates, key=lambda w: w.width() * w.height())
	# A view that has not been shown yet is still better than nothing.
	for view in views:
		try:
			if view.width() > 0 and view.height() > 0:
				view.show()
				return view
		except RuntimeError:
			continue
	return None


def _grab(target, scale: float):
	from PySide6.QtCore import Qt
	if hasattr(target, 'grabImage') and callable(target.grabImage):
		return target.grabImage(scale)
	if not target.isVisible():
		target.show()
	from PySide6.QtWidgets import QApplication
	for _ in range(4):
		QApplication.processEvents()
	image = target.grab().toImage()
	want = (round(target.width() * scale), round(target.height() * scale))
	if (image.width(), image.height()) != want:
		image = image.scaled(*want, Qt.AspectRatioMode.IgnoreAspectRatio,
		                     Qt.TransformationMode.SmoothTransformation)
	image.setDevicePixelRatio(1.0)
	return image


def _run_script(cfg: dict) -> int:
	from PySide6.QtWidgets import QApplication
	import borosilicate as pyrex
	from borosilicate.widgets import GlassView

	script = Path(cfg['script'])
	out_path = Path(cfg['output'])
	scale = float(cfg.get('scale', 2.0))
	requested_tier = str(cfg.get('tier') or 'auto')
	size = cfg.get('size')
	crop_names = list(cfg.get('crop') or [])
	want_inspect = bool(cfg.get('inspect'))

	views = []
	real_init = GlassView.__init__

	def glass_view_init(self, *args, **kwargs):
		real_init(self, *args, **kwargs)
		views.append(self)

	GlassView.__init__ = glass_view_init
	captured = {'done': False}

	def capture(app):
		if captured['done']:
			return 0
		captured['done'] = True
		target = _choose_target(views)
		if target is None:
			raise RuntimeError('the script did not create a window to capture')
		# Let the window map, the GPU layer initialize and the example build its scene.
		_pump(app, 0.25)
		if size:
			w, h = int(size[0]), int(size[1])
			try:
				if hasattr(target, 'setFixedSize'):
					target.setFixedSize(w, h)
				target.resize(w, h)
			except Exception:
				pass
			_pump(app, 0.15)
		# Wait for the GPU faces to land, then for control springs to settle.
		start = time.monotonic()
		stable_since = None
		timeout = 8.0
		while time.monotonic() - start < timeout:
			app.processEvents()
			_pump(app, 0.03)
			elapsed = time.monotonic() - start
			ready = _gpu_ready(target) if hasattr(target, 'gpu_tier') else True
			active = _active_clocks() if hasattr(target, 'gpu_tier') else 0
			if ready and elapsed >= 0.35 and active == 0:
				if stable_since is None:
					stable_since = time.monotonic()
				elif time.monotonic() - stable_since >= 0.18:
					break
			else:
				stable_since = None
		# One more repaint with everything at rest before grabbing.
		_pump(app, 0.08)
		image = _grab(target, scale)
		out_path.parent.mkdir(parents=True, exist_ok=True)
		if not image.save(str(out_path), 'PNG'):
			raise RuntimeError(f'could not write PNG to {out_path}')
		print(f'wrote {out_path}')
		data, crop_targets = inspect_target(target, requested_tier=requested_tier, scale=scale, image=image)
		data['script'] = script.name
		fallback = data.get('fallback_reason')
		tier = data.get('tier', 'cpu')
		print(f"tier: {tier}" + (f' (fallback: {fallback})' if fallback else ''))
		if want_inspect:
			json_path = out_path.with_suffix('.json')
			json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
			print(f'wrote {json_path}')
		status = 0
		for crop_name in crop_names:
			try:
				crop_target = _find_crop_target(crop_name, crop_targets)
				path = _write_crop(image, crop_target, crop_name, out_path, scale, target)
				print(f'wrote {path}')
			except Exception as error:
				print(f'borosilicate-snapshot: crop {crop_name!r}: {error}', file=sys.stderr)
				status = 2
		# Never leave a real (GPU) window open after the capture.
		try:
			target.close()
		except Exception:
			pass
		try:
			app.processEvents()
		except Exception:
			pass
		return status

	real_exec = QApplication.exec

	# Windows opened by the script must not steal focus or move the cursor. They are
	# offscreen on the CPU tier; a real GPU window is shown without activating and
	# refuses focus, and is closed right after the capture.
	from PySide6.QtCore import Qt
	from PySide6.QtWidgets import QWidget
	real_show = QWidget.show

	def quiet_show(self, *args, **kwargs):
		try:
			if self.isWindow() and not self.isVisible():
				self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
				self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
		except Exception:
			pass
		return real_show(self, *args, **kwargs)

	try:
		QWidget.show = quiet_show
	except Exception:
		real_show = None

	def snapshot_exec(*args, **kwargs):
		app = QApplication.instance()
		if app is None:
			return 1
		return capture(app)

	QApplication.exec = staticmethod(snapshot_exec)
	old_argv = list(sys.argv)
	sys.argv = [str(script)] + list(cfg.get('script_args') or [])
	script_dir = str(script.resolve().parent)
	if script_dir not in sys.path:
		sys.path.insert(0, script_dir)
	code = 0
	try:
		import runpy
		runpy.run_path(str(script), run_name='__main__')
		if not captured['done']:
			app = QApplication.instance()
			if app is not None:
				code = capture(app)
	except SystemExit as exc:
		value = exc.code
		if value is None:
			code = 0
		elif isinstance(value, int):
			code = value
		else:
			print(value, file=sys.stderr)
			code = 1
	finally:
		sys.argv = old_argv
		GlassView.__init__ = real_init
		QApplication.exec = real_exec
		if real_show is not None:
			QWidget.show = real_show
	return code


# --- parent process -----------------------------------------------------------------------------------------------

def _is_child() -> bool:
	return bool(os.environ.get(_CONFIG_ENV))


def _child(argv=None) -> int:
	try:
		cfg = json.loads(os.environ[_CONFIG_ENV])
	except Exception as error:
		print(f'borosilicate-snapshot: bad child config: {error}', file=sys.stderr)
		return 2
	return _run_script(cfg)


def _make_parser():
	ap = argparse.ArgumentParser(
		prog='borosilicate-snapshot',
		description='Render a Borosilicate example or app script to a PNG, with optional inspect JSON and 4x crops.')
	ap.add_argument('script', help='Python script using a GlassView window (an example in examples/)')
	ap.add_argument('output', help='output PNG path')
	ap.add_argument('--scale', type=float, default=2.0, metavar='N',
	                help='render at N times the window size (default 2)')
	ap.add_argument('--tier', choices=('auto', 'cpu', 'opengl', 'rhi'), default='auto',
	                help='rendering tier to request: cpu, opengl or rhi (default auto, with fallback)')
	ap.add_argument('--size', metavar='WxH', help='resize the window to WxH logical pixels before the capture')
	ap.add_argument('--inspect', action='store_true', help='write JSON beside the PNG describing panes and visible controls')
	ap.add_argument('--crop', action='append', default=[], metavar='NAME',
	                help='write a 4x crop around a named widget or pane beside the PNG (repeatable)')
	return ap


def _script_args(extra: list[str]) -> list[str]:
	args = list(extra or [])
	while args and args[0] == '--':
		args.pop(0)
	return args


def _find_xvfb() -> str | None:
	return shutil.which('xvfb-run')


def main(argv=None) -> int:
	if _is_child():
		return _child()
	ap = _make_parser()
	known, extra = ap.parse_known_args(argv)
	script = Path(known.script)
	if not script.is_file():
		print(f'borosilicate-snapshot: script not found: {known.script}', file=sys.stderr)
		return 2
	if known.scale <= 0:
		print('borosilicate-snapshot: --scale must be greater than 0', file=sys.stderr)
		return 2
	try:
		size = _parse_size(known.size)
	except ValueError as error:
		print(f'borosilicate-snapshot: {error}', file=sys.stderr)
		return 2
	out_path = Path(known.output).expanduser().resolve()
	try:
		out_path.parent.mkdir(parents=True, exist_ok=True)
	except OSError as error:
		print(f'borosilicate-snapshot: cannot create output directory: {error}', file=sys.stderr)
		return 2
	cfg = {
		'script': str(script.resolve()),
		'output': str(out_path),
		'scale': float(known.scale),
		'tier': known.tier,
		'size': list(size) if size else None,
		'inspect': bool(known.inspect),
		'crop': list(known.crop),
		'script_args': _script_args(extra),
	}
	env = os.environ.copy()
	env[_CONFIG_ENV] = json.dumps(cfg)
	pkg_root = str(Path(__file__).resolve().parents[1])
	old_pythonpath = env.get('PYTHONPATH', '')
	env['PYTHONPATH'] = pkg_root + (os.pathsep + old_pythonpath if old_pythonpath else '')
	env['BOROSILICATE_GPU_TIER'] = known.tier
	env['QT_SCALE_FACTOR'] = f'{known.scale:g}'
	platform = env.get('QT_QPA_PLATFORM', '').strip()
	use_xvfb = False
	if not platform:
		if known.tier == 'cpu':
			platform = 'offscreen'
		elif sys.platform == 'darwin':
			platform = 'cocoa'
		elif sys.platform.startswith('linux'):
			if env.get('DISPLAY') or env.get('WAYLAND_DISPLAY'):
				platform = ''
			else:
				xvfb = _find_xvfb()
				if xvfb and not env.get(_XVFB_ENV):
					use_xvfb = True
					xvfb_path = xvfb
				else:
					platform = 'offscreen'
		else:
			platform = ''
	if platform:
		env['QT_QPA_PLATFORM'] = platform
	else:
		env.pop('QT_QPA_PLATFORM', None)
	cmd = [sys.executable, '-m', 'borosilicate.snapshot']
	if use_xvfb:
		env[_XVFB_ENV] = '1'
		cmd = [xvfb_path, '-a', '-s', '-screen 0 1920x1080x24', *cmd]
	try:
		result = subprocess.run(cmd, env=env)
	except KeyboardInterrupt:
		return 130
	return int(result.returncode)


if __name__ == '__main__':
	raise SystemExit(main())
