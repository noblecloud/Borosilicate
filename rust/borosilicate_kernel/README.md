# borosilicate-kernel

Optional Rust CPU kernels for [Borosilicate](../../README.md), installed as the `borosilicate[fast]` extra or as the
standalone `borosilicate-kernel` wheel. It is a Python extension (PyO3, abi3, so one wheel per platform serves every
Python from 3.9) whose import name is `borosilicate_kernel`. It is a port of the C kernels in
`src/borosilicate/native/kernels.c`. Licence: GPL-3.0-or-later.

## What it provides

- `liquid_face(big, soft, pad, fx, fy, bev, ox, oy, into, sdf, rim_light, hairline, params)` returns the `h x w x 3`
  float32 face of a liquid pane. It is the tail of `_liquid` in `model.py` and uses the same formulas as the C
  `glass_liquid` (f64 inside, same clamps, bilinear reads). rayon spreads the rows over every core and the GIL is
  released for the whole call.
- `box_blur(a, radius)` is `boxBlur` from `model.py`: three vertical then three horizontal clamped-edge box passes over a
  2D or 3D float32 array, rounded to float32 after each pass like the C version.

Both are optional. Without this extension Borosilicate uses the C kernels (compiled on first use with the system `cc`),
then numpy. The GPU tier does not use it.

## Build

```bash
pip install maturin
cd rust/borosilicate_kernel
maturin develop --release        # into the active virtualenv (set VIRTUAL_ENV, or use a .venv)
maturin build --release          # a wheel in target/wheels, then pip install it
```

You need a Rust toolchain (`rustup` is enough). Wheels for distribution are built once per target:

```bash
# macOS, both architectures (or one universal wheel)
rustup target add aarch64-apple-darwin x86_64-apple-darwin
maturin build --release --target aarch64-apple-darwin
maturin build --release --target x86_64-apple-darwin
maturin build --release --target universal2-apple-darwin
# Linux (manylinux, in the maturin docker image or with zig)
maturin build --release --manylinux 2_17 --zig
# Windows
maturin build --release
```

## How Borosilicate picks it

`borosilicate.native.rust()` imports `borosilicate_kernel` once and returns the module, or `None` when it is not
installed. `BOROSILICATE_NATIVE=0` turns off every native path (Rust and C), and `BOROSILICATE_RUST=0` turns off only
this one. `model._liquidNative` and `native.boxBlur` use Rust when it is there, else C, else numpy.
`borosilicate.native.backend()` returns `'rust'`, `'c'` or `'numpy'`.

## Tests

`pytest tests/test_glass_rust.py` is skipped unless the extension is importable. It compares faces with the numpy path
(at most 1/255 apart) and the blur with scipy.

The crate keeps floating point strict (no fast-math), so the same source gives the same pixels on every machine.
