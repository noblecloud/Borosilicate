"""Qt widgets for liquid glass: `GlassPane` (one pane) and `GlassView` (a widget that draws panes over a backdrop).

`GlassView` is self-contained: give it a backdrop image (or use the built-in grid) and add `GlassPane`s. It draws on
the GPU when a context can be made, preferring the `QRhiWidget` tier (`borosilicate.rhi`: Metal, Vulkan, Direct 3D or
OpenGL through Qt's RHI) and falling back to the OpenGL 4.1 `QOpenGLWidget` tier (`borosilicate.gpu`), then to the CPU
tier (`borosilicate.model.render`). `gpu_tier='auto'` picks the RHI tier on macOS (Metal, verified) and when
`BOROSILICATE_RHI_API` explicitly selects an RHI API; other platforms use the OpenGL fallback until their RHI backends
are verified. Choose the tier with `gpu_tier=` or `BOROSILICATE_GPU_TIER` (`auto`, `rhi`, `opengl`, `cpu`). Panes are
in logical widget coordinates; drag one with the mouse when `interactive` is on (default).

A GPU `GlassView` also hosts child widgets' glass faces: `GlassStyle` detects the view above a control and registers
each face as a pane on the GPU layer instead of painting it on the CPU. `GlassSurface` is a `GlassView` subclass with
that setup and `interactive=False` by default.

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRectF
    from borosilicate import GlassView

    app = QApplication([])
    view = GlassView(merge=True)
    view.addPane(QRectF(40, 40, 260, 200), {'style': 'liquid', 'look': 'thin'})
    view.addPane(QRectF(318, 40, 200, 200), {'style': 'liquid', 'look': 'thin'})
    view.resize(900, 600)
    view.show()
    app.exec()
"""
from __future__ import annotations

import os
import sys
import time
import warnings
from pathlib import Path

import numpy as np

from PySide6.QtCore import Property, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import model, readability
from . import telemetry as _telemetry
from .checker import grid as checker_grid


def _pointerKey(obj) -> int:
	"""A stable key for a Qt object (its C++ address), so wrappers for one object always agree."""
	try:
		import shiboken6
		pointer = shiboken6.getCppPointer(obj)
		if pointer:
			return int(pointer[0])
	except Exception:  # noqa: BLE001 - fall back to the wrapper's identity
		pass
	return id(obj)


def imageToArray(image: QImage) -> np.ndarray:
	"""QImage -> H x W x 3 float32 0..1 RGB, for the CPU renderer."""
	img = image.convertToFormat(QImage.Format.Format_RGBA8888)
	w, h = img.width(), img.height()
	raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
	return (raw[:, :w * 4].reshape(h, w, 4)[..., :3].astype(np.float32) / 255.0)


def arrayToImage(face: np.ndarray) -> QImage:
	"""H x W x 4 float32 RGBA -> a QImage copy."""
	h, w = face.shape[:2]
	rgba = np.ascontiguousarray((np.clip(face, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8))
	return QImage(rgba.tobytes(), w, h, QImage.Format.Format_RGBA8888).copy()


def _loadImage(source) -> QImage:
	if isinstance(source, QImage):
		if source.isNull():
			raise ValueError('backdrop is a null QImage')
		return source.copy()
	if isinstance(source, (str, Path)):
		image = QImage(str(source))
		if image.isNull():
			raise ValueError(f'could not read backdrop image {str(source)!r}')
		return image
	raise TypeError(f'backdrop must be a QImage, path or None, not {type(source).__name__}')


class GlassPane:
	"""One glass pane in a `GlassView`: rect in logical widget coords, a Glass style (or spec) and corners.

	`radius` at or above half the pane's short side always draws a circle (or capsule), whether or not `squircle` is
	set. After changing a pane in place (`pane.rect`, `pane.style`, `pane.radius`, `pane.squircle`, or the `set*`
	methods), the view repaints: the setters call `GlassView.refresh()`; direct attribute writes need `view.refresh()`.
	Set `visible` to False to skip a pane while keeping its place in the stack (hosted widget faces use this).
	"""

	def __init__(self, rect, style='liquid', radius: float = 40.0, squircle: bool = True, name: str = ''):
		self.rect = QRectF(rect)
		if isinstance(style, model.Glass):
			self.style = style
		else:
			decoded = model.decode(style)
			if decoded is None:
				raise ValueError('GlassPane needs a glass style (not None/off)')
			self.style = decoded
		self.radius = float(radius)
		self.squircle = bool(squircle)
		self.name = str(name)
		self.visible = True
		self.gl = None   # marker the GPU renderer uses to tell glass cards from picture cards
		self.tone = None  # 'light' / 'dark' resolved by an adaptive view, else None
		self.levels = None
		self.look = None
		self.adaptiveKind = 'regular'  # 'regular' or 'clear'
		self.hosted = False  # True for a child widget's glass face hosted on a GPU layer
		self._view = None

	def geometry(self) -> QRectF:
		return QRectF(self.rect)

	def _touch(self):
		if self._view is not None:
			self._view._paneChanged(self)

	def setRect(self, rect):
		self.rect = QRectF(rect)
		self._touch()
		return self

	def setStyle(self, style):
		if isinstance(style, model.Glass):
			self.style = style
		else:
			decoded = model.decode(style)
			if decoded is None:
				raise ValueError('GlassPane needs a glass style (not None/off)')
			self.style = decoded
		self._touch()
		return self

	def setRadius(self, radius: float):
		self.radius = float(radius)
		self._touch()
		return self

	def setSquircle(self, squircle: bool):
		self.squircle = bool(squircle)
		self._touch()
		return self

	def __repr__(self):
		return f'GlassPane({self.rect!r}, style={self.style.style!r}, radius={self.radius!r})'


class _Overlay(QWidget):
	"""A transparent child of a `GlassView` that calls its painter function; ignores the mouse."""

	def __init__(self, view, paint):
		super().__init__(view)
		self._paint = paint
		self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
		self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
		self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

	def paintEvent(self, event):
		painter = QPainter(self)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
		                       | QPainter.RenderHint.SmoothPixmapTransform)
		self._paint(painter)
		painter.end()


class GlassView(QWidget):
	"""A widget that draws `GlassPane`s over a backdrop image (or the built-in grid), on the GPU when possible.

	Args:
		backdrop: QImage, path or None (None uses the built-in glass-checker grid).
		use_gpu: draw on a GPU tier when one can be made; `False` forces the CPU tier.
		merge: smooth-min nearby liquid panes of the same style into one blob (GPU tiers; off by default).
		merge_distance: proximity / smooth-min distance in logical px.
		interactive: allow dragging panes with the left mouse button.
		gpu_tier: `'auto'` (default), `'rhi'` (QRhiWidget only), `'opengl'` (QOpenGLWidget only) or `'cpu'`.
			`auto` uses RHI on macOS and when `BOROSILICATE_RHI_API` names an API; other platforms use the OpenGL
			fallback. `None` reads `BOROSILICATE_GPU_TIER`; `BOROSILICATE_RHI_API` picks an RHI API (`metal`,
			`vulkan`, `opengl`, `d3d11`, `d3d12`).
		adaptive: measure each pane's backdrop and adapt the pane's tone, veil and dim; off by default, so default
			rendering is unchanged. Pane tone is exposed as `pane.tone`; `adaptiveTone(rect)` resolves the tone for
			any rectangle. CPU and OpenGL tiers use static backdrop statistics; the RHI tier also runs a throttled,
			fenced live measurement of the current backdrop texture and feeds it to the same state machine.
		capture_scale: merged-group backdrop capture resolution on the GPU tiers: `'full'` (default, device
			resolution), `'auto'` (the perceptual chooser picks a coarser bucket when the group's blur hides the
			difference) or a fixed scale in (0, 1]. See `borosilicate.capture`.
	"""

	paneMoved = Signal(object)

	def __init__(self, backdrop=None, parent=None, *, use_gpu: bool = True, merge: bool = False,
	             merge_distance: float = 80.0, interactive: bool = True, gpu_tier: str | None = None,
	             adaptive: bool = False, telemetry=None, capture_scale: float | str = 'full'):
		super().__init__(parent)
		self._telemetry = _telemetry.resolve_telemetry(telemetry)
		self._panes: list[GlassPane] = []
		self._adaptive = bool(adaptive)
		self._adaptStates: dict = {}
		self._adaptClock: dict = {}
		self._liveLevels: dict = {}
		self._staticLevels: dict = {}
		self._hostFaces: dict = {}
		self._hostWatched: dict[int, QWidget] = {}
		self._hostPruneTimer = QTimer(self)
		self._hostPruneTimer.setSingleShot(True)
		self._hostPruneTimer.setInterval(0)
		self._hostPruneTimer.timeout.connect(self._pruneHostFaces)
		self._source: QImage | None = None
		self._backdrop: QImage | None = None
		self._cpuGround: np.ndarray | None = None
		self._cpuCache: dict = {}
		self._gl = None
		self._overlay = None
		self._drag = None
		self._interactive = bool(interactive)
		self._merge = bool(merge)
		self._mergeDistance = float(merge_distance)
		self._captureScale = self._normaliseCaptureScale(capture_scale)
		self._use_gpu = bool(use_gpu)
		self._gpu_tier_request = gpu_tier
		self._gpu_tier = 'cpu'
		self._gpu_failure = None
		self._mergeWarned = False
		self.setMinimumSize(64, 64)
		self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
		if self._use_gpu:
			self._selectGpuTier()
		if merge:
			self._warnCpuMerge()
		if backdrop is not None:
			self.setBackdrop(backdrop)

	@staticmethod
	def _normaliseTier(value) -> str:
		text = '' if value is None else str(value).strip().lower()
		if not text:
			return 'auto'
		text = {'gl': 'opengl', 'gpu': 'auto', 'on': 'auto', 'off': 'cpu', 'none': 'cpu'}.get(text, text)
		if text not in ('auto', 'rhi', 'opengl', 'cpu'):
			raise ValueError(f'unknown gpu_tier {value!r}; use auto, rhi, opengl or cpu')
		return text

	def _requestedTier(self) -> str:
		raw = self._gpu_tier_request
		if raw is None:
			raw = os.environ.get('BOROSILICATE_GPU_TIER')
		return self._normaliseTier(raw)

	@staticmethod
	def _rhiAutoAllowed() -> bool:
		"""Auto may choose RHI only on the verified platform (macOS/Metal) or when the caller opts into an
		explicit RHI API with BOROSILICATE_RHI_API for testing. Windows/Linux stay on the OpenGL fallback
		until their RHI backends pass CI; gpu_tier='rhi' still forces RHI anywhere."""
		return sys.platform == 'darwin' or bool(os.environ.get('BOROSILICATE_RHI_API', '').strip())

	def _selectGpuTier(self):
		tier = self._requestedTier()
		if tier == 'cpu':
			self._gpu_tier = 'cpu'
			return
		try_rhi = tier == 'rhi' or (tier == 'auto' and self._rhiAutoAllowed())
		if try_rhi and self._rhiUsable():
			try:
				self._makeRhi()
				self._gpu_tier = 'rhi'
				return
			except ValueError:
				raise
			except Exception as error:
				self._gpu_failure = str(error)
				self._gl = None
			if tier == 'rhi':
				self._gpu_tier = 'cpu'
				return
		elif tier == 'rhi':
			self._gpu_tier = 'cpu'
			return
		if tier in ('auto', 'opengl') and self._glUsable():
			try:
				self._makeGl()
				self._gpu_tier = 'opengl'
				return
			except Exception as error:
				self._gpu_failure = str(error)
				self._gl = None
		self._gpu_tier = 'cpu'

	@staticmethod
	def _glUsable() -> bool:
		try:
			from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
			context = QOpenGLContext()
			if not context.create():
				return False
			surface = QOffscreenSurface()
			surface.setFormat(context.format())
			surface.create()
			ok = context.makeCurrent(surface)
			if not ok:
				return False
			try:
				# macOS CI/VM software OpenGL reports a valid context but QOpenGLWidget is not supported and
				# never paints; treat that software renderer as unavailable instead of showing a blank frame.
				if sys.platform == 'darwin':
					renderer = context.functions().glGetString(0x1F01)
					if isinstance(renderer, (bytes, bytearray)):
						renderer = renderer.decode('utf-8', 'replace')
					if 'software' in str(renderer or '').lower():
						return False
			except Exception:
				pass
			finally:
				context.doneCurrent()
			return True
		except Exception:  # noqa: BLE001 - no GL here: CPU tier carries on
			return False

	@staticmethod
	def _rhiUsable() -> bool:
		try:
			from .rhi import RhiGround
			return RhiGround.available()
		except Exception:
			return False

	@staticmethod
	def _normaliseCaptureScale(value):
		"""Validate a merged-group capture scale the same way both GPU tiers do: `'full'`, `'auto'` or a scale in (0, 1]."""
		from . import capture
		return capture.normaliseCaptureScale(value)

	def _makeGl(self):
		from .gpu import GpuGround
		image = self._buildBackdrop()
		view = GpuGround(image, self._paneItems, self.devicePixelRatioF())
		try:
			view.setParent(self)
			view.setGeometry(self.rect())
			view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
			view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			view.merge = self._merge
			view.mergeDistance = self._mergeDistance
			view.captureScale = self._captureScale
			view._telemetry = self._telemetry
			view.failed.connect(self._glFailed, Qt.ConnectionType.QueuedConnection)
			view.lower()
			view.show()
		except Exception:
			view.deleteLater()
			raise
		self._gl = view
		self._gpu_tier = 'opengl'

	def _makeRhi(self):
		from .rhi import RhiGround
		image = self._buildBackdrop()
		view = RhiGround(image, self._paneItems, self.devicePixelRatioF())
		try:
			view.setParent(self)
			view.setGeometry(self.rect())
			view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
			view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
			view.merge = self._merge
			view.mergeDistance = self._mergeDistance
			view._telemetry = self._telemetry
			view.captureScale = self._captureScale
			view.failed.connect(self._rhiFailed, Qt.ConnectionType.QueuedConnection)
			view.lower()
			view.show()
		except Exception:
			view.deleteLater()
			raise
		self._gl = view
		self._gpu_tier = 'rhi'

	def _rhiFailed(self, reason):
		if self._gpu_tier != 'rhi' or self._gl is None:
			return
		self._gpu_failure = reason or getattr(self._gl, 'error', '')
		view = self._gl
		self._gl = None
		try:
			view.failed.disconnect(self._rhiFailed)
		except Exception:
			pass
		view.hide()
		view.setParent(None)
		view.deleteLater()
		self._gpu_tier = 'cpu'
		self._clearHostFaces()
		# A window that already holds a QRhiWidget must not also host a QOpenGLWidget: on macOS the
		# Metal layer and a late NSOpenGLContext collide. Fall back to CPU here; choosing the OpenGL
		# tier is still automatic when QRhiWidget is unavailable up front, or via gpu_tier='opengl'.
		self._warnCpuMerge()
		self.update()

	def _glFailed(self, reason):
		if self._gpu_tier != 'opengl' or self._gl is None:
			return
		reason = reason or getattr(self._gl, 'error', '') or 'OpenGL tier failed to initialize'
		self._gpu_failure = reason
		view = self._gl
		self._gl = None
		try:
			view.failed.disconnect(self._glFailed)
		except Exception:
			pass
		view.hide()
		view.setParent(None)
		view.deleteLater()
		self._gpu_tier = 'cpu'
		self._clearHostFaces()
		warnings.warn(f'OpenGL tier failed ({reason}); falling back to the CPU tier', RuntimeWarning, stacklevel=2)
		self._warnCpuMerge()
		self.update()

	@property
	def gpu_tier(self) -> str:
		"""The GPU tier in use: `'rhi'`, `'opengl'` or `'cpu'`."""
		return self._gpu_tier

	@property
	def telemetry(self):
		"""The opt-in `Telemetry` attached to this view, or `None` when disabled with `telemetry=False`."""
		return self._telemetry

	@telemetry.setter
	def telemetry(self, value) -> None:
		self.setTelemetry(value)

	def setTelemetry(self, value=None) -> None:
		"""Attach or replace the view's `Telemetry` (`None`/`True` uses the process default, `False` turns it off)."""
		self._telemetry = _telemetry.resolve_telemetry(value)
		if self._gl is not None:
			self._gl._telemetry = self._telemetry
		self.update()

	def _paneItems(self):
		return [pane for pane in self._panes if getattr(pane, 'visible', True)]

	# --- public API ---------------------------------------------------------------------------------------------

	@property
	def panes(self) -> list[GlassPane]:
		return list(self._panes)

	@property
	def gpu_active(self) -> bool:
		return self._gl is not None

	@property
	def adaptive(self) -> bool:
		"""Whether panes measure their backdrop and adapt their tone, veil and dim."""
		return self._adaptive

	@adaptive.setter
	def adaptive(self, value: bool):
		value = bool(value)
		if value == self._adaptive:
			return
		self._adaptive = value
		self._adaptStates.clear()
		self._adaptClock.clear()
		self._liveLevels.clear()
		self._staticLevels.clear()
		self._cpuCache.clear()
		for pane in self._panes:
			pane.tone = None
			pane.levels = None
			pane.look = None
		if self._gl is not None and hasattr(self._gl, 'adaptive'):
			self._gl.adaptive = value
			if hasattr(self._gl, '_adaptivePending'):
				self._gl._adaptivePending = None
				self._gl.adaptiveStats['pending'] = 0
		self._changed()

	def setAdaptive(self, adaptive: bool = True):
		"""Enable or disable adaptive readability on this view."""
		self.adaptive = adaptive
		return self

	def _backdropArray(self) -> np.ndarray | None:
		if self._cpuGround is not None:
			return self._cpuGround
		image = self._backdrop
		if image is None or image.isNull():
			return None
		return imageToArray(image)

	def _levelsForRect(self, rect, array: np.ndarray) -> readability.BackdropLevels | None:
		h, w = array.shape[:2]
		dpr = self.devicePixelRatioF() or 1.0
		x0 = max(0, min(w - 1, int(round(rect.x() * dpr))))
		y0 = max(0, min(h - 1, int(round(rect.y() * dpr))))
		x1 = max(x0 + 1, min(w, int(round((rect.x() + rect.width()) * dpr))))
		y1 = max(y0 + 1, min(h, int(round((rect.y() + rect.height()) * dpr))))
		crop = array[y0:y1, x0:x1]
		if crop.size == 0:
			return None
		return readability.measure_levels(crop, detail_px=max(1.0, 1.5 * dpr))

	def _staticLevelsForRect(self, rect, array: np.ndarray) -> readability.BackdropLevels | None:
		key = (round(rect.x(), 3), round(rect.y(), 3), round(rect.width(), 3), round(rect.height(), 3))
		hit = self._staticLevels.get(key)
		if hit is None:
			hit = self._levelsForRect(rect, array)
			if len(self._staticLevels) > 256:
				self._staticLevels.clear()
			self._staticLevels[key] = hit
		return hit

	def adaptiveLevels(self, rect):
		"""Backdrop levels (`readability.BackdropLevels`) for a rectangle in logical view coords, or None."""
		array = self._backdropArray()
		if array is None:
			return None
		return self._levelsForRect(QRectF(rect), array)

	def adaptiveTone(self, rect):
		"""Resolved tone (`'light'` or `'dark'`) for a rectangle over the static backdrop, or None."""
		levels = self.adaptiveLevels(rect)
		if levels is None:
			return None
		inp = readability.AdaptInput(kind='regular', appearance='light', flips=True)
		return readability.resolve_tone(inp, levels, 'light')

	def _hostedPaneIds(self) -> set[int]:
		return {id(entry['pane']) for entry in self._hostFaces.values()}

	def _onLiveReadings(self, readings):
		"""Take in live GPU backdrop readings (pane id, logical rect, levels) and advance adaptation."""
		if not self._adaptive or not readings:
			return
		hosted = self._hostedPaneIds()
		visible = {id(pane): pane for pane in self._panes
		           if getattr(pane, 'visible', True) and id(pane) not in hosted}
		changed = False
		for item in readings:
			try:
				pid, rect_tuple, levels = item
			except (TypeError, ValueError):
				continue
			pane = visible.get(pid)
			if pane is None or levels is None:
				continue
			r = pane.rect
			if (abs(r.x() - rect_tuple[0]) > 0.5 or abs(r.y() - rect_tuple[1]) > 0.5
			        or abs(r.width() - rect_tuple[2]) > 0.5 or abs(r.height() - rect_tuple[3]) > 0.5):
				continue
			self._liveLevels[pid] = ((r.x(), r.y(), r.width(), r.height()), levels)
			changed = True
		if not changed:
			return
		self._resolvePaneAdaptation()
		if self._gl is not None:
			self._gl.update()
		self.update()

	def _resolvePaneAdaptation(self):
		"""Resolve each visible pane's tone, look and adapted glass from live or static backdrop levels."""
		if not self._adaptive:
			return None
		array = self._backdropArray()
		hosted = self._hostedPaneIds()
		visible = [pane for pane in self._panes
		           if getattr(pane, 'visible', True) and id(pane) not in hosted]
		if not visible:
			return None
		rects = [pane.rect for pane in visible]
		levels = []
		live_flags = []
		for pane, rect in zip(visible, rects):
			rect_key = (rect.x(), rect.y(), rect.width(), rect.height())
			live = self._liveLevels.get(id(pane))
			if live is not None and live[0] == rect_key:
				levels.append(live[1])
				live_flags.append(True)
			else:
				levels.append(self._staticLevelsForRect(rect, array) if array is not None else None)
				live_flags.append(False)
		if array is None and not any(live_flags):
			return None
		adapted = {}
		for indices, combined in readability.group_levels(rects, levels, readability.GROUP_GAP):
			if combined is None:
				continue
			group_live = any(live_flags[i] for i in indices)
			for index in indices:
				pane = visible[index]
				width, height = max(0.0, pane.rect.width()), max(0.0, pane.rect.height())
				flips = readability.is_small(width, height, False)
				kind = getattr(pane, 'adaptiveKind', 'regular') or 'regular'
				inp = readability.AdaptInput(kind=kind, appearance='light', flips=flips)
				state = self._adaptStates.get(id(pane))
				if state is None:
					state = readability.initial_adapt('light')
				if group_live:
					now = time.perf_counter()
					last = self._adaptClock.get(id(pane))
					dt = 0.0 if last is None else max(0.0, min(0.1, now - last))
					self._adaptClock[id(pane)] = now
					state = readability.hear(state, inp, combined)
					state, _ = readability.settle(state, inp, state.heard)
					state, _moving = readability.step_adapt(state, inp, dt, reduced_motion=False)
				else:
					self._adaptClock.pop(id(pane), None)
					state = readability.resolve_levels(state, inp, combined)
				self._adaptStates[id(pane)] = state
				look = readability.look_from_state(state, state.shown or combined, inp)
				pane.tone = state.tone
				pane.levels = combined
				pane.look = look
				pane.adaptiveKind = kind
				adapted[id(pane)] = readability.adapt_glass(pane.style, look, kind, min(width, height))
		return adapted

	def addPane(self, rect, style='liquid', radius: float = 40.0, squircle: bool = True, name: str = '') -> GlassPane:
		pane = GlassPane(rect, style, radius, squircle, name)
		pane._view = self
		self._panes.append(pane)
		self._changed()
		return pane

	def removePane(self, pane: GlassPane):
		self._panes.remove(pane)
		self._adaptStates.pop(id(pane), None)
		self._adaptClock.pop(id(pane), None)
		self._liveLevels.pop(id(pane), None)
		pane._view = None
		self._cpuCache.pop(id(pane), None)
		self._changed()

	def clearPanes(self):
		for pane in self._panes:
			pane._view = None
		self._panes.clear()
		self._cpuCache.clear()
		self._adaptStates.clear()
		self._adaptClock.clear()
		self._liveLevels.clear()
		self._staticLevels.clear()
		self._changed()

	def refresh(self):
		"""Repaint after editing panes in place (after writing `pane.style`, `pane.rect`, ... directly).
		`GlassPane.setRect/setStyle/setRadius/setSquircle` already call this for you."""
		self._cpuCache.clear()
		self._liveLevels.clear()
		self._adaptClock.clear()
		self._changed()

	def _paneChanged(self, pane: GlassPane):
		self._cpuCache.pop(id(pane), None)
		self._liveLevels.pop(id(pane), None)
		self._changed()

	def _warnCpuMerge(self):
		if self._gl is None and self._merge and not self._mergeWarned:
			self._mergeWarned = True
			warnings.warn('GlassView merge=True has no effect on the CPU tier (no GPU tier is available); '
			              'panes are drawn separately', RuntimeWarning, stacklevel=3)

	def setOverlay(self, paint):
		"""Draw your own content (text, icons, controls) on top of the panes.

		`paint(painter)` is called with a `QPainter` (antialiased) in logical widget coordinates every time the view
		repaints, after the backdrop and every pane, on both the GPU and CPU tier. The overlay ignores the mouse, so
		panes stay draggable. Pass `None` to remove it. Call `view.update()` to repaint after your state changes."""
		if getattr(self, '_overlay', None) is not None:
			self._overlay.deleteLater()
			self._overlay = None
		if paint is not None:
			self._overlay = _Overlay(self, paint)
			self._overlay.setGeometry(self.rect())
			self._overlay.show()
			self._overlay.raise_()

	def grabImage(self, scale: float = 1.0) -> QImage:
		"""Render the whole view (backdrop, panes and overlay) to a `QImage`, `scale` times the widget size in pixels.
		Works offscreen, for screenshots; the view is shown first if it is not."""
		if not self.isVisible():
			self.show()
		from PySide6.QtWidgets import QApplication
		for _ in range(4):
			QApplication.processEvents()
		pixmap = self.grab()
		image = pixmap.toImage()
		want = (round(self.width() * scale), round(self.height() * scale))
		if (image.width(), image.height()) != want:
			image = image.scaled(*want, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		image.setDevicePixelRatio(1.0)
		return image

	def setBackdrop(self, source):
		"""Set the backdrop from a QImage or image path; scaled to the widget's device pixels."""
		self._source = _loadImage(source)
		self._refreshBackdrop()

	def _buildBackdrop(self) -> QImage:
		dpr = self.devicePixelRatioF()
		w = max(1, int(round(self.width() * dpr))) if self.width() > 1 else int(round(640 * dpr))
		h = max(1, int(round(self.height() * dpr))) if self.height() > 1 else int(round(400 * dpr))
		if self._source is not None:
			return self._source.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
		step = max(8, int(round(40 * dpr)))
		array = checker_grid(w, h, step, line=max(1, int(round(2 * dpr))))
		return arrayToImage(np.dstack([array, np.ones(array.shape[:2], np.float32)]))

	def _refreshBackdrop(self):
		image = self._buildBackdrop()
		self._backdrop = image
		self._cpuCache.clear()
		self._adaptStates.clear()
		self._adaptClock.clear()
		self._liveLevels.clear()
		self._staticLevels.clear()
		if self._gl is not None:
			if hasattr(self._gl, 'adaptive'):
				self._gl.adaptive = self._adaptive
			if self._adaptive:
				self._resolvePaneAdaptation()
			self._gl.setGeometry(self.rect())
			self._gl.setImage(image)
			self._gl.merge = self._merge
			self._gl.mergeDistance = self._mergeDistance
			if hasattr(self._gl, 'captureScale'):
				self._gl.captureScale = self._captureScale
			self._gl.update()
		else:
			self._cpuGround = imageToArray(image)
			self.update()

	def _changed(self):
		if self._gl is not None:
			if hasattr(self._gl, 'adaptive'):
				self._gl.adaptive = self._adaptive
			if self._adaptive:
				self._resolvePaneAdaptation()
			self._gl.merge = self._merge
			self._gl.mergeDistance = self._mergeDistance
			if hasattr(self._gl, 'captureScale'):
				self._gl.captureScale = self._captureScale
			self._gl.update()
		self.update()

	# --- hosted control faces (GPU tiers) -----------------------------------------------------------------------

	def gpuHostAvailable(self) -> bool:
		"""True when this view can draw child widgets' glass faces on its GPU layer."""
		return self._gl is not None

	def syncGlassFace(self, widget: QWidget, slot, rect, glass, radius: float = 40.0, squircle: bool = True,
	                  name: str = '', adaptive=None, adaptive_kind: str = 'regular') -> bool:
		"""Register or update a glass face for a child widget; returns False when no GPU tier is active.

		`rect` is in `widget` logical coordinates. The pane is kept mapped into view coordinates and follows the
		widget on move, resize, show/hide and stacking changes; `slot` separates shapes one widget owns (a slider
		has groove, fill and handle). The face is drawn on the GPU layer beneath the widgets.
		"""
		if self._gl is None:
			return False
		if not isinstance(glass, model.Glass):
			decoded = model.decode(glass)
			if decoded is None:
				return False
			glass = decoded
		try:
			if not self.isAncestorOf(widget):
				return False
		except RuntimeError:
			return False
		local = QRectF(rect)
		radius = float(radius)
		squircle = bool(squircle)
		name = str(name or (slot if isinstance(slot, str) else type(widget).__name__))
		visible = local.width() > 0.25 and local.height() > 0.25 and widget.isVisible() and not widget.isHidden()
		mapped = self._mapHostRect(widget, local)
		key = (_pointerKey(widget), slot)
		entry = self._hostFaces.get(key)
		changed = False
		adaptive_kind = str(adaptive_kind or 'regular')
		if entry is None:
			pane = GlassPane(mapped, glass, radius, squircle, name)
			pane.visible = visible
			pane._view = self
			pane.look = adaptive
			pane.tone = getattr(adaptive, 'tone', None)
			pane.adaptiveKind = adaptive_kind
			pane.hosted = True
			self._hostFaces[key] = {'widget': widget, 'slot': slot, 'local': local, 'pane': pane}
			self._panes.append(pane)
			self._watchHostChain(widget)
			changed = True
		else:
			self._hostFaces[key]['local'] = local
			pane = entry['pane']
			if (pane.rect != mapped or pane.style != glass or pane.radius != radius or pane.squircle != squircle
			        or pane.visible != visible or pane.name != name or pane.look != adaptive
			        or pane.adaptiveKind != adaptive_kind):
				self._cpuCache.pop(id(pane), None)
				pane.rect = mapped
				pane.style = glass
				pane.radius = radius
				pane.squircle = squircle
				pane.visible = visible
				pane.name = name
				pane.look = adaptive
				pane.tone = getattr(adaptive, 'tone', None)
				pane.adaptiveKind = adaptive_kind
				changed = True
		if changed:
			self._orderHostPanes()
			self._changed()
		self._scheduleHostPrune()
		return True

	def removeGlassFace(self, widget: QWidget, slot, *, notify: bool = True) -> bool:
		"""Remove one hosted face of `widget` (for example a slider fill that became empty)."""
		key = (_pointerKey(widget), slot)
		if key not in self._hostFaces:
			return False
		self._removeHostFaceKey(key)
		if notify:
			self._refreshHostWatches()
			self._changed()
		return True

	def removeGlassFaces(self, widget: QWidget) -> bool:
		"""Remove every hosted face of `widget`; the widget falls back to the CPU glass face."""
		widgetKey = _pointerKey(widget)
		keys = [key for key, entry in self._hostFaces.items() if key[0] == widgetKey]
		for key in keys:
			self._removeHostFaceKey(key)
		if keys:
			self._refreshHostWatches()
			self._changed()
		return bool(keys)

	def _removeHostFaceKey(self, key):
		entry = self._hostFaces.pop(key, None)
		if entry is None:
			return
		pane = entry['pane']
		pane._view = None
		try:
			self._panes.remove(pane)
		except ValueError:
			pass
		self._cpuCache.pop(id(pane), None)
		self._liveLevels.pop(id(pane), None)
		self._adaptStates.pop(id(pane), None)

	def _clearHostFaces(self):
		if not self._hostFaces and not self._hostWatched:
			return
		widgets = [entry['widget'] for entry in self._hostFaces.values()]
		for key in list(self._hostFaces):
			self._removeHostFaceKey(key)
		for watched in list(self._hostWatched.values()):
			try:
				watched.removeEventFilter(self)
			except RuntimeError:
				pass
		self._hostWatched.clear()
		for widget in widgets:
			try:
				widget.update()
			except RuntimeError:
				pass

	def _mapHostRect(self, widget: QWidget, local: QRectF) -> QRectF:
		try:
			origin = widget.mapTo(self, QPoint(0, 0))
		except RuntimeError:
			return QRectF(local)
		return QRectF(origin.x() + local.x(), origin.y() + local.y(), local.width(), local.height())

	def _watchHostChain(self, widget: QWidget):
		w = widget
		while w is not None and w is not self:
			key = _pointerKey(w)
			if key not in self._hostWatched:
				try:
					w.installEventFilter(self)
				except RuntimeError:
					break
				self._hostWatched[key] = w
			w = w.parentWidget()

	def _refreshHostWatches(self):
		wanted: dict[int, QWidget] = {}
		for entry in self._hostFaces.values():
			w = entry['widget']
			while w is not None and w is not self:
				wanted[_pointerKey(w)] = w
				w = w.parentWidget()
		for key in list(self._hostWatched):
			if key not in wanted:
				watched = self._hostWatched.pop(key)
				try:
					watched.removeEventFilter(self)
				except RuntimeError:
					pass
		for key, w in wanted.items():
			if key not in self._hostWatched:
				try:
					w.installEventFilter(self)
				except RuntimeError:
					continue
				self._hostWatched[key] = w

	def _orderHostPanes(self) -> bool:
		"""Keep user panes first, then hosted widget faces ordered parent-before-child and by stacking."""
		if not self._hostFaces:
			return False
		by_pane = {id(entry['pane']): entry for entry in self._hostFaces.values()}
		rest = [pane for pane in self._panes if id(pane) not in by_pane]
		hosted = [pane for pane in self._panes if id(pane) in by_pane]

		def orderKey(entry):
			chain = []
			w = entry['widget']
			while w is not None and w is not self:
				parent = w.parentWidget()
				if parent is None:
					break
				try:
					kids = [child for child in parent.children() if isinstance(child, QWidget)]
					index = kids.index(w)
				except (ValueError, RuntimeError):
					index = len(chain) + 1
				chain.append(index)
				w = parent
			chain.reverse()
			return (len(chain), tuple(chain))

		try:
			hosted.sort(key=lambda pane: orderKey(by_pane[id(pane)]))
		except RuntimeError:
			return False
		ordered = rest + hosted
		if [id(p) for p in ordered] != [id(p) for p in self._panes]:
			self._panes[:] = ordered
			return True
		return False

	def _syncHostFaces(self):
		if self._gl is None or not self._hostFaces:
			return
		changed = False
		drop = []
		for key, entry in list(self._hostFaces.items()):
			widget = entry['widget']
			try:
				if not self.isAncestorOf(widget):
					drop.append(key)
					continue
				local = entry['local']
				visible = (local.width() > 0.25 and local.height() > 0.25 and widget.isVisible()
				           and not widget.isHidden())
				mapped = self._mapHostRect(widget, local)
			except RuntimeError:
				drop.append(key)
				continue
			pane = entry['pane']
			if pane.rect != mapped or pane.visible != visible:
				pane.rect = mapped
				pane.visible = visible
				self._cpuCache.pop(id(pane), None)
				changed = True
		for key in drop:
			self._removeHostFaceKey(key)
			changed = True
		if changed:
			self._orderHostPanes()
			self._refreshHostWatches()
			self._changed()

	def _dropHostFacesUnder(self, watched: QWidget):
		watchedKey = _pointerKey(watched)
		keys = []
		for key, entry in list(self._hostFaces.items()):
			under = key[0] == watchedKey
			if not under:
				try:
					widget = entry['widget']
					while widget is not None:
						if _pointerKey(widget) == watchedKey:
							under = True
							break
						widget = widget.parentWidget()
				except RuntimeError:
					under = True
			if under:
				keys.append(key)
		for key in keys:
			self._removeHostFaceKey(key)
		if keys:
			self._refreshHostWatches()
			self._changed()

	def _removeHostFacesForWidget(self, widget: QWidget):
		if self.removeGlassFaces(widget):
			return True
		return False

	def _scheduleHostPrune(self):
		if self._hostFaces and not self._hostPruneTimer.isActive():
			self._hostPruneTimer.start()

	def _pruneHostFaces(self):
		if self._gl is None or not self._hostFaces:
			return
		from PySide6.QtWidgets import QAbstractItemView, QMenu, QTabBar
		drop = []
		for key, entry in list(self._hostFaces.items()):
			slot = entry['slot']
			widget = entry['widget']
			if not (isinstance(slot, tuple) and slot):
				continue
			kind = slot[0]
			try:
				if kind == 'row' and isinstance(widget, QAbstractItemView):
					viewModel = widget.model()
					row = int(slot[1])
					if viewModel is None or row < 0 or row >= viewModel.rowCount():
						drop.append(key)
						continue
					rect = widget.visualRect(viewModel.index(row, 0))
					if not rect.isValid() or not rect.intersects(widget.viewport().rect()):
						drop.append(key)
				elif kind == 'tab' and isinstance(widget, QTabBar):
					if int(slot[1]) >= widget.count():
						drop.append(key)
				elif kind == 'item' and isinstance(widget, QMenu):
					action_id = slot[1]
					if not any(id(action) == action_id for action in widget.actions()):
						drop.append(key)
			except RuntimeError:
				drop.append(key)
		if drop:
			for key in drop:
				self._removeHostFaceKey(key)
			self._refreshHostWatches()
			self._changed()

	def eventFilter(self, watched, event):
		try:
			key = _pointerKey(watched)
			known = key in self._hostWatched or any(faceKey[0] == key for faceKey in self._hostFaces)
		except Exception:
			known = False
		if not known:
			return super().eventFilter(watched, event)
		kind = event.type()
		if kind == QEvent.Type.Destroy:
			self._dropHostFacesUnder(watched)
			self._hostWatched.pop(key, None)
			return False
		if kind == QEvent.Type.DynamicPropertyChange:
			try:
				name = bytes(event.propertyName()).decode('ascii', 'ignore')
			except Exception:
				name = ''
			if name == 'glass':
				value = watched.property('glass') if isinstance(watched, QWidget) else None
				if value in (None, False, '', 'off', 'none', 'false'):
					self._removeHostFacesForWidget(watched)
				else:
					self._scheduleHostPrune()
			return False
		if kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide,
		            QEvent.Type.ParentChange, QEvent.Type.ZOrderChange, QEvent.Type.WindowStateChange,
		            QEvent.Type.LayoutRequest, QEvent.Type.Polish):
			self._syncHostFaces()
			if kind == QEvent.Type.ZOrderChange and self._orderHostPanes():
				self._changed()
			return False
		if kind in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.HoverEnter, QEvent.Type.HoverLeave,
		            QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.MouseButtonPress,
		            QEvent.Type.MouseButtonRelease, QEvent.Type.EnabledChange):
			if isinstance(watched, QWidget):
				watched.update()
		return False

	# Qt Properties so QSS `qproperty-merge: true` / Designer can set them
	def _getMerge(self) -> bool:
		return self._merge

	def _setMerge(self, value: bool):
		self._merge = bool(value)
		self._warnCpuMerge()
		self._changed()

	merge = Property(bool, _getMerge, _setMerge)

	def _getMergeDistance(self) -> float:
		return self._mergeDistance

	def _setMergeDistance(self, value: float):
		self._mergeDistance = float(value)
		self._changed()

	mergeDistance = Property(float, _getMergeDistance, _setMergeDistance)

	def _getCaptureScale(self):
		return self._captureScale

	def _setCaptureScale(self, value):
		self._captureScale = self._normaliseCaptureScale(value)
		self._changed()

	captureScale = Property(object, _getCaptureScale, _setCaptureScale)

	def _getInteractive(self) -> bool:
		return self._interactive

	def _setInteractive(self, value: bool):
		self._interactive = bool(value)

	interactive = Property(bool, _getInteractive, _setInteractive)

	# --- Qt events ----------------------------------------------------------------------------------------------

	def resizeEvent(self, event):
		super().resizeEvent(event)
		if getattr(self, '_overlay', None) is not None:
			self._overlay.setGeometry(self.rect())
			self._overlay.raise_()
		self._refreshBackdrop()

	def paintEvent(self, event):
		if self._gl is not None:
			return
		tel = self._telemetry
		if tel is not None and tel.enabled:
			started = tel.now()
			with tel.time('cpu.paint'):
				redrawn = self._paintCpu(tel)
			tel.frame(started, redrawn or (), ms=(tel.now() - started) * 1000.0)
		else:
			self._paintCpu(None)

	def _paintCpu(self, tel=None):
		if self._backdrop is None or self._cpuGround is None:
			self._refreshBackdrop()
		adapted = self._resolvePaneAdaptation() if self._adaptive else None
		painter = QPainter(self)
		painter.drawImage(QRectF(self.rect()), self._backdrop)
		dpr = self.devicePixelRatioF()
		gh, gw = self._cpuGround.shape[:2]
		viewRect = QRectF(self.rect())
		redrawn = [] if tel is not None else None
		for index, pane in enumerate(self._panes):
			if not getattr(pane, 'visible', True):
				continue
			# A pane can hang outside the view (dragged, or a window clamped smaller than its layout): render only
			# the part on the view so the CPU face never indexes outside the ground.
			r = QRectF(pane.rect).intersected(viewRect)
			if r.width() < 0.5 or r.height() < 0.5:
				continue
			style = pane.style
			if adapted is not None and id(pane) in adapted:
				style = adapted[id(pane)]
			key = (r.x(), r.y(), r.width(), r.height(), style.key(), pane.radius, pane.squircle, dpr)
			x = max(0, min(gw - 1, int(round(r.x() * dpr))))
			y = max(0, min(gh - 1, int(round(r.y() * dpr))))
			w = max(1, min(gw - x, int(round(r.width() * dpr))))
			h = max(1, min(gh - y, int(round(r.height() * dpr))))
			hit = self._cpuCache.get(id(pane))
			if hit is None or hit[0] != key:
				if tel is not None:
					with tel.time('cpu.face'):
						face = model.render(self._cpuGround, x, y, w, h, pane.radius * dpr, style, pane.squircle)
				else:
					face = model.render(self._cpuGround, x, y, w, h, pane.radius * dpr, style, pane.squircle)
				hit = (key, arrayToImage(face))
				self._cpuCache[id(pane)] = hit
			img = hit[1]
			spad = model.shadowPad(style, min(w, h)) / dpr if img.width() > w or img.height() > h else 0.0
			painter.drawImage(QRectF(r.x() - spad, r.y() - spad, img.width() / dpr, img.height() / dpr), img)
			if redrawn is not None:
				redrawn.append(getattr(pane, 'name', '') or f'pane-{index}')
		painter.end()
		return redrawn

	def _paneAt(self, pos: QPointF):
		for pane in reversed(self._panes):
			if pane.rect.contains(pos):
				return pane
		return None

	def mousePressEvent(self, event):
		if self._interactive and event.button() == Qt.MouseButton.LeftButton:
			pos = event.position()
			pane = self._paneAt(pos)
			if pane is not None:
				self._drag = (pane, pos - pane.rect.topLeft(), id(pane))
				event.accept()
				return
		super().mousePressEvent(event)

	def mouseMoveEvent(self, event):
		if self._drag is not None:
			pane, offset, pid = self._drag
			pane.rect.moveTo(event.position() - offset)
			self._cpuCache.pop(pid, None)
			self._changed()
			self.paneMoved.emit(pane)
			event.accept()
			return
		super().mouseMoveEvent(event)

	def mouseReleaseEvent(self, event):
		if self._drag is not None:
			self._drag = None
			event.accept()
			return
		super().mouseReleaseEvent(event)


class GlassSurface(GlassView):
	"""A `GlassView` set up as a GPU control surface: child controls draw their glass faces on the GPU layer.

	With a GPU tier active (the RHI tier on macOS, the OpenGL fallback elsewhere) `GlassStyle` sees the surface
	above a control, registers the control's face as a `GlassPane` in view coordinates and skips the CPU face, so
	the control only paints its text, icons and states over the GPU glass. When no GPU tier is available the
	controls fall back to the CPU `GlassStyle` faces. Panes are not mouse-draggable by default. Top-level menus,
	dialogs and tooltips are separate windows and keep their CPU faces. Pass `adaptive=True` to resolve control ink
	and pane tone from the backdrop and have GPU faces consume the adapted look (off by default).
	"""

	def __init__(self, backdrop=None, parent=None, *, use_gpu: bool = True, gpu_tier: str | None = None,
	             merge: bool = False, merge_distance: float = 80.0, interactive: bool = False,
	             adaptive: bool = False, telemetry=None, capture_scale: float | str = 'full'):
		super().__init__(backdrop, parent, use_gpu=use_gpu, merge=merge, merge_distance=merge_distance,
		                 interactive=interactive, gpu_tier=gpu_tier, adaptive=adaptive, telemetry=telemetry,
		                 capture_scale=capture_scale)
