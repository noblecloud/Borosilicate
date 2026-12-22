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
from .model import (THIN, CHAMFER_ANGLE, CHAMFER_WIDTH, EDGES, MATERIALS, MATERIAL_NAMES, Glass, LIQUID,
                    SNELL_BASE, SNELL_INDEX, SNELL_LUT, STYLES, decode, decodeEdge, edgeHeight, edgeTable,
                    materialTokens, pchip, render, roundedRectDistance)
from . import materials
from . import telemetry
from .style import GlassStyle
from .widgets import GlassPane, GlassSurface, GlassView
from .controls import (DEFAULT_GLASS, GLASS_CLEAR, GLASS_DARK, GLASS_FIELD, GLASS_REGULAR,
                       GlassActivityIndicator, GlassBadge, GlassButtonCluster, GlassCard, GlassChart, GlassCheckBox,
                       GlassCircularButton, GlassColorSwatch, GlassComboBox, GlassContextMenu, GlassDialog,
                       GlassDisclosureButton, GlassFlexiblePushButton, GlassGroupBox, GlassHelpButton, GlassLineEdit,
                       GlassListRow, GlassListWidget, GlassMediaControls, GlassMenu, GlassModal, GlassNotification,
                       GlassPill, GlassPopover, GlassProgressBar, GlassPushButton, GlassPushDisclosureButton,
                       GlassRadioButton, GlassSearchField,
                       GlassSegmentedControl, GlassSettingsGroup, GlassSettingsRow, GlassSheet, GlassSidebar,
                       GlassSlider, GlassSmallSquarePair, GlassSparkline,
                       GlassSpinner, GlassStatTile, GlassStepper, GlassSwitch, GlassTabBar, GlassTabWidget, GlassToast,
                       GlassToggle, GlassToolBar, GlassToolButton, GlassTooltip, GlassWeatherTile)

def example_playground(argv=None):
	"""Run the interactive glass playground (same as `python examples/playground.py`)."""
	from .playground import main
	return main(argv)


__all__ = ['THIN', 'CHAMFER_ANGLE', 'CHAMFER_WIDTH', 'DEFAULT_GLASS', 'EDGES', 'GLASS_CLEAR', 'GLASS_DARK',
           'GLASS_FIELD', 'GLASS_REGULAR', 'MATERIALS', 'MATERIAL_NAMES', 'Glass', 'GlassActivityIndicator',
           'GlassBadge', 'GlassCard', 'GlassChart', 'GlassCheckBox', 'GlassColorSwatch', 'GlassComboBox',
           'GlassContextMenu', 'GlassDialog', 'GlassEffect', 'GlassGroupBox', 'GlassLineEdit', 'GlassListRow',
           'GlassListWidget', 'GlassMediaControls', 'GlassMenu', 'GlassModal', 'GlassNotification', 'GlassPane',
           'GlassPill', 'GlassPopover', 'GlassProgressBar', 'GlassPushButton', 'GlassRadioButton',
           'GlassSearchField', 'GlassSegmentedControl', 'GlassSettingsGroup', 'GlassSettingsRow', 'GlassSheet',
           'GlassSidebar', 'GlassSlider',
           'GlassSparkline', 'GlassSpinner', 'GlassStatTile', 'GlassStepper', 'GlassStyle', 'GlassSurface', 'GlassSwitch',
           'GlassTabBar', 'GlassTabWidget', 'GlassToast', 'GlassToggle', 'GlassToolBar', 'GlassToolButton', 'GlassTooltip',
           'GlassView', 'GlassWeatherTile', 'LIQUID', 'SNELL_BASE', 'SNELL_INDEX', 'SNELL_LUT', 'STYLES', 'decode',
           'decodeEdge', 'edgeHeight', 'edgeTable', 'example_playground', 'materialTokens', 'materials', 'pchip', 'render',
           'roundedRectDistance', 'telemetry', '__version__', 'GlassButtonCluster', 'GlassCircularButton',
           'GlassDisclosureButton', 'GlassFlexiblePushButton', 'GlassHelpButton', 'GlassPushDisclosureButton',
           'GlassSmallSquarePair']
