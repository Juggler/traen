"""The plan store's measure printers and the stamp (package 2, PR 4).

An item (a goal, a hypothesis) names the numbers it rests on as ``MeasureRef``\\ s, from the
closed list in ``traen.schemas.plan_items`` (``MEASURE_FORMATS``; ``EXCLUDED_MEASURES`` are refused at
the write). Each name has one printer, ``print_<measure>(session, ref, *, on)``, here, in
``traen.analytics.goal_measures`` (sessions a week, an exercise's best) or, where a page may import it (the
threshold, body weight and W/kg), in ``traen.analytics.weight_measures``. It reads the number through the
existing pipeline function that owns it and returns that measure's
:class:`MeasureValue` model: ``available``, ``missing`` (why not, in words) and the measure's own
named fields. Every value model is ``extra="forbid"`` and built field by field from its source, never
from a dump of an upstream model, so a field added upstream later (a trend label, a band) can never
leak into a stamp that is stored for good.

**The definitions are the science reviewer's** (``science/evidence.md``: E-S84 to E-S93, E-S95 to
E-S103, and E-S214, which supersedes E-S103); each printer's docstring names its entries and says
what it never prints. The thresholds are read only through the selection pipeline
(``anchor_statuses``), the effort only through ``resolve_effort`` with the session's report loaded
first.

**The stamp** (:func:`stamp`) is what the item write stores in ``plan_item_revisions.measures``: every
measure the item names, printed for the athlete's day of the write, a review's computed numbers, and the
session an assessment judges with the facts of its key part.
It is never recomputed (there is no as-of read): "then" is what the stamp holds, "now" is the same
printer called again at read. An item recorded after the fact gets none.

**Injected, never imported by the store.** The item write and the brief take :func:`stamp` and
:func:`print_measure` from their caller, as the session write takes its executed read
(``traen.coach.past_guard``): this module reaches the execution report, whose closure reaches the
commitments, so ``traen.coach.items`` must not import it (``commitment-authorship``). What a printer
needs from the store (a goal's official time, a review's span, the hypotheses due in it)
comes in through :class:`ItemSource`, which ``traen.plan.items_read.StoredItems`` implements.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.estimate_labels import ATL_LABEL, CTL_LABEL, TSB_LABEL
from traen.analytics.goal_measures import print_exercise_best, print_weekly_sessions
from traen.analytics.weight_measures import (
    DatedReading,
    MeasureValue,
    print_body_weight,
    print_threshold,
    print_w_per_kg,
    wellness_readings,
)
from traen.clock_text import clock_text
from traen.db.models import ActivityResult
from traen.plan.dates import iso_weeks_between, week_span
from traen.schemas.execution import EXECUTED_STATUSES
from traen.schemas.plan_items import (
    BestEffortMeasure,
    CheckinAnswersMeasure,
    DoneOfPlannedMeasure,
    DueVerdict,
    EfficiencyFactorMeasure,
    Hrv7dMeasure,
    ItemFormat,
    LoadModelMeasure,
    LongestSessionMeasure,
    RaceTimeMeasure,
    RestingHrMeasure,
    ReviewedTestMeasure,
    ReviewFormat,
    SessionRpeMeasure,
    WeekVolumeMeasure,
)
from traen.timezone import athlete_day, athlete_today, utc_bounds_for_local_days, utc_stamp

_CFG = ConfigDict(extra="forbid", frozen=True)


# ── the store, as the printers see it ────────────────────────────────────────


class ItemSource(Protocol):
    """What a printer reads from the item store, handed in by the caller
    (``traen.plan.items_read.StoredItems``): one item's current content, and the hypotheses whose
    own check date (from the content, not the ``due_on`` column, which a closed item clears) falls in
    a span, and the first day a goal's next review looks at."""

    def item(self, item_id: str) -> ItemFormat | None: ...

    def unreviewed_from(self, goal_id: str, *, before: dt.date) -> dt.date | None: ...

    def due_between(self, start: dt.date, end: dt.date) -> list[DueVerdict]: ...


# ── values ───────────────────────────────────────────────────────────────────


class ReviewedAnchor(BaseModel):
    """One anchor of a test review, as the review computed it from the file: its value, display and
    unit, the formula, and ``usable`` with its refusals and flags, always."""

    model_config = _CFG

    anchor: str
    value: float | None = None
    display: str | None = None
    unit: str | None = None
    formula: str | None = None
    usable: bool
    refusals: list[str]
    flags: list[str]


class TestWindow(BaseModel):
    """What a one-window review (a steady time trial, an LTHR window) was computed from: the
    observed mean over the window, its length and samples, the pacing and the resolved RPE."""

    model_config = _CFG

    anchor: str
    observed_mean: float | None = None
    window_seconds: int | None = None
    samples: int
    pacing_cv: float | None = None
    fade: float | None = None
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None


class CssEffort(BaseModel):
    model_config = _CFG

    distance_m: float
    seconds: int
    clock: str
    pace_s_per_100m: float
    fade: float | None = None


class CssReview(BaseModel):
    """What a css_400_200 review was computed from: its two efforts and the pool."""

    model_config = _CFG

    efforts: list[CssEffort]
    pool_length_m: float | None = None
    recovery_seconds: int | None = None
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None


class BatteryTrial(BaseModel):
    model_config = _CFG

    activity_key: str
    day: dt.date
    duration_seconds: int
    samples: int | None = None
    mean_power_w: float | None = None
    distance_m: float | None = None
    fade: float | None = None
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None


class BatteryReview(BaseModel):
    """What a multi-trial battery was fitted from: each trial, the fit's r squared, the spacing."""

    model_config = _CFG

    trials: list[BatteryTrial]
    r_squared: float | None = None
    separations_hours: list[float] = []
    span_days: float | None = None


class TestActivity(BaseModel):
    model_config = _CFG

    activity_key: str
    day: dt.date
    athlete_flagged: bool


TEST_RESULT_LABEL = (
    "the review of this activity; whether it was declared, and what is selected now, is the threshold measure"
)


class TestResultValue(MeasureValue):
    measure: Literal["test_result"] = "test_result"
    protocol: str
    label: str = TEST_RESULT_LABEL
    activities: list[TestActivity] = []
    anchors: list[ReviewedAnchor] = []
    #: One per window review (the output anchor, and the LTHR window where the protocol has one).
    windows: list[TestWindow] = []
    css: CssReview | None = None
    battery: BatteryReview | None = None


LOAD_MODEL_NAME = "chronic training load, acute training load, training stress balance"
TSB_RULE = "TSB = CTL − ATL on the same day, that day's load included"


class BasisShare(BaseModel):
    model_config = _CFG

    basis: str
    sessions: int
    load_score: float
    load_share: float | None = None


class LoadModelValue(MeasureValue):
    measure: Literal["load_model"] = "load_model"
    name: str = LOAD_MODEL_NAME
    day: dt.date
    ctl: float | None = None
    atl: float | None = None
    tsb: float | None = None
    day_load: float | None = None
    ctl_label: str = CTL_LABEL
    atl_label: str = ATL_LABEL
    tsb_label: str = TSB_LABEL
    tsb_rule: str = TSB_RULE
    #: The 42 days to ``day``: which basis produced their load.
    load_basis_mix: list[BasisShare] = []
    #: "through <day>, sessions so far" when the day is the athlete's today.
    through: str | None = None


class VolumeLine(BaseModel):
    model_config = _CFG

    minutes: int
    distance_km: float | None = None
    load: float | None = None
    sessions: int


WEEK_VOLUME_LABEL = (
    "every recorded and self-reported activity, commitments and flagged recordings included; not done of planned"
)


class WeekVolumeValue(MeasureValue):
    measure: Literal["week_volume"] = "week_volume"
    iso_week: str
    sport: str
    label: str = WEEK_VOLUME_LABEL
    #: The last day counted: the week's Sunday, or the day printed for when that is earlier.
    through: dt.date
    #: "through <day>" while the week is still running.
    running: str | None = None
    by_sport: dict[str, VolumeLine] = {}
    total: VolumeLine
    #: The commitment-shaped activities among the above, on their own line.
    commitments: VolumeLine
    load_basis_mix: list[BasisShare] = []


class DoneOfPlannedSport(BaseModel):
    model_config = _CFG

    planned_minutes: float | None = None
    done_minutes: float | None = None
    unplanned_minutes: int = 0
    commitment_minutes: int = 0
    planned_sessions: int = 0
    completed_sessions: int = 0
    missed_sessions: int = 0
    unplanned_sessions: int = 0
    commitment_sessions: int = 0


DONE_OF_PLANNED_LABEL = (
    "planned minutes and minutes done in matched sessions, side by side per sport; unplanned activities and "
    "commitments apart; no percentage"
)


class DoneOfPlannedValue(MeasureValue):
    measure: Literal["done_of_planned"] = "done_of_planned"
    starts_on: dt.date
    ends_on: dt.date
    #: "missed" is read as of this day.
    as_of: dt.date
    label: str = DONE_OF_PLANNED_LABEL
    by_sport: dict[str, DoneOfPlannedSport] = {}
    #: The week's planned load, week-wide only (the report has no per-sport planned load).
    planned_load_forecast: float | None = None
    planned_load_label: str = "forecast"


RPE_SCALE = "1-10, Foster's modified CR-10 without 0"
FEEL_LABEL = "feel 1-5, wellbeing, not effort"


class EffortEntry(BaseModel):
    model_config = _CFG

    activity_key: str | None = None
    day: dt.date
    minutes: int | None = None
    rpe: float | None = None
    rpe_scale: str = RPE_SCALE
    rpe_source: str | None = None
    watch_rpe: float | None = None
    feel: int | None = None
    feel_source: str | None = None
    feel_label: str = FEEL_LABEL


class SessionRpeValue(MeasureValue):
    measure: Literal["session_rpe"] = "session_rpe"
    entries: list[EffortEntry] = []


EF_NAME = "efficiency factor, steady aerobic sessions, week against the 8 weeks before"


class EfficiencyFactorValue(MeasureValue):
    measure: Literal["efficiency_factor"] = "efficiency_factor"
    name: str = EF_NAME
    sport: str
    iso_week: str
    week_ef_median: float | None = None
    baseline_ef_median: float | None = None
    n_week: int = 0
    n_baseline: int = 0
    week_not_steady_n: int = 0
    baseline_not_steady_n: int = 0
    week_gap_speed_n: int = 0
    baseline_gap_speed_n: int = 0
    week_temp_c_median: float | None = None
    baseline_temp_c_median: float | None = None


class Hrv7dValue(MeasureValue):
    measure: Literal["hrv_7d"] = "hrv_7d"
    trend_7d_geomean_ms: float | None = None
    trend_7d_n: int = 0
    #: The last night the 7 days end on.
    as_of: dt.date | None = None
    #: "as of <date>, N days before <day>" when that night is older than the night before the day.
    window_note: str | None = None
    reference_median_ms: float | None = None
    reference_n: int = 0
    #: Days inside a recorded illness the reference left out (``wellness_view``); None when none.
    reference_ill_nights: int | None = None


RESTING_HR_SOURCE = "Garmin daily resting HR (the device's own method)"


class RestingHrValue(MeasureValue):
    measure: Literal["resting_hr"] = "resting_hr"
    day: dt.date
    day_value: float | None = None
    #: "no reading on <day>" when the day has none; the latest reading is then beside it.
    no_reading: str | None = None
    latest: DatedReading | None = None
    mean_7d: float | None = None
    n_7d: int = 0
    median_28d: float | None = None
    n_28d: int = 0
    #: The reference's first and last day; None when every day of its reach lies inside a recorded
    #: illness (the measure is then unavailable and ``missing`` says so).
    reference_from: dt.date | None = None
    reference_to: dt.date | None = None
    #: Days inside a recorded illness the reference left out, reaching back for 28 outside it;
    #: None when none.
    ill_left_out: int | None = None
    source: str = RESTING_HR_SOURCE


class AnswerEntry(BaseModel):
    model_config = _CFG

    answer_date: dt.date
    value: str
    answered_at: str
    #: An earlier value for this day was replaced (it is kept in ``answer_history``).
    replaced: bool


class CheckinAnswersValue(MeasureValue):
    measure: Literal["checkin_answers"] = "checkin_answers"
    question: str
    prompt: str | None = None
    kind: str | None = None
    first_day: dt.date
    last_day: dt.date
    answers: list[AnswerEntry] = []
    #: How the check-in is asked (``traen.interactions.schedule.describe``).
    asked: str | None = None
    #: Asked days in the span with no answer (a session check-in: its session was done).
    days_without_answer: int
    #: A session check-in's asked days in the span whose planned session was not done, unanswered.
    days_not_done: int = 0


class TimeLine(BaseModel):
    model_config = _CFG

    seconds: float
    clock: str
    label: str


OFFICIAL_LABEL = "official (stated by the athlete)"
TIMER_LABEL = "watch timer time (excludes pauses)"
ELAPSED_LABEL = "watch elapsed time (includes pauses)"
MOVING_LABEL = "moving (excludes stops)"
NO_MULTISPORT_TOTAL = "no measured total: multisport legs are not split yet"
NO_MEASURED_TIME = "no measured time: a self-report holds whole minutes"
STATE_OFFICIAL = "state the official time on the goal"


class RaceTimeValue(MeasureValue):
    measure: Literal["race_time"] = "race_time"
    activity_key: str | None = None
    official: TimeLine | None = None
    watch_timer: TimeLine | None = None
    watch_elapsed: TimeLine | None = None
    moving: TimeLine | None = None
    #: A self-report's whole minutes, labelled as not a race time.
    self_reported: str | None = None
    repair: str | None = None


BEST_EFFORT_LABEL = (
    "best recorded in any session in the 84 days; not a maximal test; run efforts on GPS distance, "
    "not grade-adjusted"
)
#: The window, counting the day printed for (E-S101; J).
BEST_EFFORT_DAYS = 84


class LeftOut(BaseModel):
    model_config = _CFG

    sensor_artefacts: int = 0
    athlete_flagged: int = 0
    faster_than_world_record: int = 0


class BestEffortValue(MeasureValue):
    measure: Literal["best_effort"] = "best_effort"
    sport: str
    effort: str
    label: str = BEST_EFFORT_LABEL
    starts_on: dt.date
    ends_on: dt.date
    #: Watts on a ride, ``m:ss`` on a run.
    best: str | None = None
    activity_key: str | None = None
    activity_day: dt.date | None = None
    activity_minutes: int | None = None
    left_out: LeftOut = LeftOut()


class LongestEntry(BaseModel):
    model_config = _CFG

    activity_key: str | None = None
    day: dt.date
    distance_km: float | None = None
    minutes: int


class LongestSessionValue(MeasureValue):
    measure: Literal["longest_session"] = "longest_session"
    sport: str
    starts_on: dt.date
    ends_on: dt.date
    #: Which of the two the planner reads first: distance for a run.
    primary: Literal["distance", "duration"]
    by_distance: LongestEntry | None = None
    by_duration: LongestEntry | None = None


# ── small helpers ────────────────────────────────────────────────────────────


def _shares(activities) -> list[BasisShare]:
    from traen.analytics.load_basis import load_basis_mix

    return [
        BasisShare(basis=s.basis, sessions=s.sessions, load_score=s.load_score, load_share=s.load_share)
        for s in load_basis_mix(activities)
    ]


def _keys(session: Session, ids) -> dict[str, str]:
    from traen.analytics.week import activity_keys

    return activity_keys(session, [str(i) for i in ids])


def _clock(seconds: float) -> str:
    """``h:mm:ss`` or ``m:ss``, to the second; a tenth is kept when the source has one."""
    return clock_text(seconds, hours=True, tenths=True)


# ── the printers ─────────────────────────────────────────────────────────────


def _anchor(anchor: str, evidence, *, value: float | None, display: str | None, unit: str | None,
            formula: str | None) -> ReviewedAnchor:
    return ReviewedAnchor(anchor=anchor, value=value, display=display, unit=unit, formula=formula,
                          usable=evidence.usable, refusals=list(evidence.refusals), flags=list(evidence.flags))


def print_test_result(session: Session, ref: ReviewedTestMeasure, *, on: dt.date) -> TestResultValue:
    """The test review of one activity (or a battery's trials), recomputed from the file by the
    functions ``test_review`` calls, with what each review was computed from (science must 5; the
    post review's must 1): per anchor the value, its formula, ``usable`` with its refusals and flags
    always; a window review's observed mean, window, samples, pacing and resolved RPE; a CSS test's
    two efforts and pool length; a battery's trials (day, length, samples, mean power or distance,
    fade, resolved RPE), the fit's r squared and the spacing. Each review's own fields are read by
    name, so a renamed field fails here rather than printing nothing. Only the protocols a review
    rule exists for reach here; any other is refused at the write (``NO_REVIEW_RULE``). ``on`` is
    not read: a review is of a recording, not of a day."""
    from traen.analytics.threshold_state.battery_review import review_battery
    from traen.analytics.threshold_state.candidates import athlete_flagged
    from traen.analytics.threshold_state.config import LTHR_WINDOW_RULES
    from traen.analytics.threshold_state.css_review import CssEvidence
    from traen.analytics.threshold_state.lthr_review import load_activity_for_review, review_lthr_window
    from traen.analytics.threshold_state.output_review import review_output
    from traen.analytics.threshold_state.vocabulary import anchor_name

    protocol = ref.protocol
    handles = list(ref.activity_keys) if ref.activity_keys else [ref.activity_key]
    activities = []
    for handle in handles:
        activity = load_activity_for_review(session, handle)
        if activity is None:
            return TestResultValue(available=False, missing=f"activity {handle} not found", protocol=protocol)
        activities.append(activity)
    keys = _keys(session, [a.id for a in activities])
    tested = [
        TestActivity(
            activity_key=keys.get(str(a.id), str(a.id)), day=athlete_day(a.started_at),
            athlete_flagged=athlete_flagged(a.anomalies),
        )
        for a in activities
    ]
    anchors: list[ReviewedAnchor] = []
    windows: list[TestWindow] = []
    css: CssReview | None = None
    battery_review: BatteryReview | None = None
    if ref.activity_keys:
        battery = review_battery(session, activities, protocol)
        for anchor in battery.anchor_ids:
            anchors.append(_anchor(anchor_name(anchor), battery, value=battery.values.get(anchor),
                                   display=battery.displays.get(anchor), unit=battery.units.get(anchor),
                                   formula=battery.formula))
        trial_keys = _keys(session, [t.activity_id for t in battery.trials])
        battery_review = BatteryReview(
            trials=[
                BatteryTrial(
                    activity_key=trial_keys.get(t.activity_id, t.activity_id), day=t.date,
                    duration_seconds=t.duration_seconds, samples=t.samples, mean_power_w=t.mean_power_w,
                    distance_m=t.distance_m, fade=t.fade, resolved_rpe=t.resolved_rpe,
                    resolved_rpe_source=t.resolved_rpe_source,
                )
                for t in battery.trials
            ],
            r_squared=battery.fit.r_squared if battery.fit is not None else None,
            separations_hours=list(battery.spacing.get("separations_hours", [])),
            span_days=battery.spacing.get("span_days"),
        )
    else:
        activity = activities[0]
        output = review_output(session, activity, protocol)
        if isinstance(output, CssEvidence):
            if output.anchor_id is not None:
                anchors.append(_anchor(anchor_name(output.anchor_id), output, value=output.value,
                                       display=output.display, unit=output.unit, formula=output.formula))
            css = CssReview(
                efforts=[
                    CssEffort(distance_m=e.distance_m, seconds=e.seconds, clock=_clock(e.seconds),
                              pace_s_per_100m=e.pace_s_per_100m, fade=e.fade)
                    for e in output.efforts
                ],
                pool_length_m=output.pool_length_m, recovery_seconds=output.recovery_seconds,
                resolved_rpe=output.resolved_rpe, resolved_rpe_source=output.resolved_rpe_source,
            )
        elif output.anchor_id is not None:
            name = anchor_name(output.anchor_id)
            anchors.append(_anchor(name, output, value=output.value, display=output.display, unit=output.unit,
                                   formula=output.formula))
            windows.append(TestWindow(
                anchor=name, observed_mean=output.observed_mean, window_seconds=output.window_seconds,
                samples=output.samples, pacing_cv=output.pacing_cv, fade=output.fade,
                resolved_rpe=output.resolved_rpe, resolved_rpe_source=output.resolved_rpe_source,
            ))
        if protocol in LTHR_WINDOW_RULES:
            lthr = review_lthr_window(session, activity, protocol)
            name = anchor_name(lthr.anchor_id) if lthr.anchor_id is not None else "lthr"
            anchors.append(_anchor(name, lthr, value=lthr.lthr_bpm, display=None, unit="bpm",
                                   formula="mean heart rate over the window"))
            windows.append(TestWindow(
                anchor=name, observed_mean=lthr.mean_bpm, window_seconds=lthr.window_seconds,
                samples=lthr.samples, resolved_rpe=lthr.resolved_rpe, resolved_rpe_source=lthr.resolved_rpe_source,
            ))
    return TestResultValue(
        available=bool(anchors), missing=None if anchors else "the review names no anchor", protocol=protocol,
        activities=tested, anchors=anchors, windows=windows, css=css, battery=battery_review,
    )


def print_load_model(session: Session, ref: LoadModelMeasure, *, on: dt.date) -> LoadModelValue:
    """CTL, ATL and TSB on ``on`` and that day's load, under ``estimate_labels``' wording, never
    named fitness, fatigue or form (E-S95); the TSB convention line (E-S96). Computed over the
    athlete's WHOLE history, as ``get_load_history`` fetches it: a curve seeded inside the history
    reads low (E-S97). The basis mix is over the 42 days to ``on``. The ratio of the two loads is
    never printed (E-S95; the measure list excludes it)."""
    from traen.analytics.activity_history import activities_between
    from traen.analytics.load import compute_load_curve

    to_dt = utc_bounds_for_local_days(on, on)[1]
    history = activities_between(session, dt.datetime.min.replace(tzinfo=dt.UTC), to_dt)
    point = compute_load_curve(history, as_of=on, lookback_days=1)[-1]
    start = on - dt.timedelta(days=41)
    window = [a for a in history if start <= athlete_day(a.started_at) <= on]
    through = f"through {on.isoformat()}, sessions so far" if on == athlete_today() else None
    if point.ctl is None:
        return LoadModelValue(
            available=False, missing="no load history to model on this day", day=on, day_load=point.load,
            load_basis_mix=_shares(window), through=through,
        )
    return LoadModelValue(
        available=True, day=on, ctl=point.ctl, atl=point.atl, tsb=point.tsb, day_load=point.load,
        load_basis_mix=_shares(window), through=through,
    )


def _volume(activities) -> VolumeLine:
    distances = [a.distance_km for a in activities if a.distance_km is not None]
    loads = [a.load_score for a in activities if a.load_score is not None]
    return VolumeLine(
        minutes=sum(int(a.duration_minutes or 0) for a in activities),
        distance_km=round(sum(distances), 2) if distances else None,
        load=round(sum(loads), 1) if loads else None,
        sessions=len(activities),
    )


def print_week_volume(session: Session, ref: WeekVolumeMeasure, *, on: dt.date) -> WeekVolumeValue:
    """One ISO week's volume through the earlier of its Sunday and ``on``, per sport and in total:
    timer minutes rounded per activity, distance, load with its basis mix, session count; the
    commitment-shaped activities on their own line, by the week reader's attribution: only a link
    that resolves into the week shields an activity from it. Every recorded and self-reported
    activity counts, flagged ones too; never done of planned, never a ratio or a week-over-week
    change (E-S20, E-S100)."""
    from traen.analytics.week import resolving_session_links
    from traen.plan.completion import commitment_shaped_activity_ids

    monday, sunday = week_span(ref.iso_week)
    through = min(sunday, on)
    activities = activities_on_days(session, monday, through) if through >= monday else []
    resolving = resolving_session_links(session, activities, monday)
    if ref.sport != "all":
        activities = [a for a in activities if a.sport_type.value == ref.sport]
    commitment_ids = commitment_shaped_activity_ids(session, activities, resolving_session_ids=resolving)
    by_sport: dict[str, list[ActivityResult]] = {}
    for a in activities:
        by_sport.setdefault(a.sport_type.value, []).append(a)
    return WeekVolumeValue(
        available=through >= monday,
        missing=None if through >= monday else f"{ref.iso_week} has not started on {on.isoformat()}",
        iso_week=ref.iso_week, sport=ref.sport, through=through,
        running=f"through {through.isoformat()}" if through < sunday else None,
        by_sport={sport: _volume(rows) for sport, rows in sorted(by_sport.items())},
        total=_volume(activities),
        commitments=_volume([a for a in activities if str(a.id) in commitment_ids]),
        load_basis_mix=_shares(activities),
    )


def done_of_planned_between(
    session: Session, start: dt.date, end: dt.date, *, as_of: dt.date, light: bool = False,
    rehab_apart: bool = False,
) -> tuple[dict[str, DoneOfPlannedSport], float | None]:
    """Planned and done minutes per sport over the days ``start`` … ``end``, from each ISO week's
    execution report (``as_of`` decides missed); and the planned load, labelled forecast, when the
    span is one whole week (the report has none per sport or per day). ``rehab_apart`` counts each
    rehab session on its own row (``audit.common.row_sport``, the session write's dose); an unplanned
    activity stays on its sport's.

    ``light`` builds each week's report as its summary only and on today's anchors
    (``summary_only``, ``own_day_anchors=False``): the same status ladder and duration deltas,
    without zones, scores or the forecast, so no planned load. A review's stamp takes it, over a
    phase of many weeks (the cost measured in WORKLOG D135).

    Memoized as a carried value (``traen.memo.carried``: it holds no row), so an item write computes a
    review's numbers before it takes the athlete's item lock (``coach.items.write.put_items``)."""
    from traen.memo import carried, tenant_key

    by_sport, planned_load = carried(
        ("done_of_planned", tenant_key(), start, end, as_of, light, rehab_apart),
        lambda: _done_of_planned_between(session, start, end, as_of=as_of, light=light, rehab_apart=rehab_apart),
    )
    return dict(by_sport), planned_load


def _done_of_planned_between(
    session: Session, start: dt.date, end: dt.date, *, as_of: dt.date, light: bool, rehab_apart: bool,
) -> tuple[dict[str, DoneOfPlannedSport], float | None]:
    from traen.analytics.execution import build_week_execution_report

    sports: dict[str, dict] = {}

    def _row(sport: str) -> dict:
        return sports.setdefault(sport, {
            "planned": [], "done": [], "unplanned_minutes": 0, "commitment_minutes": 0, "planned_sessions": 0,
            "completed_sessions": 0, "missed_sessions": 0, "unplanned_sessions": 0, "commitment_sessions": 0,
        })

    planned_load: float | None = None
    weeks = iso_weeks_between(start, end)
    for iso_week in weeks:
        report = build_week_execution_report(
            session, iso_week, as_of=as_of, analyst_reads=False, own_day_anchors=not light, summary_only=light,
        )
        if not light and (start, end) == (report.start_date, report.end_date):
            planned_load = report.load.planned
        rows = _row_sports(session, iso_week) if rehab_apart and report.sessions else {}
        for entry in report.sessions:
            if not start <= entry.date <= end:
                continue
            row = _row(rows.get(entry.session_id, entry.sport))
            row["planned_sessions"] += 1
            duration = next((d for d in entry.deltas if d.metric == "duration_min"), None)
            if duration is not None and duration.planned is not None:
                row["planned"].append(duration.planned)
            if entry.status.value in EXECUTED_STATUSES:
                row["completed_sessions"] += 1
                if duration is not None and duration.actual is not None:
                    row["done"].append(duration.actual)
            elif entry.status.value == "missed":
                row["missed_sessions"] += 1
        for extra in report.unplanned:
            if not start <= extra.date <= end:
                continue
            row = _row(extra.sport)
            if extra.commitment_id is not None:
                row["commitment_minutes"] += extra.minutes
                row["commitment_sessions"] += 1
            else:
                row["unplanned_minutes"] += extra.minutes
                row["unplanned_sessions"] += 1
    out = {
        sport: DoneOfPlannedSport(
            planned_minutes=round(sum(v["planned"]), 1) if v["planned"] else None,
            done_minutes=round(sum(v["done"]), 1) if v["done"] else None,
            **{k: v[k] for k in v if k not in ("planned", "done")},
        )
        for sport, v in sorted(sports.items())
    }
    return out, planned_load


def _row_sports(session: Session, iso_week: str) -> dict[str, str]:
    """``{session id: its row}`` for the stored sessions of ``iso_week`` (``audit.common.row_sport``);
    none for a week that fails to load, whose sessions then stay on their sports' rows, as the
    execution report turns the failure into a note."""
    from traen.analytics.audit.common import row_sport
    from traen.plan.loader import PlanLoadError, load_week_file

    try:
        week = load_week_file(session, iso_week)
    except PlanLoadError:
        return {}
    return {s.id: row_sport(s) for s in (week.sessions if week is not None else ()) if s.id}


def print_done_of_planned(session: Session, ref: DoneOfPlannedMeasure, *, on: dt.date) -> DoneOfPlannedValue:
    """One ISO week, per sport: planned minutes beside the minutes done in matched sessions, the
    unplanned and the commitment minutes apart, and session counts planned, completed, missed and
    unplanned, "missed" as of ``on``; the planned load week-wide, labelled forecast. No percentage,
    and never the week's totals of every activity as "done" (E-S91)."""
    monday, sunday = week_span(ref.iso_week)
    by_sport, planned_load = done_of_planned_between(session, monday, sunday, as_of=on)
    return DoneOfPlannedValue(
        available=bool(by_sport), missing=None if by_sport else f"nothing planned or done in {ref.iso_week}",
        starts_on=monday, ends_on=sunday, as_of=on, by_sport=by_sport, planned_load_forecast=planned_load,
    )


def _matched_activities(session: Session, session_id: str) -> list[ActivityResult]:
    from traen.analytics.week import get_planned_summary
    from traen.plan.loader import session_week

    iso_week = session_week(session, session_id)
    if iso_week is None:
        return []
    ids = [
        entry.matched_activity_id for entry in get_planned_summary(session, iso_week).sessions
        if entry.id == session_id and entry.matched_activity_id is not None
    ]
    return [row for i in ids if (row := session.get(ActivityResult, i)) is not None]


def print_session_rpe(session: Session, ref: SessionRpeMeasure, *, on: dt.date) -> SessionRpeValue:
    """The athlete's effort and feel for a session, through ``resolve_effort`` with the session's
    report loaded first (never an unread ``None``): the RPE on its scale with its source, the
    watch's own when it differs, the feel with its source, labelled as wellbeing; the day and the
    minutes. A planned session prints the canonical matcher's one claimant, or "no activity
    matched"; a second activity carrying the session's link reads unplanned and is not printed.
    Never a planned RPE or a difference from one (science must 3)."""
    from traen.analytics.activity_view import resolve_activity
    from traen.analytics.efficiency import resolve_effort
    from traen.interactions.session_report import reports_by_raw_id

    if ref.session is not None:
        activities = _matched_activities(session, ref.session)
        if not activities:
            return SessionRpeValue(available=False, missing="no activity matched")
    else:
        activity = resolve_activity(session, ref.activity_key)
        if activity is None:
            return SessionRpeValue(available=False, missing=f"activity {ref.activity_key} not found")
        activities = [activity]
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities])
    keys = _keys(session, [a.id for a in activities])
    entries = []
    for a in activities:
        effort = resolve_effort(a, reports.get(a.raw_activity_id))
        entries.append(EffortEntry(
            activity_key=keys.get(str(a.id)), day=athlete_day(a.started_at), minutes=a.duration_minutes,
            rpe=effort.rpe, rpe_source=effort.rpe_source, watch_rpe=effort.watch_rpe,
            feel=effort.feel, feel_source=effort.feel_source,
        ))
    return SessionRpeValue(available=True, entries=entries)


def print_efficiency_factor(
    session: Session, ref: EfficiencyFactorMeasure, *, on: dt.date
) -> EfficiencyFactorValue:
    """The week's efficiency factor over its steady aerobic sessions against the 8 weeks before
    (the week reader's ``SportEfficiencyWeek``): both medians and their counts, the not-steady
    counts, the grade-adjusted counts and the temperature medians. Never its trend label, nor
    "higher", "stable" or "lower" (E-S87, E-S88). ``on`` is not read: the week is named."""
    from traen.analytics.week import get_week_summary

    summary = get_week_summary(session, ref.iso_week)
    week = summary.efficiency.by_sport.get(ref.sport) if summary.efficiency is not None else None
    if week is None:
        return EfficiencyFactorValue(
            available=False, missing=f"no {ref.sport} efficiency factor in {ref.iso_week} or the 8 weeks before",
            sport=ref.sport, iso_week=ref.iso_week,
        )
    return EfficiencyFactorValue(
        available=week.week_ef_median is not None, sport=ref.sport, iso_week=ref.iso_week,
        missing=None if week.week_ef_median is not None else "no steady aerobic session in the week",
        week_ef_median=week.week_ef_median, baseline_ef_median=week.baseline_ef_median,
        n_week=week.n_week, n_baseline=week.n_baseline,
        week_not_steady_n=week.week_not_steady_n, baseline_not_steady_n=week.baseline_not_steady_n,
        week_gap_speed_n=week.week_gap_speed_n, baseline_gap_speed_n=week.baseline_gap_speed_n,
        week_temp_c_median=week.week_temp_c_median, baseline_temp_c_median=week.baseline_temp_c_median,
    )


def print_hrv_7d(session: Session, ref: Hrv7dMeasure, *, on: dt.date) -> Hrv7dValue:
    """traen's own 7-day HRV: the geometric mean of the overnight values over the 7 nights to the
    last one (``HrvTrendSignal``), with n of 7, and the 28-day reference median before it with its
    n; nothing below 5 nights. Never Garmin's 7-day figure, a band, a state, an action, a streak or
    a z (E-S84, E-S86). The trend ends on the last night with a reading; when that is older than
    the night before ``on``, the value says how old. The reference leaves a recorded illness's days
    out, as every baseline does (``wellness_view``, :func:`_ill_days`)."""
    from traen.analytics.wellness_view import HRV_ILL_CONTEXT_DAYS, get_wellness_view

    ill = _ill_days(session, on - dt.timedelta(days=34 + HRV_ILL_CONTEXT_DAYS), on)
    view = get_wellness_view(session, days=35, metrics=["overnight_hrv"], end_date=on, ill_days=ill)
    trend = view.hrv_trend if view is not None else None
    if trend is None:
        return Hrv7dValue(available=False, missing="no overnight HRV in the 35 days")
    note = (
        f"as of {trend.as_of.isoformat()}, {(on - trend.as_of).days} days before {on.isoformat()}"
        if trend.as_of < on - dt.timedelta(days=1) else None
    )
    if trend.trend_7d_geomean_ms is None:
        return Hrv7dValue(
            available=False, missing=f"{trend.trend_7d_n} of 7 nights; 5 are needed", trend_7d_n=trend.trend_7d_n,
            as_of=trend.as_of, window_note=note, reference_median_ms=trend.reference_median_ms,
            reference_n=trend.reference_n, reference_ill_nights=trend.reference_ill_nights,
        )
    return Hrv7dValue(
        available=True, trend_7d_geomean_ms=round(trend.trend_7d_geomean_ms, 1), trend_7d_n=trend.trend_7d_n,
        as_of=trend.as_of, window_note=note, reference_median_ms=trend.reference_median_ms,
        reference_n=trend.reference_n, reference_ill_nights=trend.reference_ill_nights,
    )


#: The reference's floor: no median below this many readings. The pre-review's floor; it equals the
#: generic ladder's ``LADDER_PROVISIONAL_MIN_N`` (J).
RESTING_HR_REFERENCE_MIN = 14


def _ill_days(session: Session, start: dt.date, end: dt.date) -> dict[dt.date, str] | None:
    """Each day of ``start`` … ``end`` inside a recorded illness, with its id
    (``traen.plan.items_read.illness_window``); None when this role cannot read the plan store."""
    from traen.plan.items_read import illness_window

    illness = illness_window(session, start, end, today=athlete_today())
    return dict(illness.days) if illness is not None else None


def print_resting_hr(session: Session, ref: RestingHrMeasure, *, on: dt.date) -> RestingHrValue:
    """The day's resting HR, or "no reading on <day>" with the latest reading; the 7-day mean over
    D−6..D with n of 7; the median of the 28 days D−34..D−7 before it, which never overlaps the
    mean, with its n, and none below 14 readings. The source is Garmin's own method. No z, no
    deviation label, no band (E-S84, E-S98, E-S214). The 28 days leave a recorded illness's days
    out and reach back for 28 outside it, as every baseline does (``wellness_view.reference_days``):
    ``reference_from`` then lies further back and ``ill_left_out`` counts them. When every day of
    that reach lies inside one, no reference remains: the measure is unavailable and says so, its
    day and week still printed."""
    from traen.analytics.wellness_view import ILL_REACH_DAYS, reference_days

    reference_end = on - dt.timedelta(days=7)
    ill = _ill_days(session, on - dt.timedelta(days=7 + ILL_REACH_DAYS), reference_end) or {}
    reached = wellness_readings(session, "resting_hr", days=7 + (ILL_REACH_DAYS if ill else 28), end=on)
    readings = {d: v for d, v in reached.items() if d >= on - dt.timedelta(days=34)}
    week = [v for d, v in readings.items() if on - dt.timedelta(days=6) <= d <= on]
    days, skipped = reference_days(reference_end, 28, ill)
    picked = set(days)
    reference = [v for d, v in reached.items() if d in picked]
    latest_day = max(readings) if readings else None
    day_value = readings.get(on)
    if not readings:
        missing = "no resting HR in the 35 days"
    elif not days:
        missing = (f"no reference: each of the {ILL_REACH_DAYS} days to {reference_end.isoformat()} lies "
                   "inside a recorded illness")
    else:
        missing = None
    return RestingHrValue(
        available=missing is None, missing=missing,
        day=on, day_value=day_value,
        no_reading=None if day_value is not None else f"no reading on {on.isoformat()}",
        latest=DatedReading(value=readings[latest_day], day=latest_day) if latest_day is not None else None,
        mean_7d=round(statistics.fmean(week), 1) if week else None, n_7d=len(week),
        median_28d=statistics.median(reference) if len(reference) >= RESTING_HR_REFERENCE_MIN else None,
        n_28d=len(reference), reference_from=days[0] if days else None, reference_to=days[-1] if days else None,
        ill_left_out=skipped or None,
    )


def print_checkin_answers(session: Session, ref: CheckinAnswersMeasure, *, on: dt.date) -> CheckinAnswersValue:
    """Every answer to one check-in question in the ``span_days`` days to ``on``, as they read now:
    the question's prompt and kind, each answer's day, value and time, and whether an earlier value
    for that day was replaced; the span's first and last day, how it is asked, and its asked days in
    the span with no answer, apart from a session check-in's days whose session was not done
    (``traen.interactions.schedule``: days outside its window or not asked are neither). No score,
    no average (E-S23, E-S93, E-S125)."""
    from sqlalchemy import select

    from traen.db.interactions_models import Answer, AnswerHistory, Question

    first = on - dt.timedelta(days=ref.span_days - 1)
    question = session.get(Question, ref.question)
    if question is None:
        return CheckinAnswersValue(
            available=False, missing=f"no question {ref.question}", question=ref.question, first_day=first,
            last_day=on, days_without_answer=ref.span_days,
        )
    rows = session.execute(
        select(Answer).where(
            Answer.question_id == ref.question,
            Answer.answer_date >= first.isoformat(), Answer.answer_date <= on.isoformat(),
        ).order_by(Answer.answer_date)
    ).scalars().all()
    replaced = set(session.execute(
        select(AnswerHistory.answer_date).where(
            AnswerHistory.question_id == ref.question,
            AnswerHistory.answer_date >= first.isoformat(), AnswerHistory.answer_date <= on.isoformat(),
        )
    ).scalars())
    answers = [
        AnswerEntry(
            answer_date=dt.date.fromisoformat(row.answer_date), value=row.value, answered_at=row.created_at,
            replaced=row.answer_date in replaced,
        )
        for row in rows
    ]
    from traen.interactions import schedule

    asked = schedule.schedule(session, question, first, today=on + dt.timedelta(days=1))
    return CheckinAnswersValue(
        available=True, question=ref.question, prompt=question.prompt, kind=question.kind, first_day=first,
        last_day=on, answers=answers, asked=schedule.describe(question),
        days_without_answer=len(asked.days("missing")), days_not_done=len(asked.days("not_done")),
    )


def _multisport(raw_data: dict) -> bool:
    from traen.transformers.garmin import MULTISPORT_TYPE_KEY

    type_key = (raw_data.get("activityType") or {}).get("typeKey")
    return raw_data.get("parentId") is not None or type_key == MULTISPORT_TYPE_KEY


def print_race_time(
    session: Session, ref: RaceTimeMeasure, *, on: dt.date, items: ItemSource | None = None
) -> RaceTimeValue:
    """A race's time: the official time when the goal states one, labelled as the athlete's; and
    the linked activity's watch times to the second, the timer time (pauses out) and the elapsed
    time (pauses in), moving time beside them, none of them labelled official; both when both
    exist (E-S90, E-S105). A self-report a device sync superseded is read as that recording. A
    multisport parent has no measured total yet. A self-report holds whole minutes, so it prints
    "no measured time", its minutes labelled as not a race time, and the repair; never ``mm:00``
    (E-S99). ``on`` is not read: a race is a recording."""
    from sqlalchemy import select

    from traen.db.models import RawActivity

    official_s: int | None = None
    activity_key = ref.activity_key
    if ref.goal is not None:
        goal = items.item(ref.goal) if items is not None else None
        if goal is None or goal.kind != "goal":
            return RaceTimeValue(available=False, missing=f"no goal {ref.goal}")
        official_s, activity_key = goal.official_time_s, goal.activity_key
    official = TimeLine(seconds=official_s, clock=_clock(official_s), label=OFFICIAL_LABEL) if official_s else None
    if activity_key is None:
        return RaceTimeValue(
            available=official is not None, official=official,
            missing=None if official is not None else "no official time and no linked activity",
        )
    raw = session.execute(select(RawActivity).where(RawActivity.provider_activity_id == activity_key)).scalars().first()
    if raw is not None and raw.provider == "manual" and raw.superseded_by is not None:
        # A device sync replaced this self-report: the race is the recording now.
        device = session.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == raw.superseded_by)
        ).scalars().first()
        if device is not None:
            raw, activity_key = device, device.provider_activity_id
    if raw is None:
        return RaceTimeValue(available=official is not None, official=official, activity_key=activity_key,
                             missing=f"activity {activity_key} not found")
    if raw.provider == "manual":
        result = session.execute(
            select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)
        ).scalars().first()
        minutes = result.duration_minutes if result is not None else None
        return RaceTimeValue(
            available=official is not None, official=official, activity_key=activity_key,
            missing=None if official is not None else NO_MEASURED_TIME,
            self_reported=f"self-reported duration: {minutes} min (not a race time)" if minutes is not None else None,
            repair=None if official is not None else STATE_OFFICIAL,
        )
    data = raw.raw_data or {}
    if _multisport(data):
        return RaceTimeValue(
            available=official is not None, official=official, activity_key=activity_key,
            missing=None if official is not None else NO_MULTISPORT_TOTAL,
        )
    timer, elapsed = data.get("duration"), data.get("elapsedDuration")
    result = session.execute(select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)).scalars().first()
    moving = result.moving_duration_s if result is not None else None

    def _line(seconds, label: str) -> TimeLine | None:
        if not seconds:
            return None
        return TimeLine(seconds=round(float(seconds), 1), clock=_clock(float(seconds)), label=label)

    watch_timer, watch_elapsed = _line(timer, TIMER_LABEL), _line(elapsed, ELAPSED_LABEL)
    measured = watch_timer is not None or watch_elapsed is not None
    return RaceTimeValue(
        available=official is not None or measured,
        missing=None if official is not None or measured else "the activity holds no watch time",
        activity_key=activity_key, official=official, watch_timer=watch_timer, watch_elapsed=watch_elapsed,
        moving=_line(moving, MOVING_LABEL),
    )


def print_best_effort(session: Session, ref: BestEffortMeasure, *, on: dt.date) -> BestEffortValue:
    """The best value at one effort of the duration curve over the 84 days counting ``on``
    (never a ``lookback_weeks`` from the clock), with its activity's day, key and length; what the
    curve left out, counted: sensor artefacts, athlete-flagged recordings, runs faster than
    world-record pace. A training best, not a maximal test (E-S101)."""
    from traen.analytics.duration_curve import get_duration_curve

    start = on - dt.timedelta(days=BEST_EFFORT_DAYS - 1)
    curve = get_duration_curve(session, sport=ref.sport, start=start, end=on)
    left_out = LeftOut(
        sensor_artefacts=curve.artefacts if curve else 0, athlete_flagged=curve.flagged if curve else 0,
        faster_than_world_record=curve.too_fast if curve else 0,
    )
    row = next((r for r in curve.rows if r["anchor"] == ref.effort), None) if curve is not None else None
    if row is None:
        return BestEffortValue(
            available=False, missing=f"no {ref.effort} effort in the {BEST_EFFORT_DAYS} days", sport=ref.sport,
            effort=ref.effort, starts_on=start, ends_on=on, left_out=left_out,
        )
    best = f"{row['best_power_w']} W" if ref.sport == "bike" else row["best_time"]
    keys = _keys(session, [row["source_activity_id"]])
    return BestEffortValue(
        available=True, sport=ref.sport, effort=ref.effort, starts_on=start, ends_on=on, best=best,
        activity_key=keys.get(row["source_activity_id"]), activity_day=dt.date.fromisoformat(row["source_date"]),
        activity_minutes=row["activity_duration_min"], left_out=left_out,
    )


def print_longest_session(session: Session, ref: LongestSessionMeasure, *, on: dt.date) -> LongestSessionValue:
    """The longest session of one sport over the 30 days counting ``on``: the longest by distance
    and the longest by duration, each with its day; flagged and self-reported sessions included;
    distance read first for a run. The 30 days are sourced for running only (E-S07, E-S92)."""
    from traen.analytics.audit.baselines import LONGEST_SESSION_DAYS, longest_session_30d

    start = on - dt.timedelta(days=LONGEST_SESSION_DAYS - 1)
    longest = longest_session_30d(activities_on_days(session, start, on), end_date=on, sport=ref.sport)
    keys = _keys(session, [e.activity_id for e in (longest.by_distance, longest.by_duration) if e is not None])

    def _entry(e) -> LongestEntry | None:
        if e is None:
            return None
        return LongestEntry(activity_key=keys.get(e.activity_id), day=e.day, distance_km=e.distance_km,
                            minutes=e.minutes)

    found = longest.by_duration is not None
    return LongestSessionValue(
        available=found, missing=None if found else f"no {ref.sport} session in the {LONGEST_SESSION_DAYS} days",
        sport=ref.sport, starts_on=start, ends_on=on, primary="distance" if ref.sport == "run" else "duration",
        by_distance=_entry(longest.by_distance), by_duration=_entry(longest.by_duration),
    )


# ── the dispatcher and the stamp ─────────────────────────────────────────────

#: Every printer, by its measure's name: the closed list's one printer each.
PRINTERS: dict[str, Callable[..., MeasureValue]] = {
    "threshold": print_threshold,
    "test_result": print_test_result,
    "load_model": print_load_model,
    "week_volume": print_week_volume,
    "done_of_planned": print_done_of_planned,
    "session_rpe": print_session_rpe,
    "efficiency_factor": print_efficiency_factor,
    "hrv_7d": print_hrv_7d,
    "resting_hr": print_resting_hr,
    "checkin_answers": print_checkin_answers,
    "race_time": print_race_time,
    "best_effort": print_best_effort,
    "longest_session": print_longest_session,
    "body_weight": print_body_weight,
    "w_per_kg": print_w_per_kg,
    "weekly_sessions": print_weekly_sessions,
    "exercise_best": print_exercise_best,
}


def print_measure(session: Session, ref, *, on: dt.date, items: ItemSource | None = None) -> MeasureValue:
    """One measure printed for the day ``on``: the stamp's "then" at the write, the brief's "now"
    at read."""
    return _printed(PRINTERS[ref.measure], session, ref, on=on, items=items)


def _printed(printer, session: Session, ref, *, on: dt.date, items: ItemSource | None) -> MeasureValue:
    if printer is print_race_time:
        return printer(session, ref, on=on, items=items)
    return printer(session, ref, on=on)


class ReviewSpan(BaseModel):
    model_config = _CFG

    starts_on: dt.date
    ends_on: dt.date


class ReviewNumbers(BaseModel):
    """What a review's write stores beside its text: done of planned per sport over its span and
    the hypotheses due in the span, each with its status at the write."""

    model_config = _CFG

    span: ReviewSpan
    done_of_planned: dict[str, DoneOfPlannedSport]
    due: list[DueVerdict]


#: The longest span a review of an ongoing goal reads back over: half a year, as the longest
#: ``weekly_sessions``. A convention, which no source sets.
GOAL_REVIEW_DAYS = 182


def review_span(review: ReviewFormat, items: ItemSource | None) -> ReviewSpan | None:
    """The days a review's ``about`` covers: a bare ISO week's seven days, a week item's, a phase's
    dates, an event's day; for an ongoing goal, the days since its last review, or since it was set, to this
    review's own (``on``), at most :data:`GOAL_REVIEW_DAYS`. None when the item is none of these."""
    about = review.about
    if not about.startswith("i_"):
        monday, sunday = week_span(about)
        return ReviewSpan(starts_on=monday, ends_on=sunday)
    subject = items.item(about) if items is not None else None
    if subject is None:
        return None
    if subject.kind == "week":
        monday, sunday = week_span(subject.week)
        return ReviewSpan(starts_on=monday, ends_on=sunday)
    if subject.kind == "phase":
        return ReviewSpan(starts_on=subject.starts_on, ends_on=subject.ends_on)
    if subject.kind == "goal" and not subject.ongoing:
        return ReviewSpan(starts_on=subject.on, ends_on=subject.on)
    if subject.kind == "goal":
        since = items.unreviewed_from(about, before=review.on) or review.on
        return ReviewSpan(ends_on=review.on, starts_on=min(
            review.on, max(since, review.on - dt.timedelta(days=GOAL_REVIEW_DAYS - 1))))
    return None


class AssessedSession(BaseModel):
    """What a written assessment's stamp keeps of the session it judges, as it stood at the write: a later edit
    of the plan, a new recording or a changed rule here cannot change what was judged. ``status`` is the
    session's status then and ``key_part`` its facts (``traen.schemas.key_part``), None on a session not done,
    which the write refuses (``traen.coach.items.checks.assessment_fault``)."""

    model_config = _CFG

    title: str
    purpose: str
    day: dt.date
    sport: str
    status: str
    activity_key: str | None = None
    key_part: dict | None = None


def assessed_session(session: Session, session_id: str, *, today: dt.date) -> AssessedSession | None:
    """The session an assessment judges, read off its execution report on its own day's anchors, as
    ``week_review`` and the session page read it; None when the plan no longer holds it."""
    from traen.analytics.execution import build_session_report
    from traen.interactions.store import latest_comments
    from traen.plan.loader import session_week

    iso_week = session_week(session, session_id)
    report = build_session_report(
        session, iso_week, session_id, as_of=today, comments=latest_comments,
    ) if iso_week is not None else None
    if report is None:
        return None
    key = _keys(session, [report.matched_activity_id]).get(report.matched_activity_id) if (
        report.matched_activity_id) else None
    return AssessedSession(
        title=report.title, purpose=report.purpose, day=report.date, sport=report.sport,
        status=report.status.value, activity_key=key,
        key_part=report.key_part.view() if report.key_part is not None else None,
    )


def stamp(session: Session, item: ItemFormat, *, today: dt.date, items: ItemSource | None = None) -> dict | None:
    """The measures stamp of one revision of ``item``, as ``plan_item_revisions.measures`` stores
    it: ``{"stamped_at", "athlete_today", "values": [{"ref", "value"}, …]}``, every measure the item
    names printed for ``today`` (the athlete's day of the write, which the write reads itself), and
    for a review its computed numbers under ``"review"`` and for a written assessment the session it judges
    under ``"assessment"`` (:class:`AssessedSession`). None when the item names no measure and is neither,
    and always for an item recorded after the fact (it carries no stamp). JSON throughout, so the stamp the
    write returns equals the one it stored."""
    if item.after_the_fact:
        return None
    refs = list(getattr(item, "measures", None) or [])
    review: ReviewNumbers | None = None
    if item.kind == "review":
        span = review_span(item, items)
        if span is not None:
            by_sport, _ = done_of_planned_between(session, span.starts_on, span.ends_on, as_of=today, light=True)
            due = items.due_between(span.starts_on, span.ends_on) if items is not None else []
            review = ReviewNumbers(span=span, done_of_planned=by_sport, due=due)
    judged = assessed_session(session, item.session, today=today) if (
        item.kind == "assessment" and item.status == "written") else None
    if not refs and review is None and judged is None:
        return None
    out: dict = {
        "stamped_at": utc_stamp(),
        "athlete_today": today.isoformat(),
        "values": [
            {"ref": ref.model_dump(mode="json", exclude_none=True),
             "value": _printed(PRINTERS[ref.measure], session, ref, on=today, items=items).model_dump(mode="json")}
            for ref in refs
        ],
    }
    if review is not None:
        out["review"] = review.model_dump(mode="json")
    if judged is not None:
        out["assessment"] = judged.model_dump(mode="json")
    return out
