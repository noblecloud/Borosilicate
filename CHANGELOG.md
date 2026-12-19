# Changelog

## 0.1.0

Initial release.

- Split out of the LevityDash devtools so it can be installed and used on its own.
- Renamed from QtLiquidGlass. The name Borosilicate is a placeholder and may change.
- `GlassView` and `GlassPane` widgets for PySide6, drawn on the GPU (OpenGL 4.1 core) with a CPU fallback.
- Two styles, `liquid` and `frost`, and the `look: thin` preset.
- Bevel cross-sections: named edges, superellipse exponents, custom PCHIP points, `width` and `height` on every shape,
  chamfer width and angle.
- Merging of nearby liquid panes on the GPU tier.
- CPU kernels: Rust (optional crate), C (compiled on first use) and numpy.
- Playground, curve editor and checker renderer.
- Licence: GPL-3.0-or-later.
