"""Opt-in, Qt-free frame and pane timing for glass rendering.

The module works while nothing reads it: with counting off, every hook is one
boolean test and returns, ``time()`` yields straight through, and no clock is
read. Named marks are the exception; each name is recorded once at import or
boot time so startup phases stay available when telemetry is turned on later.

Enable the module default for a whole process::

    from borosilicate import telemetry
    telemetry.set_enabled(True)
    with telemetry.time('stage'):
        ...

Or pass a dedicated instance to one widget::

    from borosilicate.telemetry import Telemetry
    view = GlassView(telemetry=Telemetry(enabled=True))

Counters hold an execution count and a summed duration in milliseconds.
``frames`` keeps recent frame timestamps and the names of the panes redrawn in
that frame; ``pane_redraws`` keeps per-pane counts, last timestamps and a
bounded timestamp history. Nothing here imports Qt, so the custom clock is
deterministic in tests and the same code drives CPU and GPU tiers.
"""
from __future__ import annotations

import time as _time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterable

__all__ = (
    'Telemetry', 'Counter', 'PaneRedraws', 'DEFAULT_MAX_SAMPLES', 'resolve_telemetry',
    'default_telemetry', 'set_enabled', 'enabled', 'clear', 'tick', 'time', 'mark',
    'frame', 'redraw', 'snapshot', 'pane_redraws',
)

DEFAULT_MAX_SAMPLES = 240


@dataclass
class Counter:
    """One named counter: how often it ran and the summed milliseconds."""

    count: int = 0
    ms: float = 0.0

    def add(self, count: int = 1, ms: float = 0.0) -> None:
        self.count += int(count)
        self.ms += float(ms)


@dataclass
class PaneRedraws:
    """Per-pane redraw count and timestamp history."""

    count: int = 0
    last: float = 0.0
    times: deque[float] = field(default_factory=deque)


class Telemetry:
    """Lightweight counters, named timers, boot marks and per-frame redraw records.

    Args:
        enabled: start counting immediately; false keeps every counter hook off.
        clock: zero-argument callable returning monotonic seconds (default ``time.perf_counter``).
        max_samples: bounded history for frame timestamps and each pane's redrawn timestamps.
    """

    __slots__ = ('_enabled', '_clock', 'max_samples', 'counters', 'marks', 'frames', 'pane_redraws')

    def __init__(self, enabled: bool = False, *, clock=None, max_samples: int = DEFAULT_MAX_SAMPLES):
        self._enabled = bool(enabled)
        self._clock = _time.perf_counter if clock is None else clock
        self.max_samples = max(1, int(max_samples))
        self.counters: dict[str, Counter] = {}
        self.marks: dict[str, float] = {}
        self.frames: deque[tuple[float, tuple[str, ...]]] = deque(maxlen=self.max_samples)
        self.pane_redraws: dict[str, PaneRedraws] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def now(self) -> float:
        """Current time from the configured clock, in seconds."""
        return float(self._clock())

    def clear(self, *, marks: bool = False) -> None:
        """Drop counters, frame records and per-pane history; marks stay unless asked."""
        self.counters.clear()
        self.frames.clear()
        self.pane_redraws.clear()
        if marks:
            self.marks.clear()

    def _add(self, name: str, count: int, ms: float) -> None:
        counter = self.counters.get(name)
        if counter is None:
            self.counters[name] = Counter(int(count), float(ms))
        else:
            counter.add(count, ms)

    def tick(self, name: str, ms: float = 0.0, *, count: int = 1) -> None:
        """Add ``count`` occurrences and ``ms`` milliseconds to a named counter."""
        if not self._enabled:
            return
        self._add(name, count, ms)

    @contextmanager
    def time(self, name: str):
        """Time a block with the active clock and add one count to ``name`` on exit."""
        if not self._enabled:
            yield
            return
        start = self._clock()
        try:
            yield
        finally:
            if self._enabled:
                self._add(name, 1, (self._clock() - start) * 1000.0)

    def mark(self, name: str) -> float:
        """Record a named boot mark once, even while counters are off; returns its timestamp."""
        seen = self.marks.get(name)
        if seen is not None:
            return seen
        at = float(self._clock())
        self.marks[name] = at
        return at

    def redraw(self, name: str, at: float | None = None) -> None:
        """Record a redraw of one pane at ``at`` (or the clock's current time)."""
        if not self._enabled:
            return
        when = self._clock() if at is None else float(at)
        entry = self.pane_redraws.get(name)
        if entry is None:
            entry = PaneRedraws(times=deque(maxlen=self.max_samples))
            self.pane_redraws[name] = entry
        entry.count += 1
        entry.last = when
        entry.times.append(when)
        self._add('pane.redraw', 1, 0.0)

    def frame(self, at: float | None = None, redrawn: Iterable[str] = (), ms: float = 0.0) -> None:
        """Record one presented frame, its duration and the panes redrawn in it."""
        if not self._enabled:
            return
        when = self._clock() if at is None else float(at)
        labels = tuple(str(name) for name in redrawn)
        self.frames.append((when, labels))
        self._add('frame', 1, ms)
        for label in labels:
            self.redraw(label, when)

    def snapshot(self) -> dict[str, dict[str, float | int]]:
        """Return a plain copy of the counters, safe to keep or compare in tests."""
        return {name: {'count': counter.count, 'ms': counter.ms} for name, counter in self.counters.items()}

    def pane_count(self, name: str) -> int:
        entry = self.pane_redraws.get(name)
        return 0 if entry is None else entry.count

    def pane_times(self, name: str) -> deque[float]:
        entry = self.pane_redraws.get(name)
        return deque() if entry is None else deque(entry.times)


_DEFAULT = Telemetry()


def default_telemetry() -> Telemetry:
    """The process-wide telemetry instance used when a widget gets no explicit one."""
    return _DEFAULT


def resolve_telemetry(value=None):
    """Resolve a ``telemetry=`` argument: None/True uses the default, False disables, or pass an instance."""
    if value is False:
        return None
    if value is None or value is True:
        return _DEFAULT
    if isinstance(value, Telemetry):
        return value
    for attr in ('enabled', 'tick', 'time', 'mark', 'frame'):
        if not hasattr(value, attr):
            raise TypeError('telemetry must be a Telemetry instance, True, False or None')
    return value


def set_enabled(value: bool = True) -> None:
    _DEFAULT.set_enabled(value)


def enabled() -> bool:
    return _DEFAULT.enabled


def clear(*, marks: bool = False) -> None:
    _DEFAULT.clear(marks=marks)


def tick(name: str, ms: float = 0.0, *, count: int = 1) -> None:
    _DEFAULT.tick(name, ms, count=count)


def time(name: str):
    return _DEFAULT.time(name)


def mark(name: str) -> float:
    return _DEFAULT.mark(name)


def frame(at: float | None = None, redrawn: Iterable[str] = (), ms: float = 0.0) -> None:
    _DEFAULT.frame(at, redrawn, ms)


def redraw(name: str, at: float | None = None) -> None:
    _DEFAULT.redraw(name, at)


def snapshot() -> dict[str, dict[str, float | int]]:
    return _DEFAULT.snapshot()


def pane_redraws(name: str) -> PaneRedraws | None:
    return _DEFAULT.pane_redraws.get(name)
