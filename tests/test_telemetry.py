"""Deterministic tests for the opt-in telemetry module (no Qt needed for the module itself)."""
import pytest

from borosilicate import telemetry
from borosilicate.telemetry import Telemetry, resolve_telemetry


class FakeClock:
    def __init__(self, start=0.0):
        self.now = float(start)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)
        return self.now


def test_disabled_has_no_clock_or_counter_cost_but_records_marks_once():
    clock = FakeClock(10.0)
    tel = Telemetry(enabled=False, clock=clock)
    assert not tel.enabled
    tel.tick('draw', 4.0)
    tel.tick('draw', 99.0, count=3)
    with tel.time('work'):
        clock.advance(0.25)
    tel.frame(12.0, ('a', 'b'))
    tel.redraw('a', 13.0)
    assert clock.calls == 0
    assert tel.snapshot() == {}
    assert not tel.frames and tel.pane_redraws == {}
    assert tel.mark('boot') == 10.25
    assert clock.calls == 1
    assert tel.mark('boot') == 10.25 and clock.calls == 1
    assert tel.marks == {'boot': 10.25}


def test_tick_time_and_error_recording():
    clock = FakeClock(1.0)
    tel = Telemetry(enabled=True, clock=clock)
    tel.tick('a')
    tel.tick('a', 2.5)
    tel.tick('a', 0.0, count=3)
    with tel.time('timed'):
        clock.advance(0.125)
    with pytest.raises(RuntimeError):
        with tel.time('broken'):
            clock.advance(0.5)
            raise RuntimeError('boom')
    snap = tel.snapshot()
    assert snap['a'] == {'count': 5, 'ms': 2.5}
    assert snap['timed'] == {'count': 1, 'ms': 125.0}
    assert snap['broken'] == {'count': 1, 'ms': 500.0}
    # The snapshot is a copy; mutating it does not touch the live counters.
    snap['a']['count'] = 999
    assert tel.snapshot()['a']['count'] == 5


def test_frame_redrawn_timestamps_and_bounded_history():
    clock = FakeClock(10.0)
    tel = Telemetry(enabled=True, clock=clock, max_samples=3)
    tel.frame(10.5, ('left', 'right'), ms=4.0)
    tel.frame(11.0, ('left',), ms=1.0)
    tel.redraw('right', 11.5)
    tel.frame(12.0, ('left', 'right'), ms=2.0)
    tel.frame(13.0, ('left',), ms=1.0)
    assert tel.snapshot()['frame'] == {'count': 4, 'ms': 8.0}
    assert len(tel.frames) == 3
    assert [entry[0] for entry in tel.frames] == [11.0, 12.0, 13.0]
    assert tel.frames[-1] == (13.0, ('left',))
    left = tel.pane_redraws['left']
    right = tel.pane_redraws['right']
    assert left.count == 4 and left.last == 13.0 and list(left.times) == [11.0, 12.0, 13.0]
    assert right.count == 3 and right.last == 12.0 and list(right.times) == [10.5, 11.5, 12.0]
    assert tel.snapshot()['pane.redraw']['count'] == 7
    assert tel.pane_count('missing') == 0 and list(tel.pane_times('missing')) == []


def test_enable_clear_and_default_helpers():
    clock = FakeClock()
    tel = Telemetry(enabled=False, clock=clock)
    tel.set_enabled(True)
    tel.tick('x', 1.0)
    tel.mark('start')
    tel.clear()
    assert tel.snapshot() == {} and not tel.frames and not tel.pane_redraws
    assert tel.marks == {'start': 0.0}
    tel.tick('x', 1.0)
    tel.clear(marks=True)
    assert tel.marks == {}
    assert resolve_telemetry(False) is None
    assert resolve_telemetry(None) is telemetry.default_telemetry()
    assert resolve_telemetry(tel) is tel
    with pytest.raises(TypeError):
        resolve_telemetry(object())

    default = telemetry.default_telemetry()
    old = default.enabled
    try:
        default.set_enabled(False)
        default.clear(marks=True)
        telemetry.set_enabled(True)
        assert telemetry.enabled()
        telemetry.tick('mod', 3.0)
        telemetry.frame(2.0, ('p',))
        telemetry.redraw('q', 3.0)
        assert telemetry.snapshot()['mod'] == {'count': 1, 'ms': 3.0}
        assert telemetry.snapshot()['frame']['count'] == 1
        assert telemetry.pane_redraws('p').count == 1
        telemetry.clear()
        assert telemetry.snapshot() == {}
    finally:
        default.set_enabled(old)
        default.clear(marks=True)


def test_glass_view_cpu_integration_counts_frames_faces_and_panes():
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QRectF
    from PySide6.QtWidgets import QApplication
    from borosilicate import GlassView

    app = QApplication.instance() or QApplication([])
    clock = FakeClock()
    tel = Telemetry(enabled=True, clock=clock)
    view = GlassView(use_gpu=False, telemetry=tel)
    assert view.telemetry is tel
    view.resize(180, 120)
    view.addPane(QRectF(10, 10, 90, 70), {'style': 'liquid', 'look': 'thin'}, radius=18, name='left')
    view.addPane(QRectF(100, 30, 60, 60), {'style': 'frost'}, radius=30)
    view.show()
    for _ in range(4):
        app.processEvents()
    image = view.grabImage()
    assert not image.isNull()
    snap = tel.snapshot()
    assert snap['frame']['count'] >= 1
    assert snap['cpu.paint']['count'] >= 1
    assert snap['cpu.face']['count'] >= 2
    assert snap['pane.redraw']['count'] >= 2
    assert tel.pane_count('left') >= 1 and tel.pane_count('pane-1') >= 1
    assert tel.pane_redraws['left'].times
    view.setTelemetry(False)
    assert view.telemetry is None
    view.close()
    view.deleteLater()
    app.processEvents()


def test_telemetry_argument_validation():
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    from borosilicate import GlassView

    QApplication.instance() or QApplication([])
    with pytest.raises(TypeError):
        GlassView(use_gpu=False, telemetry='nope')
