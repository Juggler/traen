"""Reps read off the recording's own levels (``traen.transformers.rep_finder``).

Each session is a made-up one: its blocks are ``(seconds, share of threshold)``, smoothed as a body and
a watch smooth a change of pace and given a trainer's, a road's or a runner's noise. A rep counts as
found when both its edges lie within ten seconds of the block's.
"""

from __future__ import annotations

import math
import random

import pytest

from traen.transformers.rep_finder import (
    Level,
    find_reps,
    level_speed,
    moving_floor,
    rep_sets,
    shows,
    stream_levels,
    typical_output,
)

#: ``(noise, its autocorrelation from second to second, the lag of a change in seconds)``.
_TRAINER = (0.03, 0.3, 3.0)
_ROAD = (0.28, 0.75, 3.0)
_RUN = (0.045, 0.93, 5.0)
_TEMPO = {"power": 0.76, "speed": 0.88}


def _stream(blocks: list[tuple[int, float]], kind: tuple[float, float, float], seed: int) -> list[float]:
    noise, memory, lag = kind
    rng = random.Random(seed)
    level, error, out = blocks[0][1], 0.0, []
    for seconds, target in blocks:
        for _ in range(seconds):
            level += (target - level) / lag
            error = memory * error + rng.gauss(0, noise * math.sqrt(1 - memory * memory))
            out.append(max(0.0, level * (1 + error)))
    return out


def _reps(blocks, kind, seed: int = 1, *, least: bool = True) -> list[Level]:
    metric = "speed" if kind is _RUN else "power"
    values = _stream(blocks, kind, seed)
    unit = typical_output(values, metric)
    return find_reps(stream_levels(values, unit), unit, metric, _TEMPO[metric] if least else None)


def _set(count: int, *blocks: tuple[int, float]) -> list[tuple[int, float]]:
    return list(blocks) * count


def _edges(blocks, work: float) -> list[tuple[int, int]]:
    """The blocks at ``work`` or harder, back-to-back ones as one rep."""
    out, second = [], 0
    for seconds, share in blocks:
        if share >= work:
            if out and out[-1][1] == second:
                out[-1] = (out[-1][0], second + seconds)
            else:
                out.append((second, second + seconds))
        second += seconds
    return out


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize(("blocks", "kind", "work"), [
    pytest.param([(900, .6), *_set(5, (300, 1.06), (180, .55)), (600, .5)], _TRAINER, .85, id="5x5-vo2max"),
    pytest.param([(900, .65), *_set(3, (600, .90), (300, .72)), (600, .5)], _TRAINER, .85, id="3x10-float-above-lt1"),
    pytest.param([(720, .57), (1480, .62), *_set(2, (1200, .88), (300, .55)), (900, .55)], _TRAINER, .85, id="2x20"),
    pytest.param([(900, .6), *_set(10, (30, 1.2), (30, .5)), (600, .5)], _TRAINER, .85, id="10x30-30"),
    pytest.param([(900, .6), *_set(3, *_set(8, (40, 1.15), (20, .5)), (240, .5)), (600, .5)], _TRAINER, .85,
                 id="3-sets-of-8x40-20"),
    pytest.param([(900, .6), *_set(8, (15, 2.0), (165, .55)), (600, .5)], _TRAINER, .85, id="8x15s-sprints"),
    pytest.param([(900, .6), *_set(3, *_set(3, (120, .95), (120, 1.05)), (300, .55)), (600, .5)], _TRAINER, .85,
                 id="3x12-over-unders-are-3-reps"),
    pytest.param([(900, .6), *_set(5, (360, .89), (60, .5)), (600, .5)], _TRAINER, .85, id="5x6-with-1-min"),
    pytest.param([(900, .6), *_set(5, (200, 1.0), (30, 1.3), (180, .55)), (600, .5)], _TRAINER, .85,
                 id="a-kick-is-in-its-rep"),
    pytest.param([(900, .6), *_set(5, (90, 1.2), (210, 1.0), (150, .6)), (600, .5)], _TRAINER, .85,
                 id="a-fast-start-is-in-its-rep"),
    pytest.param([*((60, .4 + .04 * i) for i in range(10)), (120, .5), *_set(3, (600, .95), (240, .5)), (600, .5)],
                 _TRAINER, .85, id="a-warm-up-ramp-is-no-rep"),
    pytest.param([(1200, .75), *_set(6, (230, 1.10), (90, .72)), (600, .72)], _RUN, .85, id="6x1000"),
    pytest.param([(900, .80), *_set(6, (180, 1.10), (120, .60)), (600, .80)], _RUN, .85,
                 id="a-warm-up-faster-than-the-jogs"),
    pytest.param([(1200, .80), *_set(4, (480, 1.0), (120, .80)), (600, .78)], _RUN, .85, id="4x8-jog-at-easy-pace"),
    pytest.param([(1200, .75), *_set(4, (900, .95), (120, .70)), (600, .72)], _RUN, .85, id="4x15-with-2-min"),
    pytest.param([(1200, .75), *_set(8, (80, 1.2), (75, 0)), (600, .72)], _RUN, .85, id="8x400-standing-rest"),
    pytest.param(_set(12, (220, 1.05), (45, 0)), _RUN, .85, id="12x1000-without-a-warm-up"),
    pytest.param([(2400, .76), *_set(6, (20, 1.35), (60, .6)), (300, .72)], _RUN, .85, id="6-strides"),
])
def test_the_reps_of_a_session_are_found_to_the_second(blocks, kind, work, seed):
    found = [(rep.start, rep.end) for rep in _reps(blocks, kind, seed)]
    truth = _edges(blocks, work)
    assert len(found) == len(truth)
    for (start, end), (true_start, true_end) in zip(found, truth):
        assert abs(start - true_start) <= 10
        assert abs(end - true_end) <= 10


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize(("blocks", "kind"), [
    pytest.param([(5400, .68)], _TRAINER, id="steady-trainer-ride"),
    pytest.param([(9000, .68)], _ROAD, id="steady-road-ride"),
    pytest.param([(3000, .77)], _RUN, id="easy-run"),
    pytest.param([(900, .77), (60, 0), (900, .77), (90, 0), (900, .78), (45, 0), (500, .77)], _RUN,
                 id="easy-run-with-three-stops"),
    pytest.param(_set(8, (240, .75), (60, .4)), _RUN, id="run-walk"),
    pytest.param([(2500, .86), (40, 0), (3000, .86)], _RUN, id="steady-run-with-a-traffic-stop"),
])
def test_a_steady_session_has_no_reps(blocks, kind, seed):
    assert _reps(blocks, kind, seed) == []


@pytest.mark.parametrize("blocks", [
    pytest.param([(900, .72), (700, .93), (40, 0), (800, .93), (600, .70)], id="a-40-s-stop"),
    pytest.param([(900, .72), (900, .93), (60, .70), (900, .93), (600, .70)], id="a-minute-in-half-an-hour"),
])
def test_a_break_too_short_for_the_efforts_beside_it_is_no_recovery(blocks):
    """20 s splits 40 s efforts; a minute does not split two quarter hours (E-S258)."""
    assert len(_reps(blocks, _RUN)) == 1


@pytest.mark.parametrize("coast", [(60, 8, 172), (120, 12, 108), (150, 15, 75)])
def test_a_coast_through_a_corner_does_not_split_a_rep(coast):
    """Five 4 min reps, one of them with a few seconds at 0 W: a recovery is 20 s or more, or a
    quarter of a rep too short for that."""
    before, still, after = coast
    blocks = [(900, .6), *_set(2, (240, 1.12), (150, .5)), (before, 1.12), (still, 0), (after, 1.12), (150, .5),
              *_set(2, (240, 1.12), (150, .5)), (600, .5)]
    assert [round(rep.seconds, -1) for rep in _reps(blocks, _TRAINER)] == [240] * 5
    assert len(_reps([(900, .6), *_set(10, (45, 1.15), (15, .5)), (600, .5)], _TRAINER)) == 10


@pytest.mark.parametrize(("rep", "rest", "easier"), [
    (15, 15, .30), (15, 15, .45), (30, 30, .20), (30, 30, .35), (60, 60, .12), (60, 60, .25), (240, 120, .15),
    (900, 60, .40), (900, 90, .40),
])
def test_shows_says_what_the_finder_finds(rep, rest, easier):
    """``execution`` holds a missing set against an athlete only where the finder would have shown it."""
    count = max(3, 1800 // (rep + rest))
    blocks = [(600, .55), *_set(count, (rep, 1.0), (rest, 1.0 - easier)), (600, .5)]
    assert shows(rep, rest, easier) == (len(_reps(blocks, _TRAINER)) == count)


def test_a_change_of_pace_is_no_level_of_its_own():
    """A half-minute drift from the rep to the recovery parts in its middle, where the rep ended."""
    drift = [1.0 - .5 * i / 30 for i in range(30)]
    values = [.6] * 600 + (drift[::-1] + [1.0] * 90 + drift + [.5] * 90) * 5 + [.6] * 600
    unit = typical_output(values, "power")
    reps = find_reps(stream_levels(values, unit), unit, "power", _TEMPO["power"])
    assert [rep.start for rep in reps] == [pytest.approx(615 + 240 * i, abs=5) for i in range(5)]
    assert [rep.seconds for rep in reps] == [pytest.approx(120, abs=5)] * 5


def test_a_road_ride_shows_its_four_long_reps():
    """A road's power swings by a quarter of itself from second to second, for seconds on end; the
    penalty measures that, so the swings are not levels."""
    blocks = [(2400, .68), *_set(4, (480, 1.0), (240, .6)), (2400, .68)]
    found = _reps(blocks, _ROAD, 3)
    assert len(found) == 4
    assert all(400 <= rep.seconds <= 560 for rep in found)


def test_without_a_tempo_line_two_reps_need_twice_the_contrast():
    """Two climbs of an endurance ride look like two reps of a sixth more; three alike are a set."""
    def laps(count, mean):
        return [Level(0, 900, 180, 900), *(level for i in range(count) for level in (
            Level(900 + 900 * i, 1500 + 900 * i, mean, 600), Level(1500 + 900 * i, 1800 + 900 * i, 175, 300)))]

    assert len(find_reps(laps(2, 250), 180, "power")) == 2
    assert find_reps(laps(2, 212), 180, "power") == []
    assert len(find_reps(laps(3, 212), 180, "power")) == 3


def test_a_set_with_standing_rests_needs_no_easy_running_beside_it():
    """Nine reps on a treadmill, walked and stood between: nothing easier was run. An easy run that
    stops at three traffic lights rests for a tenth of a stretch and holds no reps."""
    standing = _set(9, (155, 1.0), (140, .1))
    assert len(_reps(standing, _RUN, least=False)) == 9
    assert _reps(_set(6, (220, 1.05), (45, 0)), _RUN, least=False) == []


def test_a_coast_before_a_rep_leaves_the_rep_its_own_edges():
    """Endurance riding, half a minute of coasting, then 20 min at threshold: the coast is too short a
    recovery to part two efforts alike, and these are not alike."""
    blocks = [(1500, .68), (27, 0), (1200, .92), (300, .6), (1200, .92), (600, .5)]
    assert [(rep.start, rep.end) for rep in _reps(blocks, _TRAINER)] == [
        (pytest.approx(1527, abs=10), pytest.approx(2727, abs=10)),
        (pytest.approx(3027, abs=10), pytest.approx(4227, abs=10)),
    ]


def test_a_set_is_judged_by_its_median_rep():
    """One rep a touch under the tempo line stays in its set; a whole set under it is none."""
    laps = [Level(0, 900, 150, 900)]
    for mean in (230, 226, 236):
        start = laps[-1].end
        laps += [Level(start, start + 300, mean, 300), Level(start + 300, start + 420, 140, 120)]
    assert len(find_reps(laps, 150, "power", 228)) == 3
    assert find_reps(laps, 150, "power", 240) == []


def test_laps_are_read_by_the_same_rule():
    """A lap is a level: over-unders lapped at every change are one rep, 15 s laps are reps."""
    def laps(*blocks):
        out, start = [], 0
        for seconds, mean in blocks:
            out.append(Level(start, start + seconds, mean, seconds))
            start += seconds
        return out

    over_unders = laps((900, 180), *_set(2, *_set(3, (120, 285), (120, 315)), (300, 165)), (600, 150))
    assert [rep.seconds for rep in find_reps(over_unders, 180, "power", 228)] == [720, 720]
    short = laps((900, 180), *_set(10, (15, 420), (15, 120)), (600, 150))
    assert [rep.seconds for rep in find_reps(short, 180, "power", 228)] == [15] * 10


def test_sets_part_on_length_output_and_a_long_rest():
    def reps(*blocks):
        out, start = [], 0
        for seconds, mean, rest in blocks:
            out.append(Level(start, start + seconds, mean, seconds))
            start += seconds + rest
        return out

    def sizes(*blocks):
        return [len(group) for group in rep_sets(reps(*blocks))]

    assert sizes(*[(180, 300, 120)] * 5) == [5]
    assert sizes(*[(180, 312, 120), (180, 318, 120)] * 3) == [6]  # either side of the threshold is one set
    assert sizes(*[(180, 300, 120)] * 3, (180, 300, 600), *[(180, 300, 120)] * 4) == [4, 4]
    assert sizes(*[(240, 300, 120)] * 4, *[(30, 300, 60)] * 8) == [4, 8]
    assert sizes(*[(240, 330, 120)] * 4, *[(240, 270, 120)] * 4) == [4, 4]


def test_a_jog_is_running_however_fast_the_reps():
    """Reps at 4.6 m/s set what is typical, and 60 % of that is a jog; a walk is under 2 m/s."""
    assert moving_floor(4.6, "speed") == 2.0
    assert moving_floor(2.8, "speed") == pytest.approx(1.68)


def test_level_speed_is_the_same_cost_on_the_flat():
    """Minetti's fit (E-S163): 0.77 of level speed at +5 %, 0.60 at +10 %."""
    assert level_speed(3.0, None) == level_speed(3.0, 0.0) == 3.0
    assert 0.77 * level_speed(1.0, 5.0) == pytest.approx(1.0, abs=0.01)
    assert 0.60 * level_speed(1.0, 10.0) == pytest.approx(1.0, abs=0.01)
    assert level_speed(3.0, -4.0) < 3.0
    assert level_speed(3.0, -30.0) == level_speed(3.0, -10.0)


def test_every_level_has_seconds_of_its_own():
    """Half a minute of wild readings: an edge moved to its best second never passes the edge before it."""
    wild = [8, 4.8, 7.5, 7.2, 6.2, 7.4, 10.7, 2.3, 8.6, 9.2, 4.9, 6.3, 9.8, 4.5, 6.4, 5.8, 10.2, 6.2, 10.1, 6.7]
    levels = stream_levels(wild + [1.25, 1.3] * 13, 1.0)
    assert all(level.seconds > 0 for level in levels)
    assert [level.end for level in levels[:-1]] == [level.start for level in levels[1:]]


def test_nothing_recorded_has_no_levels_and_no_reps():
    assert typical_output([None, 0.0, None], "power") == 0.0
    assert stream_levels([None] * 60, 1.0) == []
    assert find_reps([], 1.0, "speed", 0.88) == []
