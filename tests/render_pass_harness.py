"""Reusable deterministic render-pass counting harness for tests (no Qt window required).

It drives the pure planning methods of `GpuGround` and `RhiGround` with lightweight cards and
summarises the draw/pass/backdrop-copy counts, so batching regressions are caught without raising
a GPU window. It also offers a tiny painter recorder for CPU ink helpers such as `softShadow`.
"""
from __future__ import annotations

import types
from dataclasses import dataclass
from types import SimpleNamespace

from borosilicate import gpu, model, rhi


class CardRect:
    """Minimal QRectF-compatible rectangle for planning tests."""

    def __init__(self, x, y, w, h):
        self._x, self._y, self._w, self._h = float(x), float(y), float(w), float(h)

    def x(self):
        return self._x

    def y(self):
        return self._y

    def width(self):
        return self._w

    def height(self):
        return self._h

    def left(self):
        return self._x

    def top(self):
        return self._y

    def right(self):
        return self._x + self._w

    def bottom(self):
        return self._y + self._h

    def __repr__(self):
        return f'CardRect({self._x}, {self._y}, {self._w}, {self._h})'


class Card:
    """Slice of a glass card read by merge planning and uniform packing."""

    def __init__(self, x, y, w, h, *, style='liquid', radius=20.0, squircle=True, face=None, name=''):
        self.rect = CardRect(x, y, w, h)
        self.style = model.Glass(style=style) if isinstance(style, str) else style
        self.radius = float(radius)
        self.squircle = bool(squircle)
        self.face = face
        self.name = name
        if face is None:
            self.gl = None  # GPU card marker: tests/model use hasattr(card, 'gl')

    def geometry(self):
        return CardRect(self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height())


@dataclass(frozen=True)
class PassPlan:
    backend: str
    ops: tuple
    card_draws: int
    passes: int
    backdrop_copies: int
    merged_groups: int
    merged_members: int
    unmerged: int

    def merged_sizes(self):
        return tuple(len(group['members']) for group, _ in self.ops if group is not None)


def _is_gpu_card(card):
    return getattr(card, 'face', None) is None and hasattr(card, 'style') and hasattr(card, 'gl')


def _is_image_card(card):
    return getattr(card, 'face', None) is not None and not hasattr(card, 'gl')


def plan_ops(backend, cards, *, merge=True, merge_distance=80.0, dpr=1.0):
    """Run the real merge planner for `'opengl'` (`GpuGround`) or `'rhi'` (`RhiGround`)."""
    if backend not in ('opengl', 'rhi'):
        raise ValueError('backend must be opengl or rhi')
    cls = gpu.GpuGround if backend == 'opengl' else rhi.RhiGround
    planner = SimpleNamespace(merge=bool(merge), mergeDistance=float(merge_distance))
    planner._mergeKey = types.MethodType(cls._mergeKey, planner)
    return cls._ops(planner, list(cards), float(dpr))


def plan_passes(backend, cards, *, merge=True, merge_distance=80.0, dpr=1.0):
    """Summarise a frame plan: ground + each scene draw + present, with one copy per GPU glass draw."""
    ops = plan_ops(backend, cards, merge=merge, merge_distance=merge_distance, dpr=dpr)
    card_draws = len(ops)
    backdrop_copies = 0
    merged_groups = 0
    merged_members = 0
    unmerged = 0
    for group, card in ops:
        if group is not None:
            merged_groups += 1
            merged_members += len(group['members'])
            backdrop_copies += 1
        else:
            unmerged += 1
            if _is_gpu_card(card):
                backdrop_copies += 1
            elif _is_image_card(card):
                pass
    # Both tiers draw the ground first and present last; every op is one scene draw/pass.
    passes = 2 + card_draws
    return PassPlan(backend, tuple(ops), card_draws, passes, backdrop_copies,
                    merged_groups, merged_members, unmerged)


class DrawRecorder:
    """Duck-typed painter that records drawing calls without needing a paint device."""

    def __init__(self):
        self.calls = []
        self.rounded_rects = []
        self.paths = []

    def save(self):
        self.calls.append('save')

    def restore(self):
        self.calls.append('restore')

    def setPen(self, pen):
        self.calls.append(('setPen', pen))

    def setBrush(self, brush):
        self.calls.append(('setBrush', brush))

    def setRenderHint(self, hint, enabled=True):
        self.calls.append(('setRenderHint', hint, enabled))

    def setOpacity(self, value):
        self.calls.append(('setOpacity', value))

    def drawRoundedRect(self, rect, rx, ry=None):
        self.rounded_rects.append((rect, rx, ry))
        self.calls.append('drawRoundedRect')

    def drawPath(self, path):
        self.paths.append(path)
        self.calls.append('drawPath')

    def drawRect(self, rect):
        self.calls.append(('drawRect', rect))

    def drawEllipse(self, rect):
        self.calls.append(('drawEllipse', rect))

    def drawImage(self, *args):
        self.calls.append(('drawImage', args))

    def drawText(self, *args):
        self.calls.append(('drawText', args))


__all__ = ('CardRect', 'Card', 'PassPlan', 'plan_ops', 'plan_passes', 'DrawRecorder')
