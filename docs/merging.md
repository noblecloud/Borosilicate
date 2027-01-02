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
- They share the same style apart from tint: lens, blur, bevel, edge, look and the rest must match
  (`Glass.mergeKey()` is `Glass.key()` without `tint` and `tintAmount`). Tint and tint amount may differ, and each
  pane keeps its own colour in the merged shape. Radius and `squircle` can differ between panes.
- They are next to each other in stacking order. A pane of another style between them breaks the run, so the
  stacking order is kept.
- Both gaps between their rectangles, horizontal and vertical, are under `mergeDistance` (in logical pixels). Panes
  that touch or overlap count as a gap of 0.

Panes linked this way, directly or through others, form a group. A group is drawn in one pass: the shape is a smooth
union of the member rounded rectangles, and the bevel, refraction, dispersion and rim light follow the merged outline.
A pane with no neighbour is drawn as before and is unchanged by turning merging on.

Each pair's smooth-union width is scaled by how much the two member outlines face each other. Across a gap the edges
point at one another and keep the full width; where the edges point the same way the width falls to zero, so a pane
that overlaps or sits inside another keeps its own outline instead of swelling outward like a metaball. The scale is
`clamp(0.5 - 0.5 * dot(n_i, n_j), 0, 1)` on the pair's outward edge normals, evaluated per pixel before the pair's
smooth-min.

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

- A group takes its lens and Snell table from its first member, so those style fields must match for panes to join;
  each member contributes its own tint. The smallest member's short side sets the bevel depth, so a large pane's
  bevel gets thinner when a small pane joins it.
- Frost panes and CPU faces never merge.
- Each merged group reads a retained backdrop capture on either GPU tier: limited to the region the group samples,
  kept across frames, shared by groups that read the same scene state and recaptured only when that state changes.
  The CPU tiers never merge and read no capture. See
  [performance.md](performance.md#retained-group-capture-gpu-tiers).

## Per-shape tint

Each merged member keeps its own tint (`tint` and `tintAmount`) instead of the group using one tint from its first
member. The merged-group shader evaluates every member's own outline and blends the member tints, weighting each by
how far inside or outside its own outline the pixel lies:

- Inside a member's outline the member's tint has full weight; outside it fades linearly to zero over
  `MERGE_TINT_FADE` (`10` logical pixels, scaled by the device pixel ratio) beyond that member's own outline.
- The blended tint colour is the weight average of the members' tints; the blended amount is the weighted average
  amount times the covered weight (`min(1, sum of weights)`), so a lone member's tint fades to nothing past its
  fade distance while overlapping or closely melted members with the same tint keep the previous look.
- Adaptive-look tint transforms (tone mix, veil, clear dim) are applied to each member's tint before blending, and
  the other adaptive fields stay group-wide.
- A pixel inside the merged outline but beyond every member's fade distance gets no tint.

The uniform block carries the per-member tints as `vec4 uTints[8]` (rgb, amount) after `uAdaptExtra`; the fade
distance in device pixels rides in the spare `uAdaptExtra.w` slot. `UNIFORM_BLOCK_SIZE` is 5920 with `uTints` at
offset 5792, repeated in every shader's std140 block and in `rhi.UNIFORM_OFFSETS`. The single-pane paths still use
the scalar `uTint`.

## More

[glass-merge.md](glass-merge.md) has the research: how macOS merges glass panes, what was measured, and the design and
frame times of this implementation.
