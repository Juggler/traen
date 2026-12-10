"""The latest readings of the days to today, as values: what the dose's ``latest`` prints (WORKLOG D232).

The dose's state sets the internal response beside the external load it shows (E-S189): each reading a value
against the athlete's own band, dated, with the band's own word; never a readiness verdict. Every number is the
``wellness`` tool's, read by the wellness view's functions on the same rows and the same ill days, so the two
never disagree; this module chooses what to read and restates no rule of the view's.

- **HRV**: the overnight HRV's 7-day trend against its reference over the window
  (``wellness_view.compute_hrv_trend_signal``, as the ``wellness`` tool's ``hrv_trend``): the back-transformed
  mean of the ln values of the 7 nights to its newest night and how many nights it holds, against the median
  and nights of the 28 nights before those seven, which share none with them; its word: the band's
  (``typical``, ``low_outside``, ``high_outside``) or, while too few nights stand for one, the state's
  (``insufficient_data``, ``provisional``), never the streak's candidate words (E-S84, E-S183). Garmin's
  ``hrv_7day_avg`` is never read: its method is not disclosed (E-S86).
- **Resting HR and sleep**: each metric's band on its newest observed night in the window
  (``wellness_view.daily_baselines`` on the metric's own ``METRIC_CFG``): the 7-day mean to that night and its
  nights, against the median and nights of its reference, the 28 nights before its seven (WORKLOG D234,
  E-S217), the median the word is scored against; the 7-day mean's level on that reference (the word
  ``week_review``'s ``7d_mean`` flags read) or ``insufficient_data`` while the view scores none, followed by
  :data:`PROVISIONAL` while that reference is (the view's ladder, ``wellness_view.ladder_status``: from
  ``LADDER_PROVISIONAL_MIN_N`` nights, below ``LADDER_ESTABLISHED_MIN_N``, the HRV reference's own counts)
  (E-S98). Sleep is its duration, the device's estimate of total sleep time, which a wrist tracker
  overestimates, more on a broken night (E-S212, E-S216); Garmin's sleep score is not read.
- **The last three nights** beside each 7-day reading, where the single night stood (WORKLOG D234): the mean of
  the three nights to its newest (HRV's from its ln values, back-transformed, the view's ``rolling_3d_mean``),
  three nights the shortest average the evidence found informative and one Garmin night mostly error (E-S218).
  It is the 3-night mean only when all three are observed; otherwise the mean of the nights it holds, with
  their count (:attr:`Reading.nights_3n`).
- **Recorded illness** (``traen.plan.items_read``, the one reader of its days, WORKLOG D221): the ill days of
  the reach the references read, handed to both as the ``wellness`` tool hands them, so the references leave
  them out exactly as the tool's do (E-S200), each reading counting the ill nights its reference left out
  (:attr:`Reading.ill_28d`); then the illnesses listed: the open ones and those that fall in
  the window, the 28 days to today (``IllnessSpan.overlaps``). One whose days lie only in the reach before the
  window is not listed, though the references leave its nights out. A role that cannot read the plan store
  (``items_readable``) reads none and is told so (``illnesses`` None), never that there was none. A closed one
  listed with a dated last day carries the days from it to today and the activities recorded on the days after
  it, today's included (:class:`Since`, WORKLOG D237): after 14 days off, runners' HR at a pace rose 11 bpm and
  their VO2max fell 4 % (Houmard 1992, E-S219), and an infection can raise HR by itself (E-S200), causes the
  readings cannot tell apart, so the first sessions back are counted and named, never judged.
- **Session RPE and feel**: the :data:`RATED_SHOWN` newest activities of the window with a rating, through the
  one resolution (``efficiency.resolve_effort``, the reports loaded first), each with the feel beside the effort
  (1 very weak to 5 very strong, a wellbeing scale, never an RPE fallback), its day, sport and minutes and the
  workout type of the session its stored link names (none for an activity with no link).
- **The evening before the newest night**, the night the readings' head names: its last finish and the night's
  habitual onset, only when it ended less than 4 h before that onset (``traen.analytics.evening_finish``, whose
  docstring is the rule, on the same ill days; WORKLOG D237, E-S220).

The easy runs' HR at pace beside them is the brief's alone, read by the dose (``traen.coach.dose``; WORKLOG D235).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from traen.analytics.evening_finish import Evening, evening_before
from traen.analytics.wellness_view import (
    METRIC_CFG,
    BaselineComputation,
    BaselineStatus,
    HrvTrendSignal,
    baseline_day_value,
    compute_hrv_trend_signal,
    context_days,
    daily_baselines,
    fetch_wellness_observations,
    ladder_status,
)
from traen.db.models import WellnessMetric, WellnessStatus
from traen.plan.items_read import IllnessSpan

#: The metrics read, in the order printed: HRV, then resting HR and sleep duration (``BANDED``).
READ_METRICS = (WellnessMetric.OVERNIGHT_HRV, WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION)
#: The metrics read on their band rather than as the HRV trend.
BANDED = (WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION)
#: How many rated sessions are shown, newest first.
RATED_SHOWN = 3
#: The word for a 7-day mean the view does not score (fewer than its 5 nights, or no band yet): the HRV
#: trend's own word for too few nights.
INSUFFICIENT = "insufficient_data"
#: Said after a band's word while its 28 days hold fewer nights than a full reference (the view's ladder,
#: ``BaselineStatus.PROVISIONAL``): the HRV trend's own word for its reference at that count.
PROVISIONAL = BaselineStatus.PROVISIONAL


@dataclass(frozen=True, slots=True)
class Reading:
    """One metric's reading on its newest observed night of the window."""

    metric: str
    #: The newest night in the window with an observed value.
    night: dt.date
    #: The mean of the observed nights among the three to ``night`` (HRV: back-transformed from ln) and how many
    #: it holds, 1 to 3: the 3-night mean only at 3 (the module docstring).
    mean_3n: float | None
    nights_3n: int
    #: The 7-day mean to ``night`` (HRV: back-transformed from ln) and the nights it holds; None below the view's
    #: floor for HRV.
    mean_7d: float | None
    nights_7d: int
    #: The median and nights of the reference the word is scored against, the 28 nights before the seven; None
    #: while too few nights stand.
    median_28d: float | None
    nights_28d: int
    #: The nights inside a recorded illness that reference left out, reaching back for 28 outside it (E-S200).
    ill_28d: int
    #: The view's word for the 7-day mean, on a band followed by :data:`PROVISIONAL` while it is one (the module
    #: docstring).
    word: str


@dataclass(frozen=True, slots=True)
class Rated:
    """One session's rating (``resolve_effort``) with what it rated."""

    day: dt.date
    sport: str
    workout_type: str | None
    minutes: int
    rpe: float
    #: The feel, 1 very weak to 5 very strong; None when none resolves.
    feel: int | None


@dataclass(frozen=True, slots=True)
class Since:
    """A closed illness against today: the days from its last day, and the activities recorded on the days
    after it, to today."""

    days: int
    activities: int


@dataclass(frozen=True, slots=True)
class LatestReadings:
    """The readings of the window, each metric None when it holds no observed night."""

    readings: dict[str, Reading | None]
    #: Newest first, at most :data:`RATED_SHOWN`.
    rated: list[Rated]
    #: The open illnesses and the closed ones in the window, by first day; None when not read.
    illnesses: tuple[IllnessSpan, ...] | None
    #: Each listed illness closed on a dated last day, by id (:class:`Since`).
    since: dict[str, Since] = field(default_factory=dict)
    #: The evening before the newest night, when its last finish ended late (``evening_finish.Evening.late``).
    evening: Evening | None = None


def _band(readings: dict, metric: WellnessMetric, night: dt.date, today: dt.date, ill: frozenset[dt.date],
          ) -> BaselineComputation:
    """``metric``'s band on ``night`` (``daily_baselines`` on its own ``METRIC_CFG``)."""
    (band,) = daily_baselines(readings, metric.value, [night], today=today, cfg=METRIC_CFG[metric.value], ill_days=ill)
    return band


def _hrv(signal: HrvTrendSignal | None, readings: dict, today: dt.date, ill: frozenset[dt.date]) -> Reading | None:
    """The HRV trend as a reading: its band's word, or its state's while it has no band; the last three nights
    from the view's band on the trend's night."""
    if signal is None:
        return None
    band = _band(readings, WellnessMetric.OVERNIGHT_HRV, signal.as_of, today, ill)
    return Reading(
        metric=WellnessMetric.OVERNIGHT_HRV.value, night=signal.as_of, mean_3n=band.rolling_3d_mean,
        nights_3n=band.rolling_3d_n, mean_7d=signal.trend_7d_geomean_ms, nights_7d=signal.trend_7d_n,
        median_28d=signal.reference_median_ms, nights_28d=signal.reference_n, ill_28d=signal.reference_ill_nights or 0,
        word=signal.band or signal.state,
    )


def _banded(readings: dict, metric: WellnessMetric, first: dt.date, today: dt.date, ill: frozenset[dt.date],
            ) -> Reading | None:
    """``metric`` on its band (``daily_baselines``) on its newest observed night from ``first`` to ``today``."""
    days = (today - dt.timedelta(days=back) for back in range((today - first).days + 1))
    night = next((day for day in days if baseline_day_value(readings, metric.value, day, today) is not None), None)
    if night is None:
        return None
    band = _band(readings, metric, night, today, ill)
    provisional = ladder_status(band.rolling_7d_ref_n) == BaselineStatus.PROVISIONAL
    return Reading(
        metric=metric.value, night=night, mean_3n=band.rolling_3d_mean, nights_3n=band.rolling_3d_n,
        mean_7d=band.rolling_7d_mean, nights_7d=band.rolling_7d_n, median_28d=band.rolling_7d_ref_median,
        nights_28d=band.rolling_7d_ref_n, ill_28d=band.rolling_7d_ref_ill_nights,
        word=" ".join([band.deviation_rolling_7d or INSUFFICIENT, *([PROVISIONAL] if provisional else [])]),
    )


def _illnesses(session: Session, first: dt.date, reach: dt.date, today: dt.date,
               ) -> tuple[tuple[IllnessSpan, ...] | None, frozenset[dt.date]]:
    """The illnesses shown (open, or with a day in ``first`` … ``today``) and the ill days from ``reach`` to
    ``today``; (None, no days) on a role that cannot read the plan store."""
    from traen.plan.items_read import ill_days, illness_spans, items_readable

    if not items_readable(session):
        return None, frozenset()
    spans = illness_spans(session, today=today)
    shown = tuple(span for span in spans if span.is_open or span.overlaps(first, today, today))
    return shown, frozenset(ill_days(spans, reach, today, today=today))


def _rated(session: Session, first: dt.date, today: dt.date) -> list[Rated]:
    """The newest :data:`RATED_SHOWN` activities of ``first`` … ``today`` with a rating, newest first."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.efficiency import resolve_effort
    from traen.interactions.session_report import reports_by_raw_id
    from traen.plan.match_source import linked_workout_types
    from traen.timezone import athlete_day

    activities = activities_on_days(session, first, today)
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities])
    rated = [(a, effort) for a in reversed(activities)
             if (effort := resolve_effort(a, reports.get(a.raw_activity_id))).rpe is not None][:RATED_SHOWN]
    types = linked_workout_types(session, [a.planned_session_id for a, _ in rated])
    return [Rated(day=athlete_day(a.started_at), sport=a.sport_type.value,
                  workout_type=types.get(a.planned_session_id or ""), minutes=a.duration_minutes, rpe=effort.rpe,
                  feel=effort.feel)
            for a, effort in rated]


def _since(session: Session, spans: tuple[IllnessSpan, ...] | None, today: dt.date) -> dict[str, Since]:
    """:class:`Since` for each of ``spans`` closed on a dated last day."""
    from traen.analytics.activity_history import activities_on_days

    return {span.id: Since(days=(today - span.last_day).days,
                           activities=len(activities_on_days(session, span.last_day + dt.timedelta(days=1), today)))
            for span in spans or () if span.last_day is not None and span.last_day <= today}


def read_latest(session: Session, *, first: dt.date, today: dt.date) -> LatestReadings:
    """The readings of ``first`` … ``today`` (the module docstring), in the caller's athlete scope: the window's
    and the reach's rows read once, as ``wellness_view.get_wellness_view`` reads them."""
    names = [m.value for m in READ_METRICS]
    illnesses, ill = _illnesses(session, first, first - dt.timedelta(days=context_days(names, ill=True)), today)
    rows = fetch_wellness_observations(
        session, first - dt.timedelta(days=context_days(names, ill=bool(ill))), today, metrics=list(READ_METRICS))
    readings = {(row.date, row.metric.value): row for row in rows}
    hrv = {row.date: row.value for row in rows if row.metric == WellnessMetric.OVERNIGHT_HRV
           and row.status == WellnessStatus.OBSERVED and row.value is not None}
    signal = compute_hrv_trend_signal(hrv, window_start=first, window_end=today, ill_days=ill)
    read = {WellnessMetric.OVERNIGHT_HRV.value: _hrv(signal, readings, today, ill),
            **{m.value: _banded(readings, m, first, today, ill) for m in BANDED}}
    newest = max((r.night for r in read.values() if r is not None), default=None)
    evening = evening_before(session, newest, ill=ill) if newest is not None else None
    return LatestReadings(
        readings=read,
        rated=_rated(session, first, today),
        illnesses=illnesses,
        since=_since(session, illnesses, today),
        evening=evening if evening is not None and evening.late else None,
    )
