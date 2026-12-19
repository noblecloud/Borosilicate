# Edges: the bevel cross-section

A liquid pane has a bevel running round its rim. The **edge** is the shape of that bevel seen in cross-section: how
high the glass stands at each distance from the rim. It decides how the picture behind the pane is bent. The `edge`
key of a [glass spec](styles.md) sets it. Frost has no bevel, so `edge` does nothing there.

In the code and in this page, `x` runs from 0 at the rim to 1 where the bevel ends and the flat middle starts, and
`h(x)` is the height, from 0 at the rim to 1 on the flat. Both are in bevel widths, and the bevel's width is `depth`
(a share of the pane's short side).

## Ways to write an edge

`borosilicate.decodeEdge(value)` turns any of these into a hashable form and raises `ValueError` for a bad one.

### A name

`EDGES` lists the names. Case and surrounding spaces are ignored.

| name | shape |
|---|---|
| `squircle` | The default. Steep at the rim, then an even roll onto the flat. Exponent 4. |
| `soft` | A gentler squircle. Exponent 3. |
| `circle` | A quarter circle. Exponent 2. |
| `chamfer` | A straight ramp, then flat. 35% of the bevel at 45 degrees (`CHAMFER_WIDTH`, `CHAMFER_ANGLE`). |
| `ogee` | An S: lies flat at the rim, steepens, flattens again (smoothstep). |
| `lip` | A quick step at the rim, then a long shallow ramp. Points `(0, 0) (0.12, 0.45) (0.4, 0.62) (1, 1)`. |

### An exponent

A number `n` of 1 or more gives the superellipse `h(x) = (1 - (1 - x)^n)^(1/n)`. 4 is the squircle, 2 a circle, 1 a
straight ramp. Larger numbers give a steeper rim and a longer flat. Below 1, or not a finite number, raises
`ValueError`.

```python
{'edge': 3}        # the same shape as 'soft'
{'edge': 6}        # a steeper rim
```

### Custom points

A list of `[x, h]` pairs, each between 0 and 1, joined by a monotone cubic (PCHIP, as in `borosilicate.pchip`) through
`(0, 0)` and `(1, 1)`, which are always added.

```python
{'edge': [[0.1, 0.5], [0.4, 0.8]]}
```

Rules: `x` values must differ, heights must not fall as `x` rises, and there must be at least one point. Points are
sorted for you. Points at `x = 0` or `x = 1` are replaced by the fixed ends. PCHIP never overshoots, so the curve
stays between your points' heights. The [curve editor](tools.md) edits these visually.

### Width and height on any shape

Give a mapping to squeeze a shape into the first part of the bevel and change its height:

```python
{'edge': {'shape': 'circle', 'width': 0.6, 'height': 1.5}}
```

| key | meaning | range |
|---|---|---|
| `shape` | A name, an exponent, `chamfer` or `custom`. | required, unless `points` is given |
| `points` | `[[x, h], ...]` for `shape: custom`. Giving `points` alone also works. | |
| `width` | The share of the bevel the shape covers. After it the glass is flat. Default 1. | above 0, at most 1 |
| `height` | The height at the end of the shape, in bevel widths. Default 1. | above 0, at most 10 |

The shape is drawn in its own unit box and then scaled: `h(x) = height * s(x / width)` for `x < width`, and `height`
(flat) after. Width 1 and height 1 is the plain shape, and decodes to it unchanged. Unknown keys raise `ValueError`,
and `points` with a named shape other than `custom` raises it too.

### Chamfer

A chamfer is a ramp of a given angle across the first `width` of the bevel, then flat at its top.

```python
{'edge': {'shape': 'chamfer', 'width': 0.5, 'angle': 30}}       # ramp over half the bevel, 30 degrees
{'edge': {'shape': 'chamfer', 'width': 0.5, 'height': 0.4}}      # the same, set by its height instead
```

- `width`: 0 to 1, default 0.35.
- `angle`: degrees from the flat, above 0 and under 90, default 45. Heights are in bevel widths like `x`, so the slope
  is `tan(angle)` and the top is `width * tan(angle)`. That is under 1 for a shallow or short ramp and over 1 for a
  steep long one.
- `height` replaces `angle`: `angle = atan2(height, width)`. Giving both raises `ValueError`.

## How the edge becomes refraction

For each pane the edge goes through `snellProfile`. A ray travelling straight down through the bevel meets the surface
at an angle `a = atan(h'(x))` to the normal, where `h'` is the slope. It enters glass of index 1.5 and bends to
`b = asin(sin(a) / 1.5)`. It then runs through the glass under that point, which is `0.3 + h(x)` bevel widths thick
(`SNELL_BASE` is the slab under the bevel), and leaves `tan(a - b)` of that thickness to the side, toward the middle.
The result is the table of **landing offsets**, in bevel widths, at 257 steps from the rim to the flat
(`SNELL_LUT`). It is large where the surface is steep (the rim) and zero on the flat.

When a face is drawn, each pixel inside the bevel reads its offset from this table, multiplies it by `bend * depth`,
and samples the backdrop that far in from where it is, along the way in from the rim. Red, green and blue each get a
slightly different reach (`dispersion`).

So the edge is the whole of the lens: a steeper, taller rim pulls the picture harder at the very edge, and a gentle
bevel spreads a small bend over a wide band. Nothing is fitted; the refraction follows from the shape and the index.

The functions are public:

```python
from borosilicate import edgeTable, edgeHeight, decodeEdge

table = edgeTable('circle')              # 257 floats, read only, cached per edge
h = edgeHeight('squircle', [0, 0.5, 1])  # the height at x
decodeEdge({'shape': 'chamfer', 'width': 0.5, 'angle': 30})   # ('chamfer', 0.5, 30.0)
```

The CPU kernels read the table from their parameters. The GPU tier uploads it as a uniform array. Both draw the same
edge.
