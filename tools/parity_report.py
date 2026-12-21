#!/usr/bin/env python3
"""Score every rendering tier against the numpy CPU face on a fixed set of scenes.

    python tools/parity_report.py out/
    python tools/parity_report.py out/ --check tests/parity_scores.json
    python tools/parity_report.py out/ --update-scores tests/parity_scores.json

Each tier renders the same fixed scenes in its own child process, because the CPU kernel is chosen when
`borosilicate` is first imported and the GPU tiers need a real Qt window on macOS (`QT_QPA_PLATFORM=cocoa`).
The numpy CPU face is the reference. For every scene and tier the report gives the mean absolute channel
difference out of 255, the p99 per-pixel difference (max over R, G, B), the share of pixels whose max channel
difference is over 16/255, and a 4x difference heatmap PNG under `out/heatmaps/`.

Tiers that cannot start are listed with the reason instead of a score. `--check` fails only when a score for
the current platform regresses past the stored score plus the tolerance in the scores file; without a stored
platform baseline it reports and passes (no absolute threshold).

Only public Borosilicate and Qt APIs are used.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import time
import warnings
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
	sys.path.insert(0, str(ROOT / 'src'))

import numpy as np  # noqa: E402

W, H = 480, 360
TIERS = ('numpy', 'c', 'rust', 'opengl', 'rhi')
CPU_TIERS = ('numpy', 'c', 'rust')
GPU_TIERS = ('opengl', 'rhi')
DEFAULT_TOLERANCE = {'mean': 0.5, 'p99': 2.0, 'over16': 0.005}
METRICS = ('mean', 'p99', 'over16')

THIN = {'style': 'liquid', 'look': 'thin'}
TINTED = {'style': 'liquid', 'look': 'thin', 'tint': '#2a8cb0', 'tint-amount': 0.32, 'depth': 0.24,
          'bend': 0.85, 'dispersion': 0.8}
FROST = {'style': 'frost', 'tint': '#101840', 'tint-amount': 0.32, 'blur': 0.06}


def build_scenes() -> list[dict]:
	"""The fixed scene list. A pane is (x, y, w, h, radius, style, squircle)."""
	from borosilicate import materials
	scene_list = [
		{'name': 'checker', 'backdrop': 'checker',
		 'panes': [(40, 40, 240, 180, 40, THIN, True),
		           (270, 170, 170, 140, 70, TINTED, True)]},
		{'name': 'photo', 'backdrop': 'photo',
		 'panes': [(60, 50, 220, 180, 44, THIN, True),
		           (285, 140, 150, 150, 75, {'style': 'liquid', 'look': 'thin', 'edge': 'circle'}, False)]},
		{'name': 'hero', 'backdrop': 'hero',
		 'panes': [(110, 95, 250, 190, 50, THIN, True),
		           (340, 210, 110, 110, 55, TINTED, True)]},
		{'name': 'frost', 'backdrop': 'photo',
		 'panes': [(70, 60, 300, 220, 48, FROST, True)]},
		{'name': 'tinted', 'backdrop': 'checker',
		 'panes': [(70, 55, 300, 220, 48, TINTED, True)]},
		{'name': 'merged', 'backdrop': 'photo', 'merge': True, 'gpu_only': True,
		 'panes': [(60, 80, 130, 110, 45, THIN, True),
		           (200, 100, 120, 100, 40, THIN, True),
		           (125, 200, 120, 100, 40, THIN, True),
		           (330, 180, 90, 90, 35, THIN, True)]},
		{'name': 'edge_squircle', 'backdrop': 'checker',
		 'panes': [(80, 55, 300, 230, 52, {**THIN, 'edge': 'squircle'}, True)]},
		{'name': 'edge_chamfer', 'backdrop': 'checker',
		 'panes': [(80, 55, 300, 230, 52, {**THIN, 'edge': {'shape': 'chamfer', 'width': 0.5, 'angle': 30}}, True)]},
		{'name': 'edge_circle', 'backdrop': 'checker',
		 'panes': [(80, 55, 300, 230, 52, {**THIN, 'edge': 'circle'}, True)]},
		{'name': 'size_small', 'backdrop': 'checker',
		 'panes': [(180, 135, 120, 90, 20, THIN, True)]},
		{'name': 'size_medium', 'backdrop': 'checker',
		 'panes': [(120, 90, 240, 180, 40, THIN, True)]},
		{'name': 'size_large', 'backdrop': 'checker',
		 'panes': [(60, 45, 360, 270, 60, THIN, True)]},
	]
	for name in ('regular', 'clear', 'field', 'dark'):
		scene_list.append({
			'name': f'material_{name}', 'backdrop': 'photo',
			'panes': [(70, 55, 320, 230, 52, materials.spec(name), True)],
		})
	return scene_list


def _backdrop_image(kind: str):
	"""Build a fixed, procedural QImage backdrop. No image assets are needed."""
	from PySide6.QtCore import QPointF, QRectF, Qt
	from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
	                           QRadialGradient)

	img = QImage(W, H, QImage.Format.Format_RGB32)
	img.fill(Qt.GlobalColor.black)
	p = QPainter(img)
	p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
	                 | QPainter.RenderHint.SmoothPixmapTransform)
	if kind == 'checker':
		# The built-in GlassView grid is used directly when backdrop is None; this is only a fallback.
		for y in range(0, H, 20):
			for x in range(0, W, 20):
				if ((x // 20) + (y // 20)) % 2 == 0:
					p.fillRect(x, y, 20, 20, QColor(235, 235, 235))
				else:
					p.fillRect(x, y, 20, 20, QColor(24, 28, 38))
	elif kind == 'hero':
		g = QLinearGradient(0, 0, 0, H)
		g.setColorAt(0.0, QColor('#0b1030'))
		g.setColorAt(0.55, QColor('#33206b'))
		g.setColorAt(1.0, QColor('#0f3b5c'))
		p.fillRect(QRectF(0, 0, W, H), g)
		for cx, cy, r, col, alpha in ((70, 45, 170, '#ff4fa0', 0.7), (420, 35, 150, '#3fb5ff', 0.7),
		                              (250, 330, 200, '#7a4dff', 0.75), (440, 300, 130, '#26e0b0', 0.55)):
			rg = QRadialGradient(QPointF(cx, cy), r)
			c = QColor(col)
			c.setAlphaF(alpha)
			rg.setColorAt(0.0, c)
			c2 = QColor(col)
			c2.setAlphaF(0.0)
			rg.setColorAt(1.0, c2)
			p.setPen(Qt.PenStyle.NoPen)
			p.setBrush(rg)
			p.drawEllipse(QPointF(cx, cy), r, r)
		p.setPen(QPen(QColor(255, 255, 255, 50), 1))
		for x in range(0, W + 1, 30):
			p.drawLine(QPointF(x, 0), QPointF(x, H))
		for y in range(0, H + 1, 30):
			p.drawLine(QPointF(0, y), QPointF(W, y))
		f = QFont()
		f.setPixelSize(148)
		f.setWeight(QFont.Weight.Black)
		p.setFont(f)
		p.setPen(QColor(255, 255, 255, 235))
		p.drawText(QRectF(0, 60, W, 170), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
		           'REFRACT')
		f2 = QFont()
		f2.setPixelSize(22)
		f2.setWeight(QFont.Weight.DemiBold)
		p.setFont(f2)
		p.setPen(QColor(255, 255, 255, 210))
		p.drawText(QRectF(0, 248, W, 36), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
		           'large type backdrop')
	else:
		# 'photo': a deterministic picture-like backdrop with gradients, edges, shapes and fine detail.
		g = QLinearGradient(0, 0, W, H)
		g.setColorAt(0.0, QColor('#16324f'))
		g.setColorAt(0.45, QColor('#d9784a'))
		g.setColorAt(0.72, QColor('#f0c56b'))
		g.setColorAt(1.0, QColor('#3a6b7c'))
		p.fillRect(QRectF(0, 0, W, H), g)
		rg = QRadialGradient(QPointF(360, 120), 130)
		rg.setColorAt(0.0, QColor('#fff4cf'))
		rg.setColorAt(0.45, QColor(255, 240, 190, 180))
		rg.setColorAt(1.0, QColor(255, 230, 160, 0))
		p.setPen(Qt.PenStyle.NoPen)
		p.setBrush(rg)
		p.drawEllipse(QPointF(360, 120), 130, 130)
		# Hills and water bands, each with a distinct edge for refraction to bend.
		for i, (base, col) in enumerate(((190, '#233b55'), (225, '#16283c'), (275, '#0d1a2a'))):
			path = QPainterPath()
			path.moveTo(0, H)
			path.lineTo(0, base)
			for x in range(0, W + 1, 20):
				y = base - 26 * np.sin((x + i * 70) / 55.0) - 9 * np.sin((x + i * 31) / 17.0)
				path.lineTo(x, float(y))
			path.lineTo(W, H)
			path.closeSubpath()
			p.setBrush(QColor(col))
			p.drawPath(path)
		# Fine detail: a grid of small coloured dots and short strokes.
		for j in range(18):
			for i in range(24):
				x = 14 + i * 19 + (j % 3) * 4
				y = 18 + j * 18
				col = QColor.fromHsv((i * 29 + j * 47) % 360, 170, 230, 120)
				p.setBrush(col)
				p.setPen(Qt.PenStyle.NoPen)
				p.drawEllipse(QPointF(x + (j % 2) * 5, y), 2.5, 2.5)
		p.setPen(QPen(QColor(255, 255, 255, 60), 1))
		for i in range(0, W, 16):
			p.drawLine(QPointF(i, 0), QPointF(i + 28, H))
		p.setPen(QPen(QColor(10, 15, 25, 100), 2))
		for y in (150, 300):
			p.drawLine(QPointF(0, y), QPointF(W, y))
	p.end()
	return img


def _scene_backdrop(scene: dict):
	"""None lets GlassView draw its own built-in checker grid; other kinds are fixed QImages."""
	if scene['backdrop'] == 'checker':
		return None
	return _backdrop_image(scene['backdrop'])


def _image_to_rgb(image) -> np.ndarray:
	"""QImage -> H x W x 3 uint8 RGB, using Qt's public API."""
	from PySide6.QtGui import QImage
	img = image.convertToFormat(QImage.Format.Format_RGBA8888)
	w, h = img.width(), img.height()
	raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
	return np.ascontiguousarray(raw[:, :w * 4].reshape(h, w, 4)[..., :3])


def write_png(path: Path, rgb: np.ndarray) -> None:
	"""Write an H x W x 3 uint8 array as a PNG without Pillow."""
	array = np.ascontiguousarray(np.clip(rgb, 0, 255).astype(np.uint8))
	h, w = array.shape[:2]
	raw = b''.join(b'\x00' + array[y].tobytes() for y in range(h))

	def chunk(tag: bytes, data: bytes) -> bytes:
		return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(b'\x89PNG\r\n\x1a\n'
	                 + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
	                 + chunk(b'IDAT', zlib.compress(raw, 9))
	                 + chunk(b'IEND', b''))


def score(reference: np.ndarray, render: np.ndarray) -> dict:
	"""Metrics comparing render to the numpy reference (both H x W x 3 uint8)."""
	if render.shape != reference.shape:
		raise ValueError(f'render shape {render.shape} does not match reference {reference.shape}')
	diff = np.abs(render.astype(np.float32) - reference.astype(np.float32))
	mean = float(diff.mean())
	per_pixel = diff.max(axis=2)
	p99 = float(np.percentile(per_pixel, 99))
	over16 = float((per_pixel > 16.0).mean())
	return {'mean': round(mean, 4), 'p99': round(p99, 4), 'over16': round(over16, 6)}


# --- worker side ---------------------------------------------------------------------------------------------

def _tier_env(tier: str) -> dict:
	env = os.environ.copy()
	env.pop('BOROSILICATE_GPU_TIER', None)
	if tier == 'numpy':
		env['BOROSILICATE_NATIVE'] = '0'
		env['BOROSILICATE_RUST'] = '0'
	elif tier == 'c':
		env['BOROSILICATE_NATIVE'] = '1'
		env['BOROSILICATE_RUST'] = '0'
	elif tier == 'rust':
		env['BOROSILICATE_NATIVE'] = '1'
		env['BOROSILICATE_RUST'] = '1'
	return env


def _rhi_detail() -> str:
	api = os.environ.get('BOROSILICATE_RHI_API', '').strip().lower()
	if api:
		return api
	return {'darwin': 'metal', 'win32': 'd3d11'}.get(sys.platform, 'opengl')


def worker(tier: str, outdir: Path) -> int:
	"""Render every scene for one tier and write the RGB arrays plus status.json into outdir."""
	tier_dir = outdir / tier
	tier_dir.mkdir(parents=True, exist_ok=True)
	status = {'tier': tier, 'status': 'error', 'reason': '', 'backend': None, 'detail': None, 'scenes': {}}

	def finish(code: int) -> int:
		(tier_dir / 'status.json').write_text(json.dumps(status, indent=2, sort_keys=True) + '\n')
		return code

	import borosilicate as pyrex
	from PySide6.QtWidgets import QApplication
	from PySide6.QtCore import QRectF, Qt

	if tier in CPU_TIERS:
		try:
			pyrex.native.warm()
		except Exception:
			pass
		if tier == 'c':
			deadline = time.time() + 60.0
			while time.time() < deadline and pyrex.native.lib() is None:
				time.sleep(0.05)
		backend = pyrex.native.backend()
		status['backend'] = backend
		if backend != tier:
			if tier == 'numpy':
				reason = f'numpy backend not selected (got {backend!r})'
			elif tier == 'rust':
				reason = 'borosilicate_kernel Rust extension is not importable (not installed or failed to load)'
			else:
				reason = 'C kernel could not be built (no compiler or build failed)'
			status.update(status='unavailable', reason=reason)
			return finish(0)
	else:
		status['detail'] = _rhi_detail() if tier == 'rhi' else '4.1 core'

	app = QApplication.instance() or QApplication(['parity-report-worker'])
	platform_name = app.platformName()
	scenes = build_scenes()
	if tier in CPU_TIERS and tier != 'numpy':
		scenes = [s for s in scenes if not s.get('gpu_only')]

	for index, scene in enumerate(scenes):
		backdrop = _scene_backdrop(scene)
		use_gpu = tier in GPU_TIERS
		gpu_tier = tier if use_gpu else 'cpu'
		merge = bool(scene.get('merge')) if use_gpu else False
		caught = []
		try:
			with warnings.catch_warnings(record=True) as caught:
				warnings.simplefilter('always')
				view = pyrex.GlassView(backdrop=backdrop, use_gpu=use_gpu, merge=merge, merge_distance=80.0,
				                       interactive=False, gpu_tier=gpu_tier)
				view.resize(W, H)
				for x, y, w, h, radius, style, squircle in scene['panes']:
					view.addPane(QRectF(x, y, w, h), style, radius=radius, squircle=squircle)
				# Render windows must never steal focus or activate the app.
				view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
				view.setWindowFlags(view.windowFlags() | Qt.WindowType.WindowDoesNotAcceptFocus)
				view.show()
				for _ in range(8):
					app.processEvents()
				used = view.gpu_tier
				if use_gpu and used != tier:
					messages = [str(item.message) for item in caught
					            if 'CPU' in str(item.message) or 'failed' in str(item.message).lower()
					            or 'OpenGL' in str(item.message)]
					if messages:
						reason = '; '.join(messages[:2])
					elif platform_name in ('offscreen', 'minimal'):
						what = 'QRhiWidget' if tier == 'rhi' else 'QOpenGLWidget'
						reason = f'{what} is unavailable on the {platform_name!r} Qt platform plugin'
					else:
						reason = f'{tier} tier did not initialize (GlassView fell back to CPU)'
					status.update(status='unavailable', reason=reason, backend='cpu')
					view.close()
					view.deleteLater()
					app.processEvents()
					return finish(0)
				image = view.grabImage(1.0)
				rgb = _image_to_rgb(image)
				np.save(tier_dir / f'{scene["name"]}.npy', rgb)
				status['scenes'][scene['name']] = f'{scene["name"]}.npy'
				view.close()
				view.deleteLater()
				for _ in range(2):
					app.processEvents()
		except Exception as error:  # noqa: BLE001 - report the error rather than crash the orchestrator
			status.update(status='error', reason=f'{type(error).__name__}: {error}')
			try:
				view.close()
			except Exception:
				pass
			return finish(1)
		del view
		if index % 4 == 3:
			gc.collect()
	status['status'] = 'ok'
	return finish(0)


# --- orchestrator side ---------------------------------------------------------------------------------------

def _run_worker(tier: str, workdir: Path, timeout: float = 420.0) -> dict:
	tier_dir = workdir / tier
	tier_dir.mkdir(parents=True, exist_ok=True)
	env = _tier_env(tier)
	command = [sys.executable, str(Path(__file__).resolve()), '--worker', tier, str(workdir)]
	try:
		done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
	except subprocess.TimeoutExpired:
		return {'tier': tier, 'status': 'unavailable', 'reason': f'timed out after {timeout:.0f} s',
		        'backend': None, 'detail': None, 'scenes': {}}
	status_file = tier_dir / 'status.json'
	if status_file.is_file():
		try:
			return json.loads(status_file.read_text())
		except Exception as error:  # noqa: BLE001
			return {'tier': tier, 'status': 'error', 'reason': f'bad status.json: {error}',
			        'backend': None, 'detail': None, 'scenes': {}}
	message = (done.stderr or done.stdout or '').strip().splitlines()
	tail = message[-1] if message else f'exit code {done.returncode}'
	return {'tier': tier, 'status': 'error', 'reason': tail, 'backend': None, 'detail': None, 'scenes': {}}


def _load_scores(path: Path) -> dict:
	if not path.is_file():
		return {}
	data = json.loads(path.read_text())
	return data.get('platforms', {}).get(sys.platform, {})


def check_regressions(report: dict, stored_path: Path) -> tuple[list[str], bool]:
	"""Compare current scores with stored scores for this platform. Returns (messages, had_baseline)."""
	if not stored_path.is_file():
		return [f'no stored scores file at {stored_path.name}; regression check skipped'], False
	data = json.loads(stored_path.read_text())
	platform_scores = data.get('platforms', {}).get(sys.platform)
	if not platform_scores:
		return [f'no stored scores for platform {sys.platform}; regression check skipped'], False
	tolerance = dict(DEFAULT_TOLERANCE)
	tolerance.update(data.get('tolerance', {}))
	messages = []
	regressions = 0
	current_tiers = report['tiers']
	for tier in TIERS:
		baseline = platform_scores.get(tier)
		if not baseline:
			continue
		current = current_tiers.get(tier, {})
		if current.get('status') != 'ok':
			messages.append(f'{tier}: unavailable here ({current.get("reason", "no reason")}); not checked')
			continue
		for scene, saved in sorted(baseline.items()):
			got = current.get('scenes', {}).get(scene)
			if got is None:
				messages.append(f'{tier}/{scene}: missing in current report; not checked')
				continue
			for metric in METRICS:
				limit = float(saved[metric]) + float(tolerance[metric])
				value = float(got[metric])
				if value > limit:
					regressions += 1
					messages.append(f'REGRESSION {tier}/{scene} {metric}: {value:.4f} > stored '
					                f'{float(saved[metric]):.4f} + {float(tolerance[metric]):.4f}')
	if regressions:
		messages.insert(0, f'{regressions} regression(s) past stored scores for {sys.platform}')
	else:
		messages.insert(0, f'no regressions past stored scores for {sys.platform}')
	return messages, True


def update_scores(report: dict, stored_path: Path) -> None:
	"""Merge this platform's current scores into the stored scores JSON."""
	if stored_path.is_file():
		data = json.loads(stored_path.read_text())
	else:
		data = {'version': 1, 'reference': 'numpy CPU face', 'tolerance': dict(DEFAULT_TOLERANCE),
		        'platforms': {}}
	data.setdefault('version', 1)
	data.setdefault('reference', 'numpy CPU face')
	data.setdefault('tolerance', dict(DEFAULT_TOLERANCE))
	data['platforms'] = data.get('platforms', {})
	platform_scores = data['platforms'].setdefault(sys.platform, {})
	for tier in TIERS:
		entry = report['tiers'].get(tier, {})
		if entry.get('status') == 'ok' and entry.get('scenes'):
			platform_scores[tier] = {
				scene: {metric: values[metric] for metric in METRICS}
				for scene, values in sorted(entry['scenes'].items())
			}
	stored_path.parent.mkdir(parents=True, exist_ok=True)
	stored_path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
	print(f'updated scores for {sys.platform} in {stored_path.name}')


def _format_cell(tier: str, scene: str, tiers: dict, metric: str) -> str:
	entry = tiers.get(tier, {})
	if entry.get('status') != 'ok':
		return 'unavailable'
	if scene not in entry.get('scenes', {}):
		if scene == 'merged' and tier in CPU_TIERS and tier != 'numpy':
			return 'n/a (GPU only)'
		return 'n/a'
	value = entry['scenes'][scene][metric]
	if metric == 'over16':
		return f'{value * 100:.3f}%'
	if metric == 'p99':
		return f'{value:.3f}'
	return f'{value:.4f}'


def write_reports(outdir: Path, report: dict, tier_order: list[str]) -> None:
	scenes = [scene['name'] for scene in build_scenes()]
	lines = [
		'# Borosilicate parity report',
		'',
		f"Reference: numpy CPU face. Environment: {report['environment']['system']} "
		f"({report['environment']['arch']}), Python {report['environment']['python']}, "
		f"PySide6 {report['environment']['pyside']}, Qt {report['environment']['qt']}.",
		'',
		'Metrics per scene and tier, compared with the numpy CPU face:',
		'',
		'- `mean`: mean absolute RGB channel difference out of 255.',
		'- `p99`: 99th percentile of the per-pixel maximum RGB channel difference out of 255.',
		'- `over16`: share of pixels whose maximum RGB channel difference is over 16/255.',
		'',
		'4x difference heatmaps are written under `heatmaps/<scene>__<tier>.png`.',
		'',
		'## Tier availability',
		'',
		'| tier | status | detail |',
		'|---|---|---|',
	]
	for tier in tier_order:
		entry = report['tiers'][tier]
		if entry['status'] == 'ok':
			detail = entry.get('detail') or entry.get('backend') or ''
			status = 'ok'
		else:
			detail = entry.get('reason') or ''
			status = entry['status']
		lines.append(f'| {tier} | {status} | {str(detail).replace("|", "/")} |')
	lines += ['', '## Mean absolute difference / 255', '',
	          '| scene | ' + ' | '.join(tier_order) + ' |',
	          '|---|' + '---|' * len(tier_order)]
	for scene in scenes:
		lines.append(f'| {scene} | ' + ' | '.join(_format_cell(tier, scene, report['tiers'], 'mean')
		                                          for tier in tier_order) + ' |')
	lines += ['', '## p99 per-pixel difference / 255', '',
	          '| scene | ' + ' | '.join(tier_order) + ' |',
	          '|---|' + '---|' * len(tier_order)]
	for scene in scenes:
		lines.append(f'| {scene} | ' + ' | '.join(_format_cell(tier, scene, report['tiers'], 'p99')
		                                          for tier in tier_order) + ' |')
	lines += ['', '## Share of pixels over 16/255', '',
	          '| scene | ' + ' | '.join(tier_order) + ' |',
	          '|---|' + '---|' * len(tier_order)]
	for scene in scenes:
		lines.append(f'| {scene} | ' + ' | '.join(_format_cell(tier, scene, report['tiers'], 'over16')
		                                          for tier in tier_order) + ' |')
	lines += ['',
	          'Notes: `merged` is a GPU-only scene (the CPU face has no merging); its reference is the numpy CPU',
	          'render of the same panes drawn separately. Tier columns whose status is not `ok` did not start in',
	          'this environment and have no scores.']
	(outdir / 'report.md').write_text('\n'.join(lines) + '\n')
	(outdir / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')


def run(outdir: Path, check_path: Path | None, update_path: Path | None) -> int:
	from PySide6 import __version__ as pyside_version
	from PySide6.QtCore import qVersion

	outdir.mkdir(parents=True, exist_ok=True)
	workdir = outdir / '.renders'
	if workdir.exists():
		shutil.rmtree(workdir)
	workdir.mkdir(parents=True)

	statuses = {}
	for tier in TIERS:
		print(f'rendering {tier} ...', flush=True)
		statuses[tier] = _run_worker(tier, workdir)

	report = {
		'version': 1,
		'reference': 'numpy CPU face',
		'environment': {
			'system': platform.system(),
			'sys_platform': sys.platform,
			'arch': platform.machine(),
			'python': platform.python_version(),
			'pyside': pyside_version,
			'qt': qVersion(),
			'qt_qpa_platform': os.environ.get('QT_QPA_PLATFORM', ''),
		},
		'metrics': ['mean', 'p99', 'over16'],
		'tiers': {},
	}

	reference_dir = workdir / 'numpy'
	reference_scenes = {}
	for scene in build_scenes():
		path = reference_dir / f'{scene["name"]}.npy'
		if path.is_file():
			reference_scenes[scene['name']] = np.load(path)
	if statuses['numpy'].get('status') != 'ok' or not reference_scenes:
		reason = statuses['numpy'].get('reason', 'numpy reference renders are missing')
		report['tiers']['numpy'] = {**statuses['numpy'], 'status': 'error',
		                            'reason': f'reference unavailable: {reason}'}
		write_reports(outdir, report, ['numpy'])
		print(f'error: numpy reference failed: {reason}', file=sys.stderr)
		return 2

	heatdir = outdir / 'heatmaps'
	if heatdir.exists():
		shutil.rmtree(heatdir)
	heatdir.mkdir(parents=True)

	for tier in TIERS:
		status = dict(statuses[tier])
		status['scenes'] = {}
		if status.get('status') == 'ok':
			for scene in build_scenes():
				name = scene['name']
				if tier in CPU_TIERS and tier != 'numpy' and scene.get('gpu_only'):
					continue
				if name not in reference_scenes:
					continue
				path = workdir / tier / f'{name}.npy'
				if not path.is_file():
					continue
				render = np.load(path)
				values = score(reference_scenes[name], render)
				diff = np.abs(render.astype(np.float32) - reference_scenes[name].astype(np.float32))
				heat = np.clip(diff * 4.0, 0.0, 255.0).astype(np.uint8)
				rel = f'heatmaps/{name}__{tier}.png'
				write_png(outdir / rel, heat)
				status['scenes'][name] = {**values, 'heatmap': rel}
		report['tiers'][tier] = status

	tier_order = list(TIERS)
	write_reports(outdir, report, tier_order)
	shutil.rmtree(workdir, ignore_errors=True)

	print(f'wrote {outdir / "report.md"} and {outdir / "report.json"}')
	for tier in TIERS:
		entry = report['tiers'][tier]
		if entry['status'] == 'ok':
			print(f'  {tier}: ok ({len(entry["scenes"])} scenes)')
		else:
			print(f'  {tier}: {entry["status"]} - {entry.get("reason", "")}')

	if update_path is not None:
		update_scores(report, update_path)
	if check_path is not None:
		messages, had_baseline = check_regressions(report, check_path)
		for line in messages:
			print(line)
		if had_baseline and any(line.startswith('REGRESSION') for line in messages):
			return 1
	return 0


def main(argv=None) -> int:
	parser = argparse.ArgumentParser(description='Score Borosilicate rendering tiers against the numpy CPU face.')
	parser.add_argument('outdir', nargs='?', default='out', help='output directory')
	parser.add_argument('--check', metavar='PATH', help='fail on a regression past the stored scores JSON')
	parser.add_argument('--update-scores', metavar='PATH', help='merge current platform scores into the JSON')
	parser.add_argument('--worker', nargs=2, metavar=('TIER', 'OUTDIR'), help=argparse.SUPPRESS)
	args = parser.parse_args(argv)
	if args.worker:
		tier, outdir = args.worker
		return worker(tier, Path(outdir))
	check_path = Path(args.check) if args.check else None
	update_path = Path(args.update_scores) if args.update_scores else None
	return run(Path(args.outdir), check_path, update_path)


if __name__ == '__main__':
	raise SystemExit(main())
