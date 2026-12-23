"""Steady stretches (``traen.analytics.response.steady``): made-up streams with known stretches, 5 s bins."""

import pytest

from traen.analytics.response.steady import running_cost, steady_stretches


def _flat(speed: list[float | None], step_s: int = 5, grade: float = 0.0) -> dict:
    distance, at = [], 0.0
    for v in speed:
        at += (v or 0.0) * step_s
        distance.append(at)
    return {"distance": distance, "altitude": [100.0 + d * grade for d in distance]}


def test_each_rep_and_the_easy_running_around_them_is_a_stretch():
    bins = 60 // 5
    speed = [2.8] * (15 * bins) + ([3.6] * (8 * bins) + [2.0] * (2 * bins)) * 2 + [2.8] * (10 * bins)
    hr = [130.0] * len(speed)
    found = steady_stretches("run", {"speed": speed, "hr": hr, **_flat(speed)}, 5)
    assert [round(s.output, 1) for s in found] == [2.8, 3.6, 3.6, 2.8]
    # A rolling mean may take a few seconds of the change at an edge, never more than a sixth of a minute.
    assert [(s.start_s, s.end_s) for s in found][1] == pytest.approx((900, 1380), abs=10)


def test_the_scored_portion_starts_at_minute_three():
    hr = [100.0] * 36 + [150.0] * 84  # 3 min of rise, then 7 at the level
    (s,) = steady_stretches("bike", {"power": [200.0] * 120, "hr": hr}, 5)
    assert (s.start_s, s.end_s, s.hr, s.active_minutes, s.bout_minutes) == (0, 600, 150.0, 6.5, 6.5)


def test_a_pause_ends_a_stretch_and_is_no_drift():
    power: list[float | None] = [200.0] * 96 + [None] * 120 + [200.0] * 96  # 8 min, a 10 min stop, 8 min
    hr = [None if p is None else 140.0 for p in power]
    first, second = steady_stretches("bike", {"power": power, "hr": hr}, 5)
    assert (first.end_s, second.start_s) == (480, 1080)
    assert second.active_minutes == pytest.approx(8 + 5.5)


def test_under_six_minutes_is_no_stretch_and_six_is():
    for seconds, count in ((355, 0), (360, 1)):
        power = [200.0] * (seconds // 5)
        assert len(steady_stretches("bike", {"power": power, "hr": [140.0] * len(power)}, 5)) == count


def test_no_heart_rate_no_stretch():
    assert steady_stretches("bike", {"power": [200.0] * 120, "hr": [None] * 120}, 5) == []


def test_minettis_cost_at_two_percent_either_way():
    """E-S163, E-S268: 1.113 and 0.897 of the level cost."""
    level = running_cost(0.0)
    assert running_cost(0.02) / level == pytest.approx(1.113, abs=0.001)
    assert running_cost(-0.02) / level == pytest.approx(0.897, abs=0.001)


def test_a_run_reads_its_flat_equivalent_and_none_without_altitude():
    speed = [3.0] * 144
    hr = [140.0] * 144
    (climb,) = steady_stretches("run", {"speed": speed, "hr": hr, **_flat(speed, grade=0.02)}, 5)
    assert climb.output == pytest.approx(3.0 * 1.113, abs=0.01)
    assert steady_stretches("run", {"speed": speed, "hr": hr}, 5) == []
    assert steady_stretches("run", {"speed": speed, "hr": hr, **_flat(speed, grade=0.05)}, 5) == []


def test_a_coast_counts_in_the_power_held_and_in_the_minutes():
    """50 s at 220 W and 10 s at nothing is 183 W held, not 220; every recorded minute is a minute of the ride."""
    power = ([220.0] * 10 + [0.0] * 2) * 30
    (s,) = steady_stretches("bike", {"power": power, "hr": [140.0] * len(power)}, 5)
    assert s.output == pytest.approx(183.3, abs=2.0)
    assert s.active_minutes == pytest.approx(16.5, abs=0.2)
    rolling = [0.0] * 360 + [200.0] * 120
    (s,) = steady_stretches("bike", {"power": rolling, "hr": [120.0] * len(rolling)}, 5)
    assert s.active_minutes == pytest.approx(36.5, abs=0.1)


def test_a_missing_altitude_at_an_edge_costs_no_run():
    speed = [3.0] * 144
    channels = {"speed": speed, "hr": [140.0] * 144, **_flat(speed, grade=0.02)}
    channels["altitude"][36] = channels["altitude"][-1] = None
    (s,) = steady_stretches("run", channels, 5)
    assert s.grade == pytest.approx(0.02, abs=0.001)
