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

- A group takes its lens, tint and Snell table from its first member, so the style must match for panes to join. The
  smallest member's short side sets the bevel depth, so a large pane's bevel gets thinner when a small pane joins it.
- Frost panes and CPU faces never merge.
- Each merged group reads a retained backdrop capture on either GPU tier: limited to the region the group samples,
  kept across frames, shared by groups that read the same scene state and recaptured only when that state changes.
  The CPU tiers never merge and read no capture. See
  [performance.md](performance.md#retained-group-capture-gpu-tiers).

## Design note: per-shape tint (not implemented)

A group takes one tint from its first member, and matching tint is part of the style key that decides which panes
may join. Letting every member keep its own tint, fading out a fixed distance beyond its own outline, is a useful
next step, but it needs a uniform-layout change, so it is written down here rather than half-wired:

- Add a per-member tint array of eight `vec4`s (128 bytes) to `GlassUniforms` and a fade distance. Reuse the spare
  `uAdaptExtra.w` component for the fade share, or add a scalar field; either way `UNIFORM_BLOCK_SIZE` grows from
  5792 to at least 5920. Update the std140 block in every shader source (all of them repeat it, even when they do
  not read the tint), `rhi.UNIFORM_OFFSETS`/`UNIFORM_BLOCK_SIZE`, `rhi.pack_group`, and the OpenGL group uniforms
  together, then rebuild every `.qsb` pack with `tools/build_rhi_shaders.py`.
- The merged-group shader evaluates each member's own outline and fades its tint over the fade distance outside that
  outline, replacing the single `uTint` mix in `group.frag` and `gpu.GLASS_GROUP`.
- Remove `tint` and `tintAmount` from `_mergeKey` so differently tinted liquid panes can share a group; lens, blur,
  bevel, edge and the other look fields still have to match. Frost never merges, so glass kinds stay separate.
  The CPU tier never merges and does not need a matching per-member path.
- Extend `tests/test_rhi.py` packing checks and add a GPU rendering case with two tinted panes melting together
  without one tint swallowing the other.

## More

[glass-merge.md](glass-merge.md) has the research: how macOS merges glass panes, what was measured, and the design and
frame times of this implementation.
