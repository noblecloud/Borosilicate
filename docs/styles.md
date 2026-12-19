# Glass styles

A glass style says how one pane looks: its tint, blur, bevel and light. You give it to `GlassView.addPane`, `GlassPane`
or `borosilicate.decode` as a **spec**: a string, a dict, or a ready-made `Glass`.

```python
from borosilicate import decode

decode('liquid')                                    # a string: just the style
decode({'style': 'liquid', 'look': 'thin'})         # a dict
decode({'style': 'liquid', 'tint': '#2a8cb0', 'tint-amount': 0.3, 'depth': 0.2})
```

`decode` returns a frozen `Glass` dataclass, or `None` for `None`, `False`, `0`, `''`, `'off'`, `'none'` or `'false'`
(`addPane` raises `ValueError` for those). `True` gives the default `Glass()` (a frost pane). Anything that is not a
string or a dict raises `ValueError`. Keys the decoder does not know are ignored without a warning.

Spec keys use dashes (`tint-amount`). `Glass` fields use camelCase (`tintAmount`). To change one field of a decoded
style, use `dataclasses.replace`:

```python
from dataclasses import replace
thin = decode({'style': 'liquid', 'look': 'thin'})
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
| `refraction` | `refraction` | float | 0.20 | Old knob, liquid only: how far the rim pushes the picture inward, as a share of the short side. `decode` turns it into `bend = refraction / depth` when you do not give `bend`. Prefer `bend`. |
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
| `rain` | `rain` | `None`, `'auto'`, 0..1 | `None` | Accepted and stored, but **not drawn by Borosilicate** (see below). |

Every numeric key must be a number that is zero or more; a negative value raises `ValueError`. A non-number raises
whatever `float()` raises. `blur-rim` and `blur-falloff` also act on frost on the GPU. `vibrancy` also acts on frost.

Two fields have no spec key. Set them with `dataclasses.replace` on a decoded `Glass`:

| field | type | default | effect |
|---|---|---|---|
| `light` | `(x, y)` | `(-0.672, -0.740)` | The screen direction toward the light (y down). The rim facing it shines most; there is a weaker echo on the opposite side. It is normalised when used. |
| `color` | `(r, g, b)` 0..1 | `(1, 1, 1)` | The colour of the light: the rim shines in it, and the haze and the fill rim lean to it. |

### Which keys each tier reads

- CPU frost: `tint`, `tint-amount`, `blur`, `shine`.
- CPU liquid: everything above except the GPU-only keys and `refraction` (which only feeds `bend` in `decode`).
- GPU liquid: everything except `refraction` and `rain`.
- GPU frost: `tint`, `tint-amount`, `blur`, `shine`, `blur-rim`, `blur-falloff`, `vibrancy`.

The CPU tier ignores GPU-only keys and its output is the same with or without them.

### The `rain` key

`rain` came from the application this library was split out of, where a layer drew drops on the pane. That layer is not
part of this repository. `decode` accepts `True`, `'auto'` or a number from 0 to 1 (anything else outside that raises
`ValueError`) and stores it in `Glass.rain`, but no tier draws it, and it is not part of the face (it does not change
`Glass.key()` or equality).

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

A different light, from the lower right and warm:

```python
from dataclasses import replace
glass = replace(decode({'style': 'liquid', 'look': 'thin'}), light=(0.7, 0.7), color=(1.0, 0.9, 0.75))
```
