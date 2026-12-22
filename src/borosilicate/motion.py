"""Motion and interaction physics for the glass controls.

Everything here is plain Python with no Qt import, so the same numbers drive the widgets and can be stepped by tests
without a display. The damped springs are analytic (no integration drift), the press feel, switch and slider lift,
segmented selection, menu morph curves, dialog swell and sheet drag follow the measured control reference.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

__all__ = (
	'Spring', 'PressFeel', 'POINTER', 'TOUCH', 'PressPhysics', 'SwitchPhysics', 'SliderPhysics', 'SegmentPhysics',
	'MenuMorph', 'DialogMotion', 'SheetPhysics', 'DEFAULT_FEEL', 'SWITCH_TRAVEL', 'spring_curve', 'band',
	'REDUCED_MOTION', 'set_reduced_motion', 'prefers_reduced_motion', 'MENU_FALL', 'MENU_INSET', 'MENU_TILT',
	'SIZES', 'sizeTokens', 'SIZE_ALIASES', 'BUTTON_SHAPES', 'AUTO_CAPSULE_MIN_HEIGHT', 'normalizeButtonShape',
	'resolveButtonShape',
	'POINTER_PRESS', 'TOUCH_PRESS', 'KEY_HELD', 'HOLD', 'DRAG_THRESHOLD', 'SWITCH_DRAG',
)

#: Press feel: how much longer side growth in pixels, and [stiffness, damping] for press and release.
@dataclass(frozen=True)
class PressFeel:
	grow: float
	press: tuple[float, float]
	release: tuple[float, float]


POINTER = PressFeel(6.0, (417.6, 29.2), (230.0, 23.7))
TOUCH = PressFeel(15.0, (515.0, 27.3), (250.0, 11.8))
DEFAULT_FEEL = POINTER
POINTER_PRESS = POINTER.press
TOUCH_PRESS = TOUCH.press
KEY_HELD = 120.0
HOLD = 150.0
DRAG_THRESHOLD = 6.0
SWITCH_DRAG = 4.0
SWITCH_SWIPE = 10.0
SWITCH_OVERSHOOT = 22.0
SWITCH_POSITION = (1000.0, 80.0)
SWITCH_COLOR = (1000.0, 80.0)
SWITCH_LIFT = (2000.0, 80.0)
SLIDER_LIFT = (2000.0, 80.0)
SEGMENT_REST = (1024.0, 58.9, 676.0, 47.8)
SEGMENT_DRAG = (2500.0, 94.0, 576.0, 44.2)
MENU_OPEN = (600.0, 46.0)
MENU_CLOSE = (121.0, 15.4)
DIALOG_OPEN = (520.0, 42.0)
DIALOG_CLOSE = (900.0, 60.0)
DIALOG_SCALE = 0.92
SHEET_SETTLE = (380.0, 39.0)
SHEET_THROWN = (380.0, 31.0)
SHEET_CLOSE = 0.25
SHEET_FLICK = 0.4
SHEET_SLOP = 4.0
SHEET_SCROLL_LOCK = 100.0

#: Sizes shared by controls (mini 24, sm 28, md 32, lg 40, xl 52): height, horizontal padding, font pixels.
SIZES = {
	'mini': (24.0, 10.0, 12.0),
	'sm': (28.0, 12.0, 13.0),
	'md': (32.0, 14.0, 13.0),
	'lg': (40.0, 16.0, 14.0),
	'xl': (52.0, 22.0, 16.0),
}
#: Names accepted by `sizeTokens` and `setSize` in addition to the short keys above.
SIZE_ALIASES = {
	'extra-large': 'xl', 'extra_large': 'xl', 'extralarge': 'xl', 'extra large': 'xl',
	'small': 'sm', 'regular': 'md', 'large': 'lg',
}
#: Button border shapes; `automatic` resolves from size (rounded to regular, capsule from large).
BUTTON_SHAPES = ('automatic', 'capsule', 'rounded', 'rounded-4', 'circle')
#: Buttons at or above this height default to a capsule under the automatic shape rule.
AUTO_CAPSULE_MIN_HEIGHT = 40.0
#: Typical height used when a control has no explicit size.
DEFAULT_SIZE = 40.0


def _sizeKey(size) -> str:
	key = str(size).casefold().strip()
	return SIZE_ALIASES.get(key, key)


def sizeTokens(size) -> tuple[float, float, float]:
	"""(height, padding, font) for a named size or numeric height; `None` gives the default control size."""
	if size is None:
		return DEFAULT_SIZE, 16.0, 14.0
	if isinstance(size, str):
		try:
			return SIZES[_sizeKey(size)]
		except KeyError:
			raise ValueError(f'unknown control size {size!r}; use {", ".join(SIZES)}') from None
	height = float(size)
	if height <= 0:
		raise ValueError('control size must be above 0')
	if height <= 29:
		return height, 12.0, 13.0
	if height <= 36:
		return height, 14.0, 13.0
	if height < 48:
		return height, 16.0, 14.0
	return height, 22.0, 16.0


def normalizeButtonShape(shape) -> str:
	"""The canonical shape name (`automatic`, `capsule`, `rounded`, `rounded-4` or `circle`)."""
	if shape is None or shape == '':
		return 'automatic'
	key = str(shape).casefold().strip().replace('_', '-')
	aliases = {
		'rounded-rectangle': 'rounded', 'roundedrectangle': 'rounded', 'rectangle': 'rounded', 'rect': 'rounded',
		'rounded4': 'rounded-4', 'radius-4': 'rounded-4', 'radius4': 'rounded-4', 'rounded-4px': 'rounded-4',
	}
	key = aliases.get(key, key)
	if key not in BUTTON_SHAPES:
		raise ValueError(f'unknown button shape {shape!r}; use {", ".join(BUTTON_SHAPES)}')
	return key


def resolveButtonShape(shape, size=None, height: float | None = None, *, symbol_only: bool = False) -> str:
	"""Resolve a button border shape name.

	`automatic` keeps a rounded rectangle through the regular size and turns into a capsule from the large
	size (`lg`/`xl`, 40 px and up); an explicitly chosen `symbol_only` button becomes a circle. Explicit
	`capsule`, `rounded`, `rounded-4` and `circle` are returned unchanged.
	"""
	key = normalizeButtonShape(shape)
	if key != 'automatic':
		return key
	if symbol_only:
		return 'circle'
	if height is None and isinstance(size, str):
		key_name = _sizeKey(size)
		if key_name in SIZES:
			height = SIZES[key_name][0]
	if height is None:
		height = DEFAULT_SIZE
	return 'capsule' if float(height) >= AUTO_CAPSULE_MIN_HEIGHT else 'rounded'


#: Reduced motion snaps every spring to its target at once.
REDUCED_MOTION = False


def set_reduced_motion(enabled: bool) -> None:
	global REDUCED_MOTION
	REDUCED_MOTION = bool(enabled)


def prefers_reduced_motion() -> bool:
	return REDUCED_MOTION


class Spring:
	"""An analytic damped spring tracking a target.

	`set()` starts toward a new target, optionally with an initial velocity (px/s) or instant. `step(dt)` advances
	by at most 0.1 s and snaps to rest when the value is within 1e-4 and velocity within 1e-3 of the target.
	"""

	__slots__ = ('value', 'target', 'velocity', 'stiffness', 'damping', '_since')

	def __init__(self, value: float = 0.0, stiffness: float = 1000.0, damping: float = 80.0):
		self.value = float(value)
		self.target = float(value)
		self.velocity = 0.0
		self.stiffness = float(stiffness)
		self.damping = float(damping)
		self._since = 0.0

	def tune(self, stiffness: float, damping: float) -> None:
		self.stiffness = float(stiffness)
		self.damping = float(damping)

	def set(self, target: float, instant: bool = False, velocity: float | None = None) -> None:
		self.target = float(target)
		if velocity is not None:
			self.velocity = float(velocity)
		if instant or REDUCED_MOTION:
			self.value = self.target
			self.velocity = 0.0

	def stop(self) -> None:
		self.value = self.target
		self.velocity = 0.0

	@property
	def settled(self) -> bool:
		return abs(self.value - self.target) < 1e-4 and abs(self.velocity) < 1e-3

	def advance(self, dt: float) -> float:
		dt = min(0.1, max(0.0, float(dt)))
		if self.settled:
			self.value = self.target
			self.velocity = 0.0
			return self.value
		x = self.value - self.target
		v = self.velocity
		half = self.damping / 2.0
		discriminant = half * half - self.stiffness
		if abs(discriminant) < 1e-4:
			decay = math.exp(-half * dt)
			b = v + half * x
			self.value = self.target + decay * (x + b * dt)
			self.velocity = decay * (v - half * b * dt)
		elif discriminant > 0:
			root = math.sqrt(discriminant)
			r1 = -half + root
			r2 = -half - root
			a = (v - r2 * x) / (r1 - r2)
			b = x - a
			self.value = self.target + a * math.exp(r1 * dt) + b * math.exp(r2 * dt)
			self.velocity = a * r1 * math.exp(r1 * dt) + b * r2 * math.exp(r2 * dt)
		else:
			omega = math.sqrt(-discriminant)
			decay = math.exp(-half * dt)
			cos = math.cos(omega * dt)
			sin = math.sin(omega * dt)
			self.value = self.target + decay * (x * cos + ((v + half * x) / omega) * sin)
			self.velocity = decay * (v * cos - ((half * v + self.stiffness * x) / omega) * sin)
		self._since += dt
		if abs(self.value - self.target) < 1e-4 and abs(self.velocity) < 1e-3:
			self.value = self.target
			self.velocity = 0.0
		return self.value

	step = advance


def clamp01(value: float) -> float:
	return 0.0 if value < 0.0 else 1.0 if value > 1.0 else float(value)


def unit(value: float) -> float:
	return clamp01(value)


class PressPhysics:
	"""Press growth, drag stretch and pointer light for a control."""

	def __init__(self, feel: PressFeel = POINTER):
		self.feel = feel
		self.values = [1.0, 1.0, 0.0, 0.0]
		release = feel.release
		self.springs = [Spring(initial, *release) for initial in self.values]
		self.light = (50.0, 50.0)
		self.pressed = False
		self.pointer_id = None
		self.start = (0.0, 0.0)
		self.box = (1.0, 1.0)
		self.stretches = True
		self.touch = False
		self._key_start = None
		self._key_release_at = None
		self._key_active = False

	def _target(self, target, feel: PressFeel) -> None:
		for spring, value in zip(self.springs, target):
			spring.tune(*feel.press)
			spring.set(value)
		# Keep the current value while the target changes; the springs carry it there on the next steps.

	def _release(self, feel: PressFeel) -> None:
		for spring in self.springs:
			spring.tune(*feel.release)
			spring.set(1.0 if spring is self.springs[0] or spring is self.springs[1] else 0.0)

	def _track(self, x: float, y: float) -> None:
		w, h = self.box
		left, top = self.start
		start_x, start_y = self._origin
		if w > 0 and h > 0:
			self.light = (clamp01((x - left) / w) * 100.0, clamp01((y - top) / h) * 100.0)
		feel = self.feel
		base = 1.0 + feel.grow / max(w, h)
		aspect = w / h if h else 1.0
		dx = (x - start_x) / aspect if aspect else 0.0
		dy = y - start_y
		length = math.hypot(dx, dy)
		if not length or not self.stretches:
			self._target((base, base, 0.0, 0.0), feel)
			return
		nx, ny = dx / length, dy / length
		rubber = 1.0 - 1.0 / (1.0 + length / h / (5.0 * aspect)) if h and aspect else 0.0
		stretch = 1.0 + (6.0 / h) * rubber * abs(abs(nx) - abs(ny)) if h else 1.0
		horizontal = abs(nx) > abs(ny)
		self._target((base * (stretch if horizontal else 1.0 / stretch),
					  base * (1.0 / stretch if horizontal else stretch),
					  nx * 8.0 * rubber, ny * 8.0 * rubber), feel)

	_origin = (0.0, 0.0)

	def down(self, x: float, y: float, width: float, height: float, *, touch: bool = False, stretches: bool = True,
			 enabled: bool = True, pointer_id=1, left: float = 0.0, top: float = 0.0) -> bool:
		if not enabled or self.pressed or self._key_active or width <= 0 or height <= 0:
			return False
		self.feel = TOUCH if touch else POINTER
		self.pointer_id = pointer_id
		self.touch = bool(touch)
		self.stretches = bool(stretches)
		self.box = (float(width), float(height))
		self.start = (float(left), float(top))
		self._origin = (float(x), float(y))
		self.pressed = True
		self.light = (clamp01((x - left) / width) * 100.0, clamp01((y - top) / height) * 100.0)
		self._track(x, y)
		return True

	def move(self, x: float, y: float) -> None:
		if self.pressed:
			self._track(x, y)

	def up(self) -> None:
		if not self.pressed:
			return
		self.pressed = False
		self.pointer_id = None
		self._release(self.feel)

	cancel = up

	def key_down(self, width: float = 100.0, height: float = 32.0, light=(50.0, 50.0), enabled: bool = True,
				 now_ms: float = 0.0) -> bool:
		if not enabled or self.pressed or self._key_active or width <= 0 or height <= 0:
			return False
		self.feel = POINTER
		self.light = tuple(light)
		grown = 1.0 + POINTER.grow / max(width, height, 1.0)
		self._target((grown, grown, 0.0, 0.0), POINTER)
		self._key_active = True
		self._key_start = float(now_ms)
		self._key_release_at = None
		return True

	def key_up(self, now_ms: float) -> None:
		if not self._key_active:
			return
		elapsed = max(0.0, float(now_ms) - (self._key_start or 0.0))
		self._key_release_at = float(now_ms) + max(0.0, KEY_HELD - elapsed)

	def _tick_key(self, now_ms: float | None) -> None:
		if self._key_release_at is not None and now_ms is not None and now_ms >= self._key_release_at:
			self._key_active = False
			self._key_release_at = None
			self._release(POINTER)

	@property
	def key_active(self) -> bool:
		return self._key_active

	@property
	def settled(self) -> bool:
		return all(spring.settled for spring in self.springs)

	@property
	def transform(self) -> tuple:
		return tuple(float(v) for v in self.values)

	@property
	def scale(self) -> tuple[float, float]:
		return self.values[0], self.values[1]

	@property
	def translate(self) -> tuple[float, float]:
		return self.values[2], self.values[3]

	def step(self, dt: float = 1.0 / 60.0, now_ms: float | None = None) -> tuple[float, float, float, float]:
		if self._key_active and self._key_start is None:
			self._key_start = 0.0
		self._tick_key(now_ms)
		for spring in self.springs:
			spring.advance(dt)
		self.values = [spring.value for spring in self.springs]
		return self.transform

	advance = step


class SwitchPhysics:
	"""Track position, colour fill and thumb lift for a switch, including drag and swipe cancellation."""

	def __init__(self, checked: bool = False, travel: float = 22.0):
		self.checked = bool(checked)
		self.travel = float(travel)
		initial = 1.0 if checked else 0.0
		self.position = Spring(initial, *SWITCH_POSITION)
		self.color = Spring(initial, *SWITCH_COLOR)
		self.lift = Spring(0.0, *SWITCH_LIFT)
		self.gesture = None
		self.light = (50.0, 50.0)
		self.ignore_click = False

	def _hold_light(self, width: float, height: float, left: float, top: float, x: float, y: float) -> None:
		if width > 0 and height > 0:
			self.light = (clamp01((x - left) / width) * 100.0, clamp01((y - top) / height) * 100.0)

	def set_checked(self, checked: bool, instant: bool = False) -> None:
		self.checked = bool(checked)
		target = 1.0 if self.checked else 0.0
		self.position.set(target, instant)
		self.color.set(target, instant)

	def down(self, x: float, y: float, now: float = 0.0, *, pointer_id=1, width: float = 52.0, height: float = 30.0,
			 left: float = 0.0, top: float = 0.0, enabled: bool = True) -> bool:
		if not enabled or self.gesture is not None:
			return False
		self.gesture = {'id': pointer_id, 'x': float(x), 'y': float(y), 'from': 1.0 if self.checked else 0.0,
						'moved': False, 'at': float(now), 'box': (left, top, width, height), 'scale': 1.0}
		self.ignore_click = False
		self._hold_light(width, height, left, top, x, y)
		self.lift.set(1.0)
		return True

	def move(self, x: float, y: float, now: float = 0.0) -> str | None:
		g = self.gesture
		if g is None:
			return None
		dx = x - g['x']
		dy = abs(y - g['y'])
		if not g['moved'] and dy > SWITCH_SWIPE and dy > abs(dx) + 4.0:
			self.gesture = None
			self.ignore_click = True
			self.lift.set(0.0)
			self.position.set(1.0 if self.checked else 0.0)
			self.color.set(1.0 if self.checked else 0.0)
			return 'cancel'
		if not g['moved'] and abs(dx) < SWITCH_DRAG:
			return None
		g['moved'] = True
		value = g['from'] + dx / max(1.0, self.travel)
		overshoot = value if value < 0.0 else value - 1.0 if value > 1.0 else 0.0
		self.position.set(unit(value) + overshoot / SWITCH_OVERSHOOT)
		self.color.set(1.0 if value > 0.5 else 0.0)
		left, top, width, height = g['box']
		self._hold_light(width, height, left, top, x, y)
		return value

	def up(self, x: float, y: float) -> bool | None:
		g = self.gesture
		if g is None:
			return None
		self.gesture = None
		self.ignore_click = True
		value = g['from'] + (x - g['x']) / max(1.0, self.travel)
		left, top, width, height = g['box']
		near = top - 24.0 <= y <= top + height + 24.0
		if g['moved']:
			result = value > 0.5
		elif near:
			result = not self.checked
		else:
			result = None
		self.lift.set(0.0)
		self.settle(result)
		return result

	def cancel(self) -> None:
		if self.gesture is None:
			return
		self.gesture = None
		self.ignore_click = True
		self.lift.set(0.0)
		self.settle(None)

	def settle(self, result: bool | None) -> None:
		if result is None:
			result = self.checked
		self.checked = bool(result)
		target = 1.0 if self.checked else 0.0
		self.position.set(target)
		self.color.set(target)
		self.lift.set(0.0)

	def tap(self) -> bool:
		self.set_checked(not self.checked)
		return self.checked

	@property
	def x(self) -> float:
		return self.position.value * self.travel

	@property
	def fill(self) -> float:
		return unit(self.color.value)

	@property
	def thumb_scale(self) -> float:
		return 0.65 + 0.25 * self.lift.value

	@property
	def face_opacity(self) -> float:
		return 1.0 - 0.85 * unit(self.lift.value)

	def step(self, dt: float = 1.0 / 60.0) -> None:
		self.position.advance(dt)
		self.color.advance(dt)
		self.lift.advance(dt)

	advance = step


class SliderPhysics:
	"""Slider thumb lift: scale 0.6 to 1 and face fade while held."""

	def __init__(self):
		self.lift = Spring(0.0, *SLIDER_LIFT)

	def down(self, enabled: bool = True) -> bool:
		if not enabled:
			return False
		self.lift.set(1.0)
		return True

	def up(self) -> None:
		self.lift.set(0.0)

	def step(self, dt: float = 1.0 / 60.0) -> None:
		self.lift.advance(dt)

	advance = step

	@property
	def value(self) -> float:
		return self.lift.value

	@property
	def thumb_scale(self) -> float:
		return 0.6 + 0.4 * self.lift.value

	@property
	def face_opacity(self) -> float:
		return 1.0 - 0.95 * unit(self.lift.value)


class SegmentPhysics:
	"""Shared selection engine for segmented controls and tab bars."""

	def __init__(self, count: int = 1, slot: float = 1.0, active: int = 0, *, drag: bool = True,
				 grow_x: float = 27.0, grow_y: float = 20.0):
		self.count = max(1, int(count))
		self.slot = max(1.0, float(slot))
		self.active = max(0, min(int(active), self.count - 1))
		self.drag_enabled = drag
		self.grow_x = float(grow_x)
		self.grow_y = float(grow_y)
		self.x = Spring(self.active * self.slot, *SEGMENT_REST[:2])
		self.lift = Spring(0.0, *SEGMENT_REST[2:])
		self.gesture = None
		self.dragging = False

	def set_count(self, count: int, slot: float | None = None, active: int | None = None, instant: bool = True) -> None:
		self.count = max(1, int(count))
		if slot is not None:
			self.slot = max(1.0, float(slot))
		if active is not None:
			self.active = max(0, min(int(active), self.count - 1))
		else:
			self.active = max(0, min(self.active, self.count - 1))
		self._rest_tune()
		self.x.set(self.active * self.slot, instant)
		self.lift.set(0.0, instant)

	def _rest_tune(self) -> None:
		self.x.tune(SEGMENT_REST[0], SEGMENT_REST[1])
		self.lift.tune(SEGMENT_REST[2], SEGMENT_REST[3])

	def _drag_tune(self) -> None:
		self.x.tune(SEGMENT_DRAG[0], SEGMENT_DRAG[1])
		self.lift.tune(SEGMENT_DRAG[2], SEGMENT_DRAG[3])

	def set_active(self, index: int, instant: bool = False) -> None:
		if self.gesture is not None:
			return
		self.active = max(0, min(int(index), self.count - 1))
		self._rest_tune()
		self.x.set(self.active * self.slot, instant)
		self.lift.set(0.0, instant)

	def down(self, index: int, x: float, now: float = 0.0, pointer_id=1) -> None:
		index = max(0, min(int(index), self.count - 1))
		anchor = index * self.slot
		self.gesture = {'id': pointer_id, 'x': float(x), 'anchor': anchor, 'moved': False, 'at': float(now)}
		self.dragging = False
		self._rest_tune()
		self.x.set(anchor)
		self.lift.set(1.0)

	def _position(self, x: float) -> float:
		g = self.gesture
		if g is None:
			return self.x.value
		return max(0.0, min(self.slot * (self.count - 1), g['anchor'] + (x - g['x'])))

	def move(self, x: float) -> bool:
		g = self.gesture
		if g is None:
			return False
		if not g['moved'] and abs(x - g['x']) > DRAG_THRESHOLD:
			g['moved'] = True
			self.dragging = True
		if g['moved'] and self.drag_enabled:
			self._drag_tune()
			self.x.set(self._position(x))
			self.lift.set(1.0)
		return g['moved']

	def up(self, x: float, near: bool = True) -> int | None:
		g = self.gesture
		if g is None:
			return None
		position = self._position(x)
		self.gesture = None
		self.dragging = False
		index = int(round(position / self.slot))
		index = max(0, min(index, self.count - 1))
		moved = g['moved']
		self._rest_tune()
		self.lift.set(0.0)
		if moved or near:
			self.active = index
			self.x.set(index * self.slot)
			return index
		self.x.set(self.active * self.slot)
		return None

	def cancel(self) -> None:
		self.gesture = None
		self.dragging = False
		self._rest_tune()
		self.x.set(self.active * self.slot)
		self.lift.set(0.0)

	def hold(self, amount: float, index: int | None = None) -> None:
		at = self.active if index is None else int(index)
		off = (at + (at and -1 or 1) * amount / 2.0) * self.slot
		self.x.set(off, True)
		self.lift.set(amount, True)

	def keyboard(self, key: str, current: int) -> int | None:
		if key == 'Home':
			return 0
		if key == 'End':
			return self.count - 1
		if key == 'Left':
			return (current - 1) % self.count
		if key == 'Right':
			return (current + 1) % self.count
		return None

	@property
	def position(self) -> float:
		return self.x.value

	@property
	def lift_value(self) -> float:
		return self.lift.value

	def lens_scale(self, width: float, height: float) -> tuple[float, float]:
		lift = max(0.0, self.lift.value)
		return (1.0 + (self.grow_x / max(1.0, width)) * lift,
				1.0 + (self.grow_y / max(1.0, height)) * lift)

	def step(self, dt: float = 1.0 / 60.0) -> None:
		self.x.advance(dt)
		self.lift.advance(dt)

	advance = step


# --- menu morph -----------------------------------------------------------------------------------------------

#: Curves read frame by frame off an opening menu, a twentieth at a time.
MENU_FALL = (0.0, 0.02, 0.07, 0.13, 0.21, 0.3, 0.38, 0.47, 0.56, 0.65, 0.73, 0.82, 0.89, 0.95, 0.99, 1.0, 0.98, 0.92, 0.78, 0.5, 0.0)
MENU_INSET = (0.0, 0.07, 0.24, 0.46, 0.69, 0.88, 1.0, 0.98, 0.89, 0.8, 0.72, 0.64, 0.57, 0.52, 0.42, 0.31, 0.21, 0.1, 0.0, 0.0, 0.0)
MENU_TILT = (0.0, 0.4, 0.8, 4.5, 9.5, 11.1, 10.1, 8.4, 6.8, 4.9, 2.9, 1.9, 1.1, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def spring_curve(points, at: float) -> float:
	at = clamp01(at)
	if len(points) < 2:
		return float(points[0]) if points else 0.0
	index = min(len(points) - 2, int(math.floor(at * (len(points) - 1))))
	fraction = at * (len(points) - 1) - index
	return float(points[index] + (points[index + 1] - points[index]) * fraction)


class MenuMorph:
	"""Capsule-to-card morph of a menu opened from a trigger."""

	curves = {'fall': MENU_FALL, 'inset': MENU_INSET, 'tilt': MENU_TILT}

	def __init__(self):
		self.spring = Spring(0.0, *MENU_OPEN)
		self.leaving = False
		self.closed = True

	def open(self, instant: bool = False) -> None:
		self.leaving = False
		self.closed = False
		self.spring.tune(*MENU_OPEN)
		self.spring.set(1.0, instant)

	def close(self, instant: bool = False) -> None:
		self.leaving = True
		self.spring.tune(*MENU_CLOSE)
		self.spring.set(0.0, instant)

	def step(self, dt: float = 1.0 / 60.0) -> float:
		self.spring.advance(dt)
		if self.leaving and self.spring.value <= 0.0:
			self.closed = True
		return self.spring.value

	advance = step

	@property
	def progress(self) -> float:
		return self.spring.value

	@property
	def settled(self) -> bool:
		return self.spring.settled

	def layout(self, from_width: float, from_height: float, to_width: float, to_height: float, radius: float = 14.0,
			   trailing: bool = True, up: bool = False) -> dict:
		"""Geometry and opacity at the current spring value for a trigger box and the opened card box."""
		t = clamp01(self.spring.value)
		settled = t >= 1.0
		fw, fh = float(from_width), float(from_height)
		tw, th = float(to_width), float(to_height)
		dip = math.sin((math.pi * t) / 0.4) ** 2 if t < 0.4 else 0.0
		grown = clamp01((t - 0.27) / 0.73) ** 1.45
		width = fw * (1.0 - 0.32 * dip) + (tw - fw) * grown
		drop = min(1.85 * fh, 0.3 * max(0.0, th - fh))
		fall = drop * spring_curve(MENU_FALL, t)
		tall = min(width * (1.0 + 0.45 * clamp01(t / 0.18) * clamp01((0.9 - t) / 0.4)), th - fall)
		height = max(fh * (1.0 - 0.2 * dip) + (th - fh) * grown, tall)
		if trailing:
			left = tw - width - 0.41 * fw * spring_curve(MENU_INSET, t)
		else:
			left = 0.41 * fw * spring_curve(MENU_INSET, t)
		top = th - fall - height if up else fall
		side = (1 if trailing else -1) * (-1 if up else 1)
		lean = side * spring_curve(MENU_TILT, t)
		round_ = min(width, height) / 2.0
		corner = round_ + (radius - round_) * clamp01((t - 0.9) / 0.09) ** 2
		lean_max = max(MENU_TILT) or 1.0
		egg = spring_curve(MENU_TILT, t) / lean_max
		head = corner + ((0.38 if up else 0.62) * height - corner) * egg
		foot = corner + ((0.62 if up else 0.38) * height - corner) * egg
		x = left + width / 2.0
		y = top + height / 2.0
		scale = min(1.0, (1.3 * width) / tw) if tw else 1.0
		across = left + (width - tw * scale) / 2.0
		start = top + height - th * scale if up else top
		hidden = max(0.0, th - height / scale)
		content_opacity = clamp01((t - 0.55) / 0.45) if self.leaving else clamp01((t - 0.3) / 0.4)
		glyph_opacity = 1.0 - clamp01((t - 0.06) / 0.16)
		glyph_blur = 5.0 * clamp01(t / 0.2)
		content_filter = 0.0 if (settled or t < 0.3) else 6.0 * (1.0 - grown)
		clip_top = hidden if up else 0.0
		clip_bottom = 0.0 if up else hidden
		clip_right = tw - (left + width - across) / scale
		clip_left = (left - across) / scale
		return {
			'width': width, 'height': height, 'left': left, 'top': top, 'lean': lean, 'corner': corner,
			'corners': (corner, head, foot), 'x': x, 'y': y, 'opacity': clamp01(t / 0.08),
			'glyph_opacity': glyph_opacity, 'glyph_blur': glyph_blur, 'content_opacity': content_opacity,
			'content_scale': scale, 'content_filter': content_filter,
			'clip': (clip_top, clip_right, clip_bottom, clip_left), 'settled': settled,
			'landed': clamp01((t - 0.9) / 0.09) ** 2, 'fall': fall, 'inset': spring_curve(MENU_INSET, t),
			'tilt': spring_curve(MENU_TILT, t),
		}


class DialogMotion:
	"""Dialog swell: scale 0.92 to 1, opacity over the first 0.6 of the spring, scrim follows."""

	def __init__(self):
		self.spring = Spring(0.0, *DIALOG_OPEN)
		self.leaving = False
		self.gone = False

	def open(self, instant: bool = False) -> None:
		self.leaving = False
		self.gone = False
		self.spring.tune(*DIALOG_OPEN)
		self.spring.set(1.0, instant)

	def close(self, instant: bool = False) -> None:
		self.leaving = True
		self.spring.tune(*DIALOG_CLOSE)
		self.spring.set(0.0, instant)

	def step(self, dt: float = 1.0 / 60.0) -> float:
		self.spring.advance(dt)
		if self.leaving and self.spring.value < 0.02:
			self.gone = True
		return self.spring.value

	advance = step

	@property
	def value(self) -> float:
		return self.spring.value

	@property
	def scale(self) -> float:
		t = self.spring.value
		return DIALOG_SCALE + (1.0 - DIALOG_SCALE) * t if t != 1.0 else 1.0

	@property
	def opacity(self) -> float:
		return clamp01(self.spring.value / 0.6)

	@property
	def scrim_opacity(self) -> float:
		return clamp01(self.spring.value)


class SheetPhysics:
	"""Draggable sheet between snap heights with rubber banding, flick and close threshold."""

	def __init__(self, snap_heights, container_height: float, panel_height: float, panel_top: float = 0.0,
				 active: int | None = None, dismissible: bool = True, fade_from_index: int | None = None):
		self.container_height = max(1.0, float(container_height))
		self.panel_height = max(1.0, float(panel_height))
		self.panel_top = float(panel_top)
		heights = [float(h) for h in snap_heights] or [self.panel_height]
		self.heights = heights
		self.rests = [max(0.0, self.panel_height - visible) for visible in heights]
		self.closed = self.container_height - self.panel_top + 48.0
		self.active = len(self.rests) - 1 if active is None else max(0, min(int(active), len(self.rests) - 1))
		self.dismissible = bool(dismissible)
		self.fade_from_index = fade_from_index
		self.spring = Spring(self.closed, *SHEET_SETTLE)
		self.drag = None
		self.trail: list[tuple[float, float]] = []
		self.leaving = False
		self.gone = False
		self.scrolled_at = -math.inf
		self.light = 0.0

	def update_layout(self, snap_heights=None, container_height: float | None = None, panel_height: float | None = None,
					  panel_top: float | None = None) -> None:
		if snap_heights is not None:
			self.heights = [float(h) for h in snap_heights] or [self.panel_height]
		if container_height is not None:
			self.container_height = max(1.0, float(container_height))
		if panel_height is not None:
			self.panel_height = max(1.0, float(panel_height))
		if panel_top is not None:
			self.panel_top = float(panel_top)
		self.rests = [max(0.0, self.panel_height - visible) for visible in self.heights]
		self.closed = self.container_height - self.panel_top + 48.0
		self.active = min(self.active, len(self.rests) - 1)

	@property
	def top_rest(self) -> float:
		return min(self.rests)

	@property
	def low_rest(self) -> float:
		return self.rests[0]

	def _settle_tune(self) -> None:
		self.spring.tune(*SHEET_SETTLE)

	def _thrown_tune(self) -> None:
		self.spring.tune(*SHEET_THROWN)

	def open(self, instant: bool = False) -> None:
		self.leaving = False
		self.gone = False
		self._settle_tune()
		self.spring.set(self.rests[self.active], instant)

	def close(self, instant: bool = False, velocity: float | None = None) -> None:
		self.leaving = True
		self._settle_tune()
		self.spring.set(self.closed, instant, velocity)

	def set_active(self, index: int, instant: bool = False) -> None:
		self.active = max(0, min(int(index), len(self.rests) - 1))
		self._settle_tune()
		self.spring.set(self.rests[self.active], instant)

	def next(self) -> int:
		if self.leaving or len(self.rests) < 2:
			return self.active
		self.active = (self.active + 1) % len(self.rests)
		self.set_active(self.active)
		return self.active

	def down(self, x: float, y: float, time_ms: float = 0.0, pointer_id=1, *, scrolls=None, scroll_lock: bool = True) -> bool:
		if self.gone:
			return False
		self.drag = {'id': pointer_id, 'start': float(y), 'from': self.spring.value, 'held': False,
					 'time': float(time_ms), 'scrolls': list(scrolls or []), 'claimed': False}
		self.trail = []
		return True

	def claim(self, y: float, time_ms: float = 0.0) -> bool:
		d = self.drag
		if d is None:
			return False
		if d['held']:
			return True
		by = y - d['start']
		if abs(by) < SHEET_SLOP:
			return False
		if d['scrolls']:
			down = by > 0 and all(box <= 0.0 for box in d['scrolls']) and (time_ms - self.scrolled_at) > SHEET_SCROLL_LOCK
			if not down:
				self.drag = None
				return False
		d['held'] = True
		d['claimed'] = True
		d['start'] += math.copysign(SHEET_SLOP, by)
		d['from'] = self.spring.value
		self.spring.stop()
		if self.leaving:
			self.leaving = False
		return True

	@staticmethod
	def band(past: float, room: float) -> float:
		"""Rubber resistance past an end: follows at a falling share of the drag."""
		if room <= 0:
			return 0.0
		return (1.0 - 1.0 / ((past * 0.55) / room + 1.0)) * room

	def move(self, y: float, time_ms: float = 0.0) -> float | None:
		d = self.drag
		if d is None or not self.claim(y, time_ms):
			return None
		top = self.rests[-1]
		low = self.rests[0]
		room = max(1.0, self.panel_height)
		next_y = d['from'] + y - d['start']
		if next_y < top:
			next_y = top - self.band(top - next_y, room)
		elif not self.dismissible and next_y > low:
			next_y = low + self.band(next_y - low, room)
		self.trail.append((float(time_ms), float(y)))
		if len(self.trail) > 6:
			self.trail.pop(0)
		self.spring.set(next_y, True)
		return next_y

	def up(self, time_ms: float = 0.0, y: float | None = None) -> dict:
		d = self.drag
		if d is None:
			return {'target': self.active, 'active': self.active, 'speed': 0.0, 'closed': False}
		self.drag = None
		if not d['held']:
			return {'target': self.active, 'active': self.active, 'speed': 0.0, 'closed': False}
		recent = [(t, v) for t, v in self.trail if time_ms - t <= 100.0]
		first, last = (recent[0], recent[-1]) if recent else (None, None)
		speed = (last[1] - first[1]) / (last[0] - first[0]) if first and last and last[0] > first[0] else 0.0
		y_now = self.spring.value if y is None else float(y)
		if abs(speed) > SHEET_FLICK:
			places = list(range(len(self.rests)))
			if speed > 0:
				below = [i for i in places if self.rests[i] > y_now + 1.0]
				target = below[-1] if below else (len(self.rests) - 1 if speed < 0 else ('closed' if self.dismissible else 0))
				if not below and speed > 0:
					target = 'closed' if self.dismissible else 0
			else:
				below = [i for i in places if self.rests[i] < y_now - 1.0]
				target = below[0] if below else len(self.rests) - 1
		else:
			target = min(range(len(self.rests)), key=lambda i: abs(self.rests[i] - y_now))
			low = self.rests[0]
			if self.dismissible and y_now - low > SHEET_CLOSE * (self.closed - low):
				target = 'closed'
		velocity = speed * 1000.0
		if target == 'closed':
			self.close(velocity=velocity)
			return {'target': 'closed', 'active': self.active, 'speed': speed, 'velocity': velocity, 'closed': True}
		changed = target != self.active
		self.active = int(target)
		self._thrown_tune()
		self.spring.set(self.rests[self.active], velocity=velocity)
		return {'target': self.active, 'active': self.active, 'speed': speed, 'velocity': velocity,
				'closed': False, 'changed': changed}

	def cancel(self) -> None:
		self.drag = None
		self.spring.set(self.rests[self.active])

	def scrim_opacity(self, y: float | None = None) -> float:
		value = self.spring.value if y is None else float(y)
		rests = self.rests
		from_index = len(rests) - 1 if self.fade_from_index is None else min(self.fade_from_index, len(rests) - 1)
		if from_index > 0:
			clear, dim = rests[from_index - 1], rests[from_index]
		else:
			clear, dim = self.closed, rests[0]
		return clamp01((clear - value) / max(1.0, clear - dim))

	def step(self, dt: float = 1.0 / 60.0) -> float:
		self.spring.advance(dt)
		if self.leaving and self.spring.value >= self.closed - 8.0:
			self.gone = True
		return self.spring.value

	advance = step

	@property
	def value(self) -> float:
		return self.spring.value

	@property
	def settled(self) -> bool:
		return self.spring.settled

	@property
	def snap_points(self):
		return list(self.heights)
