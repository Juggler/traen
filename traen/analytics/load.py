"""Training load history — day/week/month granularity.

Synchronous reads over a SQLAlchemy Session, scoped to one athlete by row-level
security (no `athlete_id` filter here: tenancy is implicit). Since 2026-09-02 the
CTL/ATL curve follows the PMC convention ``alpha = 1/tau`` (see ``ema_alpha``).
The athlete's today is `traen.timezone.athlete_today()` (audit §2.14): every day key
here converts a UTC instant through `athlete_day`.
"""

from __future__ import annotations

import datetime as dt
from calendar import monthrange
from typing import Iterable, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from traen.analytics.estimate_labels import LOAD_MODEL_KEYS, labels_for
from traen.analytics.load_basis import (
    LOAD_BASIS_DEFINITION,
    LoadBasisShare,
    load_basis_mix,
    load_basis_note,
)
from traen.analytics.monotony import monotony_strain, week_ended
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.dates import monday_of
from traen.timezone import athlete_day, athlete_today, athlete_zone, utc_bounds_for_local_days

# ---------------------------------------------------------------------------
# Load-curve constants — the Banister/Coggan Performance Management Chart
# ---------------------------------------------------------------------------

#: Time constants (days). CTL = 42-day, ATL = 7-day, as the PMC defines them.
CTL_DAYS_DEFAULT: int = 42
ATL_DAYS_DEFAULT: int = 7
WARMUP_DAYS_DEFAULT: int = ATL_DAYS_DEFAULT


def ema_alpha(tau_days: float) -> float:
    """Smoothing constant for an EMA with time constant ``tau_days``: ``1/tau``.

    This is the PMC convention (Banister 1991; Allen & Coggan): CTL and ATL are
    exponentially weighted averages of daily load with ``alpha = 1/42`` and
    ``alpha = 1/7``, so a constant load L reaches ``L * (1 - (1 - 1/tau)**tau)``
    (about 0.637 L) after ``tau`` days and an ATL step to zero halves in about
    4.5 days. It is NOT the finance-EMA form ``2 / (N + 1)``, which this curve
    followed until 2026-09-02: that form doubles alpha, so the effective time
    constants were about 21 and 3.5 days and the curve responded about twice
    as fast: under a sustained ramp TSB plateaued at about half the standard
    gap and ATL:CTL sat closer to 1, while week- and block-scale swings were
    wider — there is no fixed conversion between the two curves.
    CTL/ATL/TSB values recorded before 2026-09-02 are on the old curve
    and are not comparable with later ones.
    """
    return 1.0 / tau_days


ALPHA_CTL = ema_alpha(CTL_DAYS_DEFAULT)
ALPHA_ATL = ema_alpha(ATL_DAYS_DEFAULT)


def _advance_ema(
    ctl: float, atl: float, daily_load: float,
    alpha_ctl: float = ALPHA_CTL, alpha_atl: float = ALPHA_ATL,
) -> tuple[float, float]:
    """One day of the CTL/ATL EMA recurrence. Single source of truth for the math.

    ``new = old * (1 - alpha) + load * alpha`` with the ``ema_alpha`` constants
    above; every curve (history, per-sport state, dashboard, forecast seed and
    projection) advances through here.
    """
    ctl = ctl * (1.0 - alpha_ctl) + daily_load * alpha_ctl
    atl = atl * (1.0 - alpha_atl) + daily_load * alpha_atl
    return ctl, atl


class DailyLoadPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: dt.date
    load: float
    ctl: float | None
    atl: float | None
    tsb: float | None


def compute_load_curve(
    activities: Iterable[ActivityResult],
    as_of: dt.date,
    *,
    lookback_days: int,
    sport: SportType | None = None,
    ctl_tau_days: int = CTL_DAYS_DEFAULT,
    atl_tau_days: int = ATL_DAYS_DEFAULT,
    warmup_days: int = WARMUP_DAYS_DEFAULT,
) -> list[DailyLoadPoint]:
    """Daily load curve ending on `as_of`. Returns exactly `lookback_days` points
    from (as_of - lookback_days + 1) through as_of inclusive.

    EMAs seed from zero at the earliest activity date and iterate through
    `as_of`. Points before `warmup_days` steps have elapsed produce
    ctl=atl=tsb=None, and so does every point when no activity falls on or before
    `as_of`: no history is no history, never a CTL of 0.

    PMC convention: `alpha = 1 / tau` (`ema_alpha`), i.e. a 42-day CTL and a
    7-day ATL time constant, advanced one day at a time by `_advance_ema`.
    """
    acts = of_sport(activities, sport)

    window_start = as_of - dt.timedelta(days=lookback_days - 1)
    daily_load = _daily_load_map(acts, as_of, athlete_zone())
    if not daily_load:
        return [
            DailyLoadPoint(
                date=window_start + dt.timedelta(days=i),
                load=0.0,
                ctl=None,
                atl=None,
                tsb=None,
            )
            for i in range(lookback_days)
        ]

    earliest = min(daily_load)
    alpha_ctl = ema_alpha(ctl_tau_days)
    alpha_atl = ema_alpha(atl_tau_days)
    ctl = 0.0
    atl = 0.0
    warmup_threshold = earliest + dt.timedelta(days=warmup_days)
    state_by_date: dict[dt.date, tuple[float, float, bool]] = {}

    d = earliest
    while d <= as_of:
        load = daily_load.get(d, 0.0)
        ctl, atl = _advance_ema(ctl, atl, load, alpha_ctl, alpha_atl)
        warm = d >= warmup_threshold
        state_by_date[d] = (ctl, atl, warm)
        d += dt.timedelta(days=1)

    out: list[DailyLoadPoint] = []
    for i in range(lookback_days):
        dd = window_start + dt.timedelta(days=i)
        if dd < earliest:
            out.append(
                DailyLoadPoint(
                    date=dd,
                    load=0.0,
                    ctl=None,
                    atl=None,
                    tsb=None,
                )
            )
            continue
        ctl_v, atl_v, warm = state_by_date.get(dd, (0.0, 0.0, False))
        if not warm:
            out.append(
                DailyLoadPoint(
                    date=dd,
                    load=daily_load.get(dd, 0.0),
                    ctl=None,
                    atl=None,
                    tsb=None,
                )
            )
            continue
        out.append(load_point(dd, daily_load.get(dd, 0.0), ctl_v, atl_v))
    return out


# ---------------------------------------------------------------------------
# Column spec
# ---------------------------------------------------------------------------

#: The row columns, in order. No ratio against a baseline (an acute:chronic ratio, a change
#: against the period before): ``audit-no-acwr`` holds this module to it (WORKLOG D227).
LOAD_COLUMNS = [
    "period",
    "load",
    "hours",
    "session_count_per_sport",
    "ctl",
    "atl",
    "tsb",
    "monotony",
    "strain",
    "session_intent_distribution",
]

_COL_SESSIONS = LOAD_COLUMNS.index("session_count_per_sport")


# ---------------------------------------------------------------------------
# Period helpers
# ---------------------------------------------------------------------------


class LoadPeriod(BaseModel):
    """One row's CALENDAR span, and how far the evidence actually reaches into it.

    The two are not the same date and conflating them is issue #264: a week row
    read on a Saturday, or a month row read on the 5th, carried a calendar `end`
    days or weeks in the future, and that end was then used as the activity
    window's upper bound, as `compute_load_curve(as_of=…)` and as the date whose
    EMA point the row reported. The curve duly advanced through unelapsed days
    at zero load and a daily-training athlete read as deeply rested — a forecast
    of future inactivity presented as history.

    So: `start`/`end` are the calendar period and they are the row's LABEL.
    `observed_through` is the last day this read has evidence for — the period
    end once it has elapsed, otherwise the evidence date the caller asked
    through. Every arithmetic boundary runs on `observed_through` (which day's
    EMA point the row reports); only the label uses `end`. Monotony and strain
    need the whole week, so a running one has neither.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: dt.date
    end: dt.date
    observed_through: dt.date

    @model_validator(mode="after")
    def _observed_through_lies_inside_the_period(self) -> Self:
        if not self.start <= self.observed_through <= self.end:
            raise ValueError(
                f"observed_through {self.observed_through} is outside the period "
                f"{self.start}..{self.end}"
            )
        return self

    @property
    def elapsed(self) -> bool:
        """True when the calendar period had finished at the evidence date."""
        return self.observed_through >= self.end

    @property
    def observed_days(self) -> int:
        """Days of the period this read has evidence for."""
        return (self.observed_through - self.start).days + 1

    @property
    def calendar_days(self) -> int:
        return (self.end - self.start).days + 1

    def label(self, granularity: str) -> str:
        """The row's period label — always the CALENDAR span, never the evidence."""
        if granularity == "day":
            return self.start.isoformat()
        return f"{self.start.isoformat()}/{self.end.isoformat()}"


def _compute_periods(
    granularity: str,
    count: int,
    evidence_date: dt.date,
) -> list[LoadPeriod]:
    """Calendar periods ending at `evidence_date`, most-recent-first.

    `evidence_date` is the horizon, not a label: it anchors WHICH periods these
    are and caps each one's `observed_through`. Only the newest period can be
    partial — every older one ended before the evidence date.
    """
    spans: list[tuple[dt.date, dt.date]] = []
    if granularity == "day":
        for i in range(count):
            d = evidence_date - dt.timedelta(days=i)
            spans.append((d, d))
    elif granularity == "week":
        current_week_start = monday_of(evidence_date)
        for i in range(count):
            start = current_week_start - dt.timedelta(weeks=i)
            end = start + dt.timedelta(days=6)
            spans.append((start, end))
    elif granularity == "month":
        year, month = evidence_date.year, evidence_date.month
        for _ in range(count):
            start = dt.date(year, month, 1)
            end = dt.date(year, month, monthrange(year, month)[1])
            spans.append((start, end))
            month -= 1
            if month < 1:
                month = 12
                year -= 1
    return [
        LoadPeriod(start=start, end=end, observed_through=min(end, evidence_date))
        for start, end in spans
    ]


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------


def _aggregate_activities(
    activities: list[ActivityResult],
) -> tuple[float, float, dict[str, int], dict[str, int]]:
    """Return (total_load, total_hours, sport_counts, intent_counts)."""
    total_load = 0.0
    total_minutes = 0
    sport_counts: dict[str, int] = {}
    intent_counts: dict[str, int] = {}

    for a in activities:
        total_load += a.load_score or 0.0
        total_minutes += a.duration_minutes or 0
        sport = a.sport_type.value
        sport_counts[sport] = sport_counts.get(sport, 0) + 1
        if a.session_intent and isinstance(a.session_intent, dict):
            intent = a.session_intent.get("primary")
            if intent:
                intent_counts[intent] = intent_counts.get(intent, 0) + 1

    return total_load, round(total_minutes / 60, 1), sport_counts, intent_counts


def _week_day_loads(
    activities: list[ActivityResult], period: LoadPeriod, granularity: str, zone: dt.tzinfo, today: dt.date,
) -> list[float] | None:
    """An ended week row's seven daily loads on ``load_score``, rest days as 0, for
    :func:`monotony_strain`.

    Only a week row that has ended has monotony and strain: elapsed at the evidence date, and over
    before ``today`` by the overview's rule (:func:`week_ended`; read on its Sunday, the week is still
    running). None for a day or a month row too. Foster defined both over a week of seven days; a
    month row's thirty is no week, and a part-week's mean and SD say nothing about the week (D176).
    """
    if granularity != "week" or not period.elapsed or not week_ended(period.end, today):
        return None
    day_loads: dict[dt.date, float] = {}
    for a in activities:
        d = athlete_day(a.started_at, zone)
        day_loads[d] = day_loads.get(d, 0.0) + (a.load_score or 0.0)
    return [day_loads.get(period.start + dt.timedelta(days=i), 0.0) for i in range(period.observed_days)]


def _round1(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


# ---------------------------------------------------------------------------
# LoadHistoryResult
# ---------------------------------------------------------------------------


class PartialPeriod(BaseModel):
    """The newest row's calendar period had NOT elapsed at the evidence date.

    A different claim from `coverage`, and deliberately a different field.
    `coverage` counts how many of the rows hold any activity at all — "this
    period has gaps in its evidence". This one says "this period is still
    running" (or, on an explicit back-dated `end_date`, that the read was asked
    to stop inside it): everything in that row — load, hours and the CTL/ATL/TSB
    state — covers `observed_through` and no further, and it has no monotony or
    strain (`_week_day_loads`). The
    two can be true separately: a Monday-morning read of the current week is
    partial AND has no data; a mid-block week is complete AND fully covered.

    Only the newest row can carry this; every older period ended before the
    evidence date.
    """

    model_config = ConfigDict(extra="forbid")

    period: str
    period_end: dt.date
    observed_through: dt.date
    observed_days: int
    period_days: int


class LoadHistoryResult(BaseModel):
    """Domain result of get_load_history — the rich, canonical output.

    `agent_view()` renders the token-efficient envelope the CLI `--json` and the
    MCP tool emit; the UI read path can shape its own view over this same object.
    """

    rows: list[dict]
    coverage: str
    definitions: dict[str, str]
    notes: list[str]
    # Set only when the newest row's calendar period has not elapsed at the
    # evidence date (see PartialPeriod). None means every row is a finished
    # period — it does NOT mean every row has data; that is `coverage`.
    partial_period: PartialPeriod | None = None
    # Populated only when a sports filter is given: per requested sport, the
    # CTL/ATL/TSB state on the evidence date computed over THAT sport's load
    # only (the table's curve is over the requested sports together).
    per_sport_state: dict[str, dict] | None = None
    # What produced the load the rows sum, over the whole window (sport-filtered
    # like the rows): TSS-weighted share and session count per basis. The share
    # on the duration basis or on not-yet-derived rows is also said in
    # `notes`, in words (audit §2.4).
    load_basis_mix: list[LoadBasisShare] = Field(default_factory=list)

    def agent_view(self) -> dict:
        """The token-efficient `--json` / MCP envelope over this result."""
        payload: dict = {
            "rows": self.rows,
            "coverage": self.coverage,
            "definitions": self.definitions,
        }
        if self.partial_period is not None:
            payload["partial_period"] = self.partial_period.model_dump(mode="json")
        if self.notes:
            payload["notes"] = self.notes
        if self.per_sport_state is not None:
            payload["per_sport_state"] = self.per_sport_state
        payload["load_basis_mix"] = [share.model_dump() for share in self.load_basis_mix]
        return payload


# ---------------------------------------------------------------------------
# Main function
# ---------------------------------------------------------------------------


def get_load_history(
    session: Session,
    *,
    granularity: str = "week",
    periods: int = 8,
    sports: list[str] | None = None,
    end_date: dt.date | None = None,
) -> LoadHistoryResult | None:
    """Compute training load history.

    Returns None if there are no activities in the requested window.

    Parameters
    ----------
    session:
        SQLAlchemy sync Session.
    granularity:
        'day', 'week', or 'month'.
    periods:
        Number of periods to look back (1–52).
    sports:
        Optional filter list of sport strings ('run', 'bike', 'swim').
        The rows' load AND their CTL/ATL/TSB are over these sports only (one
        curve over their summed load, the model unchanged), so a filtered table is
        one coherent view; ``per_sport_state`` adds each sport's own state.
    end_date:
        The EVIDENCE HORIZON, inclusive: the last day this read may observe, and
        the day whose modelled state the newest row reports. Defaults to today
        on the athlete's calendar. It anchors which calendar periods the rows
        are, but a period's calendar end never becomes an evidence bound — the
        granularity changes how the same evidence is AGGREGATED, never how far
        it reaches (issue #264).
    """
    # Every day key here is the athlete's calendar day (audit §2.14): the
    # window, the period membership, monotony's day loads and the 28-day minutes.
    zone = athlete_zone()
    today = athlete_today(zone)
    evidence_date = end_date if end_date is not None else today
    period_list = _compute_periods(granularity, periods, evidence_date)

    window_start = period_list[-1].start
    # The only period that can still be running. Its CALENDAR end is a label and
    # nothing else — reading or modelling through it is issue #264 (LoadPeriod).
    newest = period_list[0]

    from_dt, to_dt = utc_bounds_for_local_days(window_start, evidence_date, zone)

    from traen.analytics.activity_history import activities_between

    # Batch-aware: under a request memo both reads below are slices of the one
    # whole-history load (traen.analytics.activity_history).
    all_activities: list[ActivityResult] = activities_between(
        session,
        from_dt,
        to_dt,
        sports=[SportType(s) for s in sports] if sports else None,
    )

    if not all_activities:
        return None

    # ALL activities (unfiltered) through the evidence date for CTL/ATL/TSB
    # accuracy. `to_dt` ends the athlete's evidence day, so a future-dated stored
    # activity is not read as completed evidence.
    all_activities_for_ctl: list[ActivityResult] = activities_between(
        session, dt.datetime.min.replace(tzinfo=dt.timezone.utc), to_dt
    )

    # The curve's points from the window's first day: every row reads the point of its own
    # observed_through, and the per-sport state its last.
    curve_days = (evidence_date - window_start).days + 1
    # With a sports filter the rows' curve runs over those sports' load only, the same
    # filter the load column has: an all-sport CTL beside a run-only load read as the
    # run's state (M6). The per-sport curves below are this same curve, one sport each.
    sport_set = {SportType(s) for s in sports} if sports else None
    curve_activities = (
        all_activities_for_ctl
        if sport_set is None
        else [a for a in all_activities_for_ctl if a.sport_type in sport_set]
    )
    # Dashboard-completed sessions are real manual ActivityResult rows now —
    # both queries above already include them (no synthetic injection).
    _load_curve = compute_load_curve(
        curve_activities,
        as_of=evidence_date,
        lookback_days=curve_days,
    )
    _curve_by_date = {p.date: p for p in _load_curve}

    rows_data: list[list] = []

    for period in reversed(period_list):
        start, end = period.start, period.observed_through
        period_activities = [
            a for a in all_activities if start <= athlete_day(a.started_at, zone) <= end
        ]

        total_load, hours, sport_counts, intent_counts = _aggregate_activities(
            period_activities,
        )

        # The modelled state on the last day with evidence — for an elapsed
        # period that IS its calendar end, so completed rows are untouched.
        point = _curve_by_date.get(period.observed_through)
        if point is None:
            ctl = atl = tsb = None
        else:
            ctl, atl, tsb = point.ctl, point.atl, point.tsb

        day_loads = _week_day_loads(period_activities, period, granularity, zone, today)
        monotony, strain = monotony_strain(day_loads) if day_loads else (None, None)

        rows_data.append(
            [
                period.label(granularity),
                round(total_load, 1),
                hours,
                sport_counts,
                ctl,
                atl,
                tsb,
                _round1(monotony),
                _round1(strain),
                intent_counts,
            ]
        )

    # Reverse to most-recent-first
    rows_data.reverse()

    # Trim the oldest periods holding no activity. An activity with no load score (a strength
    # session scored nothing, a logged entry without a duration) is data all the same.
    trimmed_count = 0
    while len(rows_data) > 1 and not rows_data[-1][_COL_SESSIONS]:
        rows_data.pop()
        trimmed_count += 1

    earliest_period = rows_data[-1][0]

    periods_with_data = sum(1 for r in rows_data if r[_COL_SESSIONS])
    gran_label = {"day": "days", "week": "weeks", "month": "months"}[granularity]
    # DATA presence, and only that. It used to end in "(complete)"/"(partial)",
    # which reads as a claim about the PERIODS having finished — the very
    # conflation issue #264 asks for: a still-running month reported
    # "1/1 months (complete)". Whether the newest period has elapsed is a
    # separate question with a separate field (`partial_period`).
    coverage = f"{periods_with_data}/{len(rows_data)} {gran_label} with data"

    # Convert list rows → dicts for the CLI render layer
    result_rows = [dict(zip(LOAD_COLUMNS, r)) for r in rows_data]

    definitions = {
        # What CTL, ATL and TSB are, worded once for every surface (G5, card 14).
        **labels_for(LOAD_MODEL_KEYS),
        "monotony": (
            "Foster's training monotony: an ended week's mean daily load ÷ its SD, rest days as 0, on load_score "
            "(Foster used session-RPE); none for the week holding today. Higher = more uniform days. Descriptive; "
            "no validated threshold."
        ),
        "strain": (
            "Foster's training strain: weekly load × the unrounded monotony (the monotony column is rounded to "
            "0.1). Descriptive; no validated risk threshold."
        ),
        "coverage": "how many of these periods hold any activity; says nothing about a period having elapsed",
        "load_basis_mix": LOAD_BASIS_DEFINITION,
    }
    partial_period: PartialPeriod | None = None
    if not newest.elapsed:
        partial_period = PartialPeriod(
            period=result_rows[0]["period"],
            period_end=newest.end,
            observed_through=newest.observed_through,
            observed_days=newest.observed_days,
            period_days=newest.calendar_days,
        )
        definitions["partial_period"] = (
            "the newest period had not elapsed at the evidence date; its whole row — load, "
            "hours and CTL/ATL/TSB — covers observed_through and no further, and it has no "
            "monotony or strain"
        )

    notes: list[str] = []
    if partial_period is not None:
        notes.append(
            f"{partial_period.period} has not elapsed: observed through "
            f"{partial_period.observed_through.isoformat()} "
            f"({partial_period.observed_days} of {partial_period.period_days} days). Its load "
            "and CTL/ATL/TSB cover those days only — nothing is modelled past that date — and "
            "it has no monotony or strain: part of a period is no whole one"
        )
    if trimmed_count:
        notes.append(
            f"no data before {earliest_period} ({trimmed_count} empty periods trimmed)"
        )
    # The window's activities, as the rows saw them (sport-filtered), so the
    # share reads against the same load the table sums.
    basis_mix = load_basis_mix(all_activities)
    if (basis_note := load_basis_note(basis_mix)) is not None:
        notes.append(basis_note)

    per_sport_state: dict[str, dict] | None = None
    if sports:
        notes.append(
            f"every row column, CTL/ATL/TSB included, is over {', '.join(sports)} load only"
        )
        per_sport_state = {}
        # 28 days ENDING AT THE EVIDENCE DATE. Counted to a calendar period end
        # instead, a month read divided five real days of minutes by four weeks
        # that have not happened.
        start_28d = evidence_date - dt.timedelta(days=27)
        for s in sports:
            sport_enum = SportType(s)
            sport_curve = compute_load_curve(
                curve_activities,
                as_of=evidence_date,
                lookback_days=curve_days,
                sport=sport_enum,
            )
            point = sport_curve[-1]
            minutes_28d = sum(
                (a.duration_minutes or 0)
                for a in all_activities_for_ctl
                if a.sport_type == sport_enum
                and start_28d <= athlete_day(a.started_at, zone) <= evidence_date
            )
            per_sport_state[s] = {
                "ctl": point.ctl,
                "atl": point.atl,
                "tsb": point.tsb,
                "weekly_avg_minutes_28d": round(minutes_28d / 4.0, 1),
            }
        definitions["per_sport_state"] = (
            "CTL/ATL/TSB on the evidence date over that sport's load only; descriptions of "
            "that sport's recent training, never a universal band or a prediction"
        )

    return LoadHistoryResult(
        rows=result_rows,
        coverage=coverage,
        definitions=definitions,
        notes=notes,
        per_sport_state=per_sport_state,
        load_basis_mix=basis_mix,
        partial_period=partial_period,
    )


def _daily_load_map(
    activities: Iterable[ActivityResult], as_of: dt.date, zone: dt.tzinfo | None = None
) -> dict[dt.date, float]:
    """Daily load_score totals for the given activities, up to and including
    as_of — keyed on the athlete's calendar day (``athlete_day``), so the day a
    22:30Z session is charged to is the local day it was done on."""
    zone = zone or athlete_zone()
    daily: dict[dt.date, float] = {}
    for a in activities:
        d = athlete_day(a.started_at, zone)
        if d > as_of:
            continue
        daily[d] = daily.get(d, 0.0) + (a.load_score or 0.0)
    return daily


def of_sport(activities: Iterable[ActivityResult], sport: SportType | None) -> list[ActivityResult]:
    """The activities of ``sport``, or all of them for None: the one filter a sport's curve
    (:func:`compute_load_curve`, the ``fitness`` table's per-sport columns) takes."""
    acts = list(activities)
    return acts if sport is None else [a for a in acts if a.sport_type == sport]


def _state_through(daily: dict[dt.date, float], as_of: dt.date) -> tuple[float, float]:
    """The unrounded (ctl, atl) on ``as_of``, advanced from zero at the first day of ``daily``;
    (0.0, 0.0) for none."""
    if not daily:
        return (0.0, 0.0)
    ctl = atl = 0.0
    d = min(daily)
    while d <= as_of:
        ctl, atl = _advance_ema(ctl, atl, daily.get(d, 0.0))
        d += dt.timedelta(days=1)
    return (ctl, atl)


def seed_state(activities: Iterable[ActivityResult], as_of: dt.date) -> tuple[float, float]:
    """Return the UNROUNDED (ctl, atl) EMA state at as_of over all sports' executed load, the
    curve :func:`compute_load_curve` draws, unrounded.

    This is the splice point for project_load_curve. Returns (0.0, 0.0) when there
    is no executed history (an unanchored projection — caller should warn).
    """
    return _state_through(_daily_load_map(activities, as_of, athlete_zone()), as_of)


def sport_seed_states(activities: Iterable[ActivityResult], as_of: dt.date) -> dict[SportType, tuple[float, float]]:
    """Every sport's UNROUNDED (ctl, atl) at as_of over its own executed load: the curve
    :func:`compute_load_curve` draws with ``sport=`` (the ``fitness`` table's per-sport columns),
    unrounded, and (0.0, 0.0) for a sport with none.

    One pass over the activities builds the daily loads keyed by sport and day, in the order
    :func:`of_sport` keeps, so each sport's sums are the ones its own curve takes; a map per sport
    over the whole history would read it once for each.
    """
    zone = athlete_zone()
    daily: dict[SportType, dict[dt.date, float]] = {sport: {} for sport in SportType}
    for a in activities:
        d = athlete_day(a.started_at, zone)
        if d > as_of:
            continue
        loads = daily[a.sport_type]
        loads[d] = loads.get(d, 0.0) + (a.load_score or 0.0)
    return {sport: _state_through(loads, as_of) for sport, loads in daily.items()}


def add_to_seed_day(seed_ctl: float, seed_atl: float, load: float) -> tuple[float, float]:
    """The EMA state at the end of the seed's own day had that day carried ``load`` more.

    A seed (:func:`seed_state`) has already advanced over its day's executed load. The
    recurrence is linear in a day's load (``_advance_ema``), so more load on that day moves
    the state by exactly what advancing a zero state over it gives: the same state as
    advancing the day before's over the whole day. The forecast puts a session still due
    today here (BH-27)."""
    ctl_more, atl_more = _advance_ema(0.0, 0.0, load)
    return seed_ctl + ctl_more, seed_atl + atl_more


def executed_load(activities: Iterable[ActivityResult], start: dt.date, end: dt.date) -> float:
    """The load executed on the athlete's days ``start`` … ``end``, inclusive."""
    zone = athlete_zone()
    return sum(load for day, load in _daily_load_map(activities, end, zone).items() if day >= start)


def load_point(day: dt.date, load: float, ctl: float, atl: float) -> DailyLoadPoint:
    """One day's modelled state, rounded as :func:`compute_load_curve` rounds it."""
    ctl_r = round(ctl, 1)
    atl_r = round(atl, 1)
    tsb_r = round(ctl_r - atl_r, 1)
    return DailyLoadPoint(date=day, load=load, ctl=ctl_r, atl=atl_r, tsb=tsb_r)


def project_load_curve(
    seed_ctl: float, seed_atl: float, start_date: dt.date, future_daily_loads: list[float],
) -> list[DailyLoadPoint]:
    """Roll the EMA forward from a seed state over one load value per future day.

    Rounding/derivation match compute_load_curve exactly so a projection of load X
    equals having executed X (see test_projection_equals_execution).
    """
    out: list[DailyLoadPoint] = []
    ctl, atl = seed_ctl, seed_atl
    for i, load in enumerate(future_daily_loads):
        ctl, atl = _advance_ema(ctl, atl, load)
        out.append(load_point(start_date + dt.timedelta(days=i), load, ctl, atl))
    return out
