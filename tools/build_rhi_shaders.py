"""Compile the RHI shader sources in src/borosilicate/shaders with `qsb` (Qt Shader Tools).

Usage: python tools/build_rhi_shaders.py
Needs `qsb` on PATH (qt6-shader-tools / Qt SDK). Outputs `<name>.vert.qsb` / `<name>.frag.qsb`
next to each source; the compiled files are checked in so users of the package need no qsb.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / 'src' / 'borosilicate' / 'shaders'
SOURCES = ('glass.vert', 'ground.frag', 'glass.frag', 'group.frag', 'frost.frag', 'image.frag', 'capture.frag',
           'measure.frag')
# GLSL for desktop OpenGL (3.3+/4.1 core); HLSL 5.0 for Direct 3D 11/12; MSL 1.2 for Metal;
# SPIR-V (the default) for Vulkan.
ARGS = ['--glsl', '150,330,410', '--hlsl', '50', '--msl', '12']


def main() -> int:
	qsb = shutil.which('qsb')
	if not qsb:
		print('qsb not found on PATH; install Qt Shader Tools to rebuild the RHI shaders', file=sys.stderr)
		return 1
	ok = True
	for name in SOURCES:
		source = SHADERS / name
		stage = source.suffix.lstrip('.')
		output = SHADERS / f'{source.stem}.{stage}.qsb'
		done = subprocess.run([qsb, *ARGS, '-o', str(output), str(source)])
		if done.returncode:
			print(f'failed: {name}', file=sys.stderr)
			ok = False
	return 0 if ok else 1


if __name__ == '__main__':
	raise SystemExit(main())
