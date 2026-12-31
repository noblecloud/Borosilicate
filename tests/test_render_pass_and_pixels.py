"""Deterministic pass-count, uniform-packing and offscreen pixel conformance tests.

Pass counts run on the pure merge planners from `render_pass_harness.py` (no window needed), so
the offscreen gate still catches batching regressions. Pixel tests sweep CPU face parameters and
compare a small stored sample table; real-GPU parity cases stay in the existing cocoa-only tests
and are skipped here with the platform reason.
"""
import struct

import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

from borosilicate import model, rhi  # noqa: E402
from render_pass_harness import Card, CardRect, DrawRecorder, plan_passes  # noqa: E402

W, H = 120, 80
CARD_W, CARD_H = 84, 56


def _ground(h=H, w=W):
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    return np.stack([
        xs / (w - 1),
        ys / (h - 1),
        0.5 + 0.5 * np.sin(xs * 0.55 + ys * 0.35),
    ], axis=-1).astype(np.float32)


def _vec4(buf, offset):
    return struct.unpack_from('<4f', buf, offset)


def _f32(buf, offset):
    return struct.unpack_from('<f', buf, offset)[0]


def _i32(buf, offset):
    return struct.unpack_from('<i', buf, offset)[0]


# --- pass/draw-count harness ------------------------------------------------------------------------------


def _near_cards(count):
    # A compact connected cluster: every neighbouring pair has both axis gaps below 80 px.
    cards = []
    for i in range(count):
        col, row = i % 4, i // 4
        cards.append(Card(20 + col * 88, 20 + row * 76, 64, 54, name=f'near-{i}'))
    return cards


@pytest.mark.parametrize('backend', ['opengl', 'rhi'])
def test_merged_group_is_one_draw_one_copy_and_one_scene_pass(backend):
    cards = _near_cards(3)
    merged = plan_passes(backend, cards, merge=True)
    assert merged.merged_groups == 1 and merged.merged_members == 3 and merged.unmerged == 0
    assert merged.merged_sizes() == (3,)
    assert merged.card_draws == 1 and merged.passes == 3 and merged.backdrop_copies == 1
    identity = [card for card in cards]
    assert [id(group['members'][i]) for group in (op[0] for op in merged.ops if op[0]) for i in range(3)] == [id(c) for c in identity]

    separate = plan_passes(backend, cards, merge=False)
    assert separate.merged_groups == 0 and separate.unmerged == 3
    assert separate.card_draws == 3 and separate.passes == 5 and separate.backdrop_copies == 3


@pytest.mark.parametrize('backend', ['opengl', 'rhi'])
def test_near_pair_and_far_pane_keep_stacking_order(backend):
    cards = [
        Card(20, 20, 70, 60, name='a'),
        Card(100, 24, 70, 60, name='b'),
        Card(420, 20, 70, 60, name='far'),
    ]
    plan = plan_passes(backend, cards, merge=True, merge_distance=80)
    assert plan.merged_groups == 1 and plan.merged_members == 2 and plan.unmerged == 1
    assert plan.merged_sizes() == (2,)
    assert plan.card_draws == 2 and plan.passes == 4 and plan.backdrop_copies == 2
    assert plan.ops[0][0] is not None and plan.ops[1][0] is None
    assert plan.ops[1][1] is cards[2]


@pytest.mark.parametrize('backend', ['opengl', 'rhi'])
def test_intervening_card_breaks_a_merge_run(backend):
    cards = [
        Card(20, 20, 70, 60, style='liquid', name='left'),
        Card(110, 20, 40, 40, style='frost', name='frost'),
        Card(120, 24, 70, 60, style='liquid', name='right'),
    ]
    plan = plan_passes(backend, cards, merge=True, merge_distance=80)
    assert plan.merged_groups == 0 and plan.unmerged == 3
    assert plan.card_draws == 3 and plan.passes == 5 and plan.backdrop_copies == 3
    assert [op[1] for op in plan.ops] == cards


@pytest.mark.parametrize('backend', ['opengl', 'rhi'])
def test_nine_connected_panes_chunk_into_eight_and_one_with_warning(backend):
    cards = _near_cards(9)
    with pytest.warns(RuntimeWarning, match='chunked'):
        plan = plan_passes(backend, cards, merge=True, merge_distance=80)
    assert plan.merged_groups == 1 and plan.merged_members == 8 and plan.unmerged == 1
    assert plan.merged_sizes() == (8,)
    assert plan.card_draws == 2 and plan.passes == 4 and plan.backdrop_copies == 2


def test_card_faces_and_mixed_layers_draw_in_order_without_backdrop_copies():
    cards = [
        Card(10, 10, 60, 40, face=object(), name='image'),
        Card(80, 12, 60, 40, style='liquid', name='glass'),
        Card(150, 14, 60, 40, style='frost', name='frost'),
    ]
    plan = plan_passes('rhi', cards, merge=True)
    assert plan.merged_groups == 0 and plan.unmerged == 3
    assert plan.card_draws == 3 and plan.passes == 5 and plan.backdrop_copies == 2
    assert [card.name for _, card in plan.ops] == ['image', 'glass', 'frost']


def test_opengl_and_rhi_plan_same_merge_groups_and_counts():
    cases = [
        (_near_cards(3), True),
        (_near_cards(9), True),
        ([Card(20, 20, 70, 60), Card(100, 24, 70, 60, style='frost'), Card(300, 20, 70, 60)], True),
        (_near_cards(3), False),
    ]
    for cards, merge in cases:
        with pytest.MonkeyPatch.context() as m:
            if len(cards) > 8:
                m.setattr('warnings.warn', lambda *a, **k: None)
            gl = plan_passes('opengl', cards, merge=merge)
            rk = plan_passes('rhi', cards, merge=merge)
        assert gl.card_draws == rk.card_draws
        assert gl.passes == rk.passes and gl.backdrop_copies == rk.backdrop_copies
        assert gl.merged_sizes() == rk.merged_sizes()
        assert gl.unmerged == rk.unmerged


def test_merge_links_hysteresis_and_k_across_the_leave_band():
	from borosilicate import gpu

	M = 80.0
	near = [(0, 0, 100, 80), (179, 0, 100, 80)]      # gap 79: joins
	leaving = [(0, 0, 100, 80), (181, 0, 100, 80)]   # gap 81: inside the 5% leave band
	apart = [(0, 0, 100, 80), (186, 0, 100, 80)]     # gap 86: leaves
	groups, links = gpu.mergeLinks(near, M, keys=['a', 'b'])
	assert groups == [[0, 1]] and links == {('a', 'b')}
	groups, links = gpu.mergeLinks(leaving, M, keys=['a', 'b'], previous=links)
	assert groups == [[0, 1]] and links == {('a', 'b')}
	# k holds at M through the band, continuous with the join edge where mergeK is capped at M
	assert gpu.mergePairs(leaving, [0, 1], M, sticky=links, keys=['a', 'b']) == {(0, 1): pytest.approx(M)}
	assert gpu.mergeK(M, 79.9) == pytest.approx(M)
	assert gpu.mergePairs(leaving, [0, 1], M, keys=['a', 'b']) == {}
	apart_groups, apart_links = gpu.mergeLinks(apart, M, keys=['a', 'b'], previous=links)
	assert apart_groups == [[0], [1]] and apart_links == set()
	# after leaving, a pair in the band does not rejoin until it is under M again
	again, held = gpu.mergeLinks(leaving, M, keys=['a', 'b'], previous=set())
	assert again == [[0], [1]] and held == set()


@pytest.mark.parametrize('backend', ['opengl', 'rhi'])
def test_merge_planner_keeps_a_pair_joined_through_the_leave_band(backend):
	import types
	from types import SimpleNamespace

	from borosilicate import gpu

	cls = gpu.GpuGround if backend == 'opengl' else rhi.RhiGround
	cards = [Card(20, 20, 100, 80, name='a'), Card(199, 20, 100, 80, name='b')]  # gap 79
	planner = SimpleNamespace(merge=True, mergeDistance=80.0, _mergeLinks=set())
	planner._mergeKey = types.MethodType(cls._mergeKey, planner)

	def group(ops):
		return ops[0][0] if len(ops) == 1 and ops[0][0] is not None else None

	assert group(cls._ops(planner, cards, 1.0)) is not None
	cards[1].rect = CardRect(201, 20, 100, 80)   # gap 81
	plan = group(cls._ops(planner, cards, 1.0))
	assert plan is not None and plan['k'] == pytest.approx(80.0)
	cards[1].rect = CardRect(206, 20, 100, 80)   # gap 86: leaves
	ops = cls._ops(planner, cards, 1.0)
	assert len(ops) == 2 and all(g is None for g, _ in ops)
	cards[1].rect = CardRect(201, 20, 100, 80)   # gap 81 again: must rejoin under M first
	ops = cls._ops(planner, cards, 1.0)
	assert len(ops) == 2 and all(g is None for g, _ in ops)
	cards[1].rect = CardRect(199, 20, 100, 80)   # gap 79: joins again
	assert group(cls._ops(planner, cards, 1.0)) is not None


# --- CPU shadow draw-count (single pass, fixed nested rects) ----------------------------------------------


def test_soft_shadow_is_six_nested_rounded_rects_in_one_pass():
    from borosilicate._ink import softShadow

    recorder = DrawRecorder()
    rect = QRectF(10, 10, 80, 30)
    softShadow(recorder, rect, 15, QColor(0, 0, 0), blur=8.0, dy=2.0, strength=1.0)
    assert len(recorder.rounded_rects) == 6
    assert sum(1 for call in recorder.calls if call == 'drawRoundedRect') == 6
    assert not any(isinstance(call, tuple) and call and call[0] in ('drawImage', 'drawRect', 'drawEllipse')
                   for call in recorder.calls)
    widths = [r.width() for r, _, _ in recorder.rounded_rects]
    assert all(a > b for a, b in zip(widths, widths[1:]))
    assert widths[0] == pytest.approx(80 + 8.0) and widths[-1] == pytest.approx(80.0)
    assert all(r.center().y() == pytest.approx(27.0) for r, _, _ in recorder.rounded_rects)


# --- shader uniform packing sweep -------------------------------------------------------------------------


def _glass_cases():
    yield model.Glass(style='liquid')
    yield model.Glass(style='liquid', tint=(0.1, 0.2, 0.3), tintAmount=0.45, blur=0.12, depth=0.22,
                      bend=0.7, zoom=1.1, dispersion=0.33, middleDispersion=0.4, saturate=1.2,
                      haze=0.1, shine=0.8, light=(-0.5, 0.5), color=(0.9, 0.8, 0.7), edge='chamfer',
                      blurRim=0.2, blurFalloff=0.3, vibrancy=0.4, edgeBleed=0.5)
    yield model.Glass(style='liquid', edge=[[0.0, 0.0], [0.3, 0.7], [1.0, 1.0]], fill=0.0, shine=0.0)
    yield model.Glass(style='frost', tint=(0.2, 0.3, 0.5), tintAmount=0.25, blur=0.08, shine=1.2)
    yield model.Glass(style='frost', tint=(0.8, 0.1, 0.1), tintAmount=0.0, blur=0.2, shine=0.0,
                      blurRim=0.5, blurFalloff=0.4, vibrancy=0.6)


def test_pack_glass_sweep_matches_style_fields_and_offsets():
    vw, vh, ydown, flip = 480.0, 360.0, 1.0, 1.0
    for style in _glass_cases():
        for radius, squircle, dpr, x, y in ((0.0, False, 1.0, 10, 20), (20.0, True, 2.0, 15, 25),
                                            (50.0, False, 1.5, 0, 0)):
            buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
            card = Card(x, y, 100, 80, style=style, radius=radius, squircle=squircle)
            rhi.pack_glass(buf, 0, card, dpr, vw, vh, ydown, flip)
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((vw, vh, ydown, 0.0))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((x * dpr, y * dpr, 100 * dpr, 80 * dpr))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx(
                (radius * dpr, 1.0 if squircle else 0.0, 0.0, 0.0))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLens']) == pytest.approx((style.depth, style.bend, style.zoom, 0.0))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uSplit']) == pytest.approx(
                (style.dispersion, style.middleDispersion, style.saturate, style.blur))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uTint']) == pytest.approx((*style.tint, style.tintAmount))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uLook']) == pytest.approx((style.haze, style.shine, *style.light))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uExtra']) == pytest.approx(
                (style.blurRim, style.blurFalloff, style.vibrancy, style.edgeBleed))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFill']) == pytest.approx((*style.color, style.fill))
            assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFrost']) == pytest.approx((0.0, 0.0, model.RIM_GAIN, 0.0))
            assert _f32(buf, rhi.UNIFORM_OFFSETS['uFlip']) == flip
            for unused in ('uShort', 'uCount', 'uSquircle'):
                assert _f32(buf, rhi.UNIFORM_OFFSETS[unused]) == 0.0
            table = np.asarray(model.edgeTable(style.edge), dtype=np.float32).reshape(-1)
            snell = rhi.UNIFORM_OFFSETS['uSnell']
            assert _f32(buf, snell) == pytest.approx(float(table[0]), abs=1e-6)
            assert _f32(buf, snell + 256 * rhi.SCALAR_ARRAY_STRIDE) == pytest.approx(float(table[256]), abs=1e-6)


def test_pack_frost_and_image_sweep_preserves_fields_and_zero_slots():
    vw, vh = 480.0, 360.0
    for style in (model.Glass(style='frost'), model.Glass(style='frost', tint=(0.7, 0.2, 0.1),
                                                         tintAmount=0.6, blur=0.15, shine=1.4,
                                                         blurRim=0.3, blurFalloff=0.2, vibrancy=0.5)):
        buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
        card = Card(5, 6, 50, 40, style=style, radius=12, squircle=False)
        rhi.pack_frost(buf, 0, card, 2.0, vw, vh, 0.0, 1.0)
        assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((10.0, 12.0, 100.0, 80.0))
        assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((24.0, 0.0, 0.0, 0.0))
        assert _vec4(buf, rhi.UNIFORM_OFFSETS['uTint']) == pytest.approx((*style.tint, style.tintAmount))
        assert _vec4(buf, rhi.UNIFORM_OFFSETS['uFrost']) == pytest.approx((style.blur, style.shine, model.RIM_GAIN, 0.0))
        assert _vec4(buf, rhi.UNIFORM_OFFSETS['uExtra']) == pytest.approx(
            (style.blurRim, style.blurFalloff, style.vibrancy, 0.0))
        for unused in ('uLens', 'uSplit', 'uLook', 'uFill'):
            assert _vec4(buf, rhi.UNIFORM_OFFSETS[unused]) == pytest.approx((0.0, 0.0, 0.0, 0.0))
    buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
    rhi.pack_image(buf, 0, 4.0, 8.0, 16.0, 32.0, vw, vh, 0.0, 0.0)
    assert _vec4(buf, rhi.UNIFORM_OFFSETS['uView']) == pytest.approx((vw, vh, 0.0, 0.0))
    assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((4.0, 8.0, 16.0, 32.0))
    assert _vec4(buf, rhi.UNIFORM_OFFSETS['uShape']) == pytest.approx((0.0, 0.0, 0.0, 0.0))


@pytest.mark.parametrize('member_count', [2, 3, 8])
def test_pack_group_sweep_members_pairs_radii_and_bounds(member_count):
    style = model.Glass(style='liquid', tint=(0.2, 0.4, 0.6), tintAmount=0.3, depth=0.35)
    cards = []
    rects = []
    for i in range(member_count):
        x, y = 10 + i * 40, 15 + (i % 2) * 30
        radius = 10 + i * 7
        squircle = i % 2 == 0
        cards.append(Card(x, y, 90 - i * 4, 70 - i * 3, style=style, radius=radius, squircle=squircle))
        rects.append((x * 2.0, y * 2.0, (90 - i * 4) * 2.0, (70 - i * 3) * 2.0))
    pairs = {(i, i + 1): float(10 + i) for i in range(member_count - 1)}
    group = {'members': cards, 'rects': rects, 'k': max(pairs.values()), 'pairs': pairs}
    buf = bytearray(rhi.UNIFORM_BLOCK_SIZE)
    rhi.pack_group(buf, 0, group, 2.0, 480.0, 360.0, 0.0, 1.0)
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    assert _vec4(buf, rhi.UNIFORM_OFFSETS['uCard']) == pytest.approx((x0, y0, x1 - x0, y1 - y0))
    assert _f32(buf, rhi.UNIFORM_OFFSETS['uShort']) == pytest.approx(min(min(r[2], r[3]) for r in rects))
    assert _i32(buf, rhi.UNIFORM_OFFSETS['uCount']) == member_count
    assert _f32(buf, rhi.UNIFORM_OFFSETS['uSquircle']) == 1.0
    k_off = rhi.UNIFORM_OFFSETS['uK']
    for a in range(8):
        for b in range(8):
            if a >= member_count or b >= member_count:
                assert _f32(buf, k_off + (a * 8 + b) * rhi.SCALAR_ARRAY_STRIDE) == 0.0
    for (a, b), kval in pairs.items():
        assert _f32(buf, k_off + (a * 8 + b) * rhi.SCALAR_ARRAY_STRIDE) == pytest.approx(kval)
        assert _f32(buf, k_off + (b * 8 + a) * rhi.SCALAR_ARRAY_STRIDE) == pytest.approx(kval)
    rects_off = rhi.UNIFORM_OFFSETS['uRects']
    radii_off = rhi.UNIFORM_OFFSETS['uRadii']
    short = min(min(r[2], r[3]) for r in rects)
    depth = max(2.0, style.depth * short)
    for i, (card, rect) in enumerate(zip(cards, rects)):
        assert _vec4(buf, rects_off + i * 16) == pytest.approx(rect)
        side = min(rect[2], rect[3])
        rad = min(card.radius * 2.0, side * 0.5)
        sq = 1.0 if card.squircle else 0.0
        sharp = min(rad * 1.25, side * 0.5) if sq > 0.5 else rad
        turn = min(max(rad, depth), side * 0.5)
        assert _vec4(buf, radii_off + i * 16) == pytest.approx((sharp, turn, sq, 0.0))
    for i in range(member_count, 8):
        assert _vec4(buf, rects_off + i * 16) == pytest.approx((0.0, 0.0, 0.0, 0.0))
        assert _vec4(buf, radii_off + i * 16) == pytest.approx((0.0, 0.0, 0.0, 0.0))


# --- offscreen CPU pixel / parameter sweep ----------------------------------------------------------------


GOLDEN_CASES = {
    'liquid': (
        model.Glass(style='liquid', tint=(0.3, 0.5, 0.7), tintAmount=0.18, blur=0.04,
                    dispersion=0.45, middleDispersion=0.4, saturate=1.3, shine=1.0, haze=0.08,
                    zoom=1.04, edge='chamfer', light=(-0.6, -0.8), color=(0.9, 0.95, 1.0)),
        [
            (0, 0, 0.9, 0.95, 1.0, 0.0),
            (0, 28, 0.708191, 0.653122, 0.750568, 1.0),
            (0, 70, 0.838269, 0.626491, 0.98525, 0.430689),
            (6, 10, 0.347749, 0.39335, 0.371848, 1.0),
            (6, 52, 0.612467, 0.316062, 0.967115, 1.0),
            (18, 10, 0.253205, 0.443824, 0.997741, 1.0),
            (18, 52, 0.586106, 0.400622, 0.209255, 1.0),
            (34, 28, 0.353006, 0.588136, 0.302832, 1.0),
            (48, 10, 0.193339, 0.723516, 0.178016, 1.0),
            (55, 52, 0.623307, 0.807283, 0.409796, 1.0),
        ],
    ),
    'frost': (
        model.Glass(style='frost', tint=(0.2, 0.3, 0.5), tintAmount=0.25, blur=0.08, shine=1.2),
        [
            (0, 0, 0.729059, 0.757595, 1.0, 0.0),
            (0, 28, 0.539383, 0.370272, 0.717013, 1.0),
            (6, 10, 0.223686, 0.245431, 0.530546, 1.0),
            (6, 52, 0.520118, 0.245393, 0.53129, 1.0),
            (18, 10, 0.223647, 0.372987, 0.531227, 1.0),
            (18, 52, 0.520118, 0.372987, 0.528314, 1.0),
            (34, 28, 0.350706, 0.543114, 0.529062, 1.0),
            (48, 10, 0.22365, 0.691978, 0.5283, 1.0),
            (55, 28, 0.42146, 0.837159, 0.598989, 1.0),
            (55, 70, 0.863176, 0.982405, 0.746699, 0.430689),
        ],
    ),
}


@pytest.mark.parametrize('name', sorted(GOLDEN_CASES))
def test_cpu_face_matches_stored_pixel_samples(name):
    glass, samples = GOLDEN_CASES[name]
    face = model.render(_ground(), 18, 12, CARD_W, CARD_H, 18, glass, squircle=False)
    for row, col, r, g, b, a in samples:
        assert face[row, col] == pytest.approx((r, g, b, a), abs=0.015)


@pytest.mark.parametrize('style', ['liquid', 'frost'])
def test_cpu_alpha_is_shape_only_across_parameter_sweep(style):
    ground = _ground()
    for radius in (0.0, 4.0, 14.0, 24.0, 40.0):
        for squircle in (False, True):
            base = model.Glass(style=style, tintAmount=0.2, blur=0.05)
            variants = [
                base,
                model.Glass(style=style, tintAmount=0.9, blur=0.2, dispersion=0.0, blurRim=0.5, vibrancy=0.8),
                model.Glass(style=style, tintAmount=0.0, shine=0.0, haze=0.5, light=(0.7, 0.7)),
            ]
            alpha = None
            for glass in variants:
                face = model.render(ground, 18, 12, CARD_W, CARD_H, radius, glass, squircle=squircle)
                assert face.shape == (CARD_H, CARD_W, 4) and face.dtype == np.float32
                assert np.isfinite(face).all() and face.min() >= 0.0 and face.max() <= 1.0
                sdf = model.roundedRectDistance(CARD_W, CARD_H, min(radius, min(CARD_W, CARD_H) / 2.0), squircle)
                mask = np.clip(0.5 - sdf, 0.0, 1.0)
                assert np.allclose(face[..., 3], mask, atol=1e-6)
                if alpha is None:
                    alpha = face[..., 3].copy()
                else:
                    assert np.array_equal(face[..., 3], alpha)
                if radius >= 8.0:
                    assert face[0, 0, 3] < 1e-6 and face[CARD_H // 2, CARD_W // 2, 3] == pytest.approx(1.0)


def test_cpu_parameter_sweep_changes_expected_pixel_regions():
    ground = _ground()
    # Frost blur lowers high-frequency variance in the flat middle.
    sharp = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                         model.Glass(style='frost', tintAmount=0.0, blur=0.0, shine=0.0), squircle=False)
    blurred = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                           model.Glass(style='frost', tintAmount=0.0, blur=0.12, shine=0.0), squircle=False)
    mid = (slice(CARD_H // 4, CARD_H // 2), slice(CARD_W // 4, CARD_W // 2), 2)
    assert blurred[mid].std() < sharp[mid].std() * 0.95

    # Tint strength pulls the face toward the tint colour.
    clear = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                         model.Glass(style='frost', tint=(1.0, 0.0, 0.0), tintAmount=0.0, blur=0.02), squircle=False)
    tinted = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                          model.Glass(style='frost', tint=(1.0, 0.0, 0.0), tintAmount=0.9, blur=0.02), squircle=False)
    tint = np.array((1.0, 0.0, 0.0), np.float32)
    assert np.abs(tinted[..., :3] - tint).mean() < np.abs(clear[..., :3] - tint).mean() - 0.05

    base = model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0, middleDispersion=0.0,
                       dispersion=0.0, shine=0.0, haze=0.0, edge='squircle')
    plain = model.render(ground, 18, 12, CARD_W, CARD_H, 18, base, squircle=False)
    dispersed = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                             model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0,
                                         middleDispersion=0.0, dispersion=0.8, shine=0.0, haze=0.0,
                                         edge='squircle'), squircle=False)
    diff = np.abs(dispersed[..., :3] - plain[..., :3]).mean(axis=-1)
    center = diff[CARD_H // 2 - 2:CARD_H // 2 + 2, CARD_W // 2 - 2:CARD_W // 2 + 2]
    rim = diff[8:CARD_H - 8, 0:10]
    assert diff.mean() > 1e-4 and rim.mean() > center.mean() * 4.0

    for changed in (
        model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0, shine=1.0, haze=0.0),
        model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0, shine=0.0, haze=0.3),
        model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0, shine=0.0, haze=0.0, light=(0.7, 0.7)),
        model.Glass(style='liquid', tintAmount=0.0, blur=0.0, saturate=1.0, shine=0.0, haze=0.0, edge='chamfer'),
    ):
        other = model.render(ground, 18, 12, CARD_W, CARD_H, 18, changed, squircle=False)
        assert np.abs(other - plain).max() > 1e-3

    again = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                         GOLDEN_CASES['liquid'][0], squircle=False)
    first = model.render(ground, 18, 12, CARD_W, CARD_H, 18,
                         GOLDEN_CASES['liquid'][0], squircle=False)
    assert np.array_equal(again, first)
