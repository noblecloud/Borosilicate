"""Export a website picture with its key rim light removed, plus the rim's normal map for live relighting.

    python tools/export_lightmap.py SCRIPT.py OUT_DIR [--scale 2] [--name NAME] [--mask] [--backdrop]

The script is run in-process through `examples/_common.py`'s `run(view, ...)` hook, so the picture and the normal map
come from the same scene. `NAME.png` is the picture with the moving key rim off (tint, bend, dispersion, hairline and
the GPU fill rim are kept). `NAME-light.png` is RGBA: RG is the screen-space unit normal of the rim bevel (y down), B
is the rim strength at full facing, A is the rim mask. `--name` defaults to the script stem.

`--mask` also writes `NAME-mask.png`, an 8-bit coverage mask of every pane (including merged bridges and frost panes)
for compositing a glass layer over a separate backdrop. `--backdrop` writes `NAME-backdrop.webp` (quality 90; PNG if
WebP is unavailable) from the view's `exportBackdrop` callable (or its backdrop image when it has none), for a
backdrop layer with parallax margins.

The normal map uses `borosilicate.model.rimNormalMap` (the same geometry `model._geometry` builds) for lone panes, and
the merged group field's own normal (the one `group.frag` uses) when a GPU tier is active with merging. Set
`QT_QPA_PLATFORM=cocoa` on macOS (or another window platform) to render merged GPU groups; with no GPU tier the CPU
panes are used. The tool never raises the window to the front.
"""
from __future__ import annotations

import argparse
import os
import runpy
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'src'
EXAMPLES = ROOT / 'examples'
if str(SRC) not in sys.path:
	sys.path.insert(0, str(SRC))
if str(EXAMPLES) not in sys.path:
	sys.path.insert(0, str(EXAMPLES))


def _parse():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument('script', type=Path)
	ap.add_argument('out_dir', type=Path)
	ap.add_argument('--scale', type=float, default=2.0)
	ap.add_argument('--name', default=None)
	ap.add_argument('--mask', action='store_true', help='also write NAME-mask.png (pane coverage mask)')
	ap.add_argument('--backdrop', action='store_true', help='also write NAME-backdrop.webp (backdrop layer)')
	return ap.parse_args()


def _box_distance(fx, fy, half_w, half_h, radius, squircle):
	qx = np.abs(fx) - half_w + radius
	qy = np.abs(fy) - half_h + radius
	mx = np.maximum(qx, 0.0)
	my = np.maximum(qy, 0.0)
	sq = bool(squircle) and radius < min(half_w, half_h)
	outer = np.power(mx ** 4 + my ** 4, 0.25) if sq else np.hypot(mx, my)
	return outer + np.minimum(np.maximum(qx, qy), 0.0) - radius


def _smin(a, b, k):
	if k <= 0:
		return np.minimum(a, b)
	h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
	return b * (1 - h) + a * h - k * h * (1 - h)


def _member_field(px, py, member, bevel):
	x, y, w, h = member['rect']
	half_w, half_h = w * 0.5, h * 0.5
	radius = member['turn'] if bevel else member['sharp']
	return _box_distance(px - x - half_w, py - y - half_h, half_w, half_h, radius, member['squircle'])


def _group_field(px, py, members, pairs, bevel):
	fields = [_member_field(px, py, m, bevel) for m in members]
	v = fields[0]
	for i in range(len(fields)):
		for j in range(i + 1, len(fields)):
			v = np.minimum(v, _smin(fields[i], fields[j], pairs.get((i, j), 0.0)))
	return v


def _group_map(members, style, pairs, image_w, image_h):
	x0 = min(m['rect'][0] for m in members)
	y0 = min(m['rect'][1] for m in members)
	x1 = max(m['rect'][0] + m['rect'][2] for m in members)
	y1 = max(m['rect'][1] + m['rect'][3] for m in members)
	k = max(pairs.values(), default=0.0)
	margin = int(np.ceil(k * 0.25)) + 4
	ix0, iy0 = max(0, int(np.floor(x0)) - margin), max(0, int(np.floor(y0)) - margin)
	ix1, iy1 = min(image_w, int(np.ceil(x1)) + margin), min(image_h, int(np.ceil(y1)) + margin)
	if ix1 <= ix0 or iy1 <= iy0:
		return None
	xs = np.arange(ix0, ix1, dtype=np.float32)
	ys = np.arange(iy0, iy1, dtype=np.float32)
	px, py = np.meshgrid(xs + 0.5, ys + 0.5)
	short = float(min(min(m['rect'][2], m['rect'][3]) for m in members))
	sdf = _group_field(px, py, members, pairs, 0)
	cover = np.clip(0.5 - sdf, 0.0, 1.0)
	any_sq = any(m['squircle'] for m in members)
	sdf_n = sdf
	if any_sq:
		gsx = _group_field(px + 1.0, py, members, pairs, 0) - _group_field(px - 1.0, py, members, pairs, 0)
		gsy = _group_field(px, py + 1.0, members, pairs, 0) - _group_field(px, py - 1.0, members, pairs, 0)
		sdf_n = sdf / np.maximum(0.5 * np.hypot(gsx, gsy), 0.5)
	gx = _group_field(px + 1.0, py, members, pairs, 1) - _group_field(px - 1.0, py, members, pairs, 1)
	gy = _group_field(px, py + 1.0, members, pairs, 1) - _group_field(px, py - 1.0, members, pairs, 1)
	length = np.maximum(np.hypot(gx, gy), 1e-6)
	nx, ny = gx / length, gy / length
	band = np.exp(np.minimum(sdf_n, 0.0) / max(1.5, 0.014 * short))
	strength = np.clip(band * cover * float(style.shine), 0.0, 1.0)
	mask = np.clip(band * cover, 0.0, 1.0)
	local = np.zeros((iy1 - iy0, ix1 - ix0, 4), np.float32)
	local[..., 0] = nx * 0.5 + 0.5
	local[..., 1] = ny * 0.5 + 0.5
	local[..., 2] = strength
	local[..., 3] = mask
	return local, ix0, iy0


def _pane_map(pane, dpr, image_w, image_h):
	style = pane['style']
	if style.style != 'liquid':
		return None
	r = pane['rect']
	x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
	iw, ih = max(1, int(round(w))), max(1, int(round(h)))
	ix, iy = int(round(x)), int(round(y))
	radius = pane['radius'] * dpr
	nx, ny, band = model.rimNormalMap(iw, ih, radius, pane['squircle'], style)
	sdf = model.roundedRectDistance(iw, ih, min(radius, min(iw, ih) / 2), pane['squircle'])
	cover = np.clip(0.5 - sdf, 0.0, 1.0).astype(np.float32)
	strength = np.clip(band * cover * float(style.shine), 0.0, 1.0)
	mask = np.clip(band * cover, 0.0, 1.0)
	local = np.zeros((ih, iw, 4), np.float32)
	local[..., 0] = nx * 0.5 + 0.5
	local[..., 1] = ny * 0.5 + 0.5
	local[..., 2] = strength
	local[..., 3] = mask
	return local, ix, iy


def _blit(dst, local, ix, iy):
	if local is None:
		return
	h, w = local.shape[:2]
	x0, y0 = max(0, ix), max(0, iy)
	x1, y1 = min(dst.shape[1], ix + w), min(dst.shape[0], iy + h)
	if x1 <= x0 or y1 <= y0:
		return
	part = local[y0 - iy:y1 - iy, x0 - ix:x1 - ix]
	region = dst[y0:y1, x0:x1]
	use = part[..., 3] > 0.002
	region[use] = part[use]


def _units(info, dpr):
	panes = info['panes']
	merge = info['tier'] in ('rhi', 'opengl') and info['merge']
	units = []
	if not merge:
		return [('pane', p) for p in panes if p['style'].style == 'liquid']
	run = []
	run_key = None

	def flush():
		nonlocal run, run_key
		if not run:
			return
		rects = [(p['rect'].x() * dpr, p['rect'].y() * dpr, p['rect'].width() * dpr, p['rect'].height() * dpr) for p in run]
		groups = gpu.mergeGroups(rects, info['merge_distance'] * dpr) if len(run) > 1 else [[0]]
		for g in groups:
			g = sorted(g)
			for start in range(0, len(g), 8):
				chunk = g[start:start + 8]
				if len(chunk) == 1:
					units.append(('pane', run[chunk[0]]))
				else:
					pairs = gpu.mergePairs(rects, chunk, info['merge_distance'] * dpr)
					units.append(('group', [run[i] for i in chunk], pairs))
		run = []
		run_key = None

	for p in panes:
		if p['style'].style == 'liquid':
			key = p['style'].key()
			if run and key != run_key:
				flush()
			if not run:
				run_key = key
			run.append(p)
		else:
			flush()
	flush()
	return units


def _lightmap(info, image_w, image_h):
	out = np.zeros((image_h, image_w, 4), np.float32)
	dpr = info['dpr']
	for unit in _units(info, dpr):
		if unit[0] == 'pane':
			local = _pane_map(unit[1], dpr, image_w, image_h)
			if local is not None:
				_blit(out, *local)
		else:
			_, members, pairs = unit
			style = members[0]['style']
			short = min(min(m['rect'].width() * dpr, m['rect'].height() * dpr) for m in members)
			depth = max(2.0, float(style.depth) * short)
			dev = []
			for m in members:
				x, y, w, h = m['rect'].x() * dpr, m['rect'].y() * dpr, m['rect'].width() * dpr, m['rect'].height() * dpr
				side = min(w, h)
				rad = min(m['radius'] * dpr, side * 0.5)
				sq = bool(m['squircle'])
				sharp = min(rad * 1.25, side * 0.5) if sq else rad
				turn = min(max(rad, depth), side * 0.5)
				dev.append({'rect': (x, y, w, h), 'sharp': sharp, 'turn': turn, 'squircle': sq})
			local = _group_map(dev, style, pairs, image_w, image_h)
			if local is not None:
				_blit(out, *local)
	return out


def _pane_cover(pane, dpr):
	r = pane['rect']
	x, y, w, h = r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr
	iw, ih = max(1, int(round(w))), max(1, int(round(h)))
	ix, iy = int(round(x)), int(round(y))
	sdf = model.roundedRectDistance(iw, ih, pane['radius'] * dpr, pane['squircle'])
	cover = np.clip(0.5 - sdf, 0.0, 1.0).astype(np.float32)
	return cover, ix, iy


def _group_cover(members, pairs, image_w, image_h):
	if not members:
		return None
	x0 = min(m['rect'][0] for m in members)
	y0 = min(m['rect'][1] for m in members)
	x1 = max(m['rect'][0] + m['rect'][2] for m in members)
	y1 = max(m['rect'][1] + m['rect'][3] for m in members)
	k = max(pairs.values(), default=0.0)
	margin = int(np.ceil(k * 0.25)) + 4
	ix0, iy0 = max(0, int(np.floor(x0)) - margin), max(0, int(np.floor(y0)) - margin)
	ix1, iy1 = min(image_w, int(np.ceil(x1)) + margin), min(image_h, int(np.ceil(y1)) + margin)
	if ix1 <= ix0 or iy1 <= iy0:
		return None
	xs = np.arange(ix0, ix1, dtype=np.float32)
	ys = np.arange(iy0, iy1, dtype=np.float32)
	px, py = np.meshgrid(xs + 0.5, ys + 0.5)
	sdf = _group_field(px, py, members, pairs, 0)
	cover = np.clip(0.5 - sdf, 0.0, 1.0).astype(np.float32)
	return cover, ix0, iy0


def _blit_max(dst, local, ix, iy):
	if local is None:
		return
	h, w = local.shape[:2]
	x0, y0 = max(0, ix), max(0, iy)
	x1, y1 = min(dst.shape[1], ix + w), min(dst.shape[0], iy + h)
	if x1 <= x0 or y1 <= y0:
		return
	region = dst[y0:y1, x0:x1]
	np.maximum(region, local[y0 - iy:y1 - iy, x0 - ix:x1 - ix], out=region)


def _coverage(info, image_w, image_h):
	out = np.zeros((image_h, image_w), np.float32)
	dpr = info['dpr']
	seen = set()
	for unit in _units(info, dpr):
		if unit[0] == 'pane':
			pane = unit[1]
			_blit_max(out, *_pane_cover(pane, dpr))
			seen.add(id(pane))
		else:
			_, members, pairs = unit
			style = members[0]['style']
			dev = []
			for m in members:
				x, y, w, h = m['rect'].x() * dpr, m['rect'].y() * dpr, m['rect'].width() * dpr, m['rect'].height() * dpr
				side = min(w, h)
				rad = min(m['radius'] * dpr, side * 0.5)
				sq = bool(m['squircle'])
				sharp = min(rad * 1.25, side * 0.5) if sq else rad
				depth = max(2.0, float(style.depth) * side)
				turn = min(max(rad, depth), side * 0.5)
				dev.append({'rect': (x, y, w, h), 'sharp': sharp, 'turn': turn, 'squircle': sq})
				seen.add(id(m))
			_blit_max(out, *_group_cover(dev, pairs, image_w, image_h))
	# Frost (and any other non-liquid) panes are not part of the light-map units.
	for pane in info['panes']:
		if id(pane) in seen:
			continue
		_blit_max(out, *_pane_cover(pane, dpr))
	return out


def _save_gray(path, arr):
	gray = np.clip(arr * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
	h, w = gray.shape
	image = QImage(gray.tobytes(), w, h, w, QImage.Format.Format_Grayscale8).copy()
	if not image.save(str(path), 'PNG'):
		raise RuntimeError(f'could not write {path}')


def _crop_if_needed(out, light_path):
	alpha = out[..., 3] > 0.0
	if not alpha.any():
		return None
	ys, xs = np.where(alpha)
	x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
	full = out.shape[0] * out.shape[1]
	cropped = (x1 - x0) * (y1 - y0)
	if cropped >= full * 0.92:
		return None
	crop = out[y0:y1, x0:x1]
	return crop, (x0, y0, x1 - x0, y1 - y0)


def _save_rgba(path, arr):
	rgba = np.clip(arr * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
	image = QImage(rgba.tobytes(), arr.shape[1], arr.shape[0], QImage.Format.Format_RGBA8888).copy()
	if not image.save(str(path), 'PNG'):
		raise RuntimeError(f'could not write {path}')


def _capture_run(state):
	def run(view, title, argv=None):
		view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
		view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
		model.RIM_GAIN = 0.0
		try:
			image = view.grabImage(state['scale'])
		finally:
			model.RIM_GAIN = 1.0
		base_path = state['out_dir'] / f"{state['name']}.png"
		if not image.save(str(base_path), 'PNG'):
			raise RuntimeError(f'could not write {base_path}')
		panes = []
		for pane in view.panes:
			if not getattr(pane, 'visible', True):
				continue
			panes.append({'rect': QRectF(pane.rect), 'style': pane.style, 'radius': float(pane.radius),
						  'squircle': bool(pane.squircle), 'name': str(getattr(pane, 'name', ''))})
		dpr = image.width() / max(1, view.width())
		gl = getattr(view, '_gl', None)
		info = {'tier': view.gpu_tier, 'failure': getattr(view, '_gpu_failure', None), 'width': view.width(),
				'height': view.height(), 'dpr': dpr, 'merge': bool(getattr(view, '_merge', False)),
				'merge_distance': float(getattr(view, '_mergeDistance', 80.0)), 'panes': panes,
				'gl_merge': getattr(gl, 'merge', None), 'gl_merge_distance': getattr(gl, 'mergeDistance', None)}
		light = _lightmap(info, image.width(), image.height())
		crop = _crop_if_needed(light, None)
		meta = None
		if crop is not None:
			light, (ox, oy, cw, ch) = crop
			meta = {'offset': [ox, oy], 'width': cw, 'height': ch, 'full_width': image.width(), 'full_height': image.height()}
		light_path = state['out_dir'] / f"{state['name']}-light.png"
		_save_rgba(light_path, light)
		if meta is not None:
			import json
			(state['out_dir'] / f"{state['name']}-light.json").write_text(json.dumps(meta) + '\n', encoding='utf-8')
		extra = {}
		if state.get('mask'):
			mask_path = state['out_dir'] / f"{state['name']}-mask.png"
			_save_gray(mask_path, _coverage(info, image.width(), image.height()))
			extra['mask'] = mask_path
		if state.get('backdrop'):
			make_backdrop = getattr(view, 'exportBackdrop', None)
			backdrop = make_backdrop() if callable(make_backdrop) else getattr(view, '_source', None)
			if backdrop is not None:
				backdrop_path = state['out_dir'] / f"{state['name']}-backdrop.webp"
				if not backdrop.save(str(backdrop_path), 'WEBP', 90):
					backdrop_path = state['out_dir'] / f"{state['name']}-backdrop.png"
					if not backdrop.save(str(backdrop_path), 'PNG'):
						raise RuntimeError(f'could not write {backdrop_path}')
				extra['backdrop'] = backdrop_path
		units = _units(info, dpr)
		state['result'] = {'base': base_path, 'light': light_path, 'meta': meta, 'tier': info['tier'],
						   'failure': info['failure'], 'image_size': (image.width(), image.height()),
						   'alpha_pixels': int((light[..., 3] > 0).sum()), 'gl_merge': info['gl_merge'],
						   'units': [(u[0], len(u[1]) if u[0] == 'group' else 1) for u in units], 'extra': extra}
		try:
			view.close()
		except Exception:
			pass
		return 0
	return run


def main(argv=None):
	args = _parse()
	script = args.script.resolve()
	if not script.exists():
		raise SystemExit(f'no such script: {script}')
	out_dir = args.out_dir.resolve()
	out_dir.mkdir(parents=True, exist_ok=True)
	name = args.name or script.stem
	os.environ['QT_SCALE_FACTOR'] = str(args.scale)
	# Keep the scene scripts' `--shot` branch so they set up a QApplication in shot mode; our run hook renders.
	sys.argv = [str(script), '--shot', str(out_dir / f'.{name}-shot.png')]
	import _common
	global QImage, QRectF, Qt, model, gpu
	from PySide6.QtCore import QRectF, Qt
	from PySide6.QtGui import QFont, QFontDatabase, QImage
	from PySide6.QtWidgets import QApplication
	from borosilicate import gpu, model
	if 'QT_QPA_PLATFORM' not in os.environ:
		os.environ['QT_QPA_PLATFORM'] = 'offscreen'
	QApplication.instance() or QApplication(sys.argv[:1])
	font_paths = [p for p in os.environ.get('BOROSILICATE_FONT', '').split(os.pathsep) if p]
	if font_paths:
		for font_path in font_paths:
			ids = QFontDatabase.addApplicationFont(font_path)
			if ids != -1 and 'Inter' not in QFontDatabase.families():
				families = QFontDatabase.applicationFontFamilies(ids)
				if families:
					QFont.insertSubstitution('Inter', families[0])
	state = {'scale': float(args.scale), 'out_dir': out_dir, 'name': name, 'result': None,
			 'mask': bool(args.mask), 'backdrop': bool(args.backdrop)}
	_common.run = _capture_run(state)
	code = 0
	try:
		runpy.run_path(str(script), run_name='__main__')
	except SystemExit as exc:
		code = exc.code if isinstance(exc.code, int) else 1
	if code not in (0, None):
		raise SystemExit(code)
	result = state['result']
	if result is None:
		raise SystemExit('the scene script did not call _common.run(view, ...)')
	base, light = result['base'], result['light']
	print(f"tier: {result['tier']}" + (f" (fallback: {result['failure']})" if result['failure'] else '') + f" gl_merge={result['gl_merge']} units={result['units']}")
	print(f"wrote {base} ({base.stat().st_size} bytes)")
	print(f"wrote {light} ({light.stat().st_size} bytes)")
	for label, path in (result.get('extra') or {}).items():
		print(f"wrote {path} ({path.stat().st_size} bytes)")
	if result['meta']:
		print(f"cropped light map: {result['meta']}")
	print(f"image {result['image_size'][0]} x {result['image_size'][1]}, rim pixels {result['alpha_pixels']}")
	return 0


if __name__ == '__main__':
	raise SystemExit(main())
