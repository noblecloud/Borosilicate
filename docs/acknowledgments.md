# Acknowledgments

Borosilicate builds on other people's work and on a few good ideas we learned from.

## Technique

- **Glisse** ([0kzh/glisse](https://github.com/0kzh/glisse)) and **liquid-dom**
  ([AndrewPrifer/liquid-dom](https://github.com/AndrewPrifer/liquid-dom)): the liquid-glass look — a lens-like bevel
  that bends the backdrop by Snell's law — was studied after these projects. We learned the technique; none of their
  code is in this repository.
- **Apple's** `NSGlassEffectView` and `NSGlassEffectContainerView` set the bar for the look and for how nearby panes
  merge. Borosilicate is independent and is not affiliated with, endorsed by or sponsored by Apple Inc. Our
  black-box observations are written up in [glass-merge](glass-merge.md); no Apple code, shaders or assets were copied
  or inspected.
- The polynomial **smooth-min** (`smin`) used to join panes is the standard construction described by Inigo Quilez.

## Tools

- **Qt for Python (PySide6)** by The Qt Company — the widget, window and OpenGL integration.
- **NumPy**, **Pillow**, and **scipy** (optional tests) — the Python numerical and image stack.
- **PyO3**, **rayon** and **maturin** — the optional Rust kernel.
- **GitHub Actions and Pages** — tests and the site you are reading.

## Origin

Borosilicate began as the glass work in [LevityDash](https://github.com/noblecloud/LevityDash), a desktop weather
dashboard, and was split out so it can be installed and used on its own.
