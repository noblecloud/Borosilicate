"""The QML module (`import Borosilicate 1.0`): the CPU `Glass` item and the GPU `GlassEffect` ShaderEffect.

    python examples/qml_glass.py [--gpu] [--shot out.png]

With no flags the two panes are drawn by `Glass` (the CPU QQuickPaintedItem, which works on every Qt Quick backend).
`--gpu` switches them to `GlassEffect`, a ShaderEffect refracting the live backdrop item; it needs a GPU scene graph
backend (on macOS run with QT_QPA_PLATFORM=cocoa, adding QSG_RENDER_LOOP=basic if a screenshot is wanted).
`--shot` writes a PNG and exits; the backend picks the CPU or GPU panes from the flags.
"""
import argparse
import sys
from pathlib import Path

import _common as c

HERE = Path(__file__).resolve().parent


def options(argv=None):
	ap = argparse.ArgumentParser()
	ap.add_argument('--shot', metavar='PATH', help='render a PNG and exit')
	ap.add_argument('--gpu', action='store_true', help='use the GlassEffect ShaderEffect (needs a GPU Qt Quick backend)')
	return ap.parse_args(argv)


o = options()
app = c.app(bool(o.shot))

import borosilicate.qml  # noqa: F401 - registers Borosilicate 1.0
from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtQuick import QQuickView

view = QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(900, 560)
view.setSource(QUrl.fromLocalFile(str(HERE / 'qml_glass.qml')))
if view.status() != QQuickView.Status.Ready:
	print('\n'.join(e.toString() for e in view.errors()), file=sys.stderr)
	sys.exit(1)
view.rootObject().setProperty('useGpu', bool(o.gpu))

if o.shot:
	view.show()
	loop = QEventLoop()
	QTimer.singleShot(700, loop.quit)   # let the backdropItem snapshot (CPU) and the shader (GPU) show up
	loop.exec()
	view.grabWindow().save(o.shot, 'PNG')
	print('wrote', o.shot)
	sys.exit(0)
view.show()
sys.exit(app.exec())
