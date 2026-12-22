"""Neutral glass material tokens and presets (`regular`, `clear`, `field`, `dark`).

The values come from measured system glass samples: refraction height and amount scale with the corner radius
(capped at 20 and 60), bleed is 0.7 of the radius, blur is 5 px for regular/field and 8.611 px for clear, and
face/highlight values differ by appearance. Import `tokens` (or `materialTokens`) for a size-scaled dictionary,
and `spec` for the CPU/GPU glass preset mapping.
"""
from __future__ import annotations

import dataclasses

from .model import MATERIAL_NAMES, MATERIALS, Glass, materialTokens

__all__ = ('MATERIALS', 'MATERIAL_NAMES', 'glass', 'materialTokens', 'spec', 'tokens')


def spec(name: str = 'regular') -> dict:
	"""A copy of the glass spec mapping for a material name."""
	key = str(name).casefold()
	if key not in MATERIALS:
		raise ValueError(f'material {name!r} is not one of {", ".join(MATERIALS)}')
	return dict(MATERIALS[key])


def tokens(name: str = 'regular', radius: float = 32.0, *, dark: bool | None = None) -> dict:
	"""Size-scaled material tokens; alias of `model.materialTokens`."""
	return materialTokens(name, radius, dark=dark)


def glass(name: str = 'regular', radius: float = 32.0, *, dark: bool | None = None) -> Glass:
	"""A `Glass` preset with the opt-in material parity layers seeded from `tokens()`.

	The base look is the decoded material (`decode(name)`), plus the token values mapped onto the opt-in
	face transfer/fill/luminance cap, blur fill and directional key/fill highlight fields (see `docs/styles.md`).
	The blur-fill radius is converted from token pixels to a share of the short side using the material's own
	blur scale; everything else is passed through unchanged.
	"""
	key = str(name).casefold()
	if key not in MATERIALS:
		raise ValueError(f'material {name!r} is not one of {", ".join(MATERIALS)}')
	t = materialTokens(key, radius, dark=dark)
	base = spec_glass(key)
	scale = float(base.blur) / max(float(t['blur']), 1e-9)
	sox, soy = t['shadowOffset']
	rox, roy = (float(t['ringShadowOffset']), 0.0) if not isinstance(t['ringShadowOffset'], (tuple, list)) else (float(t['ringShadowOffset'][0]), float(t['ringShadowOffset'][1]))
	return dataclasses.replace(
		base,
		faceWhite=float(t['faceColorMatrixWhite']), faceBlack=float(t['faceColorMatrixBlack']),
		faceSaturation=float(t['faceSaturation']), faceFill=tuple(float(c) for c in t['faceFill']),
		faceFillAlpha=float(t['faceFillAlpha']), faceMaxLuminance=float(t['faceMaxLuminance']),
		blurFill=float(t['blurFillBlurRadius']) * scale,
		blurFillLighten=float(t['lightenOpacity']), blurFillNormal=float(t['normalOpacity']),
		highlightAmount=float(t['keyFillHighlightAmount']), highlightSpread=float(t['keyFillHighlightSpread']),
		highlightHeight=float(t['keyFillHighlightHeight']), highlightOffset=float(t['keyFillHighlightOffset']),
		highlightBias=float(t['keyFillHighlightColorBias']),
		highlightAngle=float(t['keyFillHighlightAngle']),
		shadowOffset=(float(sox) * scale, float(soy) * scale),
		shadowSize=float(t['shadowSize']) * scale, shadowHeight=float(t['shadowHeight']) * scale,
		shadowAlpha=float(t['shadowAlpha']),
		ringShadowWidth=float(t['ringShadowWidth']) * scale, ringShadowBlur=float(t['ringShadowBlurRadius']) * scale,
		ringShadowOffset=(rox * scale, roy * scale), ringShadowAlpha=float(t['ringShadowOpacity']),
		ringShadowMask=bool(t['ringShadowMask']),
	)


def spec_glass(name: str) -> Glass:
	"""Decode a material preset name to its base `Glass`."""
	from .model import decode
	value = decode(str(name).casefold())
	if value is None:
		raise ValueError(f'material {name!r} is not a glass material')
	return value
