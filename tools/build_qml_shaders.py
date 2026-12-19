"""Compile the QML ShaderEffect shader sources to `.qsb` files (needs `qsb` from Qt Shader Tools on PATH).

    python tools/build_qml_shaders.py

The compiled `*.qsb` files are checked into `src/borosilicate/qml/shaders/` because Qt Quick's ShaderEffect loads
`.qsb` bytecode, not GLSL source. Re-run this after editing `glass.frag` or `frost.frag`.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHADERS = ROOT / 'src' / 'borosilicate' / 'qml' / 'shaders'
SOURCES = ('glass.frag', 'frost.frag')


def qsb() -> str:
	found = os.environ.get('QSB') or shutil.which('qsb')
	if not found:
		raise SystemExit('qsb not found: install Qt Shader Tools or set QSB=/path/to/qsb')
	return found


def main(argv=None) -> int:
	argv = sys.argv[1:] if argv is None else argv
	sources = [Path(a) for a in argv] if argv else [SHADERS / name for name in SOURCES]
	for source in sources:
		if not source.exists():
			raise SystemExit(f'missing shader source {source}')
		out = source.with_name(source.name + '.qsb')
		subprocess.run([qsb(), '--qt6', '-o', str(out), str(source)], check=True)
		print('built', out.relative_to(ROOT))
	return 0


if __name__ == '__main__':
	sys.exit(main())
