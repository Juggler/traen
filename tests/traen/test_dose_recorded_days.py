"""The recorded side of the training days, read from the store (WORKLOG D223, E-S208).

``executed_sessions.activity_kinds`` names, week by week, the recorded activities that make no
training day by their sport alone: one the week summary's matcher gave a rehab session, and one
commitment-shaped by the week reader's attribution. The dose of a week read from the store then
walks back over the recorded days by the one rule, prints last week's rehab on its own row, and its
28-day state counts rehab apart (``plan_measures.done_of_planned_between``). Invented data.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.executed_sessions import activity_kinds
from traen.analytics.plan_measures import done_of_planned_between
from traen.coach.commitments import put_commitment
from traen.coach.dose import read_dose
from traen.enums import SportType
from traen.memo import analytics_memo, bounded_reads
from traen.plan.commitments import StandingCommitment

#: Wednesday of 2026-W48 (Monday 11-23); 2026-W47 starts Monday 11-16.
TODAY = dt.date(2026, 11, 25)
REHAB_DONE, REHAB_AHEAD = "s_tdrecreh01", "s_tdrecreh02"


def _at(day: dt.date, hour: int = 7) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour), tzinfo=dt.UTC)


def _seed(db_session) -> dict[str, str]:
    """Last week: a rehab routine on Monday, done and linked; a commute-shaped ride on Tuesday; a run
    every other day. This week: runs from Monday, done to yesterday, and a rehab routine on Saturday."""
    seed_week(week_yaml("2026-W47", [
        strength_session(day="mon", minutes=20, workout_type="rehab", sid=REHAB_DONE),
    ]))
    seed_week(week_yaml("2026-W48", [
        *(endurance_session(sport="run", day=day, minutes=40, workout_type="easy", sid=f"s_tdrecr{day}0")
          for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")),
        strength_session(day="sat", minutes=25, workout_type="rehab", sid=REHAB_AHEAD),
    ]))
    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["tue"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    ids = {
        "rehab": add_activity(db_session, _at(dt.date(2026, 11, 16)), sport=SportType.STRENGTH, minutes=20,
                              key="td-rehab", planned_session_id=REHAB_DONE),
        "commute": add_activity(db_session, _at(dt.date(2026, 11, 17), 17), sport=SportType.BIKE, minutes=60,
                                key="td-commute"),
    }
    for back in range(1, 11):  # 11-15 to 11-24, but the two days above
        day = TODAY - dt.timedelta(days=back)
        if day not in (dt.date(2026, 11, 16), dt.date(2026, 11, 17)):
            add_activity(db_session, _at(day), minutes=40, key=f"td-run-{back}")
    db_session.commit()
    return {name: str(row.id) for name, row in ids.items()}


def test_a_weeks_rehab_and_commitment_recordings_are_named_by_kind(db_session):
    ids = _seed(db_session)
    kinds = activity_kinds(db_session, "2026-W47")
    assert kinds == {ids["rehab"]: "rehab", ids["commute"]: "commitment"}
    assert activity_kinds(db_session, "2026-W40") == {}


def test_the_run_into_the_week_stops_at_a_commute_and_a_rehab_recording(db_session):
    """Runs recorded Wednesday 11-18 to yesterday, then today to Sunday planned: 12 days. Before them,
    Tuesday's commute and Monday's rehab routine are recorded and are no training days, so the run
    stops there, though Sunday 11-15 was run too."""
    _seed(db_session)
    with analytics_memo(), bounded_reads():
        dose = read_dose(db_session, ["2026-W48"], today=TODAY)
    (week,) = dose.weeks
    assert week.days[0] == "rest days 0 · training days in a row into the week: 12"
    assert week.days[1] == "Mon 11-23 run 40 easy done = 40 min · load 33"
    assert week.days[6] == "Sat 11-28 run 40 easy · rehab 25 = 65 min · load 45"
    rows = {line.split("\t")[0]: line.split("\t") for line in week.sports.splitlines()[1:]}
    # Last week's rehab recording is the rehab row's; the strength row has nothing this week.
    assert rows["rehab"][1:5] == ["1", "25", "12 (flat)", "20 done"] and "strength" not in rows
    absorbed = {line.split("\t")[0]: line.split("\t") for line in dose.state.absorbed_28d.splitlines()[1:]}
    assert absorbed["rehab"][1:4] == ["1", "1", "0"] and "strength" not in absorbed


def test_the_28_day_state_counts_rehab_apart_only_when_asked(db_session):
    _seed(db_session)
    start = TODAY - dt.timedelta(days=27)
    apart, _ = done_of_planned_between(db_session, start, TODAY, as_of=TODAY, light=True, rehab_apart=True)
    together, _ = done_of_planned_between(db_session, start, TODAY, as_of=TODAY, light=True)
    assert "rehab" in apart and "strength" not in apart
    assert "rehab" not in together and together["strength"].planned_sessions == apart["rehab"].planned_sessions
