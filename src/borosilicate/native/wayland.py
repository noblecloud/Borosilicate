"""Build and load the Wayland `ext-background-effect-v1` native shim.

The C source sits in `native/wayland_background.c` beside the protocol XML from wayland-protocols
(`native/ext-background-effect-v1.xml`). On first use the build generates the protocol header and glue with
`wayland-scanner`, compiles them with the shim against `libwayland-client`, caches the shared library in the user's
cache folder and loads it with `ctypes`. Nothing here is required: `shim()` answers None with a reason in
`shimError()` when there is no scanner, no C compiler, no wayland-client headers or `BOROSILICATE_NATIVE=0`, and the
window falls back to its painted backdrop.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional

from . import _cacheDir, _cleanStaleTemps, _enabled

__all__ = ['shim', 'shimError']

SOURCE = Path(__file__).with_name('wayland_background.c')
PROTOCOL = Path(__file__).with_name('ext-background-effect-v1.xml')
_state = {'lib': None, 'tried': False, 'error': ''}
_lock = threading.Lock()


def shimError() -> str:
	"""Why `shim()` returned None, or an empty string when it loaded."""
	return _state['error']


def _command(parts, timeout: int = 120):
	return subprocess.run(parts, capture_output=True, text=True, timeout=timeout)


def _lastLine(text: str) -> str:
	lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
	return lines[-1] if lines else ''


def _pkgConfig(args):
	pkg = shutil.which('pkg-config')
	if not pkg:
		return []
	done = _command([pkg, *args, 'wayland-client'], timeout=20)
	if done.returncode != 0:
		return []
	return shlex.split(done.stdout)


def _build() -> Optional[ctypes.CDLL]:
	if not _enabled():
		_state['error'] = 'BOROSILICATE_NATIVE=0'
		return None
	if not sys.platform.startswith('linux'):
		_state['error'] = 'Wayland shim builds on Linux only'
		return None
	if not SOURCE.exists() or not PROTOCOL.exists():
		_state['error'] = 'Wayland shim sources are missing'
		return None
	scanner = os.environ.get('WAYLAND_SCANNER') or shutil.which('wayland-scanner')
	if not scanner:
		_state['error'] = 'wayland-scanner not found'
		return None
	compiler = os.environ.get('CC') or shutil.which('cc') or shutil.which('clang') or shutil.which('gcc')
	if not compiler:
		_state['error'] = 'no C compiler found'
		return None
	cflags = _pkgConfig(['--cflags'])
	libs = _pkgConfig(['--libs']) or ['-lwayland-client']
	source_bytes = SOURCE.read_bytes()
	xml_bytes = PROTOCOL.read_bytes()
	key = b'\0'.join([source_bytes, xml_bytes, compiler.encode(), scanner.encode(),
	                  ' '.join(cflags + libs).encode()])
	target = _cacheDir() / f'wayland-background-{hashlib.sha1(key).hexdigest()[:12]}.so'
	if not target.exists():
		try:
			target.parent.mkdir(parents=True, exist_ok=True)
			_cleanStaleTemps(target.parent)
			tmp = Path(tempfile.mkdtemp(prefix='tmp', dir=target.parent))
		except OSError as error:
			_state['error'] = f'cannot use the cache directory ({error})'
			return None
		try:
			header = tmp / 'ext-background-effect-client-protocol.h'
			code = tmp / 'ext-background-effect-protocol.c'
			for args in ([scanner, 'client-header', str(PROTOCOL), str(header)],
			             [scanner, 'private-code', str(PROTOCOL), str(code)]):
				done = _command(args)
				if done.returncode != 0 or not args[-1] or not Path(args[-1]).exists():
					_state['error'] = f'wayland-scanner failed ({_lastLine(done.stderr) or done.returncode})'
					return None
			out = tmp / target.name
			command = [compiler, '-O2', '-fPIC', '-shared', '-std=c99', '-I', str(tmp), *cflags,
			           str(SOURCE), str(code), '-o', str(out), *libs]
			done = _command(command)
			if done.returncode != 0 or not out.exists():
				_state['error'] = f'Wayland shim build failed ({_lastLine(done.stderr) or done.returncode})'
				return None
			try:
				os.replace(out, target)
			except OSError:
				if not target.exists():
					_state['error'] = 'could not install the Wayland shim in the cache'
					return None
		except (OSError, subprocess.SubprocessError) as error:
			_state['error'] = f'Wayland shim build failed ({error})'
			return None
		finally:
			shutil.rmtree(tmp, ignore_errors=True)
	try:
		library = ctypes.CDLL(str(target))
	except OSError as error:
		_state['error'] = f'could not load the Wayland shim ({error})'
		return None
	_declare(library)
	return library


def _declare(library: ctypes.CDLL) -> None:
	library.bsg_wl_available.restype = ctypes.c_int
	library.bsg_wl_create.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
	library.bsg_wl_create.restype = ctypes.c_void_p
	library.bsg_wl_set_blur_region.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32,
	                                           ctypes.c_int32, ctypes.c_int32]
	library.bsg_wl_set_blur_region.restype = ctypes.c_int
	library.bsg_wl_failed.argtypes = [ctypes.c_void_p]
	library.bsg_wl_failed.restype = ctypes.c_int
	library.bsg_wl_destroy.argtypes = [ctypes.c_void_p]
	library.bsg_wl_destroy.restype = None
	library.bsg_wl_last_error.argtypes = [ctypes.c_void_p]
	library.bsg_wl_last_error.restype = ctypes.c_char_p


def _load() -> None:
	try:
		_state['lib'] = _build()
	except Exception as error:  # noqa: BLE001 - no shim: the window paints its backdrop
		_state['error'] = f'Wayland shim failed ({error})'
		_state['lib'] = None


def shim() -> Optional[ctypes.CDLL]:
	"""The compiled shim library, or None when it cannot be built here (see `shimError`)."""
	with _lock:
		if not _state['tried']:
			_state['tried'] = True
			_load()
		return _state['lib']
