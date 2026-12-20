"""Neutral glass material tokens and presets (`regular`, `clear`, `field`, `dark`).

The values come from measured system glass samples: refraction height and amount scale with the corner radius
(capped at 20 and 60), bleed is 0.7 of the radius, blur is 5 px for regular/field and 8.611 px for clear, and
face/highlight values differ by appearance. Import `tokens` (or `materialTokens`) for a size-scaled dictionary,
and `spec` for the CPU/GPU glass preset mapping.
"""
from __future__ import annotations

from .model import MATERIAL_NAMES, MATERIALS, materialTokens

__all__ = ('MATERIALS', 'MATERIAL_NAMES', 'materialTokens', 'spec', 'tokens')


def spec(name: str = 'regular') -> dict:
	"""A copy of the glass spec mapping for a material name."""
	key = str(name).casefold()
	if key not in MATERIALS:
		raise ValueError(f'material {name!r} is not one of {", ".join(MATERIALS)}')
	return dict(MATERIALS[key])


def tokens(name: str = 'regular', radius: float = 32.0, *, dark: bool | None = None) -> dict:
	"""Size-scaled material tokens; alias of `model.materialTokens`."""
	return materialTokens(name, radius, dark=dark)
