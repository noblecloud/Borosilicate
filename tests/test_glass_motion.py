"""Deterministic tests for the Qt-free motion physics and neutral material tokens."""
import math

import pytest

from borosilicate import materials, model
from borosilicate import motion


def test_spring_analytic_settle_and_dt_clamp():
	s = motion.Spring(0.0, 417.6, 29.2)
	assert s.settled
	s.set(1.0)
	assert not s.settled
	# One huge step is clamped to 0.1 s, not a full jump.
	s.advance(10.0)
	assert 0.0 < s.value < 1.0
	value = s.value
	s.advance(0.0)
	assert s.value == value
	for _ in range(240):
		s.advance(1.0 / 60.0)
	assert s.settled and s.value == 1.0 and s.velocity == 0.0


def test_spring_regimes_and_instant_velocity():
	# over-damped, critical, under-damped all approach their targets without NaN
	for stiffness, damping in ((1000, 300), (1000, 2 * math.sqrt(1000)), (1000, 20)):
		s = motion.Spring(2.0, stiffness, damping)
		s.set(-3.0)
		for _ in range(400):
			s.advance(1.0 / 60.0)
		assert s.settled and s.value == -3.0
	thrown = motion.Spring(0.0, 380, 39)
	thrown.set(100.0, velocity=400.0)
	thrown.advance(1.0 / 60.0)
	assert thrown.value > 0.0
	snap = motion.Spring(0.0, 500, 40)
	snap.set(5.0, instant=True)
	assert snap.value == 5.0 and snap.velocity == 0.0


def test_spring_reduced_motion_snaps():
	motion.set_reduced_motion(True)
	try:
		s = motion.Spring(0.0, 1000, 80)
		s.set(1.0)
		assert s.value == 1.0 and s.velocity == 0.0
	finally:
		motion.set_reduced_motion(False)


def test_press_feel_growth_and_release():
	pointer = motion.PressPhysics()
	assert pointer.down(10.0, 10.0, 100.0, 32.0)
	assert pointer.pressed
	for _ in range(90):
		pointer.step(1.0 / 60.0)
	sx, sy, tx, ty = pointer.transform
	assert sx == pytest.approx(1.06, abs=0.002) and sy == pytest.approx(1.06, abs=0.002)
	assert abs(tx) < 0.01 and abs(ty) < 0.01
	assert pointer.light[0] == pytest.approx(10.0) and pointer.light[1] == pytest.approx(31.25)
	pointer.up()
	assert not pointer.pressed
	for _ in range(120):
		pointer.step(1.0 / 60.0)
	assert pointer.transform == pytest.approx((1.0, 1.0, 0.0, 0.0), abs=1e-4)
	assert pointer.settled


def test_press_touch_grows_fifteen_and_drag_stretches():
	touch = motion.PressPhysics()
	assert touch.down(20.0, 20.0, 120.0, 40.0, touch=True)
	for _ in range(90):
		touch.step(1.0 / 60.0)
	assert touch.transform[0] == pytest.approx(1.0 + 15.0 / 120.0, abs=0.004)
	touch.up()
	# A drag along one axis stretches that axis, squashes the other and follows the pointer up to 8 px.
	drag = motion.PressPhysics()
	assert drag.down(40.0, 20.0, 120.0, 40.0)
	drag.move(100.0, 28.0)
	for _ in range(90):
		drag.step(1.0 / 60.0)
	sx, sy, tx, ty = drag.transform
	assert sx > 1.0 and sy > 1.0
	assert sx / sy > 1.0
	assert 0.0 < abs(tx) <= 8.0 and 0.0 < abs(ty) <= 8.0
	# No stretch when the glass opts out: only the uniform growth remains.
	drag2 = motion.PressPhysics()
	drag2.down(40.0, 20.0, 120.0, 40.0, stretches=False)
	drag2.move(100.0, 28.0)
	for _ in range(90):
		drag2.step(1.0 / 60.0)
	assert drag2.transform[0] == pytest.approx(drag2.transform[1], abs=1e-4)
	assert abs(drag2.transform[2]) < 1e-4 and abs(drag2.transform[3]) < 1e-4


def test_press_keyboard_held_120ms_and_disabled():
	p = motion.PressPhysics()
	assert p.key_down(120.0, 40.0, now_ms=0.0)
	assert not p.key_down(120.0, 40.0, now_ms=0.0)
	p.key_up(20.0)
	p.step(0.05, now_ms=70.0)
	assert p.key_active
	p.step(0.02, now_ms=90.0)
	assert p.key_active
	p.step(0.04, now_ms=130.0)
	assert not p.key_active
	for _ in range(120):
		p.step(1.0 / 60.0, now_ms=140.0)
	assert p.transform == pytest.approx((1.0, 1.0, 0.0, 0.0), abs=1e-4)
	disabled = motion.PressPhysics()
	assert not disabled.down(10.0, 10.0, 120.0, 40.0, enabled=False)
	assert disabled.transform == (1.0, 1.0, 0.0, 0.0)


def test_switch_drag_swipe_overshoot_and_springs():
	w = motion.SwitchPhysics(False, travel=22.0)
	assert (w.position.stiffness, w.position.damping) == (1000.0, 80.0)
	assert (w.color.stiffness, w.color.damping) == (1000.0, 80.0)
	assert (w.lift.stiffness, w.lift.damping) == (2000.0, 80.0)
	assert w.down(10.0, 15.0)
	w.move(12.0, 15.0)
	assert not w.gesture['moved']
	w.move(50.0, 15.0)
	assert w.gesture['moved']
	# Overshoot past the end is divided by 22.
	assert w.position.target > 1.0 and w.position.target < 1.0 + 30.0 / 22.0
	assert w.color.target == 1.0
	for _ in range(4):
		w.step(0.016)
	assert w.lift.value > 0.0
	assert w.up(50.0, 15.0) is True and w.checked
	w.step(0.016)
	assert 0.65 < w.thumb_scale <= 0.9 and 0.15 <= w.face_opacity <= 1.0
	for _ in range(120):
		w.step(1.0 / 60.0)
	assert w.thumb_scale == pytest.approx(0.65, abs=0.01)
	# A vertical swipe cancels the press without toggling.
	swipe = motion.SwitchPhysics(False, travel=22.0)
	swipe.down(20.0, 10.0)
	assert swipe.move(23.0, 30.0) == 'cancel'
	assert swipe.gesture is None and not swipe.checked
	# A tap toggles only near the switch.
	tap = motion.SwitchPhysics(False, travel=22.0)
	tap.down(20.0, 10.0)
	assert tap.up(20.0, 120.0) is None and not tap.checked
	tap.down(20.0, 10.0)
	assert tap.up(20.0, 10.0) is True and tap.checked


def test_slider_lift_scale_and_face_opacity():
	s = motion.SliderPhysics()
	assert (s.lift.stiffness, s.lift.damping) == (2000.0, 80.0)
	assert s.thumb_scale == pytest.approx(0.6) and s.face_opacity == pytest.approx(1.0)
	assert s.down()
	for _ in range(90):
		s.step(1.0 / 60.0)
	assert s.thumb_scale == pytest.approx(1.0, abs=0.02)
	assert s.face_opacity == pytest.approx(0.05, abs=0.02)
	s.up()
	for _ in range(120):
		s.step(1.0 / 60.0)
	assert s.thumb_scale == pytest.approx(0.6, abs=0.01) and s.face_opacity == pytest.approx(1.0, abs=0.01)


def test_segment_drag_threshold_keyboard_and_lens():
	seg = motion.SegmentPhysics(3, slot=100.0, active=0)
	assert (seg.x.stiffness, seg.x.damping) == (1024.0, 58.9)
	assert (seg.lift.stiffness, seg.lift.damping) == (676.0, 47.8)
	seg.down(0, 10.0)
	seg.move(15.0)
	assert not seg.dragging
	seg.move(30.0)
	assert seg.dragging
	assert seg.up(250.0) == 2 and seg.active == 2
	assert (seg.x.stiffness, seg.x.damping) == (1024.0, 58.9)
	for _ in range(180):
		seg.step(1.0 / 60.0)
	assert seg.position == pytest.approx(200.0, abs=0.05)
	# drag tuning
	seg.down(0, 0.0)
	seg.move(10.0)
	assert (seg.x.stiffness, seg.x.damping) == (2500.0, 94.0)
	assert (seg.lift.stiffness, seg.lift.damping) == (576.0, 44.2)
	seg.cancel()
	assert seg.keyboard('Right', 2) == 0
	assert seg.keyboard('Left', 0) == 2
	assert seg.keyboard('Home', 2) == 0 and seg.keyboard('End', 0) == 2
	sx, sy = seg.lens_scale(84.0, 28.0)
	seg.lift.set(1.0, instant=True)
	assert seg.lens_scale(84.0, 28.0)[0] > sx and seg.lens_scale(84.0, 28.0)[1] > sy


def test_menu_morph_curves_and_spring():
	assert len(motion.MENU_FALL) == len(motion.MENU_INSET) == len(motion.MENU_TILT) == 21
	assert motion.MENU_FALL[0] == 0.0 and motion.MENU_FALL[15] == 1.0
	assert max(motion.MENU_TILT) == pytest.approx(11.1)
	m = motion.MenuMorph()
	assert (m.spring.stiffness, m.spring.damping) == (600.0, 46.0)
	start = m.layout(100.0, 32.0, 240.0, 180.0, 14.0, trailing=True)
	assert start['width'] == pytest.approx(100.0)
	assert start['height'] >= 32.0
	assert start['opacity'] == 0.0
	m.open()
	m.spring.set(1.0, instant=True)
	end = m.layout(100.0, 32.0, 240.0, 180.0, 14.0, trailing=True)
	assert end['settled'] and end['width'] == pytest.approx(240.0) and end['height'] == pytest.approx(180.0)
	assert end['corner'] == pytest.approx(14.0) and end['opacity'] == 1.0
	assert end['content_opacity'] == 1.0
	m.close()
	assert (m.spring.stiffness, m.spring.damping) == (121.0, 15.4)
	for _ in range(240):
		m.step(1.0 / 60.0)
	assert m.spring.value == 0.0 and m.closed


def test_dialog_motion_scale_opacity_scrim():
	d = motion.DialogMotion()
	assert (d.spring.stiffness, d.spring.damping) == (520.0, 42.0)
	assert d.scale == pytest.approx(0.92) and d.opacity == 0.0
	d.open()
	d.spring.set(0.3, instant=True)
	assert d.scale == pytest.approx(0.92 + 0.08 * 0.3)
	assert d.opacity == pytest.approx(0.5) and d.scrim_opacity == pytest.approx(0.3)
	d.close()
	assert (d.spring.stiffness, d.spring.damping) == (900.0, 60.0)
	for _ in range(60):
		d.step(1.0 / 60.0)
	assert d.gone and d.spring.value < 0.02


def test_sheet_snaps_rubber_flick_and_close_threshold():
	s = motion.SheetPhysics([210.0, 420.0], container_height=700.0, panel_height=420.0, panel_top=272.0, active=0)
	assert s.rests == [210.0, 0.0]
	assert s.closed == pytest.approx(700.0 - 272.0 + 48.0)
	assert (s.spring.stiffness, s.spring.damping) == (380.0, 39.0)
	s.close(instant=True)
	assert s.spring.value == s.closed
	s.open(instant=True)
	assert s.spring.value == 210.0
	s.down(0.0, 200.0)
	s.move(198.0, 0.0)
	assert s.drag is not None and not s.drag['held']
	assert s.move(80.0, 20.0) is not None and s.drag['held']
	assert s.move(40.0, 40.0) is not None
	result = s.up(50.0)
	assert result['active'] == 1 and result['velocity'] < 0.0
	assert (s.spring.stiffness, s.spring.damping) == (380.0, 31.0)
	assert s.spring.velocity < 0.0
	# close threshold 0.25 of the distance from the lowest snap to closed
	s2 = motion.SheetPhysics([210.0, 420.0], 700.0, 420.0, 272.0, active=0)
	s2.down(0.0, 0.0)
	s2.drag['held'] = True
	s2.drag['start'] = 0.0
	y = s2.closed * 0.0
	threshold = s2.rests[0] + motion.SHEET_CLOSE * (s2.closed - s2.rests[0])
	s2.spring.set(threshold + 20.0, instant=True)
	res = s2.up(50.0, y=threshold + 20.0)
	assert res['closed'] is True
	# rubber band past an end follows at a falling share
	assert 0.0 < s2.band(100.0, 400.0) < 100.0
	assert s2.band(0.0, 400.0) == 0.0


def test_material_tokens_measured_values_and_decode():
	regular = model.materialTokens('regular', 40.0)
	assert regular['refractionHeight'] == pytest.approx(20.0)
	assert regular['refractionAmount'] == pytest.approx(-40.0)
	assert regular['bleed'] == pytest.approx(28.0)
	assert regular['bleedHeight'] == pytest.approx(28.0)
	assert regular['blur'] == 5.0 and regular['blurOpacity'] == 0.4
	assert regular['faceFillAlpha'] == pytest.approx(0.109162)
	assert regular['faceColorMatrixWhite'] == pytest.approx(0.96)
	assert regular['keyFillHighlightSpread'] == pytest.approx(2.094395102393195)
	assert regular['keyFillHighlightAmount'] == pytest.approx(0.5)
	small = model.materialTokens('regular', 28.0)
	assert small['refractionHeight'] == pytest.approx(14.0)
	assert small['refractionAmount'] == pytest.approx(-28.0)
	big = model.materialTokens('regular', 220.0)
	assert big['refractionHeight'] == pytest.approx(20.0)
	assert big['refractionAmount'] == pytest.approx(-60.0)
	assert big['bleed'] == pytest.approx(154.0)
	assert big['blurOpacity'] == pytest.approx(0.8)
	clear = model.materialTokens('clear', 100.0)
	assert clear['blur'] == pytest.approx(8.611111)
	assert clear['refractionAmount'] == pytest.approx(-60.0)
	assert clear['bleed'] == 0.0 and clear['blurOpacity'] == 1.0
	assert clear['keyFillHighlightSpread'] == pytest.approx(1.308996938995747)
	assert clear['keyFillHighlightAmount'] == pytest.approx(0.4)
	assert clear['shadowSize'] == pytest.approx(62.5) and clear['shadowHeight'] == pytest.approx(40.0)
	dark = model.materialTokens('dark', 100.0)
	assert dark['faceColorMatrixWhite'] == pytest.approx(1.125)
	assert dark['faceColorMatrixBlack'] == pytest.approx(0.08)
	assert dark['faceSaturation'] == pytest.approx(1.3)
	assert dark['lightenOpacity'] == 0.0
	assert model.materialTokens('regular', 100.0, dark=True)['faceColorMatrixBlack'] == pytest.approx(0.08)
	clear_dark = model.materialTokens('clear', 100.0, dark=True)
	assert clear_dark['faceFillAlpha'] == pytest.approx(0.05)
	with pytest.raises(ValueError):
		model.materialTokens('bogus', 30.0)
	assert materials.tokens('field', 32.0)['blur'] == 5.0
	assert materials.spec('regular')['style'] == 'liquid'
	for name in model.MATERIAL_NAMES:
		glass = model.decode(name)
		assert glass is not None and glass.style == 'liquid'
		assert model.decode(materials.spec(name)).key() == glass.key()
	assert 'regular' in materials.__all__ or 'MATERIALS' in materials.__all__
