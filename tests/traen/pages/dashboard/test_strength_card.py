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
    assert [(row.metric, row.date) for row in option.plot.rows] == [
        ("Back squat", TODAY - dt.timedelta(days=2)), ("Leg press", TODAY - dt.timedelta(days=9))]
    assert option.takeaway.startswith("Back squat tested at 120 kg on Thu 17 Sep 2026; 3 rep max about ")


@pytest.mark.usefixtures("seed_coach_db")
def test_a_log_with_no_estimate_still_leads_to_every_exercise():
    option = _card({2: [lifted_set(1, None, 12, title="Dead bug", exercise="dead-bug", left=None)]})
    assert (option.takeaway, option.plot.exercises, option.plot.rows) == ("No lift with a rep max yet.", 1, [])
