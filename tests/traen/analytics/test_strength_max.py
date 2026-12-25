"""The rep max: what a set says of it, and how the estimate moves (``traen.analytics.strength_max``, E-S298 to E-S302).

Invented lifts only.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_max import CURVE, Evidence, estimate, evidence_of, followed, ladder_of, share
from traen.schemas.strength import StrengthSetActual, StrengthSetComparison

START = dt.date(2026, 1, 5)


def _day(week: float) -> dt.date:
    return START + dt.timedelta(days=round(week * 7))


def _at(evidence: list[Evidence], week: float):
    return estimate(list(followed(evidence))[-1], _day(week))


def _half(low: float, high: float) -> float:
    """Half the 80 % range, as a share."""
    return math.log(high / low) / 2


def test_the_curve_is_nuzzos_with_one_rep_at_the_max():
    """The table's numbers typed again, reps and spread both (Nuzzo 2024, figure 2)."""
    assert CURVE == ((1, 1.00, 0.0), (3.28, 0.95, 1.66), (4.94, 0.90, 1.90), (7.15, 0.85, 2.19), (9.75, 0.80, 2.51),
                     (12.37, 0.75, 2.88), (14.80, 0.70, 3.31))
    assert share(1) == (1.0, 0.0)
    assert share(9.75) == pytest.approx((0.80, 0.025 * 2.51))
    # Reynolds 2006 measured a bench press five rep max at 0.88 of the one rep max.
    assert abs(share(5)[0] - 0.88) < 0.025
    assert Evidence(_day(0), 100, 1, 0, "tested").one_rep == 100


@pytest.mark.parametrize("basis", ["stated", "planned"])
@pytest.mark.parametrize("gain", [0.01, 0.02, 0.036])
def test_the_estimate_keeps_within_two_weeks_of_a_steady_gain(basis, gain):
    """The owner, 2026-12-25: strength can progress fast. After a test, sets of 5 with 2 left follow the gain."""
    sets = [Evidence(_day(w), 100 * math.exp(gain * w) * share(7)[0], 5, 2, basis) for w in range(1, 9)]
    now = _at([Evidence(START, 100, 1, 0, "tested"), *sets], 8)
    behind = (8 * gain - math.log(now.one / 100)) / gain
    assert 0 < behind < 2


def test_equal_sets_never_narrow_the_range_to_nothing():
    """Six or thirty ticked sessions at one effort say the same thing again: the athlete's own reps and how the
    effort was judged stay unknown."""
    for sessions in (6, 30):
        now = _at([Evidence(_day(w), 80, 5, 2.5, "planned") for w in range(sessions)], sessions - 1)
        assert _half(now.one_low, now.one_high) >= 0.09


def test_a_test_settles_the_estimate_near_the_lift_whatever_the_sets_said():
    """The sets read 12 % under the lift: the estimate goes to the lift, and the three rep max stays the curve's share
    of it, never pulled down with the sets (Neon's and Astra's reads, 2026-12-25)."""
    sets = [Evidence(_day(w), 88 * share(7.5)[0], 5, 2.5, "planned") for w in range(8)]
    now = _at([*sets, Evidence(_day(8), 100, 1, 0, "tested")], 8)
    assert abs(math.log(now.one / 100)) < 0.025
    # Two tests of one lifter differ by 4.2 % (E-S302), so a test leaves about 5 % either way.
    assert 0.045 < _half(now.one_low, now.one_high) < 0.055
    assert now.three / now.one == pytest.approx(share(3)[0])
    # Weeks without a set widen the range and leave the estimate where it was.
    later = _at([*sets, Evidence(_day(8), 100, 1, 0, "tested")], 16)
    assert later.one == now.one
    assert _half(later.one_low, later.one_high) > 0.1


def test_the_sets_after_a_test_are_read_as_the_sets_before_it_were():
    """Equal sets before and after a test say nothing was lost."""
    sets = [Evidence(_day(w), 88 * share(7.5)[0], 5, 2.5, "planned") for w in range(8)]
    after = [Evidence(_day(w), 88 * share(7.5)[0], 5, 2.5, "planned") for w in range(9, 13)]
    now = _at([*sets, Evidence(_day(8), 100, 1, 0, "tested"), *after], 12)
    assert now.one > 94


# ── what a set says ─────────────────────────────────────────────────────────


def _logged(reps: int, load: float | None, *, effort: tuple[str, float] | None = None, planned: float | None = None,
            outcome: str = "on_target", side: str = "bilateral", semantics: str = "external",
            status: str = "done") -> LoggedSet:
    unit = "kg" if semantics == "external" else "bodyweight"
    common = dict(block_index=0, item_index=0, set_index=1, title="Back squat", mode="reps", load_unit=unit,
                  load_semantics=semantics, side=side)
    actual = StrengthSetActual(**common, status="done", actual_reps=reps, actual_load=load,
                               actual_effort={"mode": effort[0], "value": effort[1]} if effort else None)
    target = StrengthSetComparison(**common, target_reps_left=planned)
    return LoggedSet(actual.model_copy(update={"status": status}), target, outcome, status == "as_prescribed")


@pytest.mark.parametrize(("logged", "says"), [
    (_logged(5, 80, effort=("rir", 2)), (5, 2, "stated")),
    (_logged(5, 80, effort=("rpe", 8)), (5, 2, "stated")),
    # The athlete's word beats the plan's effort, and stands whether or not the set went to plan.
    (_logged(5, 80, effort=("rir", 1), planned=3, outcome="over"), (5, 1, "stated")),
    (_logged(5, 80, planned=2.5, status="as_prescribed"), (5, 2.5, "planned")),
    # A set that did not go as planned was not done at the planned effort.
    (_logged(6, 80, planned=2.5, outcome="over"), None),
    # Five or more left, more than 12 reps to failure, or no effort at all: history, not evidence.
    (_logged(5, 80, effort=("rir", 5)), None),
    (_logged(5, 80, effort=("rpe", 5)), None),
    (_logged(12, 80, effort=("rir", 1)), None),
    (_logged(5, 80), None),
    # Reps in total, load added to body weight, and an unknown load.
    (_logged(10, 40, effort=("rir", 1), side="alternating"), None),
    (_logged(5, 20, effort=("rir", 1), semantics="added_to_bodyweight"), None),
    (_logged(5, None, effort=("rir", 1)), None),
    # A single is a max by the athlete's word alone: ticked at the plan's "none left", nobody said so.
    (_logged(1, 100, effort=("rir", 0)), (1, 0, "tested")),
    (_logged(1, 100, effort=("rir", 1)), (1, 1, "stated")),
    (_logged(1, 100, planned=0, status="as_prescribed"), (1, 0, "planned")),
])
def test_what_one_set_says(logged, says):
    found = evidence_of(START, [logged])
    assert (found and (found.reps, found.left, found.basis)) == says


def _rir(reps: int, load: float, left: float) -> LoggedSet:
    return _logged(reps, load, effort=("rir", left))


@pytest.mark.parametrize(("sets", "says"), [
    # The contract's test, logged as it says: the warm-ups say nothing, and the miss makes the single before it a max
    # though one rep was thought left. Carroll 2017: a failed load is 102.8 % of the max.
    ([_logged(5, 50), _logged(3, 70), _logged(2, 80), _logged(1, 90), _rir(1, 95, 2), _rir(1, 100, 1),
      _logged(0, 102.5)], (100, 1, "tested")),
    ([_logged(1, 95), _logged(1, 100), _logged(0, 105)], (100, 1, "tested")),
    # A miss far above the last single says nothing of it.
    ([_logged(1, 60), _logged(0, 100)], None),
    ([_rir(1, 95, 1), _logged(0, 105)], (95, 1, "stated")),
    # A single under a heavier set is a warm-up, whatever was missed or said after it.
    ([_logged(1, 80), _rir(5, 100, 2), _logged(0, 107.5)], (100, 5, "stated")),
    ([_rir(1, 95, 0), _logged(1, 100)], None),
    # More reps at the same load that day: the single was tired, not a max.
    ([_logged(3, 100), _rir(1, 100, 0)], (100, 1, "stated")),
    # A ramp set never speaks over the work it led to.
    ([_rir(5, 50, 4), _logged(5, 80, planned=2.5)], (80, 5, "planned")),
    ([_logged(5, 80, planned=2.5), _logged(1, 60)], (80, 5, "planned")),
    # Once the athlete said what was left, the plan's effort no longer stands for a set as heavy, even when their
    # answer is no evidence ("5 or more", or too many reps); a word on a lighter ramp set leaves it standing.
    ([_logged(5, 80, planned=2), _rir(5, 80, 5)], None),
    ([_logged(10, 80, planned=2), _rir(10, 80, 3)], None),
    ([_logged(5, 80, planned=2), _rir(5, 80, 3)], (80, 5, "stated")),
    ([_rir(8, 60, 5), _logged(5, 80, planned=2)], (80, 5, "planned")),
    # The last of equal sets, a rep short, still speaks.
    ([_logged(6, 80), _rir(5, 80, 1)], (80, 5, "stated")),
])
def test_what_a_day_says(sets, says):
    found = evidence_of(START, sets)
    assert (found and (found.load, found.reps, found.basis)) == says


def test_one_set_speaks_for_a_day():
    """A max first, then the athlete's word, then the highest."""
    planned, light, heavy = _logged(5, 90, planned=2), _rir(8, 80, 2), _rir(6, 85, 2)
    assert evidence_of(START, [planned, light, heavy]).load == 85
    assert evidence_of(START, [planned, _rir(1, 95, 0), heavy]).basis == "tested"


@pytest.mark.parametrize("one, unit, warm_up, first, step, last_step", [
    (100, "kg", [50, 70, 80], 90, 5, 2.5),
    (143, "kg", [72.5, 100, 115], 127.5, 7.5, 2.5),
    (31, "kg", [15, 22.5, 25], 27.5, 2.5, 2.5),  # never a step of nothing
    (230, "lb", [115, 160, 185], 205, 10, 5),
])
def test_the_max_test_is_in_weights_a_bar_can_hold(one, unit, warm_up, first, step, last_step):
    assert ladder_of(one, unit) == (list(zip((5, 3, 2), warm_up)), first, step, last_step)
