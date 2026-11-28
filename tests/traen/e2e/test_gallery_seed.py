"""The gallery seed, without a browser: its measured weeks hold their own sessions and nothing else, on
every weekday, and every session id it writes is one the API accepts.

The Week screen's measures (`test_screen_floor.py`) are taken on weeks the seed places at a fixed
distance from this one: the fresh and the progressed week (`fixed_weeks=True`) and the states seed's
commitment week (`week_states=True`). The board week is placed by offset from today, and from a
Thursday its last days fall in next week. A measured week those days can reach is a different week on
a Friday than on a Tuesday, so its test goes red by itself, on the day the suite happens to run. The
commitment week was next week until it did: from Friday to Sunday the board's last
sessions joined it and pushed the week's action under the navigation. A browser test sees only the
weekday it runs on; this one sees all seven, without a browser.

The API's session routes once refused an id that was not hex while the plan took any ten lowercase
alphanumerics, so a readable id like `s_galeasyrn0` seeded without complaint and every completion the
suite then marked was refused with a 400 (what that hid: `_enter_marks_it_completed` in
`test_screen_floor.py`). The routes now read the plan's own shape (`is_session_id`), and so does this
check, without a database.

The states the seed's docstring promises are read back through the status ladder, with a database:
the ladder never judges a self-report's minutes, so a state the history's manual logs once showed
needs a recording now (`STATES_RECORDED`).
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from traen.schemas.plan_vocabulary import is_session_id

#: Any Monday will do: the seed's weeks are a function of the `today` it is given.
MONDAY = dt.date(2026, 10, 5)


@pytest.mark.parametrize("weekday", range(7), ids=["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
def test_each_measured_week_holds_only_its_own_sessions(weekday):
    today = MONDAY + dt.timedelta(days=weekday)
    weeks: dict[str, set[str]] = {}
    for session in seed._week_sessions(today, long_text=False, rest_day=False, nine_sessions=True,
                                       empty_week=False, week_states=True, fixed_weeks=True):
        weeks.setdefault(seed._iso_week(dt.date.fromisoformat(session["day"])), set()).add(session["id"])

    def week(offset: int) -> str:
        return seed._iso_week(MONDAY + dt.timedelta(weeks=offset))

    for which, offset in seed.FIXED_WEEKS.items():
        assert weeks.get(week(offset)) == set(seed.FIXED_IDS[which]), f"the {which} week, on a {today:%A}"
    assert weeks.get(week(seed.COMMITMENT_WEEKS)) == {seed.STATES_COMMITMENT_RUN, seed.STATES_COMMITMENT_RIDE}, (
        f"the commitment week, on a {today:%A}")
    # The last week the seed writes: nothing it places lands after it.
    assert not [w for w in weeks if w > week(seed.COMMITMENT_WEEKS)], (
        f"weeks after the commitment week, on a {today:%A}")


def test_every_session_id_it_writes_is_one_the_api_accepts():
    written = {session["id"]
               for weekday in range(7)
               for session in seed._week_sessions(MONDAY + dt.timedelta(days=weekday), long_text=False,
                                                  rest_day=False, nine_sessions=True, empty_week=False,
                                                  week_states=True, fixed_weeks=True)}
    refused = sorted(sid for sid in written if not is_session_id(sid))
    assert not refused, f"the API's session routes refuse these seeded ids with a 400: {refused}"


def test_the_seeded_weeks_show_the_states_they_promise():
    """Two weeks back a missed, a done, a modified and a partly done row; the progressed week a run
    done in part, a ride ridden long and a day missed whole."""
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import resolve_athlete_id
    from traen.pages.dashboard.plan_view import build_plan_payload
    from traen.plan.loader import stored_week_labels
    from traen.timezone import athlete_today

    seed.seed_gallery_athlete(SMOKE_EMAIL, week_states=True, fixed_weeks=True)
    with use_athlete(resolve_athlete_id(SMOKE_EMAIL)), open_session() as s:
        payload = build_plan_payload(s, as_of=athlete_today(), requested_weeks=stored_week_labels(s))
    status = {view.id: view.status for week in payload.weeks for view in week.sessions}
    assert [status[sid] for sid in (seed.STATES_MISSED, seed.STATES_DONE, seed.STATES_MODIFIED,
                                    seed.STATES_PARTIAL)] == ["missed", "completed", "modified", "partial"]
    progressed = seed.FIXED_IDS["progressed"]
    assert [status[progressed[n]] for n in (1, 2, 3)] == ["partial", "modified", "missed"]
