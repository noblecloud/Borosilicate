# Glass styles

A glass style says how one pane looks: its tint, blur, bevel and light. You give it to `GlassView.addPane`, `GlassPane`
or `borosilicate.decode` as a **spec**: a string, a dict, or a ready-made `Glass`.

```python
import borosilicate as pyrex

pyrex.decode('liquid')                                    # a string: just the style
pyrex.decode({'style': 'liquid', 'look': 'thin'})         # a dict
pyrex.decode({'style': 'liquid', 'tint': '#2a8cb0', 'tint-amount': 0.3, 'depth': 0.2})
```

`decode` returns a frozen `Glass` dataclass, or `None` for `None`, `False`, `0`, `''`, `'off'`, `'none'` or `'false'`
(`addPane` raises `ValueError` for those). `True` gives the default `Glass()` (a frost pane). Anything that is not a
string or a dict raises `ValueError`. Keys the decoder does not know are ignored with a `UserWarning` that lists the
known keys; an unknown `look` value warns and lists the known looks (`thin`).

Spec keys use dashes (`tint-amount`). `Glass` fields use camelCase (`tintAmount`). To change one field of a decoded
style, use `dataclasses.replace`:

```python
from dataclasses import replace
thin = pyrex.decode({'style': 'liquid', 'look': 'thin'})
wide = replace(thin, depth=0.25)
```

All sizes are shares of the pane's **short side**, so a style looks the same on any pane size and on any screen.

## The two styles

**`liquid`** is clear glass with a lens edge. A bevel runs round the rim. A ray going straight down through the bevel
is bent by Snell's law (glass index 1.5), so the rim shows the picture from further inside the pane, squeezed. Red,
green and blue are bent by different amounts (dispersion), the colour is boosted, and a thin lit rim and a hairline
edge are added. The flat middle shows the backdrop only a little blurred, and slightly magnified.

**`frost`** blurs the backdrop, mixes in the tint, raises the contrast a little and adds a bright line along the rim,
strongest at the top. It has no bevel, so the lens settings and `edge` do nothing for it.

The default style when a dict has no `style` key is `frost`.

## `look: thin`

`{'style': 'liquid', 'look': 'thin'}` is a preset for liquid glass: refraction through a thin bevel (a twelfth of the
short side), clear, with a light tint. It sets these fields, and any key you also write wins over it:

| field | value |
|---|---|
| `depth` | 0.12 |
| `bend` | 1.0 |
| `dispersion` | 0.5 |
| `tintAmount` | 0.08 |
| `haze` | 0.12 |
| `blur` | 0.003 |
| `shine` | 0.8 |

`look` is read for `liquid` only, and `thin` is the only value. The constants are `borosilicate.THIN` and
`borosilicate.LIQUID`.

Plain `liquid` starts from `LIQUID`: `tint` white, `tint-amount` 0.22, `blur` 0.003, `haze` 0.5, and the field defaults
below.

## Spec keys and `Glass` fields

Defaults in the table are those of the `Glass` dataclass. A `liquid` spec also starts from `LIQUID` (or `THIN`), as
noted in the last column.

| spec key | field | type | default | effect |
|---|---|---|---|---|
| `style` | `style` | `'frost'` or `'liquid'` | `'frost'` | Which style. Case is ignored. Anything else raises `ValueError`. |
| `look` | | `'thin'` | none | Preset, liquid only. See above. |
| `tint` | `tint` | colour | `(0.04, 0.07, 0.13)`; liquid: white | The colour the pane is stained with. See colour formats below. |
| `tint-amount` | `tintAmount` | float | 0.20; liquid: 0.22 | 0 is clear, 1 is solid tint. In liquid the stain is a little lighter toward the flat middle. |
| `blur` | `blur` | float | 0.045; liquid: 0.003 | Blur radius as a share of the short side. For liquid it softens the flat middle only. |
| `refraction` | `refraction` | float | 0.20 | **Deprecated** legacy alias for `bend`, liquid only: how far the rim pushes the picture inward, as a share of the short side. `decode` warns (`DeprecationWarning`) and turns it into `bend = refraction / depth` when you do not give `bend`. Use `bend`. |
| `light` | `light` | `(x, y)` | `(-0.672, -0.740)` | The screen direction toward the light (y down). The rim facing it shines most; there is a weaker echo on the opposite side. It is normalised when used. |
| `color` | `color` | `(r, g, b)` 0..1 | `(1, 1, 1)` | The colour of the light: the rim shines in it, and the haze and the fill rim lean to it. Same colour formats as `tint`. |
| `shine` | `shine` | float | 1.0 | Strength of the rim light and sheen. 0 turns it off. |
| `depth` | `depth` | float | 0.35; thin: 0.12 | Liquid: width of the bevel, a share of the short side. Wider means more of the pane bends. At least 2 px. |
| `bend` | `bend` | float | 1.0 | Liquid: how hard the rim pulls the picture, 0 to 1. Values above 1 are used as 1. |
| `dispersion` | `dispersion` | float | 0.6; thin: 0.5 | Liquid: how far red is bent compared with blue. 0 is no colour split. |
| `middle-dispersion` | `middleDispersion` | float | 1.0 | Liquid: the colour split across the flat middle (each colour is magnified a little differently). 0 is none, 2 is twice the default. |
| `saturate` | `saturate` | float | 1.5 | Liquid: colour boost of what shows through. 1 is none. |
| `zoom` | `zoom` | float | 1.06 | Liquid: magnification of the whole pane. Values below 0.25 are used as 0.25. |
| `haze` | `haze` | float | 0.0; liquid: 0.5; thin: 0.12 | Liquid: a grey milky veil over the middle and toward the top. The bevel stays clear. |
| `edge` | `edge` | edge | `'squircle'` | Liquid: the bevel's cross-section. See [edges](edges.md). |
| `blur-rim` | `blurRim` | float | 0.0 | **GPU only.** Extra blur toward the rim. 0 is none; 1 is about 5% of the short side more at the rim. |
| `blur-falloff` | `blurFalloff` | float | 0.15 | **GPU only.** How far in from the rim the extra blur and the fill rim reach, a share of the short side. |
| `fill` | `fill` | float | 0.35 | **GPU only, liquid.** A softer, wider rim in `color` on the sides away from the light, as a share of the key rim's strength. 0 is off. |
| `vibrancy` | `vibrancy` | float | 0.0 | **GPU only.** 0 to 1. Splits the backdrop into luma and chroma: richer colour at the same brightness. |
| `edge-bleed` | `edgeBleed` | float | 0.0 | **GPU only, liquid.** 0 to 1. Colour of the backdrop just outside the pane bleeds into the rim. |
| `face-white` | `faceWhite` | float | 1.0 | Opt-in face transfer: luma multiplier (`1` keeps luma). Applied to the backdrop before the tint. |
| `face-black` | `faceBlack` | float | 0.0 | Opt-in face transfer: luma offset. |
| `face-saturation` | `faceSaturation` | float | 1.0 | Opt-in face transfer: chroma multiplier about the luma (`1` keeps chroma). |
| `face-fill` | `faceFill` | colour | `(1, 1, 1)` | Opt-in face fill colour, mixed over the transferred face by `face-fill-alpha`. |
| `face-fill-alpha` | `faceFillAlpha` | float | 0.0 | Opt-in face fill mix, 0 off. |
| `face-max-luminance` | `faceMaxLuminance` | float | 0.0 | Opt-in Rec.709 luminance cap on the face, keeping hue; 0 off. |
| `blur-fill` | `blurFill` | float | 0.0 | Liquid: blur-fill sample radius as a share of the short side; 0 off. Needs one of the three opacities below. |
| `blur-fill-lighten` | `blurFillLighten` | float | 0.0 | Blur fill: weight of the lighter of face and fill (`max`). |
| `blur-fill-darken` | `blurFillDarken` | float | 0.0 | Blur fill: weight of the darker of face and fill (`min`). |
| `blur-fill-normal` | `blurFillNormal` | float | 0.0 | Blur fill: mix toward the coarse blurred fill sample. |
| `highlight-amount` | `highlightAmount` | float | 0.0 | Opt-in directional key/fill rim amount; 0 keeps the default lit rim. Uses `light` for direction and `shine` for strength. |
| `highlight-spread` | `highlightSpread` | float | 2.094395 | Directional rim angular spread in radians; its cosine is the lobe threshold. |
| `highlight-height` | `highlightHeight` | float | 0.5 | Directional rim band height; 0.5 matches the default rim band's width. |
| `highlight-offset` | `highlightOffset` | float | -0.5 | Directional rim band offset, in band heights (may be negative). |
| `highlight-bias` | `highlightBias` | float | 0.0 | Directional rim colour bias curve strength (may be negative to darken). |
| `highlight-angle` | `highlightAngle` | float or `null` | none | Directional rim angle in radians (screen space, y down); when unset the rim follows `light`. |
| `shadow-offset` | `shadowOffset` | `(x, y)` | `(0, 0)` | Opt-in drop shadow offset, share of the short side. |
| `shadow-size` | `shadowSize` | float | 0.0 | Opt-in drop shadow Gaussian radius, share of the short side; 0 off. |
| `shadow-height` | `shadowHeight` | float | 0.0 | Opt-in extra drop shadow vertical offset (native shadow height), share of the short side. |
| `shadow-alpha` | `shadowAlpha` | float | 0.0 | Opt-in drop shadow opacity (0 to 1); 0 off. |
| `ring-shadow-width` | `ringShadowWidth` | float | 0.0 | Opt-in ring shadow band width, share of the short side; 0 off. |
| `ring-shadow-blur` | `ringShadowBlur` | float | 0.0 | Ring shadow Gaussian radius, share of the short side. |
| `ring-shadow-offset` | `ringShadowOffset` | `(x, y)` | `(0, 0)` | Ring shadow band offset, share of the short side. |
| `ring-shadow-alpha` | `ringShadowAlpha` | float | 0.0 | Ring shadow opacity (0 to 1); 0 off. |
| `ring-shadow-mask` | `ringShadowMask` | bool | `true` | Clips the ring shadow to the pane; `false` lets it extend outside. |
| `depth-blur` | `depthBlur` | float | 0.0 | Opt-in depth-dependent blur radius in the interior, share of the short side; 0 off. |
| `depth-blur-knots` | `depthBlurKnots` | four floats | `(0.0, 0.08, 0.22, 0.45)` | Inward distances from the rim at the four piecewise-linear knots, shares of the short side (strictly increasing). |
| `depth-blur-widths` | `depthBlurWidths` | four floats | `(0.25, 0.6, 0.9, 1.0)` | Active share of `depth-blur` at each knot (0 to 1). |
| `rim-dispersion` | `rimDispersion` | float | 0.0 | Opt-in rim-only 7-tap dispersion displacement, share of the short side; 0 off. |
| `rim-dispersion-width` | `rimDispersionWidth` | float | 0.05 | Width of the rim-only dispersion edge band, share of the short side. |
| `spectral-split` | `spectralSplit` | float | 0.0 | Opt-in full-lens 7-tap spectral split displacement, share of the short side; 0 off. Blended in by the pane's frost weight, so clear regions stay a single tap. |
| `bevel-gather` | `bevelGather` | float | 0.0 | Opt-in bevel gather strength, 0 to 1; 0 off. A narrow sine bump over the bevel band that pulls the sampled backdrop inward, composed with the Snell bevel. |

Every numeric key must be a number that is zero or more, except `highlight-offset`, `highlight-bias` and
`highlight-angle`, which accept any finite number (negative included). `shadow-alpha`, `ring-shadow-alpha` and
`bevel-gather` are in 0 to 1. A negative value for the others raises `ValueError`. A non-number raises whatever `float()`
raises. `blur-rim` and `blur-falloff` also act on frost on the GPU. `vibrancy` also acts on frost. `light` must be a
pair of finite numbers; `shadow-offset`, `ring-shadow-offset` and `depth-blur-knots`/`depth-blur-widths` must be
finite numbers (the knots strictly increasing); `color` and `face-fill` take the same formats as `tint`.

The material layer keys are **opt-in**: their defaults are the identity, so a style that omits them renders exactly
as before. `face-*` works on both `liquid` and `frost`; `blur-fill*` and `highlight-*` are liquid layers. The
`highlight-*` band is directional: it lights the rim facing `light` (or `highlight-angle` when set) with a
spread-controlled lobe, offsets the band, and applies the colour-bias curve `rgb * (1 + bias * hl * (3 - 2 rgb))`.
`materials.glass()` seeds the highlight angle from the `keyFillHighlightAngle` token.

The shadow keys add an analytic drop shadow (Gaussian falloff of the shifted pane field, black at `shadow-alpha`)
outside the pane and an analytic ring-shadow band inside or across the rim. Because the drop shadow is exterior, the
CPU face and the GPU draw region expand by `shadowPad(glass, short)` (and the RHI scissor/capture footprint grows
to match). `depth-blur` adds a four-knot piecewise-linear extra blur from rim to interior, layered over `blur-rim` and
`blur-falloff` (see `depth-blur-knots`/`depth-blur-widths`). `rim-dispersion` adds a 7-tap triangular RGB fringe only in
the rim edge band, on top of the bulk per-channel dispersion rather than replacing it. `spectral-split` adds a full-lens
7-tap triangular RGB split whose strength is a share of the short side; it is blended in by the pane's frost weight
(`smoothstep` over the bevel height), so clear areas fall back to a single tap while the frosted middle splits.
`bevel-gather` adds a gather term over the bevel band, `strength * bend * depth * x * sin(pi * x)` along the bevel
height `x` (0 at the rim, 1 at its inner edge), composing with the Snell pull rather than replacing it; it pulls the
sampled backdrop inward, opposite the normal bevel pull, and leaves the flat middle untouched. `spectral-split` and
`bevel-gather` are liquid-only. Both default to 0, which renders byte-identically to a style without them.

### Which keys each tier reads

- CPU frost: `tint`, `tint-amount`, `blur`, `shine`, `depth-blur*`, the `shadow-*`/`ring-shadow-*` layers, and the
  `face-*` layers.
- CPU liquid: everything above except the GPU-only keys (`refraction` only feeds `bend` in `decode`), including
  `face-*`, `blur-fill*`, `highlight-*` (with `highlight-angle`), `depth-blur*`, `rim-dispersion*`, `spectral-split`,
  `bevel-gather`, `shadow-*` and `ring-shadow-*`.
- GPU liquid: everything except `refraction`.
- GPU frost: `tint`, `tint-amount`, `blur`, `shine`, `blur-rim`, `blur-falloff`, `vibrancy`, `depth-blur*`,
  `shadow-*`, `ring-shadow-*`, and `face-*`.

The CPU tier ignores the GPU-only keys and its output is the same with or without them. The native CPU fast kernels
implement the default layers only: when any opt-in material layer is active the CPU tier runs the numpy path, with
the same formulas as the shaders. A drop shadow or an unmasked ring shadow expands the CPU face by `shadowPad()`;
callers draw the returned image at the expanded rectangle.

## Colour formats for `tint`

- A hex string, with or without `#`: `'#2a8cb0'`, `'2a8cb0'`. The short forms `'#abc'` and `'#abcd'` double each digit.
  A fourth channel (alpha) is read but dropped, so use `tint-amount` for strength.
- A sequence of three numbers (extra entries are dropped). If the largest is 1 or less they are 0..1 floats, for
  example `(0.18, 0.55, 0.66)`. If any is above 1 all three are read as 0..255 integers, for example `(46, 140, 168)`.
  Note that `(1, 1, 1)` is white, and `(1, 0, 0)` is red, not near black.

Colour names such as `'teal'` are not accepted. A bad string raises `ValueError` from `int()`.

## Examples

A clear pane with a coloured stain and a wide bevel:

```python
{'style': 'liquid', 'look': 'thin', 'tint': '#2a8cb0', 'tint-amount': 0.3, 'depth': 0.2}
```

Strong colour fringes:

```python
{'style': 'liquid', 'look': 'thin', 'dispersion': 1.2, 'middle-dispersion': 3.0}
```

A full-lens spectral split and inward bevel gather:

```python
{'style': 'liquid', 'look': 'thin', 'spectral-split': 0.06, 'bevel-gather': 0.6}
```

A milky pane that refracts less:

```python
{'style': 'liquid', 'depth': 0.25, 'bend': 0.6, 'haze': 0.8}
```

A chamfered edge (see [edges](edges.md)):

```python
{'style': 'liquid', 'look': 'thin', 'edge': {'shape': 'chamfer', 'width': 0.5, 'angle': 30}}
```

Frost, darker and softer:

```python
{'style': 'frost', 'blur': 0.08, 'tint': '#101820', 'tint-amount': 0.45}
```

GPU only: more blur at the rim, richer colour, colour bleeding in from outside:

```python
{'style': 'liquid', 'look': 'thin', 'blur-rim': 0.6, 'vibrancy': 0.4, 'edge-bleed': 0.3}
```

Opt-in material layers from the measured tokens (default look unchanged when omitted):

```python
from borosilicate import materials
glass = materials.glass('regular', 40)
# or spell out the layers:
{'style': 'liquid', 'look': 'thin', 'face-white': 1.03, 'face-black': 0.4, 'face-saturation': 1.2,
 'face-fill': '#ffffff', 'face-fill-alpha': 0.2, 'face-max-luminance': 0.94,
 'blur-fill': 0.013, 'blur-fill-lighten': 0.9, 'blur-fill-normal': 0.5,
 'highlight-amount': 0.5, 'highlight-spread': 2.094, 'highlight-height': 0.5,
 'highlight-offset': -0.5, 'highlight-bias': -0.1875}
```

A different light, from the lower right and warm:

```python
from dataclasses import replace
glass = replace(decode({'style': 'liquid', 'look': 'thin'}), light=(0.7, 0.7), color=(1.0, 0.9, 0.75))
```
