"""The rep max: what a set says of it, and how the estimate moves (``traen.analytics.strength_max``, E-S298 to E-S302).

Invented lifts only.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_max import CURVE, Evidence, estimate, evidence_of, followed, share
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
    assert [round(share(reps)[0], 2) for reps, *_ in CURVE] == [1.0, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70]
    assert share(1) == (1.0, 0.0)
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
    assert abs(math.log(now.one / 100)) < 0.02
    assert 0.03 < _half(now.one_low, now.one_high) < 0.045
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
    assert now.one > 95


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


def test_a_heavier_single_missed_makes_the_last_one_made_a_max():
    made, missed = _logged(1, 100), _logged(0, 105)
    assert evidence_of(START, [_logged(1, 95), made, missed]) == Evidence(START, 100, 1, 0, "tested")
    # Said to have had one left, it was not all out, whatever was missed after it.
    assert evidence_of(START, [_logged(1, 100, effort=("rir", 1)), missed]).basis == "stated"


def test_one_set_speaks_for_a_day():
    """A max first, then the athlete's word, then the highest."""
    planned, light = _logged(5, 90, planned=2), _logged(5, 80, effort=("rir", 2))
    heavy = _logged(5, 85, effort=("rir", 2))
    assert evidence_of(START, [planned, light, heavy]).load == 85
    assert evidence_of(START, [planned, _logged(1, 90, effort=("rir", 0)), heavy]).basis == "tested"
