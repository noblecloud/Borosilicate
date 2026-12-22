"""Qt-free glass model (Borosilicate).

Qt-free (numpy only). A card face is built from the ground behind it, once per card size, position and ground, and
then drawn as one image, so a frame costs a blit. Only the ground is behind a card: other cards and graphs are not
blurred into it. Every size is a share of the card's shorter side, so a face looks the same on any display.

``frost`` blurs the ground, tints it and adds a rim and a sheen. ``liquid`` is clear glass with a lens edge: a clear middle and a
rounded bevel at the rim that bends the ground through it by Snell's law, red, green and blue a little apart, with a thin
lit rim and a reflection of what is just outside (see `_liquid`).
"""
from __future__ import annotations

import functools
import math
import os
import warnings
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np

from . import native

__all__ = ('Glass', 'decode', 'render', 'rimNormalMap', 'STYLES', 'MATERIALS', 'MATERIAL_NAMES', 'materialTokens')

STYLES = ('frost', 'liquid')

#: Neutral material names: `regular`, `clear`, `field` and `dark`. Their tokens come from measured glass samples
#: (size-scaled refraction and bleed, blur radius, fill and highlight); the presets below fit those into the model.
MATERIALS = {
	'regular': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.109162, 'blur': 0.008,
				'depth': 0.20, 'bend': 0.70, 'dispersion': 0.35, 'saturate': 1.20, 'haze': 0.18, 'shine': 0.62},
	'clear': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.10, 'blur': 0.0138,
			  'depth': 0.24, 'bend': 0.90, 'dispersion': 0.50, 'saturate': 1.00, 'haze': 0.10, 'shine': 0.55},
	'field': {'style': 'liquid', 'look': 'thin', 'tint': '#ffffff', 'tint-amount': 0.14, 'blur': 0.008,
			  'depth': 0.18, 'bend': 0.75, 'dispersion': 0.40, 'saturate': 1.55, 'haze': 0.14, 'shine': 0.80},
	'dark': {'style': 'liquid', 'look': 'thin', 'tint': '#0e0e16', 'tint-amount': 0.35, 'blur': 0.0116,
			 'depth': 0.22, 'bend': 0.80, 'dispersion': 0.40, 'saturate': 1.30, 'haze': 0.36, 'shine': 0.44},
}
MATERIAL_NAMES = tuple(MATERIALS)


def materialTokens(name: str = 'regular', radius: float = 32.0, *, dark: bool | None = None) -> dict:
	"""Size-scaled glass material tokens for a material name and corner radius (logical pixels).

	`dark` selects the dark face values when True, the light values when False, or `'dark'` when None. Geometry is
	shared by both appearances: refraction height and amount grow with the corner radius (height capped at 20,
	amount capped at 60), bleed is 0.7 of the radius, blur is 5 px regular/field and 8.611 px clear. `faceMaxLuminance`
	is the face luminance cap (0.94 light regular/field, 0 clear, 0.6 down to 0.35 for dark across 64..160 px corners).
	"""
	key = str(name).casefold()
	if key not in MATERIALS:
		raise ValueError(f'material {name!r} is not one of {", ".join(MATERIALS)}')
	r = max(0.0, float(radius))
	clear = key == 'clear'
	dark_face = (key == 'dark') if dark is None else bool(dark)
	if key == 'field':
		blur = 5.0
		refraction_height = min(20.0, r / 2.0)
		refraction_amount = -min(60.0, r)
		bleed = 0.7 * r
		highlight = {'height': 0.5, 'angle': math.pi / 2.0, 'spread': 2.094395102393195, 'amount': 0.5,
					 'offset': -0.5, 'color_bias': -0.1875, 'fill_radius': 8.0, 'lighten': 0.7978073,
					 'normal': 0.2729051}
	elif clear:
		blur = 8.611111
		refraction_height = min(20.0, r / 2.0)
		refraction_amount = -60.0
		bleed = 0.0
		highlight = {'height': 0.5, 'angle': math.pi / 2.0, 'spread': 1.308996938995747, 'amount': 0.4,
					 'offset': -0.5, 'color_bias': -0.25, 'fill_radius': 0.0, 'lighten': 0.0, 'normal': 0.0}
	elif dark_face:
		blur = 5.0
		refraction_height = min(20.0, r / 2.0)
		refraction_amount = -min(60.0, r)
		bleed = 0.7 * r
		highlight = {'height': 0.5, 'angle': math.pi / 2.0, 'spread': 2.094395102393195, 'amount': 0.5,
					 'offset': -0.5, 'color_bias': -0.1875, 'fill_radius': 8.0, 'lighten': 0.0,
					 'normal': 0.2729051}
	else:
		blur = 5.0
		refraction_height = min(20.0, r / 2.0)
		refraction_amount = -min(60.0, r)
		bleed = 0.7 * r
		highlight = {'height': 0.5, 'angle': math.pi / 2.0, 'spread': 2.094395102393195, 'amount': 0.5,
					 'offset': -0.5, 'color_bias': -0.1875, 'fill_radius': 8.0, 'lighten': 0.7978073,
					 'normal': 0.2729051}
	if clear:
		white, black, saturation = (0.8, 0.05, 1.0) if dark_face else (0.95, 0.2, 1.0)
		fill = (0.0, 0.0, 0.0) if dark_face else (1.0, 1.0, 1.0)
		fill_alpha = 0.05 if dark_face else 0.10
	elif dark_face or key == 'dark':
		white, black, saturation = 1.125, 0.08, 1.3
		fill = (0.0567737, 0.0567737, 0.0567737)
		fill_alpha = 0.0
		highlight['lighten'] = 0.0
	else:
		white, black, saturation = 0.96, 0.4, 1.2
		fill = (1.0, 1.0, 1.0)
		fill_alpha = 0.109162
	blur_opacity = 1.0 if clear else (0.8 if r >= 80 else 0.55 if r >= 50 else 0.4)
	# Face luminance cap (Rec.709) from the measured material recipes: clear leaves the face uncapped, light
	# regular/field cap at 0.94, and dark regular/field fall from 0.6 to 0.35 across 64..160 px corners.
	if clear:
		face_max_luminance = 0.0
	elif dark_face or key == 'dark':
		face_max_luminance = max(0.35, 0.6 * (1.0 - min(1.0, max(0.0, (r - 64.0) / 96.0))))
	else:
		face_max_luminance = 0.94
	return {
		'name': key, 'radius': r, 'dark': bool(dark_face), 'blur': blur, 'blurRadius': blur,
		'blurOpacity': blur_opacity, 'blurOpacity0': blur_opacity, 'blurOpacity1': blur_opacity,
		'blurOpacity2': 1.0, 'blurOpacity3': 1.0,
		'refractionHeight': refraction_height, 'innerRefractionHeight': refraction_height,
		'refractionAmount': refraction_amount, 'innerRefractionAmount': refraction_amount,
		'bleed': bleed, 'bleedAmount': bleed, 'bleedHeight': bleed, 'faceOpacity': 1.0,
		'faceColorMatrixWhite': white, 'faceColorMatrixBlack': black, 'faceSaturation': saturation,
		'faceFill': fill, 'faceColorMatrixFillColor': fill, 'faceFillAlpha': fill_alpha,
		'faceMaxLuminance': face_max_luminance,
		'highlight': dict(highlight),
		'keyFillHighlightHeight': highlight['height'], 'keyFillHighlightAngle': highlight['angle'],
		'keyFillHighlightSpread': highlight['spread'], 'keyFillHighlightAmount': highlight['amount'],
		'keyFillHighlightOffset': highlight['offset'], 'keyFillHighlightColorBias': highlight['color_bias'],
		'blurFillBlurRadius': highlight['fill_radius'], 'lightenOpacity': highlight['lighten'],
		'normalOpacity': highlight['normal'],
		'shadowOffset': (0.0, 8.0 if not clear else 8.0), 'shadowSize': 62.5 if clear else 0.0,
		'shadowHeight': 40.0 if clear else 0.0, 'shadowAlpha': 0.10 if clear else 0.0,
		'ringShadowWidth': 4.0, 'ringShadowBlurRadius': 5.0, 'ringShadowOffset': 8.0,
		'ringShadowOpacity': 0.0, 'ringShadowMask': 0.0 if clear else 1.0,
		'ringShadowBlur': 5.0, 'ringShadowAlpha': 0.0,
	}

#: What liquid glass starts from where its mapping says nothing.
#: How far the haze leans to the light's colour (the rest stays a plain grey).
HAZE_COLOR = 0.35
#: `look: thin`: Snell refraction through a thin bevel (a 12th of the short side), clear, with the corners continuous
#: (squircle, the border's default). Anything the mapping also sets wins.
THIN = {'depth': 0.12, 'bend': 1.0, 'dispersion': 0.5, 'tintAmount': 0.08, 'haze': 0.12, 'blur': 0.003, 'shine': 0.8}
LIQUID = {'tint': (1.0, 1.0, 1.0), 'tintAmount': 0.22, 'blur': 0.003, 'haze': 0.5}


@dataclass(frozen=True)
class Glass:
	style: str = 'frost'
	tint: tuple[float, float, float] = (0.04, 0.07, 0.13)   # what the pane is stained with
	tintAmount: float = 0.20                                  # 0 clear .. 1 solid tint
	blur: float = 0.045                                       # share of the short side (the blur radius)
	refraction: float = 0.20                                  # share of the short side the rim pushes the ground inward (liquid)
	shine: float = 1.0                                        # strength of the rim and sheen
	depth: float = 0.35                                       # liquid: width of the bevel that bends, share of the short side
	bend: float = 1.0                                         # liquid: how hard the rim pulls, 0 to 1 (1 the most it can without folding)
	dispersion: float = 0.6                                   # liquid: how much further red bends than blue
	middleDispersion: float = 1.0                             # liquid: the colour split across the flat middle (each colour magnified a little differently), 1 as it was, 0 none, 2 twice
	saturate: float = 1.5                                     # liquid: colour boost of what shows through, like real tinted glass under light
	zoom: float = 1.06                                         # liquid: over 1 the whole pane magnifies a little, as a lens
	light: tuple[float, float] = (-0.672, -0.740)              # screen direction toward the light (y down); the rim facing it shines. Set from the sun by the card
	color: tuple[float, float, float] = (1.0, 1.0, 1.0)       # the sky's light (`light.sky`): the rim shines in it and the haze leans to it
	haze: float = 0.0                                         # liquid: milky haze, thickest at the rim and the top, fading to clear inside
	edge: Any = 'squircle'                                    # liquid: the bevel's cross-section (`decodeEdge`): a name, a superellipse exponent or a tuple of (x, h) points
	blurRim: float = 0.0                                      # GPU only: extra blur toward the rim (0 flat, as before; 1 about 5% of the short side more at the rim)
	blurFalloff: float = 0.15                                 # GPU only: how far in from the rim the extra blur and the fill rim reach, share of the short side
	fill: float = 0.35                                        # GPU only (liquid): the fill rim, softer and wider than the key rim, on the sides away from the light, in `color`; share of the key's strength (0 off)
	vibrancy: float = 0.0                                     # GPU only: 0..1 luma/chroma split of the backdrop: richer colour, the same brightness (0 off)
	edgeBleed: float = 0.0                                    # GPU only: 0..1 colour of the backdrop just outside the pane bleeds into the rim (0 off)
	# Opt-in material parity layers (defaults are the identity, so the default glass is unchanged).
	faceWhite: float = 1.0                                    # face transfer: luma multiplier (1 keeps luma)
	faceBlack: float = 0.0                                    # face transfer: luma offset
	faceSaturation: float = 1.0                               # face transfer: chroma multiplier about the luma (1 keeps chroma)
	faceFill: tuple[float, float, float] = (1.0, 1.0, 1.0)    # face fill colour
	faceFillAlpha: float = 0.0                                # face fill mix, 0 off
	faceMaxLuminance: float = 0.0                             # face luminance cap (Rec.709), 0 off
	blurFill: float = 0.0                                     # liquid: blur-fill sample radius, share of the short side (0 off)
	blurFillLighten: float = 0.0                              # blur fill: max(face, fill) weight
	blurFillDarken: float = 0.0                               # blur fill: min(face, fill) weight
	blurFillNormal: float = 0.0                               # blur fill: mix toward the fill sample
	highlightAmount: float = 0.0                              # directional key/fill rim amount (0 off; the default lit rim is unchanged)
	highlightSpread: float = 2.094395102393195                # directional rim angular spread, radians
	highlightHeight: float = 0.5                              # directional rim band height (0.5 is the default rim band's width)
	highlightOffset: float = -0.5                             # directional rim band offset, in band heights
	highlightBias: float = 0.0                                # directional rim colour bias curve strength
	highlightAngle: Optional[float] = None                    # directional rim angle in radians (screen space, y down); None follows `light`
	# Opt-in shadow layers (defaults are the identity; all distances are shares of the short side).
	shadowOffset: tuple[float, float] = (0.0, 0.0)            # drop shadow offset x, y
	shadowSize: float = 0.0                                   # drop shadow Gaussian radius (0 off)
	shadowHeight: float = 0.0                                 # extra drop shadow vertical offset (shadow height)
	shadowAlpha: float = 0.0                                  # drop shadow opacity (0 off)
	ringShadowWidth: float = 0.0                              # ring shadow band width (0 off)
	ringShadowBlur: float = 0.0                               # ring shadow Gaussian radius
	ringShadowOffset: tuple[float, float] = (0.0, 0.0)        # ring shadow band offset x, y
	ringShadowAlpha: float = 0.0                              # ring shadow opacity (0 off)
	ringShadowMask: bool = True                               # ring shadow clipped to the pane when True; extends outside when False
	# Opt-in depth-dependent blur (4 knots, piecewise linear; 0 off) and rim-only 7-tap dispersion (0 off).
	depthBlur: float = 0.0                                    # extra blur radius in the interior, share of the short side
	depthBlurKnots: tuple[float, float, float, float] = (0.0, 0.08, 0.22, 0.45)   # distances inward from the rim, shares of the short side
	depthBlurWidths: tuple[float, float, float, float] = (0.25, 0.6, 0.9, 1.0)    # active share of depthBlur at each knot
	rimDispersion: float = 0.0                                # rim-only 7-tap fringe displacement, share of the short side (0 off)
	rimDispersionWidth: float = 0.05                          # rim-only dispersion band width, share of the short side
	spectralSplit: float = 0.0                                # opt-in full-lens 7-tap spectral split displacement, share of the short side (0 off)
	bevelGather: float = 0.0                                  # opt-in bevel gather strength, 0..1 (0 off)

	@property
	def ringShadowBlurRadius(self) -> float:
		"""Alias for `ringShadowBlur` (token name)."""
		return self.ringShadowBlur

	@property
	def ringShadowOpacity(self) -> float:
		"""Alias for `ringShadowAlpha` (token name)."""
		return self.ringShadowAlpha

	def materialExtras(self) -> bool:
		"""True when an opt-in material layer is active (the CPU fast kernels only implement the default layers)."""
		return (self.faceWhite != 1.0 or self.faceBlack != 0.0 or self.faceSaturation != 1.0
		        or self.faceFillAlpha > 0.0 or self.faceMaxLuminance > 0.0
		        or (self.blurFill > 0.0 and (self.blurFillLighten > 0.0 or self.blurFillDarken > 0.0 or self.blurFillNormal > 0.0))
		        or self.highlightAmount > 0.0
		        or self.shadowAlpha > 0.0 or self.ringShadowAlpha > 0.0
		        or self.depthBlur > 0.0 or self.rimDispersion > 0.0
		        or self.spectralSplit > 0.0 or self.bevelGather > 0.0)

	def key(self) -> tuple:
		return (self.style, self.tint, self.tintAmount, self.blur, self.refraction, self.shine, self.depth, self.bend, self.dispersion, self.saturate, self.zoom, self.haze, self.light, self.color, self.middleDispersion, self.edge, self.blurRim, self.blurFalloff, self.fill, self.vibrancy, self.edgeBleed, self.faceWhite, self.faceBlack, self.faceSaturation, self.faceFill, self.faceFillAlpha, self.faceMaxLuminance, self.blurFill, self.blurFillLighten, self.blurFillDarken, self.blurFillNormal, self.highlightAmount, self.highlightSpread, self.highlightHeight, self.highlightOffset, self.highlightBias, self.highlightAngle, self.shadowOffset, self.shadowSize, self.shadowHeight, self.shadowAlpha, self.ringShadowWidth, self.ringShadowBlur, self.ringShadowOffset, self.ringShadowAlpha, self.ringShadowMask, self.depthBlur, self.depthBlurKnots, self.depthBlurWidths, self.rimDispersion, self.rimDispersionWidth, self.spectralSplit, self.bevelGather)


SNELL_INDEX = 1.5   # glass
SNELL_BASE = 0.3    # the slab under the bevel, in bevel widths
SNELL_LUT = 257


def snellProfile(n: int = SNELL_LUT, index: float = SNELL_INDEX, base: float = SNELL_BASE, edge: Any = 'squircle') -> np.ndarray:
	"""How far a ray that goes straight down through the bevel lands from where it went in, in bevel widths, at `n`
	steps from the rim (0) to the flat (1).

	The bevel's height is a convex squircle by default, h(x) = (1 - (1 - x)^4)^(1/4) (a continuous-curvature surface, and
	kube.io's), as high as it is wide; `edge` picks another cross-section (`decodeEdge`). The ray meets the surface at angle a = atan(h'(x)) to the normal, enters glass of
	`index` and bends to b = asin(sin a / index); it then runs through the glass under that point, `base + h(x)` thick,
	and leaves `tan(a - b)` of that to the side, toward the middle. It is steepest at the rim and nil on the flat,
	with no fitted curve: the refraction follows from the shape and the index."""
	edge = decodeEdge(edge)
	x = np.linspace(0.0, 1.0, n)
	u = 1.0 - x
	if edge == 'squircle':
		with np.errstate(divide='ignore', invalid='ignore'):
			slope = u**3 * (1.0 - u**4) ** -.75
		height = (1.0 - u**4) ** .25
	else:
		height, slope = _edgeShape(edge, x)
	a = np.arctan(np.nan_to_num(slope, posinf=1e9))
	b = np.arcsin(np.sin(a) / index)
	return (np.tan(a - b) * (base + height)).astype(np.float64)


#: Named bevel cross-sections: a superellipse exponent, or one of the curves below. x runs 0 at the rim to 1 at the flat, h is the height.
EDGES: dict[str, Any] = {
	'squircle': 4.0,   # the default: steep at the rim, then an even roll onto the flat
	'soft': 3.0,       # a gentler squircle
	'circle': 2.0,     # a quarter circle
	'chamfer': 'chamfer',   # a straight ramp, then flat: `CHAMFER_WIDTH` of the bevel at `CHAMFER_ANGLE` degrees (a mapping sets both)
	'ogee': 'ogee',    # an S: lies flat at the rim, steepens, flattens again (smoothstep)
	'lip': ((0.0, 0.0), (0.12, 0.45), (0.4, 0.62), (1.0, 1.0)),   # a quick step at the rim, then a long shallow ramp
}
EDGE_GRID = 4097
EDGE_MAX_HEIGHT = 10.0   # an edge's `height`, in bevel widths
CHAMFER_WIDTH = 0.35   # the share of the bevel the ramp covers; the rest is flat
CHAMFER_ANGLE = 45.0   # degrees from the flat


def _chamfer(value: Any) -> Any:
	"""A chamfer's decoded form: the name ``'chamfer'`` for the defaults, else ``('chamfer', width, angle)``. `value` is a
	mapping ``{shape: chamfer, width, angle}`` or an already decoded/listed ``('chamfer', width, angle)``."""
	if isinstance(value, dict):
		unknown = set(value) - {'shape', 'width', 'angle', 'height'}
		if unknown:
			raise ValueError(f'glass chamfer takes shape, width, angle and height, not {", ".join(sorted(map(str, unknown)))}')
		if 'angle' in value and 'height' in value:
			raise ValueError('glass chamfer takes an angle or a height, not both (height = width * tan(angle))')
		width, angle = value.get('width', CHAMFER_WIDTH), value.get('angle', CHAMFER_ANGLE)
		if 'height' in value:
			height = value['height']
			if isinstance(height, (bool, str)) or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
				raise ValueError(f'glass chamfer height must be a number above 0, not {height!r}')
			if isinstance(width, (bool, str)) or not isinstance(width, (int, float)) or not math.isfinite(width) or width <= 0:
				raise ValueError(f'glass chamfer width must be above 0 and at most 1 (the share of the bevel), not {width!r}')
			angle = math.degrees(math.atan2(height, width))
	else:
		if len(value) != 3:
			raise ValueError(f'glass chamfer is (chamfer, width, angle), not {value!r}')
		width, angle = value[1], value[2]
	for label, number in (('width', width), ('angle', angle)):
		if isinstance(number, (bool, str)) or not isinstance(number, (int, float)) or not math.isfinite(number):
			raise ValueError(f'glass chamfer {label} must be a number, not {number!r}')
	width, angle = float(width), float(angle)
	if not 0.0 < width <= 1.0:
		raise ValueError(f'glass chamfer width must be above 0 and at most 1 (the share of the bevel), not {width!r}')
	if not 0.0 < angle < 90.0:
		raise ValueError(f'glass chamfer angle must be between 0 and 90 degrees, not {angle!r}')
	return 'chamfer' if (width, angle) == (CHAMFER_WIDTH, CHAMFER_ANGLE) else ('chamfer', width, angle)


def _number(value: Any, label: str, low: float, high: float, lowOpen: bool = True) -> float:
	if isinstance(value, (bool, str)) or not isinstance(value, (int, float)) or not math.isfinite(value):
		raise ValueError(f'glass edge {label} must be a number, not {value!r}')
	if value > high or (value <= low if lowOpen else value < low):
		raise ValueError(f'glass edge {label} must be above {low:g} and at most {high:g}, not {value!r}')
	return float(value)


def _shaped(base: Any, width: Any, height: Any) -> Any:
	"""A base shape (a decoded name, exponent or points) compressed into the first `width` of the bevel and scaled to `height`:
	the base itself at width 1, height 1, else ``('shaped', base, width, height)``."""
	width, height = _number(width, 'width', 0.0, 1.0), _number(height, 'height', 0.0, EDGE_MAX_HEIGHT)
	return base if (width, height) == (1.0, 1.0) else ('shaped', base, width, height)


def _decodeMapping(value: dict) -> Any:
	shape = value.get('shape')
	name = shape.strip().casefold() if isinstance(shape, str) else None
	if name == 'chamfer':
		if 'points' in value:
			raise ValueError('glass edge points go with shape: custom, not chamfer')
		return _chamfer(value)
	unknown = set(value) - {'shape', 'width', 'height', 'points'}
	if unknown:
		raise ValueError(f'glass edge takes shape, width, height and points (angle is for chamfer), not {", ".join(sorted(map(str, unknown)))}')
	if 'points' in value or name == 'custom':
		if shape is not None and name != 'custom':
			raise ValueError(f'glass edge points go with shape: custom, not {shape!r}')
		if 'points' not in value or not isinstance(value['points'], (list, tuple)):
			raise ValueError('glass edge shape custom needs points: [[x, h], ...]')
		base = _decodeBase(value['points'])
	elif shape is None:
		raise ValueError(f'glass edge mapping needs a shape (a name, an exponent, chamfer or custom with points), not {value!r}')
	elif isinstance(shape, (list, tuple, dict)):
		raise ValueError(f'glass edge shape must be a name or an exponent, not {shape!r}')
	else:
		base = _decodeBase(shape)
	return _shaped(base, value.get('width', 1.0), value.get('height', 1.0))


def decodeEdge(value: Any) -> Any:
	"""A hashable edge: a name from `EDGES` (``squircle``, ``soft``, ``circle``, ``chamfer``, ``ogee``, ``lip``), a mapping
	``{shape: chamfer, width: 0.35, angle: 45}`` (the chamfer's ramp: `width` is the share of the bevel it covers, 0 to 1, the
	rest is flat at the ramp's top; `angle` its slope in degrees, above 0 and under 90; decoded as ``('chamfer', width, angle)``,
	or just ``'chamfer'`` at the defaults), a superellipse
	exponent n >= 1 (h = (1 - (1 - x)^n)^(1/n); 4 is the squircle, 2 a circle, 1 a ramp) or a list of ``[x, h]`` points from
	the rim to the flat, 0 to 1 each, joined by a monotone cubic through (0, 0) and (1, 1). Every edge also takes
	``{shape: <name | exponent | custom>, points: [[x, h], ...], width: 0..1, height: >0}``: the shape is squeezed into the first
	`width` of the bevel (the rest is flat) and made `height` bevel widths tall; width 1, height 1 is the plain shape (decoded as
	it is). A chamfer takes `angle` instead of `height` (height = width * tan(angle)). Raises ValueError otherwise."""
	if isinstance(value, str):
		name = value.strip().casefold()
		if name not in EDGES:
			raise ValueError(f'glass edge {value!r} is not one of {", ".join(EDGES)}, an exponent from 1 up or a list of [x, h] points')
		return name
	if isinstance(value, dict):
		return _decodeMapping(value)
	if isinstance(value, (list, tuple)) and value and isinstance(value[0], str):
		if value[0].strip().casefold() == 'chamfer':
			return _chamfer(value)
		if value[0].strip().casefold() == 'shaped' and len(value) == 4:
			return _shaped(_decodeBase(value[1]), value[2], value[3])
		raise ValueError(f'glass edge {value!r} is not one of {", ".join(EDGES)}, an exponent from 1 up or a list of [x, h] points')
	if isinstance(value, bool) or value is None:
		raise ValueError(f'glass edge {value!r} is not one of {", ".join(EDGES)}, an exponent from 1 up or a list of [x, h] points')
	if isinstance(value, (int, float)):
		number = float(value)
		if not math.isfinite(number) or number < 1.0:
			raise ValueError(f'glass edge exponent must be a number from 1 up, not {value!r}')
		return 'squircle' if number == 4.0 else number
	if isinstance(value, (list, tuple)):
		points = []
		for point in value:
			if not isinstance(point, (list, tuple)) or len(point) != 2 or any(isinstance(c, (bool, str)) for c in point):
				raise ValueError(f'glass edge points are [x, h] pairs, not {point!r}')
			x, h = float(point[0]), float(point[1])
			if not (0.0 <= x <= 1.0 and 0.0 <= h <= 1.0):
				raise ValueError(f'glass edge point {point!r} must have x and h between 0 and 1')
			points.append((x, h))
		if len(points) < 1:
			raise ValueError('glass edge needs at least one [x, h] point')
		points.sort()
		xs = [p[0] for p in points]
		if len(set(xs)) != len(xs):
			raise ValueError('glass edge points must have different x')
		if any(b[1] < a[1] for a, b in zip(points, points[1:])):
			raise ValueError('glass edge heights must not fall from the rim to the flat')
		points = [p for p in points if 0.0 < p[0] < 1.0]
		return ((0.0, 0.0), *points, (1.0, 1.0))
	raise ValueError(f'glass edge {value!r} is not one of {", ".join(EDGES)}, an exponent from 1 up or a list of [x, h] points')


def _decodeBase(value: Any) -> Any:
	if isinstance(value, dict) or (isinstance(value, (list, tuple)) and value and isinstance(value[0], str)):
		raise ValueError(f'glass edge shape must be a name, an exponent or points, not {value!r}')
	return decodeEdge(value)


def pchip(xs, ys, x) -> np.ndarray:
	"""Monotone piecewise cubic Hermite interpolation (Fritsch-Carlson, as scipy's PchipInterpolator) of the points (xs, ys) at x."""
	xs = np.asarray(xs, np.float64)
	ys = np.asarray(ys, np.float64)
	x = np.asarray(x, np.float64)
	h = np.diff(xs)
	delta = np.diff(ys) / h
	d = np.zeros_like(ys)
	if len(xs) == 2:
		d[:] = delta[0]
	else:
		for i in range(1, len(xs) - 1):
			if delta[i - 1] * delta[i] > 0:
				w1 = 2 * h[i] + h[i - 1]
				w2 = h[i] + 2 * h[i - 1]
				d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
		for end, (h0, h1, d0, d1) in ((0, (h[0], h[1], delta[0], delta[1])), (-1, (h[-1], h[-2], delta[-1], delta[-2]))):
			v = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
			if np.sign(v) != np.sign(d0):
				v = 0.0
			elif np.sign(d0) != np.sign(d1) and abs(v) > 3 * abs(d0):
				v = 3 * d0
			d[end] = v
	i = np.clip(np.searchsorted(xs, x, side='right') - 1, 0, len(xs) - 2)
	t = (x - xs[i]) / h[i]
	t2, t3 = t * t, t * t * t
	return ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * d[i] + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h[i] * d[i + 1])


def _edgeShape(edge: Any, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
	"""The bevel's height and slope at `x` for a decoded, non-default edge. Exponents are exact; curves are worked on a fine grid."""
	edge = EDGES.get(edge, edge) if isinstance(edge, str) else edge
	if isinstance(edge, tuple) and edge and edge[0] == 'shaped':
		_, base, width, height = edge
		inside = x < width
		t = np.where(inside, x / width, 1.0)
		h, slope = _edgeShape(base, t)
		return h * height, np.where(inside, slope * (height / width), 0.0)
	if isinstance(edge, float):
		u = 1.0 - x
		with np.errstate(divide='ignore', invalid='ignore'):
			slope = u ** (edge - 1.0) * (1.0 - u ** edge) ** (1.0 / edge - 1.0)
		return (1.0 - u ** edge) ** (1.0 / edge), slope
	if edge == 'chamfer' or (edge and edge[0] == 'chamfer'):
		# a ramp of `angle` over the first `width` of the bevel, flat after it. Heights are in bevel widths like x, so the slope is
		# tan(angle) and the top is width * tan(angle): under 1 for a shallow or short ramp, over it for a steep long one. The
		# slab under it stays `SNELL_BASE`, so a taller ramp is a thicker glass.
		width, angle = (CHAMFER_WIDTH, CHAMFER_ANGLE) if edge == 'chamfer' else edge[1:]
		rise = math.tan(math.radians(angle))
		return np.minimum(x, width) * rise, np.where(x < width, rise, 0.0)
	grid = np.linspace(0.0, 1.0, EDGE_GRID)
	if edge == 'ogee':
		fine = grid * grid * (3.0 - 2.0 * grid)
	else:
		fine = pchip([p[0] for p in edge], [p[1] for p in edge], grid)
	return np.interp(x, grid, fine), np.interp(x, grid, np.gradient(fine, grid))


def edgeHeight(edge: Any, x) -> np.ndarray:
	"""The bevel's height at `x` (0 rim .. 1 flat, in bevel widths) for any edge `decodeEdge` takes: what the Snell table is made from."""
	return _edgeShape(decodeEdge(edge), np.asarray(x, np.float64))[0]


@functools.lru_cache(maxsize=64)
def _edgeTable(edge: Any) -> np.ndarray:
	table = snellProfile(edge=edge)
	table.flags.writeable = False
	return table


def edgeTable(edge: Any = 'squircle') -> np.ndarray:
	"""The `SNELL_LUT` landing offsets for an edge (cached per edge; read only)."""
	return _edgeTable(decodeEdge(edge))


_SNELL = snellProfile()


KNOWN_KEYS = ('style', 'look', 'tint', 'tint-amount', 'blur', 'refraction', 'shine', 'depth', 'bend', 'dispersion',
              'middle-dispersion', 'saturate', 'zoom', 'haze', 'blur-rim', 'blur-falloff', 'fill', 'vibrancy',
              'edge-bleed', 'edge', 'light', 'color',
              'face-white', 'face-black', 'face-saturation', 'face-fill', 'face-fill-alpha', 'face-max-luminance',
              'blur-fill', 'blur-fill-lighten', 'blur-fill-darken', 'blur-fill-normal',
              'highlight-amount', 'highlight-spread', 'highlight-height', 'highlight-offset', 'highlight-bias',
              'highlight-angle',
              'shadow-offset', 'shadow-size', 'shadow-height', 'shadow-alpha',
              'ring-shadow-width', 'ring-shadow-blur', 'ring-shadow-blur-radius', 'ring-shadow-offset',
              'ring-shadow-alpha', 'ring-shadow-opacity', 'ring-shadow-mask',
              'depth-blur', 'depth-blur-knots', 'depth-blur-widths', 'depth-blur-distances', 'depth-blur-alphas',
              'rim-dispersion', 'rim-dispersion-width', 'spectral-split', 'bevel-gather')
KNOWN_LOOKS = ('thin',)


def _pair(value, label):
	if isinstance(value, str) or not hasattr(value, '__iter__'):
		raise ValueError(f'glass {label} must be a pair of numbers, not {value!r}')
	items = list(value)
	if len(items) != 2:
		raise ValueError(f'glass {label} must be a pair of numbers, not {value!r}')
	x, y = (float(v) for v in items)
	if not (math.isfinite(x) and math.isfinite(y)):
		raise ValueError(f'glass {label} must be finite numbers, not {value!r}')
	return x, y


def _quad(value, label, low=0.0, high=1.0, increasing=False):
	if isinstance(value, (str, bytes)) or not hasattr(value, '__iter__'):
		raise ValueError(f'glass {label} must be four numbers, not {value!r}')
	items = list(value)
	if len(items) != 4:
		raise ValueError(f'glass {label} must be four numbers, not {value!r}')
	numbers = []
	for item in items:
		if isinstance(item, (bool, str)) or not isinstance(item, (int, float)) or not math.isfinite(float(item)):
			raise ValueError(f'glass {label} must be four finite numbers, not {value!r}')
		number = float(item)
		if number < low or number > high:
			raise ValueError(f'glass {label} must be between {low:g} and {high:g}, not {value!r}')
		numbers.append(number)
	if increasing and any(b <= a for a, b in zip(numbers, numbers[1:])):
		raise ValueError(f'glass {label} must be strictly increasing, not {value!r}')
	return tuple(numbers)


def decode(value: Any) -> Glass | None:
	"""``frost``, ``liquid``, or a mapping with ``style`` and any of the keys in `KNOWN_KEYS` (`tint`, `tint-amount`,
	`blur`, `bend`, `shine`, `depth`, `light`, `color`, ...). ``None``/``false``/``off`` is no glass. Unknown keys and
	unknown `look` values warn (a warning lists the known ones); `refraction` is a deprecated alias for `bend`.

	``blur-rim``, ``blur-falloff``, ``fill``, ``vibrancy`` and ``edge-bleed`` are read by the GPU tier only
	(`borosilicate.gpu`); the CPU face ignores them, so it is unchanged.

	The opt-in material layers (``face-*``, ``blur-fill*`` and ``highlight-*`` keys) have identity defaults: leaving
	them out keeps the existing output. They are implemented on both the CPU model and the GPU shaders."""
	if value in (None, False, 0, '', 'off', 'none', 'false'):
		return None
	if value is True:
		return Glass()
	if isinstance(value, str):
		value = dict(MATERIALS[value.casefold()]) if value.casefold() in MATERIALS else {'style': value}
	if not isinstance(value, dict):
		raise ValueError(f'glass is frost, liquid or a mapping, not {value!r}')
	unknown = sorted(set(value) - set(KNOWN_KEYS))
	if unknown:
		warnings.warn(f'glass spec ignores unknown key(s) {", ".join(map(str, unknown))}; known keys: '
		              f'{", ".join(KNOWN_KEYS)}', UserWarning, stacklevel=2)
	style = str(value.get('style', 'frost')).casefold()
	if style not in STYLES:
		raise ValueError(f'glass style {style!r} is not one of {", ".join(STYLES)}')
	if 'look' in value and value['look'] not in (None, ''):
		look = str(value['look']).casefold()
		if look not in KNOWN_LOOKS:
			warnings.warn(f'glass look {value["look"]!r} is not one of {", ".join(KNOWN_LOOKS)}; ignored',
			              UserWarning, stacklevel=2)
	# Liquid starts from a clear, barely frosted glass with a light wash of white.
	fields = dict(LIQUID) if style == 'liquid' else {}
	if style == 'liquid' and str(value.get('look', '')).casefold() == 'thin':
		fields.update(THIN)
	if 'tint' in value:
		fields['tint'] = _rgb(value['tint'])
	if 'color' in value:
		fields['color'] = _rgb(value['color'])
	if 'light' in value:
		fields['light'] = _pair(value['light'], 'light')
	deprecated = 'refraction' in value
	if deprecated:
		warnings.warn("glass key 'refraction' is deprecated; use 'bend'", DeprecationWarning, stacklevel=2)
	for key, name in (('tint-amount', 'tintAmount'), ('blur', 'blur'), ('refraction', 'refraction'), ('shine', 'shine'),
			('depth', 'depth'), ('bend', 'bend'), ('dispersion', 'dispersion'), ('middle-dispersion', 'middleDispersion'), ('saturate', 'saturate'), ('zoom', 'zoom'), ('haze', 'haze'),
			('blur-rim', 'blurRim'), ('blur-falloff', 'blurFalloff'), ('fill', 'fill'), ('vibrancy', 'vibrancy'), ('edge-bleed', 'edgeBleed')):
		if key in value:
			number = float(value[key])
			if number < 0:
				raise ValueError(f'glass {key} cannot be negative')
			fields[name] = number
	if 'edge' in value:
		fields['edge'] = decodeEdge(value['edge'])
	for key, name in (('face-white', 'faceWhite'), ('face-black', 'faceBlack'), ('face-saturation', 'faceSaturation'),
			('face-fill-alpha', 'faceFillAlpha'), ('face-max-luminance', 'faceMaxLuminance'),
			('blur-fill', 'blurFill'), ('blur-fill-lighten', 'blurFillLighten'), ('blur-fill-darken', 'blurFillDarken'),
			('blur-fill-normal', 'blurFillNormal'), ('highlight-amount', 'highlightAmount'),
			('highlight-spread', 'highlightSpread'), ('highlight-height', 'highlightHeight')):
		if key in value:
			number = float(value[key])
			if not math.isfinite(number) or number < 0:
				raise ValueError(f'glass {key} must be a finite number zero or more, not {value[key]!r}')
			fields[name] = number
	if 'face-fill' in value:
		fields['faceFill'] = _rgb(value['face-fill'])
	for key, name in (('highlight-offset', 'highlightOffset'), ('highlight-bias', 'highlightBias')):
		if key in value:
			number = float(value[key])
			if not math.isfinite(number):
				raise ValueError(f'glass {key} must be a finite number, not {value[key]!r}')
			fields[name] = number
	if 'highlight-angle' in value:
		if value['highlight-angle'] is None:
			fields['highlightAngle'] = None
		else:
			number = float(value['highlight-angle'])
			if not math.isfinite(number):
				raise ValueError(f'glass highlight-angle must be a finite number or None, not {value["highlight-angle"]!r}')
			fields['highlightAngle'] = number
	if 'shadow-offset' in value:
		fields['shadowOffset'] = _pair(value['shadow-offset'], 'shadow-offset')
	if 'ring-shadow-offset' in value:
		fields['ringShadowOffset'] = _pair(value['ring-shadow-offset'], 'ring-shadow-offset')
	for key, name in (('shadow-size', 'shadowSize'), ('shadow-height', 'shadowHeight'),
			('ring-shadow-width', 'ringShadowWidth'), ('ring-shadow-blur', 'ringShadowBlur'),
			('ring-shadow-blur-radius', 'ringShadowBlur'),
			('depth-blur', 'depthBlur'), ('rim-dispersion', 'rimDispersion'),
			('rim-dispersion-width', 'rimDispersionWidth'), ('spectral-split', 'spectralSplit')):
		if key in value:
			number = float(value[key])
			if not math.isfinite(number) or number < 0:
				raise ValueError(f'glass {key} must be a finite number zero or more, not {value[key]!r}')
			fields[name] = number
	if 'bevel-gather' in value:
		number = float(value['bevel-gather'])
		if not math.isfinite(number) or not 0.0 <= number <= 1.0:
			raise ValueError(f'glass bevel-gather must be a finite number between 0 and 1, not {value["bevel-gather"]!r}')
		fields['bevelGather'] = number
	for key, name in (('shadow-alpha', 'shadowAlpha'), ('ring-shadow-alpha', 'ringShadowAlpha'),
			('ring-shadow-opacity', 'ringShadowAlpha')):
		if key in value:
			number = float(value[key])
			if not math.isfinite(number) or not 0.0 <= number <= 1.0:
				raise ValueError(f'glass {key} must be a finite number between 0 and 1, not {value[key]!r}')
			fields[name] = number
	if 'ring-shadow-mask' in value:
		mask = value['ring-shadow-mask']
		if isinstance(mask, bool):
			fields['ringShadowMask'] = mask
		elif isinstance(mask, (int, float)) and mask in (0, 1):
			fields['ringShadowMask'] = bool(mask)
		else:
			raise ValueError(f'glass ring-shadow-mask must be true or false, not {mask!r}')
	if 'depth-blur-knots' in value or 'depth-blur-distances' in value:
		knots = value.get('depth-blur-knots', value.get('depth-blur-distances'))
		fields['depthBlurKnots'] = _quad(knots, 'depth-blur-knots', 0.0, 1.0, increasing=True)
	if 'depth-blur-widths' in value or 'depth-blur-alphas' in value:
		widths = value.get('depth-blur-widths', value.get('depth-blur-alphas'))
		fields['depthBlurWidths'] = _quad(widths, 'depth-blur-widths', 0.0, 1.0)
	if style == 'liquid' and 'refraction' in fields and 'bend' not in fields:
		# The old knob, how far in the rim reached as a share of the short side, as the bevel's own bend.
		fields['bend'] = fields['refraction'] / fields.get('depth', Glass.depth)
	return Glass(style=style, **fields)


def _rgb(value) -> tuple[float, float, float]:
	if isinstance(value, str):
		text = value.lstrip('#')
		if len(text) in (3, 4):
			text = ''.join(c * 2 for c in text)
		return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))
	r, g, b = (float(x) for x in list(value)[:3])
	return (r, g, b) if max(r, g, b) <= 1 else (r / 255, g / 255, b / 255)


def _runningMean(a: np.ndarray, size: int, axis: int, mode: str = 'nearest') -> np.ndarray:
	"""`scipy.ndimage.uniform_filter1d(a, size, axis, mode='nearest')` for odd `size`, in numpy (float32 out)."""
	r = size // 2
	a = np.moveaxis(np.asarray(a, dtype=np.float64), axis, 0)
	padded = np.concatenate([np.repeat(a[:1], r, axis=0), a, np.repeat(a[-1:], r, axis=0)], axis=0)
	c = np.cumsum(padded, axis=0)
	c = np.concatenate([np.zeros_like(c[:1]), c], axis=0)
	out = (c[size:] - c[:-size]) / size
	return np.moveaxis(out, 0, axis).astype(np.float32)


def boxBlur(a: np.ndarray, radius: float) -> np.ndarray:
	"""Three passes of a separable box blur (close to a Gaussian), edges clamped.

	`scipy.ndimage.uniform_filter1d` is the same running mean in C (3x faster than the cumulative sum this used to be,
	and the result is bit for bit the same float32)."""
	r = max(1, int(radius))
	if a.dtype == np.float32 and a.ndim in (2, 3):
		fast = native.boxBlur(a, r)  # the same running mean in C (None without the kernels)
		if fast is not None:
			return fast
	try:
		from scipy.ndimage import uniform_filter1d
	except ImportError:  # scipy is optional: the same clamped-edge running mean from a cumulative sum
		uniform_filter1d = _runningMean
	a = np.asarray(a, dtype=np.float32)
	for axis in (0, 1):
		for _ in range(3):
			a = uniform_filter1d(a, 2 * r + 1, axis=axis, mode='nearest')
	return a


_SDF: dict = {}


def roundedRectDistance(w: int, h: int, radius: float, squircle: bool = False) -> np.ndarray:
	"""Signed distance to a rounded rectangle (kept per shape, read-only: it depends on nothing else); see `_roundedRectDistance`.
	A radius of at least half the short side is always a circle (or capsule) — `squircle` is ignored there."""
	short = min(w, h)
	if radius >= short / 2:
		squircle = False
	key = (w, h, round(float(radius), 3), bool(squircle))
	hit = _SDF.get(key)
	if hit is None:
		hit = _roundedRectDistance(w, h, radius, squircle)
		hit.setflags(write=False)
		if len(_SDF) > 48:
			_SDF.clear()
		_SDF[key] = hit
	return hit


def _roundedRectDistance(w: int, h: int, radius: float, squircle: bool = False) -> np.ndarray:
	"""Signed distance to a rounded rectangle, negative inside. `squircle` swaps the circle at each corner for a flatter curve (a continuous-curvature corner). A radius of at least half the short side is a circle/capsule."""
	if radius >= min(w, h) / 2:
		squircle = False
	if squircle:
		radius = min(radius*1.25, min(w, h)/2)
	ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
	xs += .5
	ys += .5
	qx = np.abs(xs - w / 2) - (w / 2 - radius)
	qy = np.abs(ys - h / 2) - (h / 2 - radius)
	ox, oy = np.maximum(qx, 0), np.maximum(qy, 0)
	outer = np.power(ox**4 + oy**4, .25) if squircle else np.hypot(ox, oy)
	return outer + np.minimum(np.maximum(qx, qy), 0) - radius


def render(ground: np.ndarray, x: int, y: int, w: int, h: int, radius: float, glass: Glass, squircle: bool = False,
           collect: Optional[dict] = None) -> np.ndarray:
	"""The face of a ``w`` by ``h`` card whose top left is at ``x, y`` on ``ground`` (H x W x 3 floats, 0..1). Returns
	``h`` x ``w`` x 4 straight RGBA; when a drop shadow or unmasked ring shadow is active the canvas is expanded on every
	side by `shadowPad(glass, short)` and the face sits centred inside it."""
	native.warm()  # start the C kernel build in the background if it has not been started yet (after the engine env is set)
	short = min(w, h)
	rad = min(radius, short / 2)
	GH, GW = ground.shape[:2]
	tint = np.array(glass.tint, np.float32)
	sdf = roundedRectDistance(w, h, rad, squircle)
	mask = np.clip(.5 - sdf, 0, 1)[..., None]

	pad = int(.25 * short)
	x0, y0 = max(0, x - pad), max(0, y - pad)
	x1, y1 = min(GW, x + w + pad), min(GH, y + h + pad)
	big = np.zeros((h + 2 * pad, w + 2 * pad, 3), np.float32)  # the ground around the card, mirrored where the card nears the scene's edge
	sub = ground[y0:y1, x0:x1, :3]
	big[:] = np.pad(sub, ((y0 - (y - pad), (y + h + pad) - y1), (x0 - (x - pad), (x + w + pad) - x1), (0, 0)), mode='symmetric')
	oy = ox = pad
	inside = np.clip(-sdf, 0, 1e9)
	amount = glass.tintAmount

	if collect is not None:
		collect.update(ground=ground, big=big, sdf=sdf, mask=mask)

	if glass.style == 'frost':
		blurred = boxBlur(big, glass.blur * short)[oy:oy + h, ox:ox + w]  # liquid blurs its own way, so only frost pays for this
		if glass.depthBlur > 0.0:
			deep = boxBlur(big, (glass.blur + glass.depthBlur) * short)[oy:oy + h, ox:ox + w]
			eff = _depthBlurWidth(glass, np.clip(-sdf, 0.0, None) / short)[..., None]
			blurred = blurred * (1.0 - eff) + deep * eff
		out = blurred * (1 - amount) + tint * amount
		out = 1.12 * (out - .5) + .53
		out = _applyLumaCap(_applyFace(out, glass), glass)
		rim = np.exp(-inside / (.008 * short))
		top = np.linspace(1, 0, h, dtype=np.float32)[:, None]
		out = out + (rim * (.18 + .30 * top) * glass.shine * RIM_GAIN)[..., None]
	else:
		out = _liquid(big, pad, w, h, rad, sdf, glass, short, squircle, collect)
	if glass.shadowAlpha > 0.0 or glass.ringShadowAlpha > 0.0:
		return _composeShadow(np.clip(out, 0, 1), mask, w, h, rad, squircle, glass, short)
	return np.concatenate([np.clip(out, 0, 1), mask], axis=-1).astype(np.float32)


def _taps(shape, xs: np.ndarray, ys: np.ndarray):
	"""Where a picture of `shape` (H, W) is read at fractional points, edges clamped: the four neighbours' flat indices'
	first corner, the row stride and the two fractions. Worked out once for every plane read at the same points."""
	H, W = shape
	xs = np.clip(xs, 0, W - 1.001)
	ys = np.clip(ys, 0, H - 1.001)
	x0, y0 = xs.astype(np.int32), ys.astype(np.int32)
	return y0 * W + x0, W, xs - x0, ys - y0


def _gather(plane: np.ndarray, taps) -> np.ndarray:
	"""A contiguous H x W plane read at `_taps`, bilinear. (A flat `take` is several times quicker than fancy indexing
	a 3-D picture four times, and the arithmetic is the same.)"""
	i, stride, fx, fy = taps
	flat = plane.reshape(-1)
	top = flat.take(i) * (1 - fx) + flat.take(i + 1) * fx
	bottom = flat.take(i + stride) * (1 - fx) + flat.take(i + stride + 1) * fx
	return top * (1 - fy) + bottom * fy


_LUMA = np.array((.2126, .7152, .0722), np.float32)


def _applyFace(out: np.ndarray, glass: Glass) -> np.ndarray:
	"""Face colour transfer (luma white/black, chroma saturation) then face fill; identity at the defaults."""
	if glass.faceWhite == 1.0 and glass.faceBlack == 0.0 and glass.faceSaturation == 1.0 and glass.faceFillAlpha <= 0.0:
		return out
	luma = out @ _LUMA
	transferred = ((glass.faceWhite - glass.faceBlack) * luma + glass.faceBlack)[..., None] + glass.faceSaturation * (out - luma[..., None])
	out = np.clip(transferred, 0.0, 1.0)
	if glass.faceFillAlpha > 0.0:
		alpha = min(1.0, float(glass.faceFillAlpha))
		out = out * (1.0 - alpha) + np.array(glass.faceFill, np.float32) * alpha
	return out


def _applyLumaCap(out: np.ndarray, glass: Glass) -> np.ndarray:
	"""Clamp the face's Rec.709 luminance to `faceMaxLuminance`, keeping hue (0 leaves it alone)."""
	if glass.faceMaxLuminance <= 0.0:
		return out
	luma = out @ _LUMA
	scale = np.where(luma > glass.faceMaxLuminance, glass.faceMaxLuminance / np.maximum(luma, 1e-6), 1.0)
	return np.clip(out * scale[..., None], 0.0, 1.0)


def _applyBlurFill(out: np.ndarray, fill: np.ndarray, glass: Glass) -> np.ndarray:
	"""Blur fill: lighten/darken max/min blend with a coarse blurred backdrop, then a normal mix toward it."""
	lighten = min(1.0, max(0.0, float(glass.blurFillLighten)))
	darken = min(1.0, max(0.0, float(glass.blurFillDarken)))
	normal = min(1.0, max(0.0, float(glass.blurFillNormal)))
	if lighten + darken == 0.0 and normal == 0.0:
		return out
	shared = lighten + darken
	if shared > 1.0:
		lighten, darken = lighten / shared, darken / shared
	blended = lighten * np.maximum(out, fill) + darken * np.minimum(out, fill) + (1.0 - lighten - darken) * out
	return blended * (1.0 - normal) + fill * normal


def _applyHighlight(out: np.ndarray, glass: Glass, ox: np.ndarray, oy: np.ndarray, sdf: np.ndarray, short: float) -> np.ndarray:
	"""Directional key/fill rim: two-sided angular lobe on the rim band, with colour bias (off at highlightAmount 0)."""
	if glass.highlightAmount <= 0.0 or glass.shine <= 0.0:
		return out
	if glass.highlightAngle is not None:
		lx, ly = math.cos(float(glass.highlightAngle)), math.sin(float(glass.highlightAngle))
	else:
		lx, ly = glass.light
	norm = math.hypot(lx, ly) or 1.0
	lx, ly = lx / norm, ly / norm
	band_w = max(1.0, 0.03 * float(glass.highlightHeight) * short)
	d = sdf - float(glass.highlightOffset) * band_w
	band = np.exp(np.minimum(d, 0.0) / band_w)
	align = ox * lx + oy * ly
	spread = math.cos(float(glass.highlightSpread))
	lobe = np.clip((align - spread) / max(1.0 - spread, 1e-6), 0.0, 1.0)
	amount_factor = 1.0 / max(float(glass.highlightAmount), 1e-6) - 2.0
	response = lobe / np.maximum(amount_factor * (1.0 - lobe) + 1.0, 1e-6)
	highlight = np.clip(band * response * float(glass.shine), 0.0, 1.0)
	out = out * (1.0 - highlight[..., None]) + highlight[..., None]
	if glass.highlightBias != 0.0:
		out = np.clip((1.0 + glass.highlightBias * highlight[..., None] * (3.0 - 2.0 * out)) * out, 0.0, 1.0)
	return out


def _gaussianShadowFalloff(z: np.ndarray) -> np.ndarray:
	"""Degree-9 odd minimax approximation to 0.5 * (1 - erf(z) / erf(2)) over z in [-2, 2] (1 at -2, 0.5 at 0, 0 at 2)."""
	clamped = np.clip(z, -2.0, 2.0).astype(np.float32)
	z2 = clamped * clamped
	poly = ((((-0.0005269 * z2 + 0.0076296) * z2 - 0.0482727) * z2 + 0.1836938) * z2 - 0.565899)
	return np.clip(0.5 + clamped * poly, 0.0, 1.0)


def shadowPad(glass: Glass, short: float) -> int:
	"""Device pixels the drop/ring shadow extends beyond the pane on every side (0 when no shadow is active)."""
	short = float(short)
	pad = 0.0
	if glass.shadowAlpha > 0.0:
		size = max(0.0, float(glass.shadowSize)) * short
		dx = float(glass.shadowOffset[0]) * short
		dy = (float(glass.shadowOffset[1]) + float(glass.shadowHeight)) * short
		pad = max(pad, 2.0 * size + max(abs(dx), abs(dy)) + 2.0)
	if glass.ringShadowAlpha > 0.0 and not glass.ringShadowMask:
		blur = max(0.5, float(glass.ringShadowBlur) * short)
		width = float(glass.ringShadowWidth) * short
		dx = float(glass.ringShadowOffset[0]) * short
		dy = float(glass.ringShadowOffset[1]) * short
		pad = max(pad, 2.0 * blur + width + max(abs(dx), abs(dy)) + 2.0)
	return int(math.ceil(pad)) if pad > 0.0 else 0


def _depthBlurWidth(glass: Glass, d: np.ndarray) -> np.ndarray:
	"""Piecewise-linear active share of `depthBlur` at inward distance `d` (share of the short side)."""
	k0, k1, k2, k3 = glass.depthBlurKnots
	w0, w1, w2, w3 = glass.depthBlurWidths
	r0 = np.clip((d - k0) / max(k1 - k0, 1e-6), 0.0, 1.0)
	r1 = np.clip((d - k1) / max(k2 - k1, 1e-6), 0.0, 1.0)
	r2 = np.clip((d - k2) / max(k3 - k2, 1e-6), 0.0, 1.0)
	return (w0 - (w0 - w1) * r0 - (w1 - w2) * r1 - (w2 - w3) * r2).astype(np.float32)


def _sdfCanvas(cw: int, ch: int, pw: int, ph: int, rad: float, squircle: bool, cx: float, cy: float,
               shift: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
	"""Signed distance to a `pw` x `ph` rounded rectangle centred at (cx, cy) on a `cw` x `ch` canvas, optionally shifted."""
	if rad >= min(pw, ph) / 2:
		squircle = False
	if squircle:
		rad = min(rad * 1.25, min(pw, ph) / 2)
	ys, xs = np.mgrid[0:ch, 0:cw].astype(np.float32)
	xs += 0.5 - shift[0] - cx
	ys += 0.5 - shift[1] - cy
	qx = np.abs(xs) - (pw / 2 - rad)
	qy = np.abs(ys) - (ph / 2 - rad)
	ox, oy = np.maximum(qx, 0), np.maximum(qy, 0)
	outer = np.power(ox ** 4 + oy ** 4, .25) if squircle else np.hypot(ox, oy)
	return outer + np.minimum(np.maximum(qx, qy), 0) - rad


def _shadowAndRing(w: int, h: int, rad: float, squircle: bool, glass: Glass, short: float, pad: int):
	"""CPU drop-shadow alpha and ring-shadow weight arrays on the expanded canvas (or the face when pad is 0)."""
	cw, ch = w + 2 * pad, h + 2 * pad
	cx, cy = cw / 2.0, ch / 2.0
	shadow = None
	ring = None
	if glass.shadowAlpha > 0.0:
		dx = float(glass.shadowOffset[0]) * short
		dy = (float(glass.shadowOffset[1]) + float(glass.shadowHeight)) * short
		size = max(float(glass.shadowSize) * short, 0.5)
		sdf = _sdfCanvas(cw, ch, w, h, rad, squircle, cx, cy, (dx, dy))
		shadow = (float(glass.shadowAlpha) * _gaussianShadowFalloff(sdf / size)).astype(np.float32)
	if glass.ringShadowAlpha > 0.0:
		dx = float(glass.ringShadowOffset[0]) * short
		dy = float(glass.ringShadowOffset[1]) * short
		blur = max(float(glass.ringShadowBlur) * short, 0.5)
		width = float(glass.ringShadowWidth) * short
		sdf = _sdfCanvas(cw, ch, w, h, rad, squircle, cx, cy, (dx, dy))
		r0 = sdf / blur
		r1 = r0 + width / blur
		band = np.clip(_gaussianShadowFalloff(r0 * 0.70710678) - _gaussianShadowFalloff(r1 * 0.70710678), 0.0, 1.0)
		ring = (float(glass.ringShadowAlpha) * band).astype(np.float32)
	return shadow, ring


def _composeShadow(face: np.ndarray, mask: np.ndarray, w: int, h: int, rad: float, squircle: bool,
                   glass: Glass, short: float) -> np.ndarray:
	"""Apply ring shadow (inside) and drop shadow (exterior, expanding the canvas by `shadowPad`)."""
	spad = shadowPad(glass, short)
	shadow, ring = _shadowAndRing(w, h, rad, squircle, glass, short, spad)
	out = np.array(face, dtype=np.float32, copy=True)
	if ring is not None:
		rc = ring[spad:spad + h, spad:spad + w]
		if glass.ringShadowMask:
			weight = np.clip(rc * mask[..., 0], 0.0, 1.0)
		else:
			weight = np.clip(rc, 0.0, 1.0)
		out = out * (1.0 - weight[..., None])
	if spad == 0:
		return np.concatenate([np.clip(out, 0, 1), mask], axis=-1).astype(np.float32)
	cw, ch = w + 2 * spad, h + 2 * spad
	canvas = np.zeros((ch, cw, 4), np.float32)
	face_a = np.zeros((ch, cw), np.float32)
	face_a[spad:spad + h, spad:spad + w] = mask[..., 0]
	sh_a = np.zeros((ch, cw), np.float32)
	if shadow is not None:
		sh_a = shadow
	elif glass.shadowAlpha > 0.0:
		sh_a[:] = 0.0
	if ring is not None and not glass.ringShadowMask:
		sh_a = np.clip(sh_a + ring * (1.0 - sh_a), 0.0, 1.0)
	total_a = face_a + sh_a * (1.0 - face_a)
	face_rgb = np.zeros((ch, cw, 3), np.float32)
	face_rgb[spad:spad + h, spad:spad + w] = out
	safe = np.maximum(total_a, 1e-6)
	canvas[..., :3] = face_rgb * (face_a[..., None] / safe[..., None])
	canvas[..., 3] = total_a
	return canvas


#: Where the key light comes from (upper left) and its weaker echo (lower right), as unit vectors on screen.
KEY = np.array((-0.7071, -0.7071), np.float32)
#: Multiplier for the moving key rim (the hairline and fill rim are not affected); the website light-map exporter sets
#: it to 0 to render the base picture. 1.0 is the normal look.
RIM_GAIN = 1.0


_GEOMETRY: dict = {}
_RIM_NORMALS: dict = {}


def _rim_normal_map(w, h, rad, squircle, depth, short, sdf):
	"""The rim's unit normal (screen space, y down) and its rim mask for a liquid shape, cached per shape. It depends
	only on the shape, not on the picture behind it or the light."""
	key = (w, h, round(rad, 2), squircle, round(depth, 2))
	hit = _RIM_NORMALS.get(key)
	if hit is not None:
		return hit
	ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
	fx, fy = xs + .5 - w / 2, ys + .5 - h / 2
	rx, ry = np.abs(fx) - w / 2 + rad, np.abs(fy) - h / 2 + rad
	inCorner = (rx > 0) & (ry > 0)
	rl = np.maximum(np.hypot(rx, ry), 1e-4)
	nx = np.where(inCorner, np.sign(fx) * rx / rl, np.where(rx > ry, np.sign(fx), 0)).astype(np.float32)
	ny = np.where(inCorner, np.sign(fy) * ry / rl, np.where(rx > ry, 0, np.sign(fy))).astype(np.float32)
	band = np.exp(np.minimum(sdf, 0) / max(1.5, .014 * short)).astype(np.float32)
	hit = (nx, ny, band)
	for a in hit:
		a.setflags(write=False)
	if len(_RIM_NORMALS) > 48:
		_RIM_NORMALS.clear()
	_RIM_NORMALS[key] = hit
	return hit


def rimNormalMap(w, h, radius, squircle=False, glass=None):
	"""The rim normal map `(nx, ny, band)` for a `w` x `h` liquid pane at pixel scale, from the same geometry the face
	uses. `glass` only supplies the bevel depth share (default `Glass()`)."""
	glass = Glass() if glass is None else glass
	short = min(w, h)
	rad = min(radius, short / 2)
	depth = max(2.0, glass.depth * short)
	sdf = roundedRectDistance(w, h, rad, squircle)
	return _rim_normal_map(w, h, rad, squircle, depth, short, sdf)


def _geometry(w, h, rad, squircle, depth, short, sdf, light=(-0.672, -0.740)):
	"""Everything about a liquid face that depends only on the card's shape, not on the picture behind it: built once
	per (size, radius, corners, bevel) and kept, so a face rebuilt for a new sky only pays for the sampling."""
	lx, ly = light
	norm = math.hypot(lx, ly) or 1.0
	lx, ly = lx / norm, ly / norm
	key = (w, h, round(rad, 2), squircle, round(depth, 2), round(lx, 2), round(ly, 2))
	hit = _GEOMETRY.get(key)
	if hit is not None:
		return hit
	ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
	fx, fy = xs + .5 - w / 2, ys + .5 - h / 2
	# The way in from the rim is the gradient of the smoothed bevel height: it turns smoothly through every corner,
	# where joining one side's normal to the corner's left a hard diagonal seam that the bend then folded like a crease.
	turn = min(max(rad, depth), min(w, h) / 2)
	qx, qy = np.abs(fx) - w / 2 + turn, np.abs(fy) - h / 2 + turn
	x = boxBlur(np.clip(-sdf / depth, 0, 1).astype(np.float32), max(1.5, depth * .22))  # the kink in the height map, smoothed
	gy, gx = np.gradient(-x)
	length = np.maximum(np.hypot(gx, gy), 1e-6)
	ox = (gx / length).astype(np.float32)
	oy = (gy / length).astype(np.float32)
	# A corner bends hardest; `into` is how far into a corner a pixel is.
	t = np.clip(np.minimum(qx, qy) / (.5 * turn), 0, 1)
	into = t * t * (3 - 2 * t)
	# Specular light: a bright line hugging the rim, fading inward over a few pixels, brightest where the rim faces the
	# light (`light`, toward the sun on the screen; upper left by default) with a weaker echo opposite, as macOS lights
	# its glass. The normal map and rim mask depend only on the shape; the light is one dot product.
	nx, ny, band = _rim_normal_map(w, h, rad, squircle, depth, short, sdf)
	towards = nx * lx + ny * ly
	facing = np.maximum(towards, 0) ** 2 * .9 + np.maximum(-towards, 0) ** 2 * .35 + .12
	rimLight = (band * facing).astype(np.float32)
	hairline = (np.clip(1 + sdf / 1.25, 0, 1) * (.08 + .13 * oy**2)).astype(np.float32)
	hit = (fx, fy, qx, qy, turn, x, ox, oy, into, rimLight, hairline)
	for a in hit:
		if isinstance(a, np.ndarray):
			a.setflags(write=False)
	if len(_GEOMETRY) > 32:
		_GEOMETRY.clear()
	_GEOMETRY[key] = hit
	return hit


def _liquid(big, pad, w, h, rad, sdf, glass: Glass, short, squircle, collect: Optional[dict] = None):
	"""Liquid glass (technique after Glisse, github.com/0kzh/glisse, and liquid-dom,
	github.com/AndrewPrifer/liquid-dom, both MIT; the technique, not their code).

	A bevel `depth` wide runs round the rim, its height a convex squircle. A ray straight down through it is bent by
	Snell's law (index 1.5) and lands further in, most at the very rim, so the rim shows the ground from inside the
	card, squeezed; the flat middle shows the ground where it is, only softened a little. Red, green and blue each
	have their own index (`dispersion`), so the bent part fringes. What shows through is saturated, then lightly
	tinted. At the rim the glass also reflects what is just outside it where that is brighter than what it refracts,
	and catches a key light from the upper left and its echo from the lower right in a thin band."""
	depth = max(2.0, glass.depth * short)
	# The bevel reads a field whose corner radius is at least its own width. Inset contours of a rounded rectangle
	# lose their arc once the inset passes the corner radius, and every contour deeper than that is a sharp
	# rectangle: that corner is the diagonal crease the bend used to fold. With the radius kept at the bevel width
	# every contour stays an arc, and the slight blur removes the C0 kink where an arc meets a side.
	fx, fy, qx, qy, turn, x, ox, oy, into, rimLight, hairline = _geometry(w, h, rad, squircle, depth, short, sdf, glass.light)
	rimLight = (rimLight * RIM_GAIN).astype(np.float32)
	soft = boxBlur(big, max(1.0, glass.blur * short * .5))
	deep = None
	eff = None
	if glass.depthBlur > 0.0:
		deep = boxBlur(big, max(1.0, (glass.blur + glass.depthBlur) * short * .5))
		eff = _depthBlurWidth(glass, np.clip(-sdf, 0.0, None) / short)
	zoom = max(.25, glass.zoom)
	if collect is None and not glass.materialExtras():
		fast = _liquidNative(big, soft, pad, w, h, sdf, glass, short, depth, zoom, (fx, fy, x, ox, oy, into, rimLight, hairline))
		if fast is not None:
			return fast
	# How far in the ground is drawn: a ray straight down through the squircle bevel, bent by Snell's law
	# (`snellProfile`), scaled by `bend`. The corners need no boost: the profile already bends them from both sides.
	bend = min(float(glass.bend), 1.0)
	pull = bend * depth * np.interp(x, np.linspace(0, 1, SNELL_LUT), edgeTable(glass.edge)).astype(np.float32)
	if glass.bevelGather > 0.0:
		# Opt-in bevel gather: a narrow band whose sine bump pulls the sampled backdrop inward, opposite the
		# Snell bevel's outward pull, and composes with it instead of replacing it.
		gather = float(glass.bevelGather) * bend * depth * x * np.sin(np.pi * x)
		pull = pull - gather
	channels = []
	# The bevel is the clear part of the pane and the flat middle is the frosted part: the magnified ground inside the
	# bevel is read from the sharp picture, and the frost fades in as the surface flattens out. Sampling the blurred
	# picture everywhere made a wide bevel look milky instead of like a lens.
	frost = x
	uvs = []
	for channel, k in enumerate((1.0, 0.0, -1.0)):
		# Each colour has its own magnification, so the flat middle fringes too, not only where the rim pulls.
		zk = zoom * (1.0 + .03 * glass.middleDispersion * glass.dispersion * k * (1.0 - into))
		cx, cy = pad + w / 2 + fx / zk - .5, pad + h / 2 + fy / zk - .5
		reach = pull * (1 + .08 * glass.dispersion * k * (1 - into))
		sx, sy = cx - ox * reach, cy - oy * reach
		uvs.append((sx / max(1, big.shape[1] - 1), sy / max(1, big.shape[0] - 1)))
		taps = _taps(big.shape[:2], sx, sy)  # the sharp and the blurred picture are read at the same points
		sharp = _gather(np.ascontiguousarray(big[..., channel]), taps)
		fuzzy = _gather(np.ascontiguousarray(soft[..., channel]), taps)
		if deep is not None:
			fuzzy_deep = _gather(np.ascontiguousarray(deep[..., channel]), taps)
			fuzzy = fuzzy * (1.0 - eff) + fuzzy_deep * eff
		channels.append(sharp * (1 - frost) + fuzzy * frost)
	out = np.stack(channels, axis=-1)
	if collect is not None:
		collect.update(bevel=x, pull=pull, red=channels[0], green=channels[1], blue=channels[2],
		               uv_red=np.stack([uvs[0][0], uvs[0][1], np.zeros_like(uvs[0][0])], -1),
		               uv_green=np.stack([uvs[1][0], uvs[1][1], np.zeros_like(uvs[1][0])], -1),
		               uv_blue=np.stack([uvs[2][0], uvs[2][1], np.zeros_like(uvs[2][0])], -1))
	if glass.spectralSplit > 0.0:
		# Opt-in full-lens spectral split: seven triangularly weighted R/G/B taps across the whole lens, faded
		# in by the pane's frost weight so clear regions stay a single tap.
		mag = float(glass.spectralSplit) * short
		t_split = np.clip(x / 0.35, 0.0, 1.0)
		split_mix = t_split * t_split * (3.0 - 2.0 * t_split)
		base_x = pad + w / 2 + fx / zoom - .5 - ox * pull
		base_y = pad + h / 2 + fy / zoom - .5 - oy * pull
		r_len = np.maximum(np.hypot(fx, fy), 1e-6)
		dir_x, dir_y = fx / r_len, fy / r_len
		planes = [np.ascontiguousarray(big[..., c]) for c in range(3)]
		soft_planes = [np.ascontiguousarray(soft[..., c]) for c in range(3)]
		deep_planes = [np.ascontiguousarray(deep[..., c]) for c in range(3)] if deep is not None else None
		acc_r = np.zeros((h, w), np.float32)
		acc_g = np.zeros((h, w), np.float32)
		acc_b = np.zeros((h, w), np.float32)
		for tap in range(-3, 4):
			s = tap / 3.0
			sx, sy = base_x + s * dir_x * mag, base_y + s * dir_y * mag
			taps = _taps(big.shape[:2], sx, sy)
			rgb = []
			for c in range(3):
				sharp = _gather(planes[c], taps)
				fuzzy = _gather(soft_planes[c], taps)
				if deep_planes is not None:
					fuzzy_deep = _gather(deep_planes[c], taps)
					fuzzy = fuzzy * (1.0 - eff) + fuzzy_deep * eff
				rgb.append(sharp * (1 - frost) + fuzzy * frost)
			if s > 0.0:
				acc_r += s * rgb[0]
			if s < 0.0:
				acc_b += (-s) * rgb[2]
			acc_g += (1.0 - abs(s)) * rgb[1]
		disp = np.stack([acc_r * 0.5, acc_g / 3.0, acc_b * 0.5], axis=-1)
		out = out * (1.0 - split_mix[..., None]) + disp * split_mix[..., None]
	grey = (out @ np.array((.2126, .7152, .0722), np.float32))[..., None]
	out = np.clip(grey + (out - grey) * glass.saturate, 0, 1)
	if glass.blurFill > 0.0 and (glass.blurFillLighten > 0.0 or glass.blurFillDarken > 0.0 or glass.blurFillNormal > 0.0):
		fill_blur = boxBlur(big, max(1.0, glass.blurFill * short * .5))
		out = _applyBlurFill(out, fill_blur[pad:pad + h, pad:pad + w], glass)
	out = _applyFace(out, glass)
	# The bevel stays clearest so it bends what is behind it; the tint is densest just inside it and thins only a
	# little toward the middle, so the pane keeps its own colour; the pane is lit a little from the light's side and
	# falls off away from it.
	inner = np.exp(np.minimum(sdf, 0) / (.18 * short))
	amount = glass.tintAmount * ((1 - x) * 0.85 + x * (0.85 + 0.15 * inner))
	out = out * (1 - amount[..., None]) + np.array(glass.tint, np.float32) * amount[..., None]
	out = _applyLumaCap(out, glass)
	lx, ly = glass.light
	norm = math.hypot(lx, ly) or 1.0
	side = (fx * lx + fy * ly) / (norm * .5 * math.hypot(w, h))  # -1 away from the light .. 1 toward it
	out = np.clip(out * (1 + .10 * side[..., None]) + .04 * np.maximum(side, 0)[..., None], 0, 1)
	if glass.rimDispersion > 0.0:
		# Rim-only 7-tap fringe: a foreground band at the edge, sampled along the outward normal with the
		# triangular channel weights (R toward +offset, B toward -offset, G centred). Does not replace bulk dispersion.
		band = max(float(glass.rimDispersionWidth) * short, 1.0)
		edge = np.clip(1.0 + np.minimum(sdf, 0.0) / band, 0.0, 1.0).astype(np.float32)
		mag = float(glass.rimDispersion) * short * edge
		base_x = pad + w / 2 + fx / zoom - .5 - ox * pull
		base_y = pad + h / 2 + fy / zoom - .5 - oy * pull
		acc_r = np.zeros((h, w), np.float32)
		acc_g = np.zeros((h, w), np.float32)
		acc_b = np.zeros((h, w), np.float32)
		planes = [np.ascontiguousarray(big[..., c]) for c in range(3)]
		for tap in range(-3, 4):
			s = tap / 3.0
			sx, sy = base_x + s * ox * mag, base_y + s * oy * mag
			taps = _taps(big.shape[:2], sx, sy)
			if s > 0.0:
				acc_r += s * _gather(planes[0], taps)
			if s < 0.0:
				acc_b += (-s) * _gather(planes[2], taps)
			acc_g += (1.0 - abs(s)) * _gather(planes[1], taps)
		disp = np.stack([acc_r * 0.5, acc_g / 3.0, acc_b * 0.5], axis=-1)
		out = out * (1.0 - edge[..., None]) + disp * edge[..., None]
	if glass.haze > 0:
		# A milky haze over the flat middle and toward the top; the bevel keeps clear, so what it magnifies is not
		# washed out at the very place the eye is drawn to.
		top = np.clip(.5 - fy / h, 0, 1)
		# Smoky: an even grey veil, not white and no pattern; the middle is frosted rather than whitened, with a
		# faint veil a little stronger toward the top.
		mist = (glass.haze * (.16 * x * x + .10 * top * x))[..., None]
		veil = .62 * (1 + (np.array(glass.color, np.float32) - 1) * HAZE_COLOR)
		out = out * (1 - mist) + veil * mist
	if glass.shine > 0:
		# Specular light (a bright line hugging the rim, brightest where it faces an upper-left key light) and a
		# hairline edge with a faint light along the top and bottom: both are geometry only, see `_geometry`.
		color = np.array(glass.color, np.float32)
		lit = np.clip(rimLight * glass.shine, 0, 1)[..., None]
		out = out * (1 - lit) + color * lit
		lit = (hairline * glass.shine)[..., None]
		out = out * (1 - lit) + color * lit
	out = _applyHighlight(out, glass, ox, oy, sdf, short)
	if collect is not None:
		collect['face'] = out
	return out


_THREADS = max(1, min(4, (os.cpu_count() or 1)))
_POOL = None


def _pool():
	global _POOL
	if _POOL is None:
		from concurrent.futures import ThreadPoolExecutor
		_POOL = ThreadPoolExecutor(_THREADS, thread_name_prefix='glass')
	return _POOL


def _liquidNative(big, soft, pad, w, h, sdf, glass: Glass, short, depth, zoom, geometry):
	"""The rest of `_liquid` as one Rust call (`rust/borosilicate_kernel`) or C pass (`src/borosilicate/native/kernels.c`, same formulas), or None without either."""
	rust = native.rust()
	library = None if rust is not None else native.lib()
	if rust is None and library is None:
		return None
	import ctypes
	f32 = ctypes.POINTER(ctypes.c_float)
	fx, fy, x, ox, oy, into, rimLight, hairline = geometry
	keep = [np.ascontiguousarray(a, dtype=np.float32) for a in (big, soft, fx, fy, x, ox, oy, into, sdf, rimLight, hairline)]
	params = np.array([depth, glass.bend, glass.dispersion, zoom, glass.saturate, glass.tintAmount, glass.haze, glass.shine, short,
	                   *glass.tint, *glass.color, *glass.light, HAZE_COLOR,
	                   float(SNELL_LUT), glass.middleDispersion, *edgeTable(glass.edge)], dtype=np.float64)
	if rust is not None:
		# One call: rayon spreads the rows over every core and the GIL is released for the whole of it.
		return rust.liquid_face(keep[0], keep[1], pad, *keep[2:], params)
	out = np.empty((h, w, 3), np.float32)
	ptr = lambda a: a.ctypes.data_as(f32)
	bigPix, softPix = keep[0], keep[1]
	args = (w, h, pad, bigPix.shape[1], bigPix.shape[0], ptr(bigPix), ptr(softPix), *[ptr(a) for a in keep[2:]],
	        params.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), ptr(out))
	# Row bands on several threads: the call drops the GIL, and every pixel is independent of the others.
	bands = max(1, min(_THREADS, h // 48))
	if bands == 1:
		library.glass_liquid(*args, ctypes.c_long(0), ctypes.c_long(h))
	else:
		edges = [h * k // bands for k in range(bands + 1)]
		list(_pool().map(lambda k: library.glass_liquid(*args, ctypes.c_long(edges[k]), ctypes.c_long(edges[k + 1])), range(bands)))
	return out
