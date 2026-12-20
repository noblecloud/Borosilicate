"""Borosilicate: liquid glass for Qt (PySide6) — glass panes over a backdrop, on GPU or CPU.

Public API:
    Glass, decode, render      model: glass specs, edges/Snell tables, CPU faces (numpy + optional C/Rust kernels)
    GlassPane, GlassView       widgets: add glass panes to a widget; GPU (Qt RHI, OpenGL 4.1 fallback) with CPU fallback
    GlassSurface               a GlassView that hosts GlassStyle controls' faces on its GPU layer
    GlassEffect                effects: a QGraphicsEffect (CPU face) for any widget or QGraphicsItem
    GlassStyle                 style: experimental QProxyStyle painting glass behind widgets and standard controls with `glass` set
    GlassPushButton, ...       controls: drop-in glass controls (buttons, fields, switches, segmented controls, ...)
    import borosilicate.qml    QML: registers `Glass` (CPU) and `GlassEffect` (GPU ShaderEffect) under Borosilicate 1.0
    example_playground()       launch the interactive playground window
"""
from __future__ import annotations

__version__ = '0.1.0'

from .effects import GlassEffect
from .model import (THIN, CHAMFER_ANGLE, CHAMFER_WIDTH, EDGES, Glass, LIQUID, SNELL_BASE, SNELL_INDEX,
                    SNELL_LUT, STYLES, decode, decodeEdge, edgeHeight, edgeTable, pchip, render,
                    roundedRectDistance)
from .style import GlassStyle
from .widgets import GlassPane, GlassSurface, GlassView
from .controls import (DEFAULT_GLASS, GlassActivityIndicator, GlassBadge, GlassCard, GlassChart, GlassCheckBox,
                       GlassColorSwatch, GlassComboBox, GlassContextMenu, GlassDialog, GlassGroupBox, GlassLineEdit,
                       GlassListRow, GlassListWidget, GlassMediaControls, GlassMenu, GlassModal, GlassNotification,
                       GlassPill, GlassPopover, GlassProgressBar, GlassPushButton, GlassRadioButton, GlassSearchField,
                       GlassSegmentedControl, GlassSettingsRow, GlassSidebar, GlassSlider, GlassSparkline, GlassSpinner,
                       GlassStatTile, GlassSwitch, GlassTabWidget, GlassToast, GlassToggle, GlassToolBar,
                       GlassToolButton, GlassTooltip, GlassWeatherTile)

def example_playground(argv=None):
	"""Run the interactive glass playground (same as `python examples/playground.py`)."""
	from .playground import main
	return main(argv)


__all__ = ['THIN', 'CHAMFER_ANGLE', 'CHAMFER_WIDTH', 'DEFAULT_GLASS', 'EDGES', 'Glass', 'GlassActivityIndicator',
           'GlassBadge', 'GlassCard', 'GlassChart', 'GlassCheckBox', 'GlassColorSwatch', 'GlassComboBox',
           'GlassContextMenu', 'GlassDialog', 'GlassEffect', 'GlassGroupBox', 'GlassLineEdit', 'GlassListRow',
           'GlassListWidget', 'GlassMediaControls', 'GlassMenu', 'GlassModal', 'GlassNotification', 'GlassPane',
           'GlassPill', 'GlassPopover', 'GlassProgressBar', 'GlassPushButton', 'GlassRadioButton',
           'GlassSearchField', 'GlassSegmentedControl', 'GlassSettingsRow', 'GlassSidebar', 'GlassSlider',
           'GlassSparkline', 'GlassSpinner', 'GlassStatTile', 'GlassStyle', 'GlassSurface', 'GlassSwitch', 'GlassTabWidget',
           'GlassToast', 'GlassToggle', 'GlassToolBar', 'GlassToolButton', 'GlassTooltip', 'GlassView',
           'GlassWeatherTile', 'LIQUID', 'SNELL_BASE', 'SNELL_INDEX', 'SNELL_LUT', 'STYLES', 'decode', 'decodeEdge',
           'edgeHeight', 'edgeTable', 'example_playground', 'pchip', 'render', 'roundedRectDistance', '__version__']
