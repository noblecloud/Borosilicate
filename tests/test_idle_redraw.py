"""Nothing keeps painting or ticking when the glass is idle.

After a `GlassView`/`GlassSurface` settles, a 2 s window must contain zero paint events, zero timer ticks and no
active QTimers. An indeterminate progress bar or a visible spinner may animate; a hidden one must stop. Every
spring clock in the controls must stop once its springs settle.
"""
import time

import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from borosilicate import GlassSurface, GlassView, rhi
from borosilicate.controls import (GlassCheckBox, GlassColorSwatch, GlassComboBox, GlassDialog, GlassLineEdit,
                                   GlassMenu, GlassPopover, GlassProgressBar, GlassPushButton, GlassRadioButton,
                                   GlassSearchField, GlassSegmentedControl, GlassSheet, GlassSidebar, GlassSlider,
                                   GlassSpinner, GlassStepper, GlassSwitch, GlassToast)


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def _backdrop(width: int = 640, height: int = 420) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    gradient = QLinearGradient(0, 0, width, height)
    gradient.setColorAt(0.0, QColor('#1450a0'))
    gradient.setColorAt(0.5, QColor('#c0308a'))
    gradient.setColorAt(1.0, QColor('#f2c000'))
    painter.fillRect(0, 0, width, height, gradient)
    painter.fillRect(0, height // 2, width, 32, QColor('#20c997'))
    painter.end()
    return image


class _Watch(QObject):
    """Counts paint, update-request and timer events delivered to a view and everything below it."""

    def __init__(self, root: QObject, app):
        super().__init__()
        self.paints = 0
        self.timers = 0
        self.updates = 0
        targets = [root] + list(root.findChildren(QObject))
        try:
            handle = root.windowHandle() if isinstance(root, QWidget) else None
            if handle is not None and handle not in targets:
                targets.append(handle)
        except RuntimeError:
            pass
        for target in targets:
            target.installEventFilter(self)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.Paint:
            self.paints += 1
        elif kind == QEvent.Type.UpdateRequest:
            self.updates += 1
        elif kind == QEvent.Type.Timer:
            self.timers += 1
        return False


def _active_timers(*roots) -> list[tuple[str, int]]:
    found = []
    for root in roots:
        for timer in root.findChildren(QTimer):
            if timer.isActive():
                owner = timer.parent()
                while owner is not None and not isinstance(owner, QWidget):
                    owner = owner.parent()
                found.append((type(owner).__name__ if owner is not None else '?', timer.interval()))
    return sorted(set(found))


def _pump(app, milliseconds: int = 60):
    deadline = time.monotonic() + milliseconds / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.004)


def _no_focus(view: QWidget):
    """A test window must not take keyboard focus or activate the app."""
    view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    view.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)


def _close(view: QWidget, app):
    view.close()
    view.deleteLater()
    app.processEvents()


def _wait_gpu_frames(view: GlassView, app, timeout: float = 5.0) -> bool:
    gl = view._gl
    if gl is None:
        return False
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        app.processEvents()
        if getattr(gl, 'frames', None):
            return True
        QTest.qWait(20)
    return bool(getattr(gl, 'frames', None))


def _build_controls(view: QWidget) -> list[QWidget]:
    widgets = []
    widgets.append(GlassSwitch(view, checked=True))
    widgets[-1].setGeometry(20, 20, 52, 30)
    widgets.append(GlassSlider(Qt.Orientation.Horizontal, view))
    widgets[-1].setGeometry(90, 18, 180, 36)
    widgets[-1].setValue(62)
    widgets.append(GlassSegmentedControl(['Light', 'Dark', 'Auto'], 1, view))
    widgets[-1].setGeometry(290, 18, 220, 36)
    widgets.append(GlassProgressBar(view))
    widgets[-1].setGeometry(20, 70, 180, 28)
    widgets[-1].setValue(68)
    widgets.append(GlassPushButton('Manage Account…', view, variant='filled'))
    widgets[-1].setGeometry(220, 68, 150, 32)
    widgets.append(GlassSearchField(view))
    widgets[-1].setGeometry(390, 68, 200, 32)
    widgets.append(GlassStepper(3, 0, 12, 1, view))
    widgets[-1].setGeometry(20, 114, 92, 28)
    widgets.append(GlassCheckBox('Sync', view))
    widgets[-1].setGeometry(140, 112, 100, 32)
    widgets[-1].setChecked(True)
    widgets.append(GlassRadioButton('Newest', view))
    widgets[-1].setGeometry(250, 112, 110, 32)
    widgets[-1].setChecked(True)
    widgets.append(GlassComboBox(view))
    widgets[-1].setGeometry(380, 112, 140, 32)
    widgets[-1].addItems(['Small', 'Medium', 'Large'])
    widgets.append(GlassLineEdit(view))
    widgets[-1].setGeometry(20, 160, 220, 32)
    widgets.append(GlassColorSwatch('#4aa8ff', view, selected=True))
    widgets[-1].setGeometry(260, 158, 36, 36)
    widgets.append(GlassSidebar(view))
    widgets[-1].setGeometry(330, 154, 220, 96)
    widgets[-1].addRow('General', selected=True)
    widgets[-1].addRow('Appearance')
    # Hidden buttons/indicators must not keep their animations alive.
    spinner = GlassSpinner(view, 24)
    spinner.setGeometry(560, 160, 24, 24)
    spinner.show()
    spinner.start(16)
    spinner.hide()
    widgets.append(spinner)
    hidden_progress = GlassProgressBar(view)
    hidden_progress.setGeometry(560, 200, 120, 28)
    hidden_progress.show()
    hidden_progress.hide()
    hidden_progress.setIndeterminate(True)
    widgets.append(hidden_progress)
    return widgets


# --- hidden spinners, progress bars, toast and stepper timers stop -------------------------------------------------


def test_spinner_stops_when_hidden_and_resumes(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(320, 120)
    spinner = GlassSpinner(parent, 28)
    spinner.setGeometry(20, 20, 28, 28)
    clocks = []
    spinner.start(16)
    clocks.append(_active_timers(spinner))
    assert not spinner.isRunning()  # not shown yet: no timer until visible
    parent.show()
    _pump(app)
    try:
        assert spinner.isRunning()
        angle = spinner._angle
        QTest.qWait(80)
        assert spinner._angle != angle
        spinner.hide()
        assert not spinner.isRunning()
        frozen = spinner._angle
        QTest.qWait(120)
        assert spinner._angle == frozen
        spinner.show()
        assert spinner.isRunning()
        parent.hide()
        _pump(app, 20)
        assert not spinner.isRunning()
        parent.show()
        _pump(app, 20)
        assert spinner.isRunning()
        spinner.stop()
        assert not spinner.isRunning()
        assert clocks == [[]]
    finally:
        spinner.stop()
        _close(parent, app)


def test_indeterminate_progress_stops_when_hidden(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(320, 120)
    progress = GlassProgressBar(parent)
    progress.setGeometry(20, 20, 180, 28)
    parent.show()
    _pump(app)
    try:
        assert not progress.isIndeterminate() and not _active_timers(progress)
        progress.setIndeterminate(True)
        assert _active_timers(progress)
        phase = progress.progressPhase()
        QTest.qWait(80)
        assert progress.progressPhase() != phase
        progress.hide()
        assert not _active_timers(progress)
        frozen = progress.progressPhase()
        QTest.qWait(120)
        assert progress.progressPhase() == frozen
        # switching to indeterminate while hidden does not start a timer either
        progress.setIndeterminate(False)
        assert not _active_timers(progress)
        progress.setIndeterminate(True)
        assert not _active_timers(progress)
        progress.show()
        assert _active_timers(progress)
        progress.setIndeterminate(False)
        assert not _active_timers(progress)
    finally:
        _close(parent, app)


def test_loading_button_spinner_stops_when_hidden(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(320, 120)
    button = GlassPushButton('Uploading', parent, loading=True)
    button.setGeometry(20, 20, 160, 32)
    assert button.loadingProgress() == 1.0
    parent.show()
    _pump(app)
    try:
        assert button.isLoading() and button._spinnerTimer.isActive()
        button.hide()
        assert not button._spinnerTimer.isActive()
        assert not button._loadClock.isActive()
        button.show()
        assert button._spinnerTimer.isActive()
        button.setLoading(False)
        assert button._loadClock.isActive() or button._loadSpring.settled
        QTest.qWait(900)
        assert not button._spinnerTimer.isActive() and not button._loadClock.isActive()
        assert _active_timers(button) == []
        assert button.loadingProgress() < 0.01
    finally:
        _close(parent, app)


def test_toast_timer_stops_when_hidden(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(320, 160)
    toast = GlassToast('Saved', parent, duration=400)
    toast.setGeometry(20, 20, 240, 70)
    dismissed = []
    toast.dismissed.connect(lambda: dismissed.append(True))
    parent.show()
    _pump(app)
    toast.show()
    _pump(app)
    try:
        assert toast._timer.isActive()
        toast.hide()
        assert not toast._timer.isActive()
        QTest.qWait(500)
        assert dismissed == []
        toast.show()
        assert toast._timer.isActive()
        toast.dismiss()
        assert dismissed == [True] and not toast._timer.isActive()
    finally:
        _close(parent, app)


def test_stepper_hold_repeat_stops_when_hidden(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(320, 160)
    stepper = GlassStepper(3, 0, 10, 1, parent)
    stepper.setGeometry(20, 20, 92, 28)
    parent.show()
    _pump(app)
    try:
        QTest.mousePress(stepper, Qt.MouseButton.LeftButton, pos=QPoint(70, 14))
        assert stepper._holdTimer.isActive()
        QTest.qWait(600)
        assert stepper._repeatTimer.isActive()
        value = stepper.value()
        QTest.qWait(250)
        assert stepper.value() > value
        stepper.hide()
        assert not stepper._holdTimer.isActive() and not stepper._repeatTimer.isActive()
        frozen = stepper.value()
        QTest.qWait(300)
        assert stepper.value() == frozen
        QTest.mouseRelease(stepper, Qt.MouseButton.LeftButton, pos=QPoint(70, 14))
        assert _active_timers(stepper) == []
    finally:
        _close(parent, app)


# --- spring clocks stop once settled ------------------------------------------------------------------------------


def test_control_timers_stop_after_interaction(app):
    parent = QWidget()
    _no_focus(parent)
    parent.resize(760, 420)
    children = _build_controls(parent)
    switch, slider, segmented = children[0], children[1], children[2]
    progress, button, stepper = children[3], children[4], children[6]
    sheet = GlassSheet(parent)
    sheet.setGeometry(0, 120, 420, 300)
    offscreen = app.platformName().lower() in ('offscreen', 'minimal')
    popover = dialog = menu = None
    if offscreen:
        popover = GlassPopover(parent)
        popover.setGeometry(420, 240, 220, 130)
        dialog = GlassDialog(parent, 'Title')
        dialog.setGeometry(480, 260, 240, 160)
        menu = GlassMenu(parent)
        menu.addAction('One')
        menu.addAction('Two')
        menu.setTrigger(button)
    parent.show()
    _pump(app)
    try:
        switch.click()
        slider.setFocus(Qt.FocusReason.MouseFocusReason)
        slider.setValue(25)
        QTest.keyClick(slider, Qt.Key.Key_Right)
        segmented.setCurrentIndex(2)
        button.click()
        progress.setValue(35)
        stepper.increase()
        sheet.open()
        if menu is not None:
            popover.showAnimated()
            dialog.show()
            menu.popup(QPoint(220, 120))
        _pump(app, 100)
        if menu is not None:
            popover.hideAnimated()
            dialog.reject()
            menu.closeAnimated()
        sheet.close()
        QTest.qWait(1800)
        roots = [parent, sheet] + [w for w in (popover, dialog, menu) if w is not None]
        assert _active_timers(*roots) == []
        assert not any(isinstance(w, GlassSpinner) and w.isRunning() for w in children)
    finally:
        for widget in (popover, dialog, menu, sheet):
            if widget is not None:
                widget.close()
        _close(parent, app)


# --- idle GlassView / GlassSurface per tier ------------------------------------------------------------------------


def _check_tier_available(app, tier: str):
    if tier == 'cpu':
        return
    if app.platformName().lower() in ('offscreen', 'minimal'):
        pytest.skip(f'{tier} tier needs a window platform with QRhiWidget/QOpenGLWidget (offscreen has no GPU tier)')
    if tier == 'rhi' and not rhi.RhiGround.available():
        pytest.skip('RHI tier needs a window platform with QRhiWidget')
    if tier == 'opengl' and not GlassView._glUsable():
        pytest.skip('OpenGL tier is not available on this platform')


def _idle_surface(app, tier: str, *, with_controls: bool):
    view = GlassSurface(use_gpu=(tier != 'cpu'), gpu_tier=tier)
    _no_focus(view)
    view.resize(640, 420)
    view.setBackdrop(_backdrop())
    view.addPane(QRectF(20, 20, 160, 100), {'style': 'liquid', 'look': 'thin'})
    controls = _build_controls(view) if with_controls else []
    view.show()
    app.processEvents()
    if tier != 'cpu':
        if view.gpu_tier != tier:
            failure = view._gpu_failure or 'unknown'
            _close(view, app)
            pytest.skip(f'{tier} tier could not start: {failure}')
        if not _wait_gpu_frames(view, app):
            _close(view, app)
            pytest.skip(f'{tier} tier produced no frame')
    try:
        if with_controls and tier != 'cpu':
            _pump(app, 300)
            assert view.gpu_active and view._hostFaces, f'{tier} did not host the control faces'
            # Regular controls only have string slots, so no prune timer may be left ticking after paint.
            assert not view._hostPruneTimer.isActive()
        # Settle the first paints and any startup timers before measuring.
        QTest.qWait(1200)
        app.processEvents()
        assert _active_timers(view) == [], f'{tier} controls={with_controls} left timers before idle window'
        watch = _Watch(view, app)
        QTest.qWait(2000)
        app.processEvents()
        assert watch.paints == 0, f'{tier} controls={with_controls}: {watch.paints} paints while idle'
        assert watch.timers == 0, f'{tier} controls={with_controls}: {watch.timers} timer ticks while idle'
        assert watch.updates == 0, f'{tier} controls={with_controls}: {watch.updates} update requests while idle'
        assert _active_timers(view) == [], f'{tier} controls={with_controls} left timers after idle window'
        if with_controls and tier == 'cpu':
            assert not any(isinstance(w, GlassSpinner) and w.isRunning() for w in controls)
    finally:
        _close(view, app)


@pytest.mark.parametrize('with_controls', [False, True], ids=['panes', 'controls'])
@pytest.mark.parametrize('tier', ['cpu', 'rhi', 'opengl'])
def test_idle_surface_has_zero_paints_and_timer_ticks(app, tier, with_controls):
    _check_tier_available(app, tier)
    _idle_surface(app, tier, with_controls=with_controls)


def test_host_prune_timer_only_scheduled_for_tuple_slots(app):
    view = GlassView(use_gpu=False)
    try:
        view._gl = object()  # no real GPU needed: only the scheduling decision is under test
        view._hostFaces = {'a': {'slot': 'panel'}}
        view._scheduleHostPrune()
        assert not view._hostPruneTimer.isActive()
        view._hostFaces = {'a': {'slot': 'panel'}, 'b': {'slot': ('row', 0)}}
        view._scheduleHostPrune()
        assert view._hostPruneTimer.isActive()
    finally:
        view._hostPruneTimer.stop()
        view._gl = None
        view._hostFaces.clear()
        view.deleteLater()
        app.processEvents()
