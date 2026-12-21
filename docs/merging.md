# Merging panes

When two glass panes are close, you can have them melt into one shape, with a neck that thins and breaks as they move
apart. Borosilicate calls this **merging**.

```python
view = GlassView(merge=True, merge_distance=80.0)
# or later:
view.merge = True
view.mergeDistance = 64.0
```

Merging is **off by default** and works on the **GPU tiers only** (both the RHI tier and the OpenGL fallback). With
`use_gpu=False`, `gpu_tier='cpu'`, or when no GPU tier can start, `merge` is accepted and does nothing.

## Which panes merge

Panes merge when all of these hold:

- They are `liquid` panes. Frost panes never merge.
- They share the same style, down to every field of `Glass` (`Glass.key()`: tint, lens, bevel, edge and the rest).
  Radius and `squircle` can differ between panes.
- They are next to each other in stacking order. A pane of another style between them breaks the run, so the
  stacking order is kept.
- Both gaps between their rectangles, horizontal and vertical, are under `mergeDistance` (in logical pixels). Panes
  that touch or overlap count as a gap of 0.

Panes linked this way, directly or through others, form a group. A group is drawn in one pass: the shape is a smooth
union of the member rounded rectangles, and the bevel, refraction, dispersion and rim light follow the merged outline.
A pane with no neighbour is drawn as before and is unchanged by turning merging on.

A group has up to **8 panes per pass**. A larger group is split into chunks of eight in stacking order, with a
`RuntimeWarning`, and the join between chunks can show a seam.

## `mergeDistance`

`mergeDistance` is the distance, in logical pixels, under which two panes are linked and across which the shape is
smoothed. The default is 80. Larger values merge from further away and make a thicker neck. 0 turns merging off in
effect (no gap is under 0).

A pair with gap `g` is joined with a smoothing width `k = min(M, M^2 / (2 (M - g)))`, where `M` is `mergeDistance`.
Panes with a gap under `M / 2` always have a bridge. Between `M / 2` and `M` the width is capped, and at `M` it drops
to 0, so the outline can pop as a pane crosses that distance. There is no fade or hysteresis yet.

## Limits

- A group takes its lens, tint and Snell table from its first member, so the style must match for panes to join. The
  smallest member's short side sets the bevel depth, so a large pane's bevel gets thinner when a small pane joins it.
- Frost panes and CPU faces never merge.
- Each merged group reads a backdrop capture. On the RHI tier that capture is limited to the region the group samples
  and kept across frames, shared by groups that read the same scene state and recaptured only when that state
  changes; the OpenGL fallback still copies the whole viewport once per group per frame. See
  [performance.md](performance.md#retained-group-capture-rhi-tier).

## More

[glass-merge.md](glass-merge.md) has the research: how macOS merges glass panes, what was measured, and the design and
frame times of this implementation.
