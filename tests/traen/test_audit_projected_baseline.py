"""A week after today has a projected baseline (E-S137, WORKLOG D175).

Its 28-day and 30-day windows reach days that have not happened. Read as executed history
they held no activity and counted as zero: the 28-day average shrank and the spike's reference
shrank or vanished. Days after today now read the plan as if done as written, a planned day before
today that was not done never counts, the executed 28-day average as of today stands beside the
projected one (D243), and the 52-week rank stays on executed history.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from types import SimpleNamespace

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.dated import assemble_dated_audit
from traen.analytics.audit.models import DatedAudit, SportRamp, WeekAudit
from traen.enums import SportType
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import session_date, week_monday
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import WeekFile

#: Wednesday of 2026-W27: the athlete's today in every case here.
TODAY = dt.date(2026, 7, 1)


def _run(day: dt.date, minutes: int):
    return SimpleNamespace(
        sport_type=SportType("run"), started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.timezone.utc),
        duration_minutes=minutes, load_score=float(minutes), distance_meters=None, distance_km=None,
    )


def _week(iso: str, runs: dict[str, float]) -> WeekFile:
    return parse_week_text(week_yaml(iso, [
        endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy", sid=f"s_pj{iso[-2:]}{day}000")
        for day, minutes in runs.items()
    ]))


def _audit(
    weeks: Sequence[str],
    plan: Sequence[WeekFile],
    *,
    activities: Sequence = (),
    occurrences: Sequence[CommitmentOccurrence] = (),
    today: dt.date = TODAY,
    done: dict[str, dt.date] | None = None,
) -> DatedAudit:
    """The audit of ``weeks``, with ``plan``'s weeks on record (the overlay's span); ``done`` maps a
    done session's id to its activity's day."""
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
        plan=overlay, weeks=list(weeks), evidence_date=today, activities=list(activities), profile={},
        zone_sets={}, occurrences=occurrences, done=done,
    )


def _week_of(report: DatedAudit, iso: str) -> WeekAudit:
    return next(w for w in report.weeks if w.iso_week == iso)


def _run_row(week: WeekAudit) -> SportRamp:
    return next(s for s in week.ramp.sports if s.sport == "run")


def _spikes(week: WeekAudit) -> list[tuple[str, str]]:
    return [(f.severity, f.message) for f in week.flags if f.code == "LONG_RUN_SPIKE"]


def test_the_old_long_run_leaves_the_window_and_the_planned_runs_are_the_reference():
    """A 120-minute run 25 days before today, then 60-minute planned runs each Saturday, then
    a 120-minute run in week 3: against the projected reference (60) it is 2.0x, the one
    warning tier. The old 120 is before W30's window (2026-06-20 … 07-19)."""
    plan = [
        _week("2026-W27", {"sat": 60}), _week("2026-W28", {"sat": 60}), _week("2026-W29", {"sat": 60}),
        _week("2026-W30", {"sat": 120}),
    ]
    week = _week_of(_audit(["2026-W30"], plan, activities=[_run(TODAY - dt.timedelta(days=25), 120)]), "2026-W30")
    row = _run_row(week)
    assert (row.longest_planned_minutes_30d, row.longest_executed_minutes_30d) == (60.0, None)
    assert row.baseline_planned_days == 18  # 2026-07-02 … 07-19
    ((severity, message),) = _spikes(week)
    assert severity == "warning"
    assert "is 2.00x the longest run in the last 30 days (60 min, projected), by minutes. Frandsen 2025" in message
    assert week.ramp.notes[0] == (
        "projected: 18 of 28 days planned, assumes they are done as written (the 28-day averages and the "
        "30-day longest run)."
    )
    # The 28-day average holds the three planned 60s, not zeroes: 180 / 4.
    assert row.baseline_weekly_minutes_28d == 45.0


def test_a_planned_run_before_today_that_was_not_done_is_not_in_the_reference():
    """A 100-minute run planned for Monday of today's week was not done: it never counts. The
    reference is the planned 60, so a 70-minute run is a warning; with the 100 it was none."""
    plan = [_week("2026-W27", {"mon": 100, "sat": 60}), _week("2026-W28", {"sat": 70})]
    week = _week_of(_audit(["2026-W28"], plan, activities=[_run(dt.date(2026, 6, 20), 50)]), "2026-W28")
    row = _run_row(week)
    assert (row.longest_planned_minutes_30d, row.longest_executed_minutes_30d) == (60.0, 50.0)
    ((severity, message),) = _spikes(week)
    assert severity == "warning" and "1.17x" in message and "(60 min, projected)" in message
    assert row.baseline_weekly_minutes_28d == 27.5  # (50 + 60) / 4: the undone 100 is not in it


def test_todays_session_counts_until_an_activity_has_matched_it():
    plan = [_week("2026-W27", {"wed": 90}), _week("2026-W28", {"sat": 80})]
    sid = plan[0].sessions[0].id
    open_today = _run_row(_week_of(_audit(["2026-W28"], plan), "2026-W28"))
    assert (open_today.longest_planned_minutes_30d, open_today.baseline_weekly_minutes_28d) == (90.0, 22.5)
    assert open_today.baseline_planned_days == 5  # today, and 07-02 … 07-05
    done = _run_row(_week_of(
        _audit(["2026-W28"], plan, activities=[_run(TODAY, 85)], done={sid: TODAY}), "2026-W28"
    ))
    assert (done.longest_planned_minutes_30d, done.longest_executed_minutes_30d) == (None, 85.0)
    assert (done.baseline_weekly_minutes_28d, done.baseline_planned_days) == (21.2, 4)


def test_a_projected_week_keeps_the_executed_28_day_average_as_of_today_beside_the_projected_one():
    """20 min/wk executed, 300 min/wk planned: the projected average of week 4 is far above it, and each week
    after today still says what was done in the 28 days to today, as a figure and no instruction (D243)."""
    activities = [_run(TODAY - dt.timedelta(days=2 + 7 * i), 20) for i in range(4)]
    plan = [_week(f"2026-W{n}", {"tue": 100, "thu": 100, "sat": 100}) for n in (28, 29, 30, 31)]
    plan.insert(0, _week("2026-W27", {"sat": 100}))
    report = _audit(["2026-W28", "2026-W29", "2026-W30", "2026-W31"], plan, activities=activities)
    for week in report.weeks:
        assert _run_row(week).executed_weekly_minutes_28d == 20.0, week.iso_week
        assert not any("return" in n or "treat" in n for n in week.ramp.notes), week.iso_week
    assert _run_row(_week_of(report, "2026-W31")).baseline_weekly_minutes_28d > 200


def test_the_52_week_rank_counts_completed_executed_weeks_before_todays():
    """A planned week is never a week of the rank, and nor is today's partial week."""
    activities = [_run(dt.date(2026, 6, 23), 200), _run(TODAY, 500)]
    plan = [_week("2026-W27", {"sat": 400}), _week("2026-W28", {"sat": 150})]
    row = _run_row(_week_of(_audit(["2026-W28"], plan, activities=activities), "2026-W28"))
    assert row.weeks_higher_in_52 == 1  # W26's 200 only; not today's 500, not the planned 400


def test_the_spike_names_the_planned_run_it_depends_on():
    """Executed alone, 100 against today's 60 is a spike; the planned 95 on 07-11 makes it
    none. The info says the check depends on that run being done."""
    plan = [_week("2026-W27", {}), _week("2026-W28", {"sat": 95}), _week("2026-W29", {"sat": 100})]
    week = _week_of(_audit(["2026-W29"], plan, activities=[_run(dt.date(2026, 6, 25), 60)]), "2026-W29")
    assert _spikes(week) == [
        ("info", "spike check depends on the planned 2026-07-11 run (95 min) being done, by minutes.")]


def test_a_commitment_counts_in_the_minutes_never_in_the_spike_reference():
    occurrences = [
        CommitmentOccurrence(
            commitment_id="c_pjcommut01", label="Run commute", sport="run", day=TODAY + dt.timedelta(days=d),
            ordinal=1, duration_minutes=120.0, estimated_load=40.0, load_basis="device", consumes_availability=False,
        )
        for d in (1, 2)
    ]
    plan = [_week("2026-W27", {}), _week("2026-W28", {"sat": 50})]
    row = _run_row(_week_of(_audit(["2026-W28"], plan, occurrences=occurrences), "2026-W28"))
    assert row.baseline_weekly_minutes_28d == 60.0  # the two 120-minute occurrences
    assert row.longest_planned_minutes_30d is None


def test_a_current_week_audit_reads_executed_history_only():
    """Today inside the audited week: every window day is past, the plan after today is not
    read for the baseline, and nothing says projected."""
    plan = [_week("2026-W26", {"sat": 60}), _week("2026-W27", {"thu": 200, "sat": 90}), _week("2026-W28", {"sat": 300})]
    week = _week_of(_audit(["2026-W27"], plan, activities=[_run(dt.date(2026, 6, 27), 60)]), "2026-W27")
    row = _run_row(week)
    assert (row.baseline_weekly_minutes_28d, row.longest_executed_minutes_30d) == (15.0, 60.0)
    assert (row.baseline_planned_days, row.longest_planned_minutes_30d) == (None, None)
    assert not any("projected" in n for n in week.ramp.notes)
    dumped = week.model_dump(mode="json", exclude_none=True)
    assert "baseline_planned_days" not in dumped["ramp"]["sports"][0]


def test_a_session_done_ahead_of_its_day_counts_once_as_executed():
    """Friday's 70 was run today: its activity is the executed side's, and the plan's copy of
    it is not counted again."""
    plan = [_week("2026-W27", {"fri": 70}), _week("2026-W28", {"sat": 60})]
    sid = plan[0].sessions[0].id
    row = _run_row(_week_of(
        _audit(["2026-W28"], plan, activities=[_run(TODAY, 70)], done={sid: TODAY}), "2026-W28"
    ))
    assert (row.baseline_weekly_minutes_28d, row.longest_planned_minutes_30d) == (17.5, None)


def _dated_week(iso: str, runs: dict[dt.date, float], *, sport: str = "run") -> WeekFile:
    """A week of ``sport`` sessions on the given dates."""
    workout = {"run": "easy", "swim": "aerobic_endurance", "bike": "endurance"}[sport]
    return parse_week_text(week_yaml(iso, [
        endurance_session(
            sport=sport, day=f'"{day.isoformat()}"', minutes=minutes, workout_type=workout,
            sid=f"s_pd{day.strftime('%m%d')}{sport[:2]}00",
        )
        for day, minutes in runs.items()
    ]))


def test_the_dependency_reads_the_windows_executed_runs_not_todays_30_days():
    """Today 2026-11-26, audited week from 12-14 (window 11-14 … 12-13). Today's own 30 days
    hold a 100, which would hide the spike; the window's executed runs hold only the 60, and
    against it the 95 is a spike, so the check depends on the planned 90 on 12-06."""
    today = dt.date(2026, 11, 26)
    activities = [_run(dt.date(2026, 11, 1), 100), _run(dt.date(2026, 11, 20), 60)]
    week = _week_of(_audit(["2026-W51"], [
        _dated_week("2026-W48", {}), _dated_week("2026-W49", {dt.date(2026, 12, 6): 90}),
        _dated_week("2026-W50", {}), _dated_week("2026-W51", {dt.date(2026, 12, 19): 95}),
    ], activities=activities, today=today), "2026-W51")
    assert _spikes(week) == [
        ("info", "spike check depends on the planned 2026-12-06 run (90 min) being done, by minutes.")]


def test_the_dependency_holds_with_no_executed_run_in_the_window():
    """Week 4 ahead: the executed 120 is 28 days before today, outside the window; the planned
    95 is the reference, and without it the 100 has none — the info names the 95."""
    activities = [_run(TODAY - dt.timedelta(days=28), 120)]
    plan = [_week("2026-W27", {}), _week("2026-W28", {}), _week("2026-W29", {}),
            _week("2026-W30", {"sat": 95}), _week("2026-W31", {"sat": 100})]
    week = _week_of(_audit(["2026-W31"], plan, activities=activities), "2026-W31")
    assert _spikes(week) == [
        ("info", "spike check depends on the planned 2026-07-25 run (95 min) being done, by minutes.")]


def test_with_no_reference_the_info_names_the_last_executed_run_at_any_age():
    """No run executed or planned in the 30 days before the week: the info names the last run on record, 95
    days back, and no note says what to do (D243, E-S231)."""
    plan = [_week("2026-W28", {"sat": 60})]
    week = _week_of(_audit(["2026-W28"], plan, activities=[_run(TODAY - dt.timedelta(days=95), 45)]), "2026-W28")
    (spike,) = _spikes(week)
    assert spike[0] == "info" and spike[1].endswith(
        f"has no reference; the last run on record {(TODAY - dt.timedelta(days=95)).isoformat()}, 45 min.")
    assert not any("90 days" in n or "treat" in n for n in week.ramp.notes)


def test_a_session_today_leaves_the_plan_once_an_activity_of_its_sport_is_on_record():
    """Today's planned 90 is unmatched, but a 40-minute run is on record today: today is the
    executed side's, so the 90 is not counted on top of it."""
    plan = [_week("2026-W27", {"wed": 90}), _week("2026-W28", {"sat": 50})]
    row = _run_row(_week_of(_audit(["2026-W28"], plan, activities=[_run(TODAY, 40)]), "2026-W28"))
    assert (row.baseline_weekly_minutes_28d, row.longest_planned_minutes_30d) == (10.0, None)
    assert row.baseline_planned_days == 4


def test_planned_days_are_per_sport():
    """A swim planned today adds today to the swim's planned days, not the run's."""
    plan = [_dated_week("2026-W27", {TODAY: 45}, sport="swim"), _week("2026-W28", {"sat": 50})]
    week = _week_of(_audit(["2026-W28"], plan, activities=[_run(dt.date(2026, 6, 20), 50)]), "2026-W28")
    days = {s.sport: s.baseline_planned_days for s in week.ramp.sports}
    assert (days["run"], days["swim"]) == (4, 5)


def test_a_ratio_just_past_the_edge_never_prints_as_the_edge():
    plan = [_week("2026-W27", {}), _week("2026-W28", {"sat": 110.01})]
    week = _week_of(_audit(["2026-W28"], plan, activities=[_run(dt.date(2026, 6, 20), 100)]), "2026-W28")
    ((severity, message),) = _spikes(week)
    assert severity == "warning" and "is 1.11x the longest run" in message
