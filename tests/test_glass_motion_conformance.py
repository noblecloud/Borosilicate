"""Closed-form conformance tests for the analytic springs in `borosilicate.motion`.

The expected values come from the independent damped-oscillator solution below (in terms of the
second-order roots and decay) and from a small literal table; the tests never call `Spring.advance`
to generate their own expectation. They pin sparse frames, 0/60/120/165 Hz samples, retargeting
with velocity, the settle thresholds and the reduced-motion snap.
"""
import math

import pytest

from borosilicate import motion


def reference_spring(value, velocity, target, stiffness, damping, elapsed):
    """Independent closed-form solution of x'' + damping*x' + stiffness*(x - target) = 0."""
    x0 = float(value) - float(target)
    v0 = float(velocity)
    k = float(stiffness)
    c = float(damping)
    t = float(elapsed)
    if t == 0.0:
        return float(value), v0
    half = c / 2.0
    discriminant = half * half - k
    if abs(discriminant) < 1e-4:
        decay = math.exp(-half * t)
        b = v0 + half * x0
        return (float(target) + decay * (x0 + b * t),
                decay * (v0 - half * b * t))
    if discriminant > 0.0:
        root = math.sqrt(discriminant)
        r1 = -half + root
        r2 = -half - root
        a = (v0 - r2 * x0) / (r1 - r2)
        b = x0 - a
        e1 = math.exp(r1 * t)
        e2 = math.exp(r2 * t)
        return (float(target) + a * e1 + b * e2,
                a * r1 * e1 + b * r2 * e2)
    omega = math.sqrt(-discriminant)
    decay = math.exp(-half * t)
    cos = math.cos(omega * t)
    sin = math.sin(omega * t)
    return (float(target) + decay * (x0 * cos + ((v0 + half * x0) / omega) * sin),
            decay * (v0 * cos - ((half * v0 + k * x0) / omega) * sin))


# Literal samples generated from the independent solution above. Sorted absolute times; values are
# (elapsed seconds, value, velocity). The first entry is the initial state.
REFERENCE_TABLE = {
    'pointer_press': {
        'start': 0.0, 'velocity': 0.0, 'target': 1.0, 'stiffness': 417.6, 'damping': 29.2,
        'samples': [
            (0.0, 0.000000000000, 0.000000000000),
            (1.0 / 165.0, 0.007227196678, 2.313685840820),
            (1.0 / 120.0, 0.013360291518, 3.074057353706),
            (1.0 / 60.0, 0.049170985584, 5.405210224461),
            (0.1, 0.732584752356, 6.715493026115),
        ],
    },
    'overdamped': {
        'start': 0.0, 'velocity': 0.0, 'target': 1.0, 'stiffness': 380.0, 'damping': 39.0,
        'samples': [
            (0.0, 0.000000000000, 0.000000000000),
            (1.0 / 165.0, 0.006452652398, 2.046324978819),
            (1.0 / 120.0, 0.011848516815, 2.691725407589),
            (1.0 / 60.0, 0.042623450674, 4.576059536289),
            (0.1, 0.579997997043, 5.408667674688),
        ],
    },
    'underdamped_retarget': {
        'start': 2.0, 'velocity': 100.0, 'target': -0.5, 'stiffness': 1000.0, 'damping': 20.0,
        'samples': [
            (0.0, 2.000000000000, 100.000000000000),
            (1.0 / 165.0, 2.523303246300, 72.713079326285),
            (1.0 / 120.0, 2.677033783272, 62.588272584566),
            (1.0 / 60.0, 3.048081322117, 26.939515103621),
            (0.1, -1.194181592270, -42.476556106700),
        ],
    },
}


@pytest.mark.parametrize('name', sorted(REFERENCE_TABLE))
def test_spring_matches_literal_reference_table(name):
    case = REFERENCE_TABLE[name]
    spring = motion.Spring(case['start'], case['stiffness'], case['damping'])
    spring.set(case['target'], velocity=case['velocity'])
    elapsed = 0.0
    for at, want_value, want_velocity in case['samples']:
        if at > elapsed:
            spring.advance(at - elapsed)
        elapsed = at
        assert spring.value == pytest.approx(want_value, abs=1e-9)
        assert spring.velocity == pytest.approx(want_velocity, abs=1e-8)


@pytest.mark.parametrize('name', sorted(REFERENCE_TABLE))
def test_spring_zero_rate_initial_state_and_zero_dt(name):
    case = REFERENCE_TABLE[name]
    spring = motion.Spring(case['start'], case['stiffness'], case['damping'])
    spring.set(case['target'], velocity=case['velocity'])
    want_value, want_velocity = reference_spring(
        case['start'], case['velocity'], case['target'], case['stiffness'], case['damping'], 0.0)
    assert spring.value == pytest.approx(want_value, abs=0.0)
    assert spring.velocity == pytest.approx(want_velocity, abs=0.0)
    hold = (spring.value, spring.velocity)
    spring.advance(0.0)
    assert (spring.value, spring.velocity) == hold


@pytest.mark.parametrize('rate', [60.0, 120.0, 165.0])
@pytest.mark.parametrize('stiffness,damping,start,target,initial_velocity', [
    (417.6, 29.2, 0.0, 1.0, 0.0),
    (1000.0, 80.0, 2.0, -3.0, 0.0),
    (1000.0, 20.0, 2.0, -0.5, 100.0),
    (380.0, 39.0, 0.0, 100.0, 400.0),
    (1024.0, 58.9, 0.0, 200.0, 0.0),
    (72.0, 36.0, 0.0, 1.0, 0.0),
])
def test_spring_matches_independent_solution_at_refresh_rates(rate, stiffness, damping, start, target, initial_velocity):
    spring = motion.Spring(start, stiffness, damping)
    spring.set(target, velocity=initial_velocity)
    dt = 1.0 / rate
    elapsed = 0.0
    for _ in range(int(rate * 0.12) + 1):
        spring.advance(dt)
        elapsed += dt
        if spring.settled:
            assert spring.value == target and spring.velocity == 0.0
            break
        want_value, want_velocity = reference_spring(start, initial_velocity, target, stiffness, damping, elapsed)
        assert spring.value == pytest.approx(want_value, abs=1e-9)
        assert spring.velocity == pytest.approx(want_velocity, abs=1e-8)


@pytest.mark.parametrize('name', sorted(REFERENCE_TABLE))
def test_spring_sparse_uneven_timesteps_agree_with_independent_solution(name):
    case = REFERENCE_TABLE[name]
    steps = [0.0, 0.001, 0.004, 0.016, 0.033, 0.007, 0.09, 0.0, 0.05]
    spring = motion.Spring(case['start'], case['stiffness'], case['damping'])
    spring.set(case['target'], velocity=case['velocity'])
    elapsed = 0.0
    for step in steps:
        before = spring.value
        spring.advance(step)
        elapsed += step
        if step == 0.0:
            assert spring.value == before
        if spring.settled:
            assert spring.value == case['target'] and spring.velocity == 0.0
            continue
        want_value, want_velocity = reference_spring(
            case['start'], case['velocity'], case['target'], case['stiffness'], case['damping'], elapsed)
        assert spring.value == pytest.approx(want_value, abs=1e-9)
        assert spring.velocity == pytest.approx(want_velocity, abs=1e-8)


def test_spring_retarget_preserves_value_and_velocity():
    spring = motion.Spring(0.0, 380.0, 39.0)
    spring.set(2.0, velocity=150.0)
    for _ in range(3):
        spring.advance(1.0 / 60.0)
    held_value, held_velocity = spring.value, spring.velocity
    spring.set(-0.5)
    assert spring.target == -0.5
    assert spring.value == held_value and spring.velocity == held_velocity
    elapsed = 0.0
    for _ in range(12):
        spring.advance(1.0 / 120.0)
        elapsed += 1.0 / 120.0
        if spring.settled:
            assert spring.value == -0.5 and spring.velocity == 0.0
            break
        want_value, want_velocity = reference_spring(
            held_value, held_velocity, -0.5, 380.0, 39.0, elapsed)
        assert spring.value == pytest.approx(want_value, abs=1e-9)
        assert spring.velocity == pytest.approx(want_velocity, abs=1e-8)


def test_spring_instant_and_velocity_arguments():
    spring = motion.Spring(0.0, 1000.0, 80.0)
    spring.set(5.0, instant=True)
    assert spring.value == 5.0 and spring.velocity == 0.0 and spring.settled
    spring = motion.Spring(0.0, 1000.0, 80.0)
    spring.set(5.0, velocity=200.0)
    spring.advance(1.0 / 120.0)
    want_value, want_velocity = reference_spring(0.0, 200.0, 5.0, 1000.0, 80.0, 1.0 / 120.0)
    assert spring.value == pytest.approx(want_value, abs=1e-9)
    assert spring.velocity == pytest.approx(want_velocity, abs=1e-8)


def test_spring_settle_thresholds_snap_exactly():
    # Outside the position or velocity band, the spring is still active.
    spring = motion.Spring(1.0 - 2e-4, 1000.0, 80.0)
    spring.set(1.0)
    assert not spring.settled
    spring.value = 1.0
    spring.velocity = 2e-3
    assert not spring.settled
    # Inside both bands, advance snaps to the exact target and clears velocity.
    spring.value = 1.0 - 5e-5
    spring.velocity = 5e-4
    assert spring.settled
    spring.advance(0.0)
    assert spring.value == 1.0 and spring.velocity == 0.0 and spring.settled
    # Crossing both bands mid-step also leaves an exact resting state.
    spring = motion.Spring(1.0 - 2e-4, 1000.0, 80.0)
    spring.set(1.0)
    assert not spring.settled
    for _ in range(120):
        spring.advance(1.0 / 60.0)
        if spring.settled:
            break
    assert spring.settled and spring.value == 1.0 and spring.velocity == 0.0
    # A long run ends at rest for every damping regime.
    for stiffness, damping in ((1000.0, 300.0), (1000.0, 2.0 * math.sqrt(1000.0)), (1000.0, 20.0)):
        spring = motion.Spring(2.0, stiffness, damping)
        spring.set(-3.0)
        for _ in range(600):
            spring.advance(1.0 / 60.0)
        assert spring.settled and spring.value == -3.0 and spring.velocity == 0.0


def test_reduced_motion_snaps_springs_and_press_immediately():
    motion.set_reduced_motion(True)
    try:
        spring = motion.Spring(0.0, 1000.0, 80.0)
        spring.set(1.0, velocity=50.0)
        assert spring.value == 1.0 and spring.velocity == 0.0 and spring.settled
        press = motion.PressPhysics()
        assert press.down(10.0, 10.0, 100.0, 32.0)
        press.step(0.0)
        assert press.transform[0] == pytest.approx(1.0 + 6.0 / max(100.0, 32.0), abs=1e-9)
        assert press.transform[1] == pytest.approx(1.0 + 6.0 / max(100.0, 32.0), abs=1e-9)
        assert press.transform[2] == 0.0 and press.transform[3] == 0.0
    finally:
        motion.set_reduced_motion(False)
    spring = motion.Spring(0.0, 1000.0, 80.0)
    spring.set(1.0)
    assert not spring.settled
