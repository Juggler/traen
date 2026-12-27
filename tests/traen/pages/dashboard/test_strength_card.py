"""The Strength card of Stats (WORKLOG D317): which lift leads and what its sentence says. Invented lifts only;
``tests/traen/analytics/test_strength_history.py`` holds the estimates."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import lifted_set
from tests.traen.pages.dashboard.stats_seed import add_activity
from traen.db.session import open_session
from traen.pages.dashboard.strength import build_strength_view
from traen.schemas.dashboard import CardOption

TODAY = dt.date(2026, 10, 7)


def _card(days: dict[int, list[dict]]) -> CardOption:
    """The card's one option after these sets, each day so many days ago."""
    with open_session() as s:
        for ago, sets in days.items():
            add_activity(s, TODAY - dt.timedelta(days=ago), sport="strength", minutes=40, km=None, key=f"g{ago}",
                         strength_sets=sets)
        s.flush()
        (option,) = build_strength_view(s, as_of=TODAY).options
    return option


@pytest.mark.usefixtures("seed_coach_db")
def test_the_lift_estimated_last_leads_and_only_a_single_reads_as_tested():
    squat, press = (dict(title=title, exercise=key) for title, key in (("Back squat", "squat"), ("Leg press", "press")))
    option = _card({20: [lifted_set(1, 120, 1, left=0, **squat)], 9: [lifted_set(1, 200, 5, **press)],
                    2: [lifted_set(1, 110, 5, left=2, **squat), lifted_set(2, 90, 20, **press)]})
    # The leg press was done as late, but its last set that says anything of a max is nine days old.
    two = TODAY - dt.timedelta(days=2)
    assert [(row.metric, row.date, row.last) for row in option.plot.rows] == [
        ("Back squat", two, "110 kg × 5"), ("Leg press", two, "90 kg × 20")]
    assert option.plot.rows[0].value == f"≈ {option.value} kg"
    assert option.takeaway.startswith("Back squat tested at 120 kg on Thu 17 Sep 2026; 3 rep max about ")


@pytest.mark.usefixtures("seed_coach_db")
def test_a_log_with_no_estimate_still_leads_to_every_exercise():
    option = _card({2: [lifted_set(1, None, 12, title="Dead bug", exercise="dead-bug", left=None)]})
    assert (option.takeaway, option.plot.exercises) == ("No lift with a rep max yet.", 1)
    assert [(row.metric, row.last, row.value) for row in option.plot.rows] == [("Dead bug", "12 reps", None)]


@pytest.mark.usefixtures("seed_coach_db")
def test_the_lifts_with_a_max_come_first_then_the_body_part_s_other_exercises_done_lately():
    """The card held two lifts over a blank half (the phone review of 2026-12-27), and no weight that was lifted."""
    squat = dict(title="Back squat", exercise="squat")
    split, old = (dict(title=title, exercise=key, left=None) for title, key in (
        ("Split squat", "split-squat"), ("Single-leg step-down", "step-down")))
    option = _card({100: [lifted_set(1, None, 8, **old)],
                    9: [lifted_set(1, 60, 5, **squat), *(lifted_set(at, 100, 5, left=2, **squat) for at in (2, 3))],
                    2: [lifted_set(1, 24, 12, **split)]})
    assert [(row.metric, row.last) for row in option.plot.rows] == [
        ("Back squat", "100 kg × 5, 5"), ("Split squat", "24 kg × 12")]
    assert option.plot.rows[1].value is None
