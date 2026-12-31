"""The dose a session write answers with, rendered from the dated audit (``traen.coach.dose``).

Pure: the audit is assembled from weeks a test hands in (as ``test_audit_projected_baseline``
does), and each week is rendered as ``put_sessions`` shows it. Facts only, the executed and the
projected kept apart (E-S137), the run spike rounded as the audit's warning (E-S07); what a write
changed, from the weeks before it and after it (item 1b, D201). Invented data.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from types import SimpleNamespace

import pytest

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit import ramp
from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.audit.dated import assemble_dated_audit
from traen.analytics.audit.models import DatedAudit, WeekAudit
from traen.analytics.audit.ramp import spike_percent
from traen.analytics.forecast.distance import MIN_RUNG_SECONDS, LapSample, SpeedBook
from traen.analytics.hr_at_pace import EasyRunSide, HrAtPace, hr_at_pace_text
from traen.analytics.latest_readings import LatestReadings, Rated, Reading
from traen.coach import dose
from traen.enums import SportType
from traen.intensity_domains import band_at, domain_bands
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import WEEKDAY_CODES, session_date, week_monday
from traen.plan.items_read import IllnessSpan
from traen.plan.my_week import OwnWeek
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import WeekFile
from traen.schemas.plan_items import parse_item

#: Wednesday of 2026-W27: the athlete's today in every case here.
TODAY = dt.date(2026, 7, 1)


def _activity(sport: str, day: dt.date, minutes: float):
    return SimpleNamespace(
        sport_type=SportType(sport), started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.timezone.utc),
        duration_minutes=minutes, load_score=float(minutes), distance_meters=None, distance_km=None,
    )


def _week(iso: str, sessions: dict[str, tuple[str, float, str]], *, percent: float = 70.0) -> WeekFile:
    """``{day: (sport, minutes, workout_type)}`` as a stored week."""
    return parse_week_text(week_yaml(iso, [
        endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, percent=percent,
                          sid=f"s_dr{iso[-2:]}{day}{sport[:2]}0")
        for day, (sport, minutes, kind) in sessions.items()
    ]))


def _audit(weeks: Sequence[str], plan: Sequence[WeekFile], *, activities: Sequence = (),
           today: dt.date = TODAY, speed_book: SpeedBook | None = None,
           anchor_staleness: dict[str, str] | None = None, own_week: OwnWeek = OwnWeek(),
           occurrences: Sequence[CommitmentOccurrence] = ()) -> DatedAudit:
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
        speed_book=(lambda: speed_book) if speed_book is not None else None, anchor_staleness=anchor_staleness,
        own_week=own_week, occurrences=occurrences,
    )


def _rendered(iso: str, plan: Sequence[WeekFile], *, activities: Sequence = (), item=None) -> tuple[WeekAudit,
                                                                                               dose.DoseWeek]:
    (week,) = _audit([iso], plan, activities=activities).weeks
    return week, dose.render_week(week, item=item, today=TODAY)


def _rows(table: str) -> dict[str, dict[str, str]]:
    head, *lines = table.split("\n")
    columns = head.split("\t")
    return {cells[0]: dict(zip(columns, cells, strict=True)) for cells in (line.split("\t") for line in lines)}


# ── executed and projected, kept apart (E-S137) ──────────────────────────────


def test_a_week_after_today_labels_its_longest_projected_and_dates_the_executed_longest():
    """An 80-minute run done ten days ago, a 100-minute run planned in the next week's window: the
    week after it reads a projected reference of 100, the planned run's day beside it, and the 80
    done, dated."""
    plan = [_week("2026-W28", {"sat": ("run", 100, "long")}), _week("2026-W29", {"sun": ("run", 110, "long")})]
    week, shown = _rendered("2026-W29", plan, activities=[_activity("run", TODAY - dt.timedelta(days=10), 80)])
    run = _rows(shown.sports)["run"]
    assert run["longest_30d_min"] == "100 projected (planned 2026-07-11); 80 done 2026-06-21"
    assert run["avg_week_min_28d"].endswith(" projected")
    # Planned minus the average shown beside it, whose cell says projected; the difference says it no more.
    average = int(run["avg_week_min_28d"].split()[0])
    assert run["vs_avg_28d_min"] == f"{110 - average:+d}"
    # The days of the week's own baseline read from the plan, never the sessions planned ahead (D274).
    assert " · baseline projected: 11 of its 28d planned · " in shown.week
    # The projected reference holds a run still only planned, so the longest done stands beside it; the
    # reference's minutes and days are the run row's, said there once.
    assert shown.run_spike == "by minutes: 10 % over the 30d longest, projected; 38 % over the longest done"
    # Only an executed value is called done; the previous week, wholly after today, is planned.
    assert run["prev_week_min"] == "100 planned"
    assert run["vs_prev_week_min"] == "+10"


def test_next_week_read_on_a_sunday_reads_executed():
    """On Sunday the next week's 28 days end today, so none of them is planned (``planned_days``
    0): nothing reads projected (production's first read-back, 2026-11-29)."""
    sunday = dt.date(2026, 7, 5)
    plan = [_week("2026-W28", {"sat": ("run", 90, "long")})]
    (week,) = _audit(["2026-W28"], plan, activities=[_activity("run", dt.date(2026, 6, 20), 80)], today=sunday).weeks
    assert {r.baseline_planned_days for r in week.ramp.sports} == {0}
    shown = dose.render_week(week, item=None, today=sunday)
    run = _rows(shown.sports)["run"]
    assert " · baseline done · " in shown.week
    assert run["longest_30d_min"] == "80 done 2026-06-20"
    assert "projected" not in shown.sports and "projected" not in (shown.run_spike or "")


def test_a_week_holding_today_reads_an_executed_baseline():
    plan = [_week("2026-W27", {"sat": ("run", 60, "easy")})]
    _, shown = _rendered("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 20), 70)])
    run = _rows(shown.sports)["run"]
    assert " · baseline done · " in shown.week
    assert run["longest_30d_min"] == "70 done 2026-06-20"
    assert "projected" not in shown.sports
    assert run["vs_avg_28d_min"] == f"{60 - int(run['avg_week_min_28d']):+d}"


# ── the run spike: one percentage, rounded as the audit's warning (E-S07) ─────


@pytest.mark.parametrize("planned, shown, warning", [
    (95, "19 %", "1.19x"),
    (88, "10 %", None),  # the inclusive edge: no warning, and 10 %
    (88.01, "11 %", "1.11x"),
])
def test_the_run_spike_is_the_percent_the_audits_warning_rounds_up(planned, shown, warning):
    plan = [_week("2026-W27", {"sat": ("run", planned, "long")})]
    week, out = _rendered("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 20), 80)])
    assert out.run_spike == f"by minutes: {shown} over the 30d longest"
    assert _rows(out.sports)["run"]["longest_30d_min"] == "80 done 2026-06-20"
    assert spike_percent(planned, 80) - 100 == int(shown.split()[0])
    spikes = [f.message for f in week.flags if f.code == "LONG_RUN_SPIKE"]
    if warning is None:
        assert spikes == []
    else:
        (message,) = spikes
        assert f"is {warning} the longest run" in message


@pytest.mark.parametrize("planned, shown", [
    (60, "25 % under"),
    (79.9, "1 % under"),  # rounded up either side: a run just short never reads equal
    (80, "equals"),
    (80.1, "1 % over"),
])
def test_the_word_comes_from_the_comparison_and_the_number_has_no_sign(planned, shown):
    plan = [_week("2026-W27", {"sat": ("run", planned, "long")})]
    _, out = _rendered("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 20), 80)])
    assert out.run_spike == f"by minutes: {shown} the 30d longest"


# ── the run spike by distance beside the minutes (E-S210, WORKLOG D229) ──────


def _book(seconds: float = 3000) -> SpeedBook:
    """Easy laps at 3.0 m/s (0.75 of threshold, endurance on the default zones) over 90 days."""
    label = band_at(domain_bands(DEFAULT_REFERENCE_FOR_SPORT["run"], {}), 0.75).label
    return SpeedBook(laps={"run": [LapSample(seconds=seconds, speed=3.0, fraction=0.75, label=label)]},
                     window_days={"run": 90})


def _ran(day: dt.date, minutes: float, km: float | None):
    run = _activity("run", day, minutes)
    run.distance_km = km
    return run


def _in_basis_order(minutes: str, distance: str) -> str:
    """The run spike's two parts, the flag's basis first (``constants.LONG_RUN_SPIKE_BASIS``, read where the flag
    reads it)."""
    return "; ".join([minutes, distance] if ramp.LONG_RUN_SPIKE_BASIS == "minutes" else [distance, minutes])


def _spike_with_book(book: SpeedBook, activities: Sequence) -> str | None:
    plan = [_week("2026-W27", {"sat": ("run", 95, "long")})]
    (week,) = _audit(["2026-W27"], plan, activities=activities, speed_book=book).weeks
    return dose.render_week(week, item=None, today=TODAY).run_spike


@pytest.mark.parametrize("basis", ["minutes", "distance"])
def test_the_run_spike_prints_the_distance_basis_beside_the_minutes(monkeypatch, basis):
    """95 min at the easy laps' 3.0 m/s is 17.1 km against the 14.0 km run on 2026-06-20; the recording
    with no distance is counted. The flag's basis (``constants.LONG_RUN_SPIKE_BASIS``) comes first, so the
    switch flips the line with the flag."""
    monkeypatch.setattr(ramp, "LONG_RUN_SPIKE_BASIS", basis)
    minutes = "by minutes: 19 % over the 30d longest"
    distance = ("by distance: est. 17.1 km (laps of its label, 90d), 23 % over 14.0 km done 2026-06-20; 1 run "
                "in the 30 days with no distance")
    shown = _spike_with_book(_book(), [_ran(dt.date(2026, 6, 20), 80, 14.0), _ran(dt.date(2026, 6, 25), 40, None)])
    assert shown == _in_basis_order(minutes, distance)
    assert shown.startswith(f"by {basis}: ")


@pytest.mark.parametrize("basis", ["minutes", "distance"])
def test_a_run_with_no_estimate_says_which_and_why(monkeypatch, basis):
    """With a side unread the flag compares minutes on either basis, so the minutes come first."""
    monkeypatch.setattr(ramp, "LONG_RUN_SPIKE_BASIS", basis)
    shown = _spike_with_book(_book(MIN_RUNG_SECONDS - 1), [_ran(dt.date(2026, 6, 20), 80, 14.0)])
    assert shown == ("by minutes: 19 % over the 30d longest; "
                     "by distance: no estimate for the 2026-07-04 run (too few laps)")
    # With no recorded distance either, the missing estimate alone says why nothing is compared.
    shown = _spike_with_book(_book(MIN_RUNG_SECONDS - 1), [_ran(dt.date(2026, 6, 20), 80, None)])
    assert shown == ("by minutes: 19 % over the 30d longest; by distance: no estimate for the 2026-07-04 run "
                     "(too few laps)")


@pytest.mark.parametrize("basis", ["minutes", "distance"])
def test_no_recorded_distance_in_the_30_days_is_said(monkeypatch, basis):
    monkeypatch.setattr(ramp, "LONG_RUN_SPIKE_BASIS", basis)
    shown = _spike_with_book(_book(), [_ran(dt.date(2026, 6, 20), 80, None)])
    assert shown == ("by minutes: 19 % over the 30d longest; by distance: est. 17.1 km (laps of its label, "
                     "90d); no run in the 30 days before the week recorded a distance")


def test_no_run_in_the_30_days_prints_the_planned_run_and_its_estimate_or_why_it_has_none():
    assert _spike_with_book(_book(), []) == (
        "longest planned run 95 min, est. 17.1 km (laps of its label, 90d); no run in the 30 days before the week")
    assert _spike_with_book(_book(MIN_RUNG_SECONDS - 1), []) == (
        "longest planned run 95 min, no estimate for the 2026-07-04 run (too few laps); no run in the 30 days before "
        "the week")


# ── the audit's flags on each week (WORKLOG D231) ────────────────────────────


def _flagged_week(*, activities: Sequence = (), anchor_staleness: dict[str, str] | None = None) -> WeekAudit:
    """Two easy runs at 105 % of threshold pace (mismatched) and a 95-minute long run."""
    plan = [parse_week_text(week_yaml("2026-W27", [
        endurance_session(sport="run", day="tue", minutes=50, workout_type="easy", percent=105, sid="s_drflag0001"),
        endurance_session(sport="run", day="thu", minutes=50, workout_type="easy", percent=105, sid="s_drflag0002"),
        endurance_session(sport="run", day="sat", minutes=95, workout_type="long", sid="s_drflag0003"),
    ]))]
    (week,) = _audit(["2026-W27"], plan, activities=activities, anchor_staleness=anchor_staleness).weeks
    return week


def test_audit_flags_name_each_warning_code_once_with_its_sessions_dates():
    week = _flagged_week(activities=[_activity("run", dt.date(2026, 6, 20), 80)],
                         anchor_staleness={"threshold_pace": "stale"})
    assert dose.render_week(week, item=None, today=TODAY).audit_flags == (
        "LONG_RUN_SPIKE 2026-07-04 · WORKOUT_TYPE_MISMATCH 2026-06-30, 2026-07-02 · STALE_ANCHOR_TARGETS "
        "2026-06-30, 2026-07-02, 2026-07-04")


def test_audit_flags_leave_an_info_out_and_say_none_when_nothing_warns():
    """No run in the 30 days: the spike is an info (no reference), not in the line."""
    week = _flagged_week()
    assert [(f.code, f.severity) for f in week.flags if f.code == "LONG_RUN_SPIKE"] == [("LONG_RUN_SPIKE", "info")]
    assert dose.render_week(week, item=None, today=TODAY).audit_flags == (
        "WORKOUT_TYPE_MISMATCH 2026-06-30, 2026-07-02")
    plan = [_week("2026-W27", {"sat": ("run", 60, "long")})]
    (quiet,) = _audit(["2026-W27"], plan, activities=[_activity("run", dt.date(2026, 6, 20), 80)]).weeks
    assert dose.render_week(quiet, item=None, today=TODAY).audit_flags == "none"


def test_bike_and_swim_show_the_longest_pair_and_no_percentage():
    plan = [_week("2026-W27", {"thu": ("bike", 150, "endurance"), "fri": ("swim", 60, "aerobic_endurance")})]
    _, shown = _rendered("2026-W27", plan, activities=[
        _activity("bike", dt.date(2026, 6, 21), 120), _activity("swim", dt.date(2026, 6, 23), 45)])
    rows = _rows(shown.sports)
    assert (rows["bike"]["longest_planned_min"], rows["bike"]["longest_30d_min"]) == ("150", "120 done 2026-06-21")
    assert (rows["swim"]["longest_planned_min"], rows["swim"]["longest_30d_min"]) == ("60", "45 done 2026-06-23")
    assert shown.run_spike is None
    assert "%" not in shown.sports
    # A swim's load is the flat rate, named (E-S100).
    assert rows["swim"]["planned_load"].endswith("(flat)")


# ── intensity, two ways (E-S188) ─────────────────────────────────────────────


def test_three_sweet_spot_rides_list_no_hard_session_and_three_quality_ones():
    plan = [_week("2026-W27", {d: ("bike", 75, "sweet_spot") for d in ("tue", "thu", "sat")}, percent=90.0)]
    week, shown = _rendered("2026-W27", plan)
    assert (week.recovery.hard_count_total, week.recovery.quality_count_total) == (0, 3)
    assert shown.hard == (
        "none · quality, not hard: bike 2026-06-30 sweet_spot, bike 2026-07-02 sweet_spot, bike 2026-07-04 sweet_spot "
        "· seam: no session planned the week before"
    )
    assert shown.planned_time_in_zone.startswith("bike mid 225 min")


def test_the_minutes_by_rpe_or_open_default_and_unresolved_are_left_out_at_zero():
    """Said where they hold minutes, as the rest days' counts are; a zero is not printed twice a week."""
    def week(fallback: float, unresolved: float) -> SimpleNamespace:
        bike = SimpleNamespace(sport="bike", low_minutes=60.0, mid_minutes=0.0, high_minutes=0.0,
                               fallback_minutes=fallback, unresolved_minutes=unresolved)
        return SimpleNamespace(distribution=SimpleNamespace(sports=[bike]))

    assert dose._intensity_text(week(0.0, 0.4)) == "bike low 60 min"
    assert dose._intensity_text(week(30.0, 0.0)) == "bike low 60 min; 30 min by RPE or open default"
    assert dose._intensity_text(week(30.0, 15.0)) == "bike low 60 min; 30 min by RPE or open default; 15 min unresolved"


def test_the_brief_says_the_sports_columns_once_and_the_write_answer_in_each_week():
    """The brief's later week prints its rows under the first week's column names (``dose_lines``), and each
    week's ``prev_week_min`` basis once, on its label (WORKLOG D237): one basis a week, so the word said once is
    the word each cell carries in a session write's answer, which keeps each week's table whole."""
    plan = [_week("2026-W27", {"tue": ("run", 50, "easy")}), _week("2026-W28", {"sat": ("run", 70, "long")})]
    audit = _audit(["2026-W27", "2026-W28"], plan, activities=[_activity("run", dt.date(2026, 6, 23), 50)])
    weeks = [dose.render_week(w, item=None, today=TODAY) for w in audit.weeks]
    state = dose.DoseState(goal="no open goal", phase="no phase holds today", absorbed_28d="none",
                           time_in_zone_28d="none", anchors="none", deviations_28d="none", latest="none")
    lines = dose.dose_lines(dose.Dose(state=state, weeks=weeks), names={"2026-W27": "this week"})
    header = "\t".join(dose.SPORT_COLUMNS)
    assert all(w.sports.startswith(header + "\n") for w in weeks)
    assert [w.prev_week_basis for w in weeks] == ["done", "done+planned"]
    assert _rows(weeks[0].sports)["run"]["prev_week_min"] == "50 done"
    assert _rows(weeks[1].sports)["run"]["prev_week_min"] == "0 done+planned"
    assert "prev_week_basis" not in repr(weeks[0].model_dump())
    assert lines.count(header) == 1 and lines[lines.index(header) - 1] == "sports (prev week done):"
    assert lines[lines.index(header) + 1].split("\t")[4] == "50"
    at = lines.index("sports (columns above, prev week done+planned):")
    assert lines[at - 1].startswith("2026-W28: ") and lines[at + 1].split("\t")[4] == "0"
    assert lines[at + 1].split("\t")[6] == "12 projected"  # another column's basis word stays in its cell


def test_the_brief_leaves_a_week_whose_previous_week_holds_nothing_unlabelled():
    """No cell carries a basis (each ``-``: no sport the week plans was done or planned the week before), so
    the label says none (:func:`dose._basis_once`)."""
    sports = "\t".join(dose.SPORT_COLUMNS) + "\n" + "\t".join(["run", "1", "50", "41 (pace)", "-", "-", "-", "-", "50",
                                                             "-"])
    assert dose._basis_once(sports, "done") == (sports, None)
    assert dose._basis_once(sports, None) == (sports, None)
    assert dose._basis_once("none", "done") == ("none", None)


def test_the_brief_says_what_the_flat_rate_swims_and_the_days_in_a_row_count_on_the_first_week_to_print_it():
    """The streak's scope and the flat-rate swims' qualifier said once (WORKLOG D235): the streak's on the first
    week, which always prints it; the qualifier on the first week whose swims print it, so a later week's flat
    rate is never left without it. A write's answer keeps each week whole."""
    plan = [_week("2026-W27", {"tue": ("run", 50, "easy")}), _week("2026-W28", {"sat": ("run", 70, "long")}),
            _week("2026-W29", {"sat": ("run", 70, "long")})]
    audit = _audit(["2026-W27", "2026-W28", "2026-W29"], plan)
    weeks = [dose.render_week(w, item=None, today=TODAY) for w in audit.weeks]
    flat = ", 1 swim on the flat rate only"
    weeks[1:] = [w.model_copy(update={"week": w.week + flat + dose.FLAT_RATE_APART}) for w in weeks[1:]]
    state = dose.DoseState(goal="no open goal", phase="no phase holds today", absorbed_28d="none",
                           time_in_zone_28d="none", anchors="none", deviations_28d="none", latest="none")
    lines = dose.dose_lines(dose.Dose(state=state, weeks=weeks))
    heads = [line for line in lines if line.startswith("2026-W")]
    assert [dose.FLAT_RATE_APART in h for h in heads] == [False, True, False]
    assert heads[2].endswith(flat)
    days = [line for line in lines if line.startswith("days: ")]
    assert [dose.STREAK_SCOPE in d for d in days] == [True, False, False]
    assert all(dose.STREAK_SCOPE in w.days[0] for w in weeks)
    assert all(dose.FLAT_RATE_APART in w.week for w in weeks[1:])


def test_the_brief_says_the_day_lines_unit_on_the_first_week_with_a_total():
    """A week with nothing planned prints no day's total, so no unit: the next week's first total says it, and a
    later week's are left without it (D274's review). A write's answer keeps each week whole."""
    plan = [_week("2026-W28", {"sat": ("run", 70, "long"), "sun": ("bike", 60, "endurance")}),
            _week("2026-W29", {"sat": ("run", 70, "long")})]
    audit = _audit(["2026-W27", "2026-W28", "2026-W29"], plan)
    weeks = [dose.render_week(w, item=None, today=TODAY) for w in audit.weeks]
    assert [sum(dose.DAY_UNIT + ", load " in day for day in w.days) for w in weeks] == [0, 1, 1]
    state = dose.DoseState(goal="no open goal", phase="no phase holds today", absorbed_28d="none",
                           time_in_zone_28d="none", anchors="none", deviations_28d="none", latest="none")
    lines = dose.dose_lines(dose.Dose(state=state, weeks=weeks))
    totals = [line for line in lines if " = " in line and ", load " in line]
    assert totals == ["Sat 2026-07-11 run 70 easy long = 70 min, load 57", "Sun 2026-07-12 bike 60 easy = 60, load 49",
                      "Sat 2026-07-18 run 70 easy long = 70, load 57"]


# ── a day outside the athlete's own week (E-S342, E-S343) ─────────────────────


def _time(**minutes: int) -> object:
    return parse_item({"kind": "schedule", "status": "standing", "schedule_type": "time", "day_minutes": minutes})


CLUB = parse_item({"kind": "schedule", "status": "standing", "schedule_type": "fixed", "title": "Rowing club",
                   "weekday": "fri", "sport": "other", "minutes": 75})
CABIN = parse_item({"kind": "schedule", "status": "standing", "schedule_type": "dates", "title": "Cabin week",
                    "starts_on": "2026-07-05", "ends_on": "2026-07-12", "minutes": 45})


def test_a_day_outside_the_athletes_own_week_says_so_last_on_its_line():
    """Wednesday is today: the two numbers compared stand apart from the day's own, which count the ride to work too.
    Friday counts a club night nobody planned, by name; Saturday's sport is closed; Sunday is over the trip's own time.
    Monday is past, and Thursday is within its time, so neither says a thing."""
    plan = [_week("2026-W27", {
        "mon": ("run", 90, "easy"), "wed": ("run", 80, "easy"), "thu": ("run", 60, "easy"), "fri": ("run", 40, "easy"),
        "sat": ("swim", 45, "aerobic_endurance"), "sun": ("run", 60, "easy")})]
    commute = CommitmentOccurrence(label="Ride to the office", sport="bike", day=TODAY, ordinal=1, load_basis="none",
                                   duration_minutes=40, consumes_availability=False)
    own_week = OwnWeek([_time(**dict.fromkeys(WEEKDAY_CODES, 61)), CLUB, CABIN], {dt.date(2026, 7, 4): ["swim"]})
    (week,) = _audit(["2026-W27"], plan, own_week=own_week, occurrences=[commute]).weeks
    said = {line.split()[0]: line.partition(" · counts ")[2] or line.partition(" · swim is ")[2]
            for line in dose.day_lines(week)[1:]}
    assert said == {
        "Mon": "", "Tue": "", "Wed": "80 min, over the athlete's usual 61 min", "Thu": "",
        "Fri": "115 min with Rowing club 75 not planned, over the athlete's usual 61 min",
        "Sat": "closed to the athlete", "Sun": "60 min, over the 45 min of Cabin week"}
    wednesday = next(line for line in dose.day_lines(week) if line.startswith("Wed"))
    assert " = 120, load " in wednesday, "the day's own minutes hold the ride to work"


def test_a_session_of_unknown_length_makes_the_count_the_least_it_can_be():
    week = _week("2026-W27", {"fri": ("run", 80, "easy")})
    untimed = week.sessions[0].model_copy(deep=True, update={"id": "s_drunknown01"})
    untimed.prescription.general_info.estimated_duration_minutes = None
    week.sessions.append(untimed)
    (audited,) = _audit(["2026-W27"], [week], own_week=OwnWeek([_time(fri=60)])).weeks
    assert dose.day_lines(audited)[5].endswith(" · counts ≥80 min, over the athlete's usual 60 min")


@pytest.mark.parametrize("entries", [
    [_time(**dict.fromkeys(WEEKDAY_CODES, 240))], [_time(**dict.fromkeys(WEEKDAY_CODES, 0))], [CLUB]],
    ids=["four hours a day", "no time", "a club night"])
def test_the_athletes_own_week_moves_no_load_no_minute_and_quiets_no_warning(entries):
    """More time is no reason a longer run is safe (E-S07), and a club night nobody planned is no training yet: the
    week reads the same but for its days outside, the running spike and the rehab-only rest day among it (E-S207)."""
    plan = [_week("2026-W28", {"tue": ("run", 40, "easy"), "sat": ("run", 100, "long")})]
    plan[0].sessions.append(parse_week_text(week_yaml("2026-W28", [
        strength_session(day="fri", minutes=20, workout_type="rehab", sid="s_drrehab001")])).sessions[0])
    done = [_activity("run", TODAY - dt.timedelta(days=9), 80)]
    (alone,) = _audit(["2026-W28"], plan, activities=done).weeks
    (beside,) = _audit(["2026-W28"], plan, activities=done, own_week=OwnWeek(entries)).weeks
    assert "LONG_RUN_SPIKE" in {flag.code for flag in alone.flags}
    assert alone.recovery.rest_days_rehab_only == 1
    assert beside.model_copy(update={"outside_own_week": None}) == alone
    assert alone.outside_own_week is None


def test_the_seam_is_the_previous_weeks_last_hard_session():
    prev = _week("2026-W26", {"tue": ("run", 50, "vo2max"), "sat": ("run", 45, "threshold")}, percent=105.0)
    plan = [prev, _week("2026-W27", {"tue": ("run", 50, "threshold")}, percent=105.0)]
    _, shown = _rendered("2026-W27", plan)
    assert shown.hard == "run 2026-06-30 threshold · quality, not hard: none · seam: run 2026-06-27 threshold"


# ── the difference columns: subtraction, never a ratio (E-S193, E-S20, E-S35) ──


@pytest.mark.parametrize("planned, prev, shown", [(60.4, 59.6, "0"), (60.5, 59.5, "0"), (75.2, 59.8, "+15")])
def test_a_difference_is_the_whole_figures_shown_beside_it_subtracted(planned, prev, shown):
    """60.4 against 59.6 prints 60 and 60, so 0, never a +1 the figures beside it do not show; the
    rounding is the one ``_n`` prints (half to even: 60.5 is 60, 59.5 is 60)."""
    row = SimpleNamespace(planned_minutes=planned, prev_week_done_minutes=prev, baseline_weekly_minutes_28d=prev,
                          baseline_planned_days=0, session_count=1, commitment_occurrence_count=0,
                          commitment_minutes=0.0, planned_tss=1.0, planned_load_by_basis={},
                          longest_planned_minutes=planned, longest_minutes_30d=None,
                          longest_executed_minutes_30d=None, longest_executed_day_30d=None, sport="run")
    out = dose._sport_row(row, prev_basis="done")
    assert (out["vs_prev_week_min"], out["vs_avg_28d_min"]) == (shown, shown)
    assert out["prev_week_min"].endswith(" done")
    assert int(out["planned_min"]) - int(out["prev_week_min"].split()[0]) == int(shown)


def test_the_tables_differences_carry_no_percentage_and_sit_beside_their_figures():
    plan = [_week("2026-W26", {"tue": ("run", 40, "easy"), "thu": ("bike", 60, "endurance")}),
            _week("2026-W27", {"tue": ("run", 50, "easy"), "thu": ("bike", 90, "endurance")})]
    _, shown = _rendered("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 23), 40)])
    head = shown.sports.split("\n")[0].split("\t")
    assert head.index("vs_prev_week_min") == head.index("prev_week_min") + 1
    assert head.index("vs_avg_28d_min") == head.index("avg_week_min_28d") + 1
    assert "%" not in shown.sports
    rows = _rows(shown.sports)
    # The figure says its basis; the difference beside it does not repeat it.
    assert (rows["run"]["prev_week_min"], rows["run"]["vs_prev_week_min"]) == ("40 done", "+10")


# ── what the write changed (item 1b, D201) ───────────────────────────────────


def _session(sport: str, day: str, minutes: float, kind: str, sid: str, percent: float = 70.0,
             structure: str | None = None) -> str:
    return endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, sid=sid, percent=percent,
                             structure_yaml=structure)


def _weekfile(iso: str, *sessions: str) -> WeekFile:
    return parse_week_text(week_yaml(iso, list(sessions)))


def _changed(weeks: Sequence[str], before: Sequence[WeekFile], after: Sequence[WeekFile],
             touched: set[tuple[str, str]], *, activities: Sequence = (), places=None) -> list[str]:
    """``changed`` between the plan before a write and after it, on one history."""
    was = {w.iso_week: w for w in _audit(weeks, before, activities=activities).weeks}
    now = {w.iso_week: w for w in _audit(weeks, after, activities=activities).weeks}
    return dose.changed_lines(was, now, touched, places=places)


@pytest.mark.parametrize("planned, shown", [(88, "13 % under → 10 % over"), (88.01, "13 % under → 11 % over")])
def test_the_run_spike_before_and_after_is_in_the_spikes_own_words(planned, shown):
    """The 30-day longest is 80 min, executed, and the week's longest run goes from 70 to 88: 13 % under
    before, 10 % over after, rounded up as the audit's warning is, so 88.01 is 11 % (E-S07)."""
    sid = "s_drchg00001"
    before = [_weekfile("2026-W27", _session("run", "sat", 70, "long", sid))]
    after = [_weekfile("2026-W27", _session("run", "sat", planned, "long", sid))]
    # Same day, nothing hard: nothing on the week's line differs, so the week has no line.
    sport, spike, later = _changed(["2026-W27"], before, after, {("2026-W27", "run")},
                                   activities=[_activity("run", dt.date(2026, 6, 20), 80)])
    assert sport.startswith("2026-W27 run: planned 70 → 88 min (+18) · sessions 1 → 1 · longest 70 → 88 min")
    assert spike == f"2026-W27 run spike: {shown} the 30d longest, by minutes"
    assert later == dose.LATER_WEEKS


def test_a_projected_reference_is_labelled_projected_on_each_side():
    """A week after today: its 30-day window holds a planned 100-min run, the longest done is 80, and
    the week's longest run goes from 90 to 110. Each side reads against the projected 100 (E-S137)."""
    sid = "s_drchg00010"
    planned = _session("run", "sat", 100, "long", "s_drchg00011")
    before = [_weekfile("2026-W28", planned), _weekfile("2026-W29", _session("run", "sun", 90, "long", sid))]
    after = [_weekfile("2026-W28", planned), _weekfile("2026-W29", _session("run", "sun", 110, "long", sid))]
    lines = _changed(["2026-W29"], before, after, {("2026-W29", "run")},
                     activities=[_activity("run", TODAY - dt.timedelta(days=10), 80)])
    assert lines[1] == ("2026-W29 run spike: 10 % under the 30d longest, projected → 10 % over the 30d "
                        "longest, projected, by minutes")


def test_an_easy_run_turned_into_threshold_work_shows_though_the_minutes_do_not_move():
    """Same day, same 50 minutes: the high minutes and the hard session change (E-S188)."""
    sid = "s_drchg00002"
    before = [_weekfile("2026-W27", _session("run", "tue", 50, "easy", sid, percent=70.0))]
    after = [_weekfile("2026-W27", _session("run", "tue", 50, "threshold", sid, percent=105.0))]
    sport, week, later = _changed(["2026-W27"], before, after, {("2026-W27", "run")})
    assert sport.startswith("2026-W27 run: planned 50 → 50 min (0) · sessions 1 → 1 · longest 50 → 50 min · ")
    assert "high 0 → 50 min" in sport and "low 50 → 0 min" in sport
    # The rest days, the streak and how far apart the hard sessions are read as before, so they are left out.
    assert week == "2026-W27: hard added run 2026-06-30 threshold"


def test_an_intensity_only_write_still_says_what_later_weeks_are_measured_against_can_move():
    """No minute moves, yet the seam and what later weeks are measured against can (D201)."""
    sid = "s_drchg00012"
    before = [_weekfile("2026-W27", _session("run", "sun", 50, "easy", sid, percent=70.0))]
    after = [_weekfile("2026-W27", _session("run", "sun", 50, "threshold", sid, percent=105.0))]
    *_, later = _changed(["2026-W27"], before, after, {("2026-W27", "run")})
    assert later == dose.LATER_WEEKS
    assert "can move with this write" in later and "the seam" in later and "the 28-day average" in later


def test_minutes_that_stop_resolving_show_as_unresolved():
    """An easy run with a structure becomes one with none, at the same 50 minutes (E-S188)."""
    sid = "s_drchg00013"
    before = [_weekfile("2026-W27", _session("run", "tue", 50, "easy", sid))]
    after = [_weekfile("2026-W27", _session("run", "tue", 50, "easy", sid, structure="        []\n"))]
    sport, *_ = _changed(["2026-W27"], before, after, {("2026-W27", "run")})
    assert sport.endswith("· low 50 → 0 min · unresolved 0 → 50 min")


def test_a_longest_run_with_nothing_to_measure_it_against_says_so():
    """No run in the 30 days before, and a first 75-minute run: the return from a break is the fact."""
    sid = "s_drchg00014"
    before = [_weekfile("2026-W27", _session("bike", "thu", 60, "endurance", "s_drchg00015"))]
    after = [_weekfile("2026-W27", _session("bike", "thu", 60, "endurance", "s_drchg00015"),
                       _session("run", "sat", 75, "long", sid))]
    sport, spike, week, _later = _changed(["2026-W27"], before, after, {("2026-W27", "run")})
    assert "longest none → 75 min" in sport
    assert spike == "2026-W27 run spike: no run in the 30 days before the week"
    assert week == "2026-W27: planned rest days 6 → 5"


def test_a_move_that_puts_two_hard_days_side_by_side_shows_in_hard_and_rest_not_in_minutes():
    """Thursday's threshold run moves to Wednesday, the day after Tuesday's, done: no minute moves, the
    hard session, how far apart the hard sessions are and the run of training days do (E-S22)."""
    tue, thu = _session("run", "tue", 50, "threshold", "s_drchg00003", 105.0), "s_drchg00004"
    before = [_weekfile("2026-W27", tue, _session("run", "thu", 40, "threshold", thu, 105.0))]
    after = [_weekfile("2026-W27", tue, _session("run", "wed", 40, "threshold", thu, 105.0))]
    sport, week, _later = _changed(["2026-W27"], before, after, {("2026-W27", "run")},
                                   activities=[_activity("run", dt.date(2026, 6, 30), 50)])
    assert sport == "2026-W27 run: planned 90 → 90 min (0) · sessions 2 → 2 · longest 50 → 50 min"
    # Tue → Thu is 2 days apart, Tue → Wed 1.
    assert week == ("2026-W27: hard moved run 2026-07-02 → 2026-07-01 threshold · hard sessions, fewest days apart "
                    "(seam included) 2 → 1 · training days in a row 1 → 2")


def test_a_hard_day_moved_next_to_another_shows_in_the_days_apart_though_the_streak_does_not_move():
    """Every day of the week trained, hard on Tuesday and Friday: Friday's hard session moves to
    Wednesday, Friday's easy run stays. The fewest days apart read 3 → 1; the streak, 7 → 7,
    and the rest days read as before, so they are left out."""
    easy = [_session("run", day, 30, "easy", f"s_drchgdy{day}") for day in ("mon", "wed", "thu", "fri", "sat", "sun")]
    tue = _session("run", "tue", 50, "threshold", "s_drchg00016", 105.0)
    hard = "s_drchg00017"
    before = [_weekfile("2026-W27", tue, *easy, _session("bike", "fri", 60, "threshold", hard, 105.0))]
    after = [_weekfile("2026-W27", tue, *easy, _session("bike", "wed", 60, "threshold", hard, 105.0))]
    *_sports, week, _later = _changed(["2026-W27"], before, after, {("2026-W27", "bike")})
    assert "hard sessions, fewest days apart (seam included) 3 → 1" in week
    assert "training days in a row" not in week and "rest days" not in week
    assert week == ("2026-W27: hard moved bike 2026-07-03 → 2026-07-01 threshold · hard sessions, fewest days apart "
                    "(seam included) 3 → 1")


def test_a_move_across_weeks_counts_in_both_weeks():
    """A sweet-spot ride moves from this week's Thursday to next week's Tuesday: each week has its
    line, and each names the move."""
    ride = "s_drchg00005"
    easy = _session("run", "tue", 40, "easy", "s_drchg00006")
    before = [_weekfile("2026-W27", easy, _session("bike", "thu", 75, "sweet_spot", ride, 90.0)),
              _weekfile("2026-W28", _session("run", "sat", 60, "long", "s_drchg00007"))]
    after = [_weekfile("2026-W27", easy),
             _weekfile("2026-W28", _session("bike", "tue", 75, "sweet_spot", ride, 90.0),
                       _session("run", "sat", 60, "long", "s_drchg00007"))]
    lines = _changed(["2026-W27", "2026-W28"], before, after, {("2026-W27", "bike"), ("2026-W28", "bike")})
    this_bike, this_week, next_bike, next_week, later = lines
    assert this_bike.startswith("2026-W27 bike: planned 75 → 0 min (-75) · sessions 1 → 0 · longest 75 min → none")
    assert next_bike.startswith("2026-W28 bike: planned 0 → 75 min (+75) · sessions 0 → 1 · longest none → 75 min")
    moved = "quality (not hard) moved bike 2026-07-02 → 2026-07-07 sweet_spot"
    # Tuesday's run, before today, was not recorded: the ride was the week's one training day.
    assert this_week == f"2026-W27: {moved} · planned rest days 5 → 6 · training days in a row 1 → 0"
    assert next_week == f"2026-W28: {moved} · planned rest days 6 → 5"
    assert later == dose.LATER_WEEKS


def test_a_session_moved_to_a_week_not_shown_reads_moved_never_removed():
    """A hard run moves from this week to one five weeks on, which the answer does not show: this week's
    line says where it went, and the week is named on its own line."""
    sid, gone = "s_drchg00018", dt.date(2026, 8, 4)
    before = [_weekfile("2026-W27", _session("run", "tue", 50, "threshold", sid, 105.0))]
    after = [_weekfile("2026-W27")]
    places = {sid: (("2026-W27", dt.date(2026, 6, 30)), ("2026-W32", gone))}
    *_sport, week, also, later = _changed(["2026-W27"], before, after, {("2026-W27", "run")}, places=places)
    assert week.startswith("2026-W27: hard moved run 2026-06-30 threshold to 2026-08-04, not shown · ")
    assert "removed" not in week
    assert also == "also changed, not shown: 2026-W32; plan_audit reads them"
    assert later == dose.LATER_WEEKS


def test_changed_names_only_the_sports_the_write_touched_and_no_load():
    """The bike is untouched, so it has no line, and a touched sport with no row on either side has
    none either; nothing in ``changed`` is load (D201)."""
    run = "s_drchg00008"
    ride = _session("bike", "thu", 90, "endurance", "s_drchg00009")
    before = [_weekfile("2026-W27", ride, _session("run", "tue", 40, "easy", run))]
    after = [_weekfile("2026-W27", ride, _session("run", "tue", 55, "easy", run))]
    lines = _changed(["2026-W27"], before, after, {("2026-W27", "run"), ("2026-W27", "swim")})
    assert [line.split(":")[0] for line in lines] == ["2026-W27 run", "2026-W27 run spike", "later weeks"]
    text = " ".join(lines).lower()
    for word in ("load", "tss", "ratio", "risk", "should", "warning", "consider"):
        assert word not in text, word


# ── the estimate line says what it counts ────────────────────────────────────


def test_the_estimates_count_strength_by_reason_and_name_the_flat_rate_swims_apart():
    week_file = parse_week_text(week_yaml("2026-W27", [
        strength_session(day="tue", minutes=40, workout_type="lower", sid="s_drest00001"),
        endurance_session(sport="swim", day="thu", minutes=45, workout_type="aerobic_endurance", percent=70.0,
                          sid="s_drest00002"),
    ]))
    _, shown = _rendered("2026-W27", [week_file])
    assert shown.week.endswith(
        " · load at low confidence: 1 of 2 sessions (coarse_strength 1), 1 swim on the flat rate only, not in that "
        "count")


def test_one_session_reads_in_the_singular_with_its_reason():
    """No pace anchor here (``profile={}``), so the run's pace target cannot be read."""
    _, shown = _rendered("2026-W27", [_week("2026-W27", {"sat": ("run", 60, "easy")})])
    assert shown.week.endswith(" · load at low confidence: 1 of 1 session (anchor_unusable 1)")


# ── the previous week as done ────────────────────────────────────────────────


def test_an_unplanned_previous_week_the_athlete_ran_in_shows_its_done_minutes_not_unknown():
    """W26 holds no stored session, so the audit's planned previous week is unknown (BH-87); the
    dose shows what was run in it."""
    plan = [_week("2026-W27", {"sat": ("run", 60, "easy")})]
    week, shown = _rendered("2026-W27", plan, activities=[
        _activity("run", dt.date(2026, 6, 23), 50), _activity("run", dt.date(2026, 6, 27), 40)])
    run = next(r for r in week.ramp.sports if r.sport == "run")
    assert run.prev_week_minutes is None and week.ramp.prev_week_total_minutes is None
    assert _rows(shown.sports)["run"]["prev_week_min"] == "90 done"
    assert _rows(shown.sports)["run"]["vs_prev_week_min"] == "-30"


def test_the_fields_the_dose_reads_stay_out_of_plan_audits_answer():
    plan = [_week("2026-W27", {"sat": ("run", 60, "easy"), "thu": ("bike", 75, "sweet_spot")}, percent=90.0)]
    report = _audit(["2026-W27"], plan, activities=[_activity("run", dt.date(2026, 6, 23), 50)])
    dumped = report.model_dump(mode="json", exclude_none=True)
    text = repr(dumped)
    for field in ("longest_executed_day_30d", "prev_week_done_minutes", "planned_load_by_basis", "prev_week_basis",
                  "low_confidence_sessions", "fallback_minutes", "quality_sessions", "'longest_minutes_30d'",
                  "min_hard_gap_days", "spike_distance", "'dates'"):
        assert field not in text, field


# ── facts only ───────────────────────────────────────────────────────────────


def test_the_week_is_numbers_and_names_never_a_verdict():
    item = parse_item({"id": "i_doseweek0001", "kind": "week", "status": "set", "week": "2026-W27", "role": "step",
                       "hours": {"min": 4, "max": 5}, "intent": "made-up intent"})
    plan = [_week("2026-W27", {"tue": ("run", 50, "easy"), "sat": ("run", 95, "long")})]
    _, shown = _rendered("2026-W27", plan, activities=[_activity("run", dt.date(2026, 6, 20), 80)], item=item)
    assert shown.week == ("i_doseweek0001 step · 4-5 h · planned 2.4 h · baseline done · load at low "
                          "confidence: 2 of 2 sessions (anchor_unusable 2)")
    # Tuesday's run was not recorded: missed, and no training day (D223). The minutes' unit is said on the
    # week's first day with a total alone (D274).
    assert shown.days == [
        "planned rest days 5 · training days in a row (done to yesterday, then planned): 1",
        "Mon 2026-06-29 rest", "Tue 2026-06-30 run 50 easy missed = 50 min, load 41", "Wed 2026-07-01 rest",
        "Thu 2026-07-02 rest", "Fri 2026-07-03 rest", "Sat 2026-07-04 run 95 easy long = 95, load 78",
        "Sun 2026-07-05 rest"]
    text = " ".join(str(v) for v in shown.model_dump().values()).lower()
    for word in ("warning", "too ", "should", "risk", "ratio", "consider", "safe", "spike check", "x the"):
        assert word not in text, word
    # The run's planned load names the bases it stands on.
    assert _rows(shown.sports)["run"]["planned_load"].endswith("(pace)")


# ── the state block ──────────────────────────────────────────────────────────


def _goal(item_id: str, on: str, priority: str, title: str):
    return parse_item({"id": item_id, "kind": "goal", "status": "planned", "title": title, "on": on,
                       "priority": priority, "target": "made-up", "role": "made-up"})


def test_the_state_names_the_next_goal_and_the_next_a_goal_when_it_is_another():
    goals = [_goal("i_dosegoal0001", "2026-06-20", "A", "Past race"), _goal("i_dosegoal0002", "2026-07-26", "B",
             "Tune-up 10k"), _goal("i_dosegoal0003", "2026-09-13", "A", "Main  race")]
    assert dose.goal_line(goals, TODAY) == (
        "i_dosegoal0002 B 2026-07-26 Tune-up 10k (3w 4d); next A: i_dosegoal0003 2026-09-13 Main race (10w 4d)")
    assert dose.goal_line(goals[2:], TODAY) == "i_dosegoal0003 A 2026-09-13 Main race (10w 4d)"
    assert dose.goal_line([], TODAY) == "no open goal ahead"


def test_the_state_counts_the_reviews_deviations_by_every_cause():
    review = parse_item({"id": "i_dosereview01", "kind": "review", "status": "written", "about": "2026-W26",
                         "on": "2026-06-29", "what_happened": "made-up", "deviations": [
                             {"cause": "fatigue", "note": "made-up"}, {"cause": "life", "note": "made-up"},
                             {"cause": "life", "note": "made-up"}]})
    assert dose.deviations_line([review]) == (
        "1 review: illness 0 · injury 0 · fatigue 1 · life 2 · choice 0 · plan_changed 0")
    # No review item written in the 28 days: the deviations are not known, never none (D274).
    assert dose.deviations_line([]) == "no review written"


def test_the_state_names_the_phase_holding_today():
    phase = parse_item({"id": "i_dosephase001", "kind": "phase", "status": "set", "title": "Build", "starts_on":
                        "2026-06-15", "ends_on": "2026-07-26", "purpose": "made-up", "rhythm": "made-up",
                        "method": {"run": "made-up"}})
    assert dose.phase_line([phase], TODAY) == "i_dosephase001 Build, to 2026-07-26"
    assert dose.phase_line([phase], dt.date(2026, 8, 1)) == "no phase holds today"


def _reading(metric: str, night: dt.date, mean_3n: float, mean: float | None, n7: int, median: float | None, n28: int,
             word: str, nights_3n: int = 3, ill: int = 0) -> Reading:
    return Reading(metric=metric, night=night, mean_3n=mean_3n, nights_3n=nights_3n, mean_7d=mean, nights_7d=n7,
                   median_28d=median, nights_28d=n28, ill_28d=ill, word=word)


def _ill(id_: str, first: dt.date, last: dt.date | None, status: str) -> IllnessSpan:
    return IllnessSpan(id=id_, first_day=first, last_day=last, status=status, site="made-up", onset_in_words=False)


def test_latest_prints_the_illness_first_then_each_reading_against_its_band_then_the_ratings_each_dated():
    night = dt.date(2026, 6, 30)
    latest = LatestReadings(
        readings={"overnight_hrv": _reading("overnight_hrv", night, 49.32, 52.3, 6, 55.4, 27, "low_outside"),
                  "resting_hr": _reading("resting_hr", night, 50.0, 48.29, 7, 47.0, 26, "high_mild"),
                  "sleep_duration": _reading("sleep_duration", night, 410.4, 432.4, 7, 450.0, 28, "normal")},
        rated=[Rated(day=night, sport="run", workout_type="long", minutes=95, rpe=4.0, feel=2),
               Rated(day=dt.date(2026, 6, 29), sport="bike", workout_type=None, minutes=32, rpe=3.5, feel=None)],
        illnesses=(_ill("i_doseill0001", dt.date(2026, 6, 2), dt.date(2026, 6, 5), "resolved"),
                   _ill("i_doseill0002", dt.date(2026, 6, 27), None, "active")),
    )
    at_pace = hr_at_pace_text(HrAtPace(as_of=night, current=EasyRunSide(5, 2.0, 3.0, 0.791, 36.0),
                                       reference=EasyRunSide(14, 2.0, 3.0, 0.804, 41.0), k=25.3, missing=None,
                                       bpm=2.4))
    # The head names the median each word is scored against, the 28 nights before the seven, and the last figure.
    assert dose.READINGS_HEAD == "7d mean (n) vs 28d before (n), 3d mean"
    # Each session's feel beside its RPE, ``-`` where none resolves, the feel's scale said once (D235); then, in the
    # brief, the easy runs' HR at pace.
    assert dose.latest_line(latest, dt.date(2026, 6, 29), at_pace) == (
        "illness i_doseill0001 2026-06-02 to 2026-06-05, i_doseill0002 open since 2026-06-27 · "
        f"to 2026-06-30, {dose.READINGS_HEAD}: HRV 52 ms (6) vs 55 (27) low_outside, 49; "
        "resting HR 48.3 bpm (7) vs 47 (26) high_mild, 50; "
        "sleep (watch estimate) 432 min (7) vs 450 (28) normal, 410 · "
        "RPE/feel (feel 1 very weak, 5 very strong) 4/2 run long 95 min 2026-06-30, 3.5/- bike 32 min 2026-06-29 · "
        "easy runs HR at pace +2 bpm, 21d (5) vs 56d before (14); RPE/feel 2/3 vs 2/3; pace 0.79 vs 0.80; 36 vs 41 "
        "min · check-in answer 2026-06-29")
    # The newest night heads the readings once; a reading on an older night alone names its own; a metric with
    # none, and too few nights for a mean, say so.
    latest = LatestReadings(
        readings={"overnight_hrv": _reading("overnight_hrv", dt.date(2026, 6, 29), 49.0, None, 4, 55.0, 27,
                                            "insufficient_data", nights_3n=2),
                  "resting_hr": None,
                  "sleep_duration": _reading("sleep_duration", night, 410.0, 432.0, 7, 450.0, 28, "normal",
                                             nights_3n=1)},
        rated=[], illnesses=None)
    # On fewer than three nights the figure is the mean of those it holds, with their count: never a 3-night mean.
    assert dose.latest_line(latest, None, hr_at_pace_text(None)) == (
        "illness not read: this connection's role cannot read the plan store · "
        f"to 2026-06-30, {dose.READINGS_HEAD}: HRV 2026-06-29 - ms (4) vs 55 (27) insufficient_data, 49 (2); "
        "resting HR none in 28d; sleep (watch estimate) 432 min (7) vs 450 (28) normal, 410 (1) · "
        "RPE none in 28d · easy runs HR at pace none: no threshold pace · check-in answer none in 28d")
    two_runs = HrAtPace(as_of=night, current=EasyRunSide(0, None, None, None, None),
                        reference=EasyRunSide(2, 3.0, 3.0, 0.8, 40.0), k=25.3, missing=None, bpm=None)
    empty = LatestReadings(readings=dict.fromkeys(("overnight_hrv", "resting_hr", "sleep_duration")), rated=[],
                           illnesses=())
    assert dose.latest_line(empty, None, hr_at_pace_text(two_runs)) == (
        "no illness in 28d · HRV, resting HR and sleep none in 28d · RPE none in 28d · "
        "easy runs HR at pace none, 21d (0) vs 56d before (2) · check-in answer none in 28d")
    # A write's answer reads no HR at pace (D235): the line goes from the ratings to the check-in answer.
    assert dose.latest_line(empty, None) == (
        "no illness in 28d · HRV, resting HR and sleep none in 28d · RPE none in 28d · "
        "check-in answer none in 28d")


def test_latest_names_a_closed_illnesss_days_and_activities_since_and_a_late_evening_after_the_readings():
    """A closed illness with a dated last day carries the days from it and the activities recorded after it; an
    open one and one with no dated last day carry none (WORKLOG D237). The evening before the readings' newest
    night, when it ended late (``evening_finish.Evening.late``), follows the readings with the night's habitual
    onset: facts, no verdict."""
    from traen.analytics.evening_finish import Evening, Finish
    from traen.analytics.latest_readings import Since
    from traen.timezone import use_athlete_zone

    night = dt.date(2026, 6, 30)
    finish = Finish(activity_key="k1", day=dt.date(2026, 6, 29), sport="swim", workout_type="aerobic_endurance",
                    minutes=70, ended=dt.datetime(2026, 6, 30, 0, 20))
    latest = LatestReadings(
        readings={"overnight_hrv": None, "resting_hr": None,
                  "sleep_duration": _reading("sleep_duration", night, 410.4, 432.4, 7, 450.0, 28, "normal")},
        rated=[],
        illnesses=(_ill("i_doseill0001", dt.date(2026, 6, 2), dt.date(2026, 6, 5), "resolved"),
                   _ill("i_doseill0003", dt.date(2026, 6, 20), dt.date(2026, 6, 26), "resolved"),
                   _ill("i_doseill0004", dt.date(2026, 6, 10), None, "resolved"),
                   _ill("i_doseill0002", dt.date(2026, 6, 27), None, "active")),
        since={"i_doseill0001": Since(days=25, activities=14), "i_doseill0003": Since(days=4, activities=1)},
        evening=Evening(finish=finish, habitual_onset=dt.datetime(2026, 6, 29, 23, 40), late=True))
    with use_athlete_zone(dt.UTC):
        illness, readings = dose.latest_line(latest, None).split(" · ")[:2]
    assert illness == ("illness i_doseill0001 2026-06-02 to 2026-06-05, 25d ago, 14 activities since, "
                       "i_doseill0003 2026-06-20 to 2026-06-26, 4d ago, 1 activity since, "
                       "i_doseill0004 2026-06-10 to not stated, i_doseill0002 open since 2026-06-27")
    assert readings == (f"to 2026-06-30, {dose.READINGS_HEAD}: HRV none in 28d; resting HR none in 28d; "
                        "sleep (watch estimate) 432 min (7) vs 450 (28) normal, 410; "
                        "after swim aerobic_endurance 70 min to 00:20+1, habitual onset 23:40")
    unlinked = Finish(activity_key="k2", day=night, sport="bike", workout_type=None, minutes=150,
                      ended=dt.datetime(2026, 6, 30, 21, 0))
    with use_athlete_zone(dt.UTC):
        evening = Evening(finish=unlinked, habitual_onset=dt.datetime(2026, 7, 1, 0, 10), late=True)
        assert dose.evening_text(evening) == "after bike 150 min to 21:00, habitual onset 00:10"


def test_a_reference_that_left_ill_nights_out_says_so_on_its_reading_alone():
    """A reference that skipped a recorded illness's nights and reached back for 28 outside it says so beside its
    nights (``ILL_LEFT_OUT``), on its own reading: the head, printed on every dose, is unchanged. It said "28
    nights before" of a reference that reached further back (PR 1's review)."""
    night = dt.date(2026, 6, 30)
    latest = LatestReadings(
        readings={"overnight_hrv": _reading("overnight_hrv", night, 49.0, 52.3, 7, 55.4, 28, "low_outside", ill=4),
                  "resting_hr": _reading("resting_hr", night, 50.0, 48.29, 7, 47.0, 28, "high_mild"),
                  "sleep_duration": None},
        rated=[], illnesses=())
    assert dose.latest_line(latest, None).split(" · ")[1] == (
        f"to 2026-06-30, {dose.READINGS_HEAD}: HRV 52 ms (7) vs 55 (28, ill out) low_outside, 49; "
        "resting HR 48.3 bpm (7) vs 47 (28) high_mild, 50; sleep (watch estimate) none in 28d")


def test_when_every_reference_left_ill_nights_out_the_head_says_it_once():
    """Every reading's reference left a recorded illness's nights out, as at the dose's largest: the head says so
    once (``READINGS_HEAD_ILL``) and no reading repeats it (D235)."""
    night = dt.date(2026, 6, 30)
    latest = LatestReadings(
        readings={"overnight_hrv": _reading("overnight_hrv", night, 49.0, 52.3, 7, 55.4, 28, "low_outside", ill=4),
                  "resting_hr": _reading("resting_hr", night, 50.0, 48.29, 7, 47.0, 28, "high_mild", ill=4),
                  "sleep_duration": None},
        rated=[], illnesses=())
    assert dose.READINGS_HEAD_ILL == "7d mean (n) vs 28d before (n, ill out), 3d mean"
    assert dose.latest_line(latest, None).split(" · ")[1] == (
        f"to 2026-06-30, {dose.READINGS_HEAD_ILL}: HRV 52 ms (7) vs 55 (28) low_outside, 49; "
        "resting HR 48.3 bpm (7) vs 47 (28) high_mild, 50; sleep (watch estimate) none in 28d")


def test_a_provisional_band_prints_its_word_beside_the_bands_and_the_hrvs_alone():
    """The reader's word as it reads (``latest_readings.PROVISIONAL``): after a band's word, in place of the
    HRV's band word."""
    night = dt.date(2026, 6, 30)
    latest = LatestReadings(
        readings={"overnight_hrv": _reading("overnight_hrv", night, 49.0, 52.3, 7, 55.4, 20, "provisional"),
                  "resting_hr": _reading("resting_hr", night, 50.0, 48.29, 7, 47.0, 16, "high_mild provisional"),
                  "sleep_duration": None},
        rated=[], illnesses=())
    assert dose.latest_line(latest, None).split(" · ")[1] == (
        f"to 2026-06-30, {dose.READINGS_HEAD}: HRV 52 ms (7) vs 55 (20) provisional, 49; "
        "resting HR 48.3 bpm (7) vs 47 (16) high_mild provisional, 50; sleep (watch estimate) none in 28d")


def test_a_planned_load_is_split_by_what_each_bout_stands_on():
    """A warm-up with no target reads at the open default, a main set on threshold pace on pace, a
    rated set on its RPE: the parts sum to the session's load (E-S100)."""
    from traen.analytics.forecast.estimator import estimate_session_tss

    structure = (
        "        - {type: segment, intent: warmup, name: warm, prescription: {mode: time, time_minutes: 15}}\n"
        "        - type: segment\n          intent: work\n          name: main\n"
        "          prescription: {mode: time, time_minutes: 30}\n"
        "          targets: {intensity: {percent: 95, of: threshold_pace}}\n"
        "        - type: segment\n          intent: work\n          name: rated\n"
        "          prescription: {mode: time, time_minutes: 10}\n"
        "          targets: {rpe: {min: 6, max: 7}}\n"
    )
    week = parse_week_text(week_yaml("2026-W27", [endurance_session(
        sport="run", day="tue", minutes=55, workout_type="tempo", sid="s_drbasis001", structure_yaml=structure)]))
    (session,) = week.sessions
    estimate = estimate_session_tss(session, {}, {})
    assert set(estimate.load_by_basis) == {"open", "pace", "rpe"}
    assert sum(estimate.load_by_basis.values()) == pytest.approx(estimate.tss, abs=0.2)
    assert "load_by_basis" not in estimate.model_dump()
