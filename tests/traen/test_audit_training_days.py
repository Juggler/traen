"""One definition of a training day on both sides of today; rehab apart from strength; each day as
planned (WORKLOG D223, E-S207, E-S208, E-S209).

Pure: the dated audit is assembled from weeks a test hands in, with recorded activities and their
kinds (``recovery.ActivityKinds``: rehab, commitment) handed in as ``executed_sessions.activity_kinds``
would read them, and each week rendered as ``put_sessions`` shows it. Invented data.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from types import SimpleNamespace

import pytest

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.common import REHAB_TYPES, is_rehab
from traen.analytics.audit.dated import assemble_dated_audit
from traen.analytics.audit.models import DatedAudit
from traen.analytics.audit.recovery import (
    STREAK_CAP_DAYS,
    TRAINING_SPORTS,
    is_training_activity,
    is_training_session,
)
from traen.coach import dose
from traen.enums import SportType
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import session_date, week_monday
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import WeekFile

#: Wednesday of 2026-W27: the athlete's today in every case here. 2026-W28 starts Monday 07-06.
TODAY = dt.date(2026, 7, 1)
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

_YOGA = (
    "  - id: {sid}\n"
    "    day: {day}\n"
    "    sport: other\n"
    "    title: Easy yoga\n"
    "    purpose: test\n"
    "    prescription:\n"
    "      description: easy flow\n"
    "      duration_minutes: 30\n"
    "      effort: easy\n"
    "      activity_type: yoga\n"
)


def _run(day: str, sid: str, minutes: float = 40, kind: str = "easy") -> str:
    return endurance_session(sport="run", day=day, minutes=minutes, workout_type=kind, sid=sid)


def _rehab(day: str, sid: str, minutes: float = 20, kind: str = "rehab") -> str:
    return strength_session(day=day, minutes=minutes, workout_type=kind, sid=sid)


def _week(iso: str, *sessions: str) -> WeekFile:
    return parse_week_text(week_yaml(iso, list(sessions)))


_IDS = iter(range(10**6))


def _activity(sport: str, day: dt.date, minutes: float = 40, *, activity_id: str | None = None):
    return SimpleNamespace(
        id=activity_id or f"a{next(_IDS)}", sport_type=SportType(sport),
        started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.UTC), duration_minutes=minutes,
        load_score=float(minutes), distance_meters=None, distance_km=None,
    )


def _audit(weeks: Sequence[str], plan: Sequence[WeekFile], *, activities: Sequence = (),
           kinds: Mapping[str, str] | None = None, occurrences: Sequence[CommitmentOccurrence] = (),
           done: Mapping[str, dt.date] | None = None, today: dt.date = TODAY) -> DatedAudit:
    """The audit of ``weeks``; ``kinds`` maps an activity id to its kind, for every week alike, and
    ``done`` a done session's id to its activity's day."""
    overlaid = [
        OverlaidSession(session=s, iso_week=w.iso_week, date=session_date(w.iso_week, s.day), ordinal=i)
        for w in plan for i, s in enumerate(w.sessions)
    ]
    first = min(week_monday(weeks[0]) - dt.timedelta(days=7), today)
    overlay = PlanOverlay(
        first=first, last=week_monday(weeks[-1]) + dt.timedelta(days=6),
        sessions=sorted(overlaid, key=lambda o: (o.date, o.ordinal)), drafted=[], removed={}, moved_from={},
    )
    return assemble_dated_audit(
        plan=overlay, weeks=list(weeks), evidence_date=today, activities=list(activities), profile={}, zone_sets={},
        occurrences=list(occurrences), done=done, activity_kinds=lambda _iso: dict(kinds or {}),
    )


def _days(iso: str, plan: Sequence[WeekFile], **kwargs) -> list[str]:
    (week,) = _audit([iso], plan, **kwargs).weeks
    return dose.render_week(week, item=None, today=kwargs.get("today", TODAY)).days


def _first(rest: str, in_a_row: str) -> str:
    """The days' first line: ``rest`` the planned rest days and what they held."""
    return (f"planned rest days {rest} · training days in a row (recorded to yesterday, then "
            f"planned): {in_a_row}")


# ── one definition, both sides of today (E-S208) ─────────────────────────────


@pytest.mark.parametrize("sport, kind, expected", [
    ("run", None, True), ("bike", None, True), ("swim", None, True), ("strength", None, True),
    ("strength", "rehab", False), ("other", None, False), ("bike", "commitment", False),
])
def test_an_authored_session_and_a_recorded_activity_make_a_training_day_by_one_rule(sport, kind, expected):
    """The same kind of session counts the same planned and recorded: a run, ride, swim or strength
    session does; rehab, the other sport (walks, hikes, yoga) and a commitment do not."""
    recorded = is_training_activity(sport, kind)
    assert recorded is expected
    if kind == "commitment":  # a commitment is never an authored session: it is an occurrence
        return
    text = (_YOGA.format(day="mon", sid="s_tdrule0001") if sport == "other"
            else _rehab("mon", "s_tdrule0001") if kind == "rehab"
            else strength_session(day="mon", minutes=40, workout_type="lower", sid="s_tdrule0001")
            if sport == "strength" else endurance_session(sport=sport, day="mon", minutes=40, workout_type={
                "run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[sport], sid="s_tdrule0001"))
    (session,) = _week("2026-W28", text).sessions
    assert is_training_session(session) is expected
    assert TRAINING_SPORTS == {"run", "bike", "swim", "strength"}


@pytest.mark.parametrize("sport, kind, expected", [
    ("other", "run", True), ("other", "bike", True), ("strength", "rehab", False), ("strength", "other", False),
])
def test_a_recording_linked_to_a_session_counts_as_that_session_whatever_its_own_sport(sport, kind, expected):
    """A race recorded as one multisport file, or a ride as an e-bike ride, that completed a planned run or
    ride makes a training day; one that completed rehab, or an ``other`` session, makes none (E-S208)."""
    assert is_training_activity(sport, kind) is expected


@pytest.mark.parametrize("kind", sorted(REHAB_TYPES))
def test_a_strength_session_typed_rehab_or_mobility_is_rehab(kind):
    (rehab,) = _week("2026-W28", _rehab("mon", "s_tdrehab001", kind=kind)).sessions
    (lower,) = _week("2026-W28", _rehab("mon", "s_tdrehab002", kind="lower")).sessions
    assert is_rehab(rehab) and not is_rehab(lower)


def test_monday_rehab_alone_is_a_rest_day_and_breaks_the_run_of_training_days():
    """Runs every day from today to next Sunday but next Monday, which holds rehab 20 alone: one rest
    day, held by rehab only, and the run into next week starts on Tuesday (E-S207)."""
    this = _week("2026-W27", *(_run(d, f"s_tdmon27{d}") for d in ("wed", "thu", "fri", "sat", "sun")))
    following = _week("2026-W28", _rehab("mon", "s_tdmon28mon"), *(_run(d, f"s_tdmon28{d}") for d in _DAYS[1:]))
    days = _days("2026-W28", [this, following])
    assert days[0] == _first("1 (1 with rehab only)", "6")
    assert days[1] == "Mon 2026-07-06 rest · rehab 20 = 20 min · load 10"


def test_rehab_beside_a_run_is_a_training_day_and_the_run_reaches_back_through_it():
    this = _week("2026-W27", *(_run(d, f"s_tdbes27{d}") for d in ("wed", "thu", "fri", "sat", "sun")))
    following = _week("2026-W28", _rehab("mon", "s_tdbes28reh"), *(_run(d, f"s_tdbes28{d}") for d in _DAYS))
    days = _days("2026-W28", [this, following])
    # Wednesday (today) to next Sunday: 12 days.
    assert days[0] == _first("0", "12")
    assert days[1] == "Mon 2026-07-06 rehab 20 · run 40 easy = 60 min · load 43"


def test_the_days_before_today_read_as_recorded_by_the_same_rule():
    """Before today only what was recorded counts: an unlinked strength session does, a recorded
    activity that completed a rehab session, a commitment-shaped ride and a walk do not, and a planned
    session with no recording does not either."""
    plan = [_week("2026-W27", _run("mon", "s_tdrec27mon"), *(_run(d, f"s_tdrec27{d}") for d in _DAYS[2:]))]
    monday, tuesday = dt.date(2026, 6, 29), dt.date(2026, 6, 30)
    # Tuesday: strength, recorded and linked to nothing; Monday: the planned run was not recorded.
    unlinked = [_activity("strength", tuesday)]
    assert _days("2026-W27", plan, activities=unlinked)[0].endswith("then planned): 6")
    for sport, kind in (("strength", "rehab"), ("bike", "commitment"), ("other", None)):
        one = _activity(sport, tuesday, activity_id=f"a_td_{sport}")
        kinds = {one.id: kind} if kind else {}
        # Tuesday is no training day, so the run starts today.
        assert _days("2026-W27", plan, activities=[one], kinds=kinds)[0].endswith("then planned): 5"), sport
    # Monday recorded too: Monday to Sunday.
    both = [_activity("run", monday), _activity("strength", tuesday)]
    assert _days("2026-W27", plan, activities=both)[0].endswith("then planned): 7")


def test_a_recording_before_today_counts_as_the_session_it_completed_and_an_unlinked_other_one_breaks_the_run():
    """Runs planned every day of the week. Tuesday was recorded as one multisport file the matcher linked to
    Tuesday's run: it counts, so the run reaches Monday. Recorded as rowing or on an elliptical (``other``) and
    linked to nothing, it does not: the run starts today, and Monday's run, recorded too, stands alone."""
    plan = [_week("2026-W27", *(_run(d, f"s_tdlnk27{d}") for d in _DAYS))]
    monday, tuesday = dt.date(2026, 6, 29), dt.date(2026, 6, 30)
    race = _activity("other", tuesday, activity_id="a_td_multisport")
    days = _days("2026-W27", plan, activities=[_activity("run", monday), race], kinds={race.id: "run"})
    assert days[0] == _first("0", "7")
    for name in ("rowing", "elliptical"):
        unlinked = _activity("other", tuesday, activity_id=f"a_td_{name}")
        assert _days("2026-W27", plan, activities=[_activity("run", monday), unlinked])[0] == _first("0", "5"), name


@pytest.mark.parametrize("recorded, shown", [(40, "40"), (95, f"{STREAK_CAP_DAYS}+")])
def test_recorded_days_run_into_the_week_past_two_weeks_and_stop_at_the_cap(recorded, shown):
    """A run of recorded days up to yesterday and a run planned today: 40 days read 40 (the audit's
    two weeks capped it at 14 before, D223), 95 read ``90+``."""
    plan = [_week("2026-W27", _run("wed", "s_tdcap27wed"))]
    activities = [_activity("run", TODAY - dt.timedelta(days=n)) for n in range(1, recorded)]
    days = _days("2026-W27", plan, activities=activities)
    assert days[0] == _first("6", shown)


def test_the_seam_at_today_is_counted_once():
    """Yesterday recorded, today planned and done, its recording today too: two days, not three; an
    unplanned recording today with no session planned makes no training day (today reads the plan)."""
    plan = [_week("2026-W27", _run("wed", "s_tdseam0001"))]
    yesterday = _activity("run", TODAY - dt.timedelta(days=1))
    done = _days("2026-W27", plan, activities=[yesterday, _activity("run", TODAY)], done={"s_tdseam0001": TODAY})
    assert done[0] == _first("6", "2")
    assert done[3] == "Wed 2026-07-01 run 40 easy done = 40 min · load 33"
    unplanned = _days("2026-W27", [_week("2026-W27")], activities=[yesterday, _activity("run", TODAY)])
    assert unplanned[0] == _first("7", "1")


def test_a_session_done_on_another_day_counts_on_its_activitys_day_alone():
    """Today's run, done yesterday (the sync's day-shifted link): yesterday is the recording's, and today
    is no training day too, so one day, not two. Tomorrow's run done today counts today, not tomorrow."""
    plan = [_week("2026-W27", _run("wed", "s_tdshift001"))]
    yesterday = _activity("run", TODAY - dt.timedelta(days=1))
    days = _days("2026-W27", plan, activities=[yesterday], done={"s_tdshift001": TODAY - dt.timedelta(days=1)})
    assert days[0] == _first("6", "1")
    assert days[3] == "Wed 2026-07-01 run 40 easy done = 40 min · load 33"
    ahead = [_week("2026-W27", _run("thu", "s_tdshift002"), _run("sat", "s_tdshift003"))]
    days = _days("2026-W27", ahead, activities=[yesterday], done={"s_tdshift002": TODAY})
    # Yesterday and today in a row; Thursday, its session done, and Friday are none, Saturday is one.
    assert days[0] == _first("5", "2")


# ── each day as planned (A1, E-S209) ─────────────────────────────────────────


def test_each_day_prints_its_sessions_by_their_own_types_and_the_commitments_apart():
    commute = CommitmentOccurrence(
        commitment_id="c_tdcommute1", label="Made-up commute", sport="bike", day=dt.date(2026, 7, 7), ordinal=1,
        duration_minutes=25.0, estimated_load=10.0, load_basis="device", consumes_availability=False)
    plan = [_week(
        "2026-W28",
        _rehab("mon", "s_tdday00001"),
        endurance_session(sport="swim", day="mon", minutes=60, workout_type="aerobic_endurance", sid="s_tdday00002"),
        _rehab("wed", "s_tdday00003", minutes=15, kind="mobility"),
        strength_session(day="wed", minutes=28, workout_type="full_body", sid="s_tdday00004", difficulty=6),
        endurance_session(sport="swim", day="wed", minutes=90, workout_type="threshold_css", sid="s_tdday00005",
                          percent=100.0),
        _YOGA.format(day="thu", sid="s_tdday00006"),
        _run("sun", "s_tdday00007", minutes=60, kind="long"),
        strength_session(day="sun", minutes=22, workout_type="lower", sid="s_tdday00008", difficulty=7),
    )]
    days = _days("2026-W28", plan, occurrences=[commute])
    assert days == [
        _first("4 (1 with an other session, 1 with a commitment)", "1"),
        "Mon 2026-07-06 rehab 20 · swim 60 easy = 80 min · load 60",
        "Tue 2026-07-07 rest · bike 25 commitment = 25 min · load 10",
        "Wed 2026-07-08 mobility 15 · strength full_body 28 d6 · swim 90 hard = 133 min · load 96",
        "Thu 2026-07-09 rest · other 30 = 30 min · load 8",
        "Fri 2026-07-10 rest",
        "Sat 2026-07-11 rest",
        "Sun 2026-07-12 run 60 easy long · strength lower 22 d7 = 82 min · load 60",
    ]
    text = " ".join(days).lower()
    for word in ("heavy", "warning", "too ", "should", "risk", "ratio", "consider"):
        assert word not in text, word


def test_a_past_day_names_each_session_done_or_missed_and_a_planned_one_nothing():
    plan = [_week("2026-W27", _run("mon", "s_tdpast0001"), _run("tue", "s_tdpast0002"),
                  _run("thu", "s_tdpast0003"))]
    days = _days("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 29))],
                 done={"s_tdpast0001": dt.date(2026, 6, 29)})
    assert days[1:5] == ["Mon 2026-06-29 run 40 easy done = 40 min · load 33",
                         "Tue 2026-06-30 run 40 easy missed = 40 min · load 33", "Wed 2026-07-01 rest",
                         "Thu 2026-07-02 run 40 easy = 40 min · load 33"]


def test_a_day_with_a_session_of_unresolved_duration_prints_its_figures_as_lower_bounds():
    """A swim of 1,500 m with no CSS to time it: its duration and its load do not resolve, so it adds no
    minutes and its day reads ``≥`` beside rehab, and ``?`` alone: never ``0 min`` for a day that holds a
    session."""
    def unresolved(day: str, sid: str) -> str:
        return endurance_session(sport="swim", day=day, minutes=None, workout_type="aerobic_endurance", sid=sid,
                                 structure_yaml=(
                                     "        - type: segment\n          intent: work\n          name: main\n"
                                     "          prescription: {mode: distance, distance_meters: 1500}\n"))

    plan = [_week("2026-W28", unresolved("mon", "s_tdunres001"), _rehab("mon", "s_tdunres002"),
                  unresolved("tue", "s_tdunres003"))]
    days = _days("2026-W28", plan)
    assert days[1] == "Mon 2026-07-06 swim ? easy · rehab 20 = ≥20 min · load ≥10"
    assert days[2] == "Tue 2026-07-07 swim ? easy = ? min · load ?"


# ── rehab on its own row, the totals unchanged (A2) ──────────────────────────


def _rows(table: str) -> dict[str, dict[str, str]]:
    head, *lines = table.split("\n")
    columns = head.split("\t")
    return {cells[0]: dict(zip(columns, cells, strict=True)) for cells in (line.split("\t") for line in lines)}


def test_rehab_is_its_own_row_beside_strength_and_the_totals_hold():
    plan = [_week("2026-W28", strength_session(day="tue", minutes=40, workout_type="lower", sid="s_tdrow00001"),
                  _rehab("wed", "s_tdrow00002"), _rehab("fri", "s_tdrow00003", kind="mobility"))]
    (week,) = _audit(["2026-W28"], plan).weeks
    rows = {r.sport: r for r in week.ramp.sports}
    assert [r.sport for r in week.ramp.sports] == ["strength", "rehab"]
    assert (rows["strength"].session_count, rows["strength"].planned_minutes) == (1, 40.0)
    assert (rows["rehab"].session_count, rows["rehab"].planned_minutes, rows["rehab"].planned_tss) == (2, 40.0, 20.0)
    assert week.ramp.total_planned_minutes == 80.0 and week.ramp.total_planned_tss == 40.0
    shown = _rows(dose.render_week(week, item=None, today=TODAY).sports)
    assert shown["rehab"]["planned_min"] == "40" and shown["rehab"]["longest_30d_min"] == "-"


def test_a_previous_week_recording_that_completed_rehab_counts_on_the_rehab_row():
    """This week's Monday and Tuesday held a rehab routine and a lower-body session, both recorded: next
    week reads the rehab one, which its kind names, on the rehab row's last week, the other on the
    strength row's."""
    plan = [_week("2026-W27"), _week("2026-W28", strength_session(day="tue", minutes=40, workout_type="lower",
                                                                   sid="s_tdprev0001"), _rehab("wed", "s_tdprev0002"))]
    routine = _activity("strength", dt.date(2026, 6, 29), 20, activity_id="a_td_routine")
    lifted = _activity("strength", dt.date(2026, 6, 30), 45)
    (week,) = _audit(["2026-W28"], plan, activities=[routine, lifted], kinds={routine.id: "rehab"}).weeks
    rows = _rows(dose.render_week(week, item=None, today=TODAY).sports)
    assert rows["strength"]["prev_week_min"] == "45 done+planned"
    assert rows["rehab"]["prev_week_min"] == "20 done+planned"


# ── what the write changed, and what plan_audit leaves out ───────────────────


def test_the_changed_line_prints_the_cap_as_the_days_line_does():
    """85 days recorded to yesterday and runs planned from today on, but next Monday: a run added on
    that Monday joins next week to them."""
    activities = [_activity("run", TODAY - dt.timedelta(days=n)) for n in range(1, 86)]
    this = _week("2026-W27", *(_run(d, f"s_tdchg27{d}") for d in _DAYS[2:]))
    before = [this, _week("2026-W28", *(_run(d, f"s_tdchg28{d}") for d in _DAYS[1:]))]
    after = [this, _week("2026-W28", *(_run(d, f"s_tdchg28{d}") for d in _DAYS))]
    was = {w.iso_week: w for w in _audit(["2026-W28"], before, activities=activities).weeks}
    now = {w.iso_week: w for w in _audit(["2026-W28"], after, activities=activities).weeks}
    (line,) = [line for line in dose.changed_lines(was, now, {("2026-W28", "run")}) if line.startswith("2026-W28: ")]
    assert line == f"2026-W28: planned rest days 1 → 0 · training days in a row 6 → {STREAK_CAP_DAYS}+"


def test_plan_audit_splits_the_rest_days_and_leaves_the_days_out():
    """``rest_days`` counts a rehab-only day and an ``other``-only day as rest, so ``plan_audit`` says how many
    of each (D223); a split at 0 is left out, and the day lines are the dose's alone."""
    plan = [_week("2026-W28", _rehab("mon", "s_tdout00001"), _YOGA.format(day="thu", sid="s_tdout00002"),
                  _run("sat", "s_tdout00003"))]
    (week,) = _audit(["2026-W28"], plan).model_dump(mode="json", exclude_none=True)["weeks"]
    recovery = week["recovery"]
    assert (recovery["rest_days"], recovery["rest_days_rehab_only"], recovery["rest_days_other"]) == (6, 1, 1)
    assert recovery["max_consecutive_training_days_scope"] == "recorded_then_authored"
    assert "days" not in recovery
    (alone,) = _audit(["2026-W28"], [_week("2026-W28", _run("sat", "s_tdout00004"))]).model_dump(
        mode="json", exclude_none=True)["weeks"]
    assert "rest_days_rehab_only" not in alone["recovery"] and "rest_days_other" not in alone["recovery"]
