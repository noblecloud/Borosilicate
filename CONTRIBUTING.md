# Contributing

## Set up

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
```

Python 3.10 or newer. PySide6 6.8 or newer, numpy and Pillow are installed for you. scipy is optional (a numpy fallback
is used without it).

## Tests

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

`tests/test_glass_rust.py` is skipped unless the Rust extension is installed. GPU paths need an OpenGL 4.1 core context;
tests that do not have one use the CPU tier.

## Style

- Indent Python with tabs.
- `model.py` stays Qt-free (numpy only). Qt code goes in `widgets.py`, `gpu.py` and the tools.
- Keep the CPU and GPU tiers in step: a change to the look in `_liquid` needs the matching change in the GLSL in
  `gpu.py`, and the Rust and C kernels must give the same pixels as numpy (the Rust test checks this).
- A new spec key goes in `decode` and in `docs/styles.md`.

## The Rust kernel

```sh
pip install maturin
cd rust/borosilicate_kernel
maturin develop --release
```

See [rust/borosilicate_kernel/README.md](rust/borosilicate_kernel/README.md).

## Licence

By contributing you agree that your work is released under the GPL-3.0-or-later licence in `LICENSE`.
