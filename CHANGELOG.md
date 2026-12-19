# Changelog

## 0.1.1

- Absolute links in the README so images and docs work on PyPI.
- Added project URLs and classifiers to the package metadata.

## 0.1.0

Initial release.

- Split out of the LevityDash devtools so it can be installed and used on its own.
- Renamed from QtLiquidGlass.
- `GlassView` and `GlassPane` widgets for PySide6, drawn on the GPU (OpenGL 4.1 core) with a CPU fallback.
- Two styles, `liquid` and `frost`, and the `look: thin` preset.
- Bevel cross-sections: named edges, superellipse exponents, custom PCHIP points, `width` and `height` on every shape,
  chamfer width and angle.
- Merging of nearby liquid panes on the GPU tier.
- CPU kernels: Rust (optional crate), C (compiled on first use) and numpy.
- Playground, curve editor and checker renderer.
- `--engine numpy` launched as `python -m borosilicate.playground` no longer picks the C kernel: the C build no longer
  starts at package import, before the engine env is set.
- `GlassPane.setRect/setStyle/setRadius/setSquircle` and `GlassView.refresh()` repaint after edits.
- `merge=True` on a CPU-tier view warns once; the CPU tier does not merge.
- A `radius` of half the short side (or more) is a circle or capsule on both tiers, whatever `squircle` says.
- `decode` warns on unknown keys and unknown `look` values, accepts `light` and `color`, and deprecates `refraction`.
- Removed the unused `rain` field and the goo text-effect kernels; dropped personal/date notes from comments.
- GPU/CPU parity test for a circle, rounded rect, capsule and merged trio; GPU textures are released in `closeEvent`
  (and the about-to-be-destroyed hook is guarded).
- Licence: GPL-3.0-or-later.
