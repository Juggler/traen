"""Each week's ``since_authored`` in ``plan_week`` — its drift since it was first written,
computed from the revision trail alone (issue #358; the MCP pivot). It was a text trailer
under the table until the read answered an object (the toolkit evaluation's item 11).

Every tactical revision here passes its gates, and this is the only read that shows what
they add up to: the net minutes, the rung on the easy / quality / hard ladder, the date,
per session, plus what was removed or added since. The baseline is the week's first
write — the routines are gone, so a weekly run's window no longer
moves it — and each changed session carries its latest revision's reason, the one record
of why it is as it is.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.app.tools import plan as plan_tools
from traen.db.coach_models import PlanRevision
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject

SUBJECT = "github|drift-tests"
ISO = "2026-W41"  # Monday 2026-10-05
MONDAY = "2026-10-05"
RUN = "s_drf0000001"
RIDE = "s_drf0000002"
UTC = dt.timezone.utc


@pytest.fixture(autouse=True)
def _subject():
    provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    with use_subject(SUBJECT):
        yield


def _run(*, minutes: float, day: str = "tue", workout_type: str = "easy") -> str:
    return endurance_session(
        sport="run", day=day, minutes=minutes, workout_type=workout_type, sid=RUN, title="Easy run",
        percent=100.0 if workout_type == "hills" else 70.0,
    )


def _ride() -> str:
    return endurance_session(sport="bike", day="sat", minutes=60, workout_type="endurance", sid=RIDE,
                             title="Endurance ride")


def _put(sessions: list[str], reason: str, *, new: bool = False) -> dict:
    return seed_week(week_yaml(ISO, sessions), base_revision="new" if new else None, reason=reason)


def _stamp(reason: str, at: dt.datetime) -> None:
    """Move the week's revisions written for ``reason`` to ``at`` — the seed is 'last Sunday'."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        for row in s.execute(select(PlanRevision).where(PlanRevision.reason == reason)).scalars():
            if (row.entity_kind == "week" and row.entity_id == ISO) or (
                row.entity_kind == "session" and (row.content or {}).get("iso_week") == ISO
            ):
                row.ts = at.isoformat()


def _trailer() -> dict:
    """The week's ``since_authored``, as ``plan_week`` serves it."""
    (week,) = [w for w in plan_tools.plan_week(start=MONDAY)["weeks"] if w["iso_week"] == ISO]
    return week["since_authored"]


def test_a_fresh_week_reads_as_written_at_its_first_write_with_nothing_since():
    _put([_run(minutes=60)], "plan the week", new=True)
    trailer = _trailer()
    # Nothing changed, nothing listed: the moment it was written and a zero.
    assert set(trailer) == {"authored_at", "revisions_since"} and trailer["revisions_since"] == 0
    assert dt.datetime.strptime(trailer["authored_at"], "%Y-%m-%d %H:%MZ")


def test_the_trailer_reports_the_net_delta_per_session_its_reason_and_what_was_removed_or_added():
    _put([_run(minutes=60, workout_type="hills")], "plan: hills 60 on Tuesday", new=True)
    _put([_run(minutes=45, day="thu")], "daily: sleep 5 h on 2026-10-06, cut and moved")
    _put([_run(minutes=40, day="thu"), _ride()], "daily: HRV concern corroborated on 2026-10-08, cut again; ride added")
    trailer = _trailer()
    assert trailer["revisions_since"] == 3
    # NET, not per edit: 60 -> 40 min, two rungs down the ladder, Tuesday -> Thursday, over
    # two revisions — and why it is as it is now: its latest revision's reason.
    assert trailer["changed"] == [
        f"{RUN}  Easy run: 60→40 min (-20); hard→easy (-2); 2026-10-06→2026-10-08; 2 revision(s); "
        "why: daily: HRV concern corroborated on 2026-10-08, cut again; ride added",
    ]
    assert trailer["added"] == [f"{RIDE} (Endurance ride, 60 min)"]
    assert "removed" not in trailer

    _put([_ride()], "daily: run dropped, calf tight 2026-10-09")
    trailer = _trailer()
    # Four: the tombstone. The ride keeps its place in the week (put_sessions moves no stored
    # session's ordinal), so no revision of it is added; the count is the trail's.
    assert trailer["revisions_since"] == 4
    # The removed session is named as it was first written (60 min), not as last seen.
    assert trailer["removed"] == [f"{RUN} (Easy run, 60 min)"]
    assert "changed" not in trailer


def test_the_baseline_is_the_first_write_even_inside_a_weekly_routine_run():
    """The weekly routine's last write used to be the baseline, found by the run's wall
    clock; the routines are gone, and that read went with them."""
    _put([_run(minutes=60)], "weekly: skeleton", new=True)
    _put([_run(minutes=45)], "weekly: re-detailed")
    sunday = dt.datetime(2026, 8, 9, 9, 0, tzinfo=UTC)
    _stamp("weekly: skeleton", sunday)
    _stamp("weekly: re-detailed", sunday + dt.timedelta(minutes=2))  # inside the run's 08:55-09:05 window
    _put([_run(minutes=30)], "daily: cut")
    trailer = _trailer()
    assert "weekly run" not in str(trailer)
    # The first write (60 min) is the baseline, not the run's last one (45 min).
    assert trailer["changed"] == [
        f"{RUN}  Easy run: 60→30 min (-30); easy→easy; 2026-10-06→2026-10-06; 2 revision(s); why: daily: cut",
    ]


def test_the_first_write_ends_where_another_write_lands_even_in_the_same_instant():
    """The first write is the LEADING run of rows sharing its author and reason, in write
    order: a later write that happens to repeat its reason inside the minute does not pull
    the edit that landed between them into the baseline."""
    longer_ride = endurance_session(sport="bike", day="sat", minutes=90, workout_type="endurance", sid=RIDE,
                                    title="Endurance ride")
    with time_machine.travel(dt.datetime(2026, 10, 4, 18, 0, tzinfo=UTC), tick=False):
        _put([_run(minutes=60), _ride()], "plan the week", new=True)
        _put([_run(minutes=45), _ride()], "daily: cut the run")
        _put([_run(minutes=45), longer_ride], "plan the week")
    trailer = _trailer()
    assert trailer["revisions_since"] == 2
    run, ride = trailer["changed"]
    assert run == (f"{RUN}  Easy run: 60→45 min (-15); easy→easy; 2026-10-06→2026-10-06; 1 revision(s); "
                   "why: daily: cut the run")
    assert ride.startswith(f"{RIDE}  Endurance ride: 60→90 min (+30)") and ride.endswith("why: plan the week")


def test_when_the_week_row_is_written_first_every_later_session_reads_as_added():
    """C1, a characterization test of the plan-store redesign: the first write is the leading
    run of revisions sharing the first row's author and reason, so when a week's own revision
    (its note, written alone) comes before its sessions, the baseline holds no session and every
    session written after it reads as ``added`` in the week's drift, never as changed. No package
    of the redesign plans to change this; the test stays as a guard."""
    from tests.traen.plan_seed import seed_session

    with time_machine.travel(dt.datetime(2026, 10, 4, 18, 0, tzinfo=UTC), tick=False):
        seed_week(week_yaml(ISO, []) + "notes: a lighter week before the long ride\n", reason="week note")
        seed_session(_run(minutes=60), week=ISO, reason="plan the run")
        trailer = _trailer()
    assert trailer == {
        "authored_at": "2026-10-04 18:00Z",
        "revisions_since": 1,
        "added": [f"{RUN} (Easy run, 60 min)"],
    }


def test_a_session_moved_out_of_the_week_is_named_where_it_went():
    _put([_run(minutes=60), _ride()], "plan the week", new=True)
    with athlete_context():
        ride = plan_tools.plan_session(RIDE)
    plan_tools_put = ride["session_yaml"].replace("day: '2026-10-10'", "day: '2026-10-13'")
    from traen.analytics.executed_sessions import executed_session_ids_in
    from traen.analytics.zones_view import anchor_reader
    from traen.coach.write import put_sessions
    from traen.db.session import get_engine
    from traen.schemas.plan_sessions import SessionPut

    engine = get_engine()
    with athlete_context():
        put_sessions(engine, [SessionPut(session_yaml=plan_tools_put, base_revision=ride["base_revision"])],
                     author="test", reason="moved into next week", read_anchors=anchor_reader(engine),
                     read_executed=executed_session_ids_in, allow_past_or_done=True)
    assert _trailer()["removed"] == [f"{RIDE} (Endurance ride, 60 min) → moved to 2026-10-13"]




def test_a_first_write_whose_reason_ends_in_removed_is_the_baseline_not_a_removal():
    """The suffix alone is no removal (``drift.is_removal``): a session the week's first write
    created with a reason ending in "(removed)" is in the baseline, so a later cut reads as a
    change of it, never as a session added since."""
    _put([_run(minutes=60)], "plan: strides (removed)", new=True)
    _put([_run(minutes=45)], "daily: cut")
    trailer = _trailer()
    assert [line.split("  ")[0] for line in trailer["changed"]] == [RUN]
    assert "added" not in trailer and "removed" not in trailer
