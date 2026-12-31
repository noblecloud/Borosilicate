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
Panes with a gap under `M / 2` always have a bridge; past `M / 2` the width is capped at `M` and the bridge is
gone. That is the one abrupt step, and it matches macOS: its bridge also vanishes abruptly as the gap passes
`M / 2` (gap 50 to 55 at spacing 100), with no fade. Between `M / 2` and `M` the remaining bulge shrinks
continuously to nothing at `M`.

Joining has hysteresis: a pair that was joined stays in one group while both axis gaps are under `1.05 M` (its
`k` held at `M` across that band), and only leaves past `1.05 M`. A pane dragged back and forth across `M`
therefore does not flip between one group and two draws every frame, and once it has left it must come back
under `M` to join again.

## Limits

- A group takes its lens, tint and Snell table from its first member, so the style must match for panes to join. Each
  member's bevel depth follows its own short side and is blended by the field weights, so a large pane keeps its
  bevel when a small pane joins it; blur, rim and shadow sizes still take the smallest member's short side.
- Frost panes and CPU faces never merge.
- Each merged group reads a retained backdrop capture on either GPU tier: limited to the region the group samples,
  kept across frames, shared by groups that read the same scene state and recaptured only when that state changes.
  The CPU tiers never merge and read no capture. See
  [performance.md](performance.md#retained-group-capture-gpu-tiers).

## More

[glass-merge.md](glass-merge.md) has the research: how macOS merges glass panes, what was measured, and the design and
frame times of this implementation.
