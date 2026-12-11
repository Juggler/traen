"""Week summary analytics — executed-side week view.

Computes a Mon-Sun ISO week summary:  per-day activity breakdown, weekly
totals by sport, and wellness flags: each day's multi-night readings beyond the
athlete's own reference (:func:`week_wellness`).

ISO week resolution:
- iso_week="2026-W24"  → explicit, its days read by ``traen.plan.dates``
- iso_week=None        → most recent COMPLETE Mon-Sun week (last week when
                          today is mid-week; i.e. the week that ended last
                          Sunday)

Year-boundary note: ISO 8601 week 1 may start in the prior calendar year
(e.g. 2026-W01 may start 2025-12-29); ``traen.plan.dates`` handles this.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Callable, Iterable, Mapping
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.efficiency import (
    EfficiencySummary,
    efficiency_windows,
    weekly_efficiency_from_rows,
)
from traen.analytics.execution_flags import flag_illness
from traen.analytics.load_basis import LoadBasisShare, load_basis_mix, load_basis_note
from traen.analytics.strength_execution import performed_set_count
from traen.analytics.wellness_view import (
    HRV_UNSCORED_STATES,
    METRIC_CFG,
    PERSISTENT_CHANNELS,
    DeviationLevel,
    WellnessReading,
    compute_hrv_trend_signal,
    context_days,
    daily_baselines,
    fetch_wellness_observations,
)
from traen.db.models import ActivityResult, RawActivity, WellnessMetric, WellnessStatus
from traen.memo import memoized
from traen.plan.dates import WEEKDAY_NAMES, iso_week_of, monday_of, week_monday, week_span
from traen.plan.loader import PlanLoadError
from traen.plan.match_source import prescribed_sessions_for_date
from traen.plan.schema import ISO_WEEK_RE
from traen.schemas.execution import WeekExecutionReport
from traen.timezone import athlete_day, athlete_today, athlete_zone

# ---------------------------------------------------------------------------
# Public result models
# ---------------------------------------------------------------------------


class ActivityEntry(BaseModel):
    """One activity within a day."""

    model_config = ConfigDict(extra="forbid")

    activity_id: str  # UUID as string
    sport: str
    title: str | None = None  # the athlete's name for a self-report, Garmin's for a synced one
    minutes: int
    distance_km: float | None = None
    load_score: float | None = None
    data_tier: str
    interval_summary: str | None = None
    intensity_ratio: float | None = None
    # Planned-vs-executed linkage (Phase 3). None/False when no plan files.
    planned_session_id: str | None = None
    matched: bool = False  # linked to a plan session in this week
    unplanned: bool = False  # executed but no plan session matched


class PlannedSessionEntry(BaseModel):
    """One planned session from the week's plan file, with execution status."""

    model_config = ConfigDict(extra="forbid")

    #: The session's ``s_`` id (``PlanSession.id``): the activity link, and the handle every
    #: session read and write takes (``traen.plan.match_source``).
    id: str
    date: datetime.date
    weekday: str
    sport: str
    title: str
    purpose: str
    duration_minutes: float | None = None
    executed: bool = False  # an activity linked to this session
    matched_activity_id: str | None = None
    match_inferred: bool = False  # linked on read (same day + sport), not by the sync transform


class DayEntry(BaseModel):
    """One day in the week (Mon–Sun)."""

    model_config = ConfigDict(extra="forbid")

    date: datetime.date
    weekday: str  # "Monday", "Tuesday", …
    activities: list[ActivityEntry] = Field(default_factory=list)
    planned: list[PlannedSessionEntry] = Field(default_factory=list)


class PlannedSummary(BaseModel):
    """Planned-vs-executed roll-up for the week (the `planned` seam).

    Note: completed_count reflects rescheduling tolerance — match_session allows
    a DATE_SHIFTED match (±1 day), so a session executed one day early or late
    still counts as completed, not missed.
    """

    model_config = ConfigDict(extra="forbid")

    sessions: list[PlannedSessionEntry] = Field(default_factory=list)
    planned_count: int = 0
    completed_count: int = 0
    missed_count: int = 0
    unplanned_count: int = 0
    note: str | None = None  # e.g. "no plan file for week 2026-W24"

    def review_view(
        self, *, keys: dict[str, str], today: datetime.date, report: WeekExecutionReport | None,
        intensities: Mapping[str, str] | None = None,
    ) -> dict:
        """The roll-up as ``week_review`` publishes it (:meth:`WeekSummary.review_view`):
        each session by its durable ids, its effective intensity (``intensities``, by session id:
        ``week_sports.session_facts``, D245) and its status as of ``today``, the statuses
        counted, and each session's adherence and their mean from ``report``, the week's
        execution report (``traen.analytics.execution``), which recomputes it against the
        current plan as every session view does. None leaves adherence out."""
        live = {r.session_id: r for r in report.sessions} if report is not None else {}
        sessions = []
        for p in self.sessions:
            adherence = live.get(p.id)
            entry = {
                "session_id": p.id,
                "date": str(p.date),
                "sport": p.sport,
                "title": p.title,
                "intensity": (intensities or {}).get(p.id),
                "duration_minutes": p.duration_minutes,
                "status": status_on(p.date, p.executed, today),
                "activity_key": keys.get(p.matched_activity_id) if p.matched_activity_id else None,
                "adherence_score": adherence.adherence_score if adherence is not None else None,
                "adherence_verdict": adherence.adherence_verdict if adherence is not None else None,
                "match_inferred": True if p.match_inferred else None,
            }
            sessions.append({k: v for k, v in entry.items() if v is not None})
        counts: dict[str, int] = {}
        for s in sessions:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        view: dict = {
            "sessions": sessions,
            "counts": counts,
            "unplanned_count": self.unplanned_count,
            "mean_adherence_score": report.mean_adherence_score if report is not None else None,
        }
        if self.note is not None:
            view["note"] = self.note
        return view


class SportTotals(BaseModel):
    """Aggregated totals for a single sport."""

    model_config = ConfigDict(extra="forbid")

    minutes: int
    distance_km: float | None = None
    load_score: float | None = None
    session_count: int


class WeekTotals(BaseModel):
    """Weekly totals across all sports."""

    model_config = ConfigDict(extra="forbid")

    by_sport: dict[str, SportTotals] = Field(default_factory=dict)
    total_minutes: int = 0
    total_load: float | None = None
    session_count: int = 0
    # What produced `total_load`: TSS-weighted share and session count per
    # basis, and the plain sentence when part of it is on the duration basis,
    # a plan's estimate, or rows not derived yet (audit §2.4).
    load_basis_mix: list[LoadBasisShare] = Field(default_factory=list)
    load_basis_note: str | None = None


class WellnessFlag(BaseModel):
    """One multi-night wellness reading beyond the athlete's own reference. No single night
    flags (WORKLOG D234, E-S218)."""

    model_config = ConfigDict(extra="forbid")

    date: datetime.date
    metric: str
    observed: float  # the 7-day mean, or the HRV trend's back-transformed 7-day mean
    z: float
    level: str  # DeviationLevel string, e.g. "high_mild", or the HRV trend's candidate state
    basis: Literal["7d_mean", "hrv_7d_trend"] = Field(
        description=(
            "Whether the flag is the metric's 7-day mean against the 28 nights before its seven, "
            "or the longitudinal HRV trend."
        )
    )


class WeekSummary(BaseModel):
    """Full week summary returned by get_week_summary."""

    model_config = ConfigDict(extra="forbid")

    week: str  # "2026-W24"
    start_date: datetime.date  # Monday
    end_date: datetime.date  # Sunday
    days: list[DayEntry]
    totals: WeekTotals
    wellness_flags: list[WellnessFlag] = Field(default_factory=list)
    #: Each overnight metric's days of the week on which its multi-night reading could be scored, by
    #: metric name (:class:`WeekWellness`): what the headroom gate's coverage reads
    #: (``execution_flags``). Never served.
    wellness_scored: dict[str, list[datetime.date]] = Field(default_factory=dict)
    # Planned-vs-executed (Phase 3). None only in the executed-only view;
    # a populated PlannedSummary (possibly empty + note) when a plan store exists.
    planned: PlannedSummary | None = None
    # Bidirectional efficiency signals (EF vs trailing baseline + RPE-vs-output
    # trend); None when nothing is derivable in the windows.
    efficiency: EfficiencySummary | None = None

    def review_view(
        self, *, keys: dict[str, str], today: datetime.date, report: WeekExecutionReport | None,
        ill_days: Mapping[datetime.date, str] | None = None, activity_facts: Mapping[str, dict] | None = None,
        intensities: Mapping[str, str] | None = None,
    ) -> dict:
        """The ``week_review`` tool's envelope: every handle durable, every planned
        session once.

        ``activity_facts`` (by analytics id) and ``intensities`` (by session id) are each session's
        own facts (``week_sports.session_facts``, D245): laid on its activity's entry and on its planned
        session's.

        A wellness flag inside a recorded illness carries that illness's ``illness_id``
        (``ill_days``: each ill day with its id, read by ``execution_flags.flag_illness``; None
        leaves every flag unmarked).

        - An activity is named by its ``activity_key`` (``keys``, from
          :func:`activity_keys`), never by the analytics id every transform re-mints,
          and carries the ``session_id`` of the planned session it completed, or
          ``unplanned``. Neither appears while the week's plan failed to load.
        - A planned session is listed once, under ``planned`` (not again under its day),
          by its ``s_`` id, with the status
          :func:`status_on` reads against the athlete's ``today``, and its adherence off
          ``report`` (:meth:`PlannedSummary.review_view`).
        - ``planned.counts`` counts those statuses. ``PlannedSummary.missed_count``
          counts every session not done, today's and the future's included.
        """
        days = []
        for day in self.days:
            activities = []
            for a in day.activities:
                entry = {
                    "activity_key": keys.get(a.activity_id),
                    "sport": a.sport,
                    # What the session was: an `other` session is named only here (BH-14).
                    "title": a.title,
                    "minutes": a.minutes,
                    "distance_km": a.distance_km,
                    "load_score": a.load_score,
                    "data_tier": a.data_tier,
                    "interval_summary": a.interval_summary,
                    "intensity_ratio": a.intensity_ratio,
                    **(activity_facts or {}).get(a.activity_id, {}),
                    "session_id": a.planned_session_id if a.matched else None,
                    "unplanned": True if a.unplanned else None,
                }
                activities.append({k: v for k, v in entry.items() if v is not None})
            days.append({"date": str(day.date), "weekday": day.weekday, "activities": activities})
        payload: dict = {
            "week": self.week,
            "start_date": str(self.start_date),
            "end_date": str(self.end_date),
            "days": days,
            "planned": (
                None if self.planned is None
                else self.planned.review_view(keys=keys, today=today, report=report, intensities=intensities)
            ),
            "totals": self._totals_view(),
            "wellness_flags": self._wellness_flags_view(ill_days or {}),
            "efficiency": None if self.efficiency is None else self.efficiency.agent_view(),
        }
        if self.totals.session_count == 0:
            payload["note"] = f"no activities recorded for week {self.week}"
        return payload

    def _totals_view(self) -> dict:
        # No per-sport totals: week_review prints its own row per sport, planned beside done
        # (``traen.coach.week_sports``, WORKLOG D232).
        return {
            "total_minutes": self.totals.total_minutes,
            "total_load": self.totals.total_load,
            "session_count": self.totals.session_count,
            "load_basis_mix": [share.model_dump() for share in self.totals.load_basis_mix],
            **(
                {"load_basis_note": self.totals.load_basis_note}
                if self.totals.load_basis_note is not None
                else {}
            ),
        }

    def _wellness_flags_view(self, ill_days: Mapping[datetime.date, str]) -> list[dict]:
        # A flag inside a recorded illness carries its id, by the rule the overreach evidence uses
        # (``execution_flags.flag_illness``).
        return [
            {
                "date": str(f.date),
                "metric": f.metric,
                "observed": f.observed,
                "z": f.z,
                "level": f.level,
                "basis": f.basis,
                **({"illness_id": illness_id} if (illness_id := flag_illness(f, ill_days)) else {}),
            }
            for f in self.wellness_flags
        ]


# ---------------------------------------------------------------------------
# ISO week helpers
# ---------------------------------------------------------------------------

def _checked_iso_week(iso_week: str) -> str:
    """The week ``"YYYY-Www"`` names, as its label (surrounding whitespace dropped).
    Raises ValueError on a bad format or a week that does not exist."""
    m = ISO_WEEK_RE.match(iso_week.strip())
    if not m:
        raise ValueError(
            f"Invalid ISO week format: {iso_week!r}. Expected 'YYYY-Www' (e.g. '2026-W24')."
        )
    try:
        return iso_week_of(week_monday(iso_week.strip()))
    except ValueError as exc:
        raise ValueError(
            f"Invalid ISO week: {iso_week!r} — week {int(m.group(2))} does not exist in year {int(m.group(1))}."
        ) from exc


def current_iso_week() -> str:
    """Today's (in-progress) ISO week as 'YYYY-Www' — what "this week" means,
    on the athlete's calendar (audit §2.14)."""
    return iso_week_of(athlete_today())


def last_complete_iso_week(today: datetime.date | None = None) -> str:
    """The most recent complete Mon-Sun week as 'YYYY-Www'.

    'Complete' means ended in the past — i.e. the week whose Sunday was
    yesterday or earlier.  If today is Sunday we still use *last* week
    (today's week is not yet complete from a review perspective).

    ``today`` defaults to the athlete's today, not the server's; a caller replaying
    a past run (the ``criterion-read-weekly`` claim, #356) passes the run's own day
    so "the week the weekly reviewed" is decided by this one rule in both places.
    """
    return iso_week_of(monday_of(today or athlete_today()) - datetime.timedelta(weeks=1))


# ---------------------------------------------------------------------------
# Activity fetch
# ---------------------------------------------------------------------------


def activity_keys(db: Session, activity_ids: Iterable[str]) -> dict[str, str]:
    """``{ActivityResult id -> activity_key}`` for the given analytics rows, in one query.

    The ``activity_key`` (``RawActivity.provider_activity_id``) is the handle every
    activity read and write takes and the one that survives ``traen db retransform``;
    the summary keys its entries on the analytics id, which every transform re-mints.
    """
    wanted = {uuid.UUID(i) for i in activity_ids}
    if not wanted:
        return {}
    rows = db.execute(
        select(ActivityResult.id, RawActivity.provider_activity_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.id.in_(wanted))
    ).all()
    return {str(result_id): key for result_id, key in rows}


# ---------------------------------------------------------------------------
# Wellness flags for a 7-day window
# ---------------------------------------------------------------------------


class WeekWellness(NamedTuple):
    """A run of days' wellness read (:func:`week_wellness`): its flags, and the days each overnight
    metric's multi-night reading could be scored on."""

    flags: list[WellnessFlag]
    #: Each metric's days, by metric name, on which its reading could be scored and so could have
    #: flagged, beyond the band or not: an observed night whose HRV trend is not unscored
    #: (``wellness_view.HRV_UNSCORED_STATES``: five of seven nights and 21 reference nights), or whose
    #: 7-day mean has its level (``deviation_rolling_7d``: five of seven nights and 14 in the reference).
    scored: dict[str, list[datetime.date]]


def week_wellness(
    db: Session,
    start: datetime.date,
    end: datetime.date,
    *,
    today: datetime.date | None = None,
    ill_days: Iterable[datetime.date] | None = None,
) -> WeekWellness:
    """Compute wellness flags for each day in [start, end], the week summary's: what
    ``week_review`` serves and the headroom gate reads (``execution_flags``).

    ``ill_days`` are the days inside a recorded illness: every band and the HRV trend's reference
    leave them out (``wellness_view``'s module docstring), the same exclusion every other read of
    the baselines makes. None: no illness is read here.

    Only multi-night readings flag (WORKLOG D234): the overnight HRV by its seven-day ln-HRV
    trend, surfacing only concern/alarm candidates, and each persistent channel
    (``PERSISTENT_CHANNELS``) by its 7-day mean beyond MILD against the 28 nights before its seven,
    on an observed day. One night beyond the band never flags: one Garmin night's HRV error is about
    half the athlete's own night-to-night spread, and three nights is the shortest average the
    evidence found informative (E-S218); one night stays readable where it is served
    (``wellness`` detail, the overview's daily table, ``session_context``).

    Beside the flags, the days each reading could be scored on (:attr:`WeekWellness.scored`), read off
    the same trend and bands: a channel counts toward "wellness clean" only where its silence is a
    reading, so the first 20 nights of a wearer's history (27 for HRV) give no coverage
    (``execution_flags.WELLNESS_COVERAGE_CHANNELS``).
    """
    today = today or athlete_today()
    ill = frozenset(ill_days or ())
    history_fetch_start = start - datetime.timedelta(days=context_days(list(METRIC_CFG), ill=bool(ill)))

    all_rows = fetch_wellness_observations(
        db, history_fetch_start, end, metrics=[WellnessMetric(m) for m in METRIC_CFG]
    )
    obs_lookup: dict[tuple[datetime.date, str], WellnessReading] = {}
    for row in all_rows:
        obs_lookup[(row.date, row.metric.value)] = row

    flags: list[WellnessFlag] = []
    scored: dict[str, list[datetime.date]] = {}
    days = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]

    hrv_values = {
        row.date: row.value
        for row in all_rows
        if row.metric == WellnessMetric.OVERNIGHT_HRV
        and row.status == WellnessStatus.OBSERVED
        and row.value is not None
    }

    for d in days:
        hrv_signal = compute_hrv_trend_signal(hrv_values, window_start=d, window_end=d, ill_days=ill)
        if hrv_signal is None or hrv_signal.state in HRV_UNSCORED_STATES:
            continue
        scored.setdefault(WellnessMetric.OVERNIGHT_HRV.value, []).append(d)
        if (
            hrv_signal.state in {"concern_candidate", "alarm_candidate"}
            and hrv_signal.trend_7d_geomean_ms is not None
            and hrv_signal.delta_robust_sigma is not None
        ):
            flags.append(WellnessFlag(
                date=d,
                metric=WellnessMetric.OVERNIGHT_HRV.value,
                observed=hrv_signal.trend_7d_geomean_ms,
                z=hrv_signal.delta_robust_sigma,
                level=hrv_signal.state,
                basis="hrv_7d_trend",
            ))

    # Each channel's baseline per day, the wellness view's own (`wellness_view.daily_baselines`).
    baselines = {
        metric_name: dict(zip(days, daily_baselines(obs_lookup, metric_name, days, today=today,
                                                     cfg=METRIC_CFG[metric_name], ill_days=ill)))
        for metric_name in PERSISTENT_CHANNELS
    }
    for d in days:
        for metric_name, by_day in baselines.items():
            comp = by_day[d]
            # An unsynced day is not another persistent day, and a 7-day mean with no level is no reading.
            if comp.observed_value is None or comp.deviation_rolling_7d is None:
                continue
            scored.setdefault(metric_name, []).append(d)
            if (
                comp.deviation_rolling_7d != DeviationLevel.NORMAL
                and comp.z_rolling_7d is not None
                and comp.rolling_7d_mean is not None
            ):
                flags.append(
                    WellnessFlag(
                        date=d,
                        metric=metric_name,
                        observed=round(comp.rolling_7d_mean, 2),
                        z=round(comp.z_rolling_7d, 3),
                        level=comp.deviation_rolling_7d,
                        basis="7d_mean",
                    )
                )

    return WeekWellness(flags=flags, scored=scored)


# ---------------------------------------------------------------------------
# Planned-vs-executed
# ---------------------------------------------------------------------------


def status_on(day: datetime.date, executed: bool, today: datetime.date) -> str:
    """A planned session's status before any per-session comparison refines it:
    ``completed`` when an activity matched it, otherwise where its day sits against
    the athlete's ``today`` — ``planned`` ahead, ``today``, ``missed`` behind.

    The first rung of the execution report's ladder (``traen.analytics.execution``'s module
    docstring), which then judges a completion ``partial`` or ``modified`` against what the
    plan asked for. Every status a reader shows is this rung or that ladder: the week review
    without ``detail`` and the execution flags' completion rate read this
    rung alone; the screens and ``week_review(detail)`` the report.
    """
    if executed:
        return "completed"
    if day > today:
        return "planned"
    if day == today:
        return "today"
    return "missed"


def commitment_shaped_activity_ids(
    session: Session,
    activities: list[ActivityResult],
    *,
    resolving_session_ids: set[str] | None,
) -> set[str]:
    """ActivityResult ids (str) that read as a standing commitment's occurrence.

    ``resolving_session_ids`` is the set of plan-session links that resolve this week
    (:func:`resolving_session_links`); only those shield an activity. None only when the week's
    plan cannot load: then any stored link shields it.

    Same attribution the execution report and the sync-side filter use, so the
    three surfaces cannot disagree about what a commute looks like. `ambiguous`
    counts as commitment-shaped for the same reason it does at sync time: the
    activity is commitment-like by definition, and claiming it for a planned
    session is strictly worse than leaving it unmatched.
    """
    from traen.analytics.commitment_match import attribute_activities
    from traen.plan.commitment_read import list_commitments

    commitments = [c for c in list_commitments(session) if c.match_rule is not None]
    if not commitments or not activities:
        return set()
    attributions = attribute_activities(
        activities,
        commitments,
        zone=athlete_zone(),
        resolving_session_ids=resolving_session_ids,
    )
    out: set[str] = set()
    for a in activities:
        attribution = attributions.get(a.raw_activity_id)
        if attribution is None:
            continue
        if attribution.commitment_id is not None or attribution.unattributed_reason == "ambiguous":
            out.add(str(a.id))
    return out


def _week_links(activities: list[ActivityResult], session_dicts: list[dict]) -> set[str]:
    """The stored ``planned_session_id`` values among ``activities`` that name a session of the
    week ``session_dicts`` holds. A link is the session's ``s_`` id (``traen.plan.match_source``),
    so a link to a session since moved to another week, or removed, names none here."""
    week_ids = {s["id"] for s in session_dicts}
    return {a.planned_session_id for a in activities if a.planned_session_id in week_ids}


def resolving_session_links(activities: list[ActivityResult], monday: datetime.date) -> set[str] | None:
    """The stored ``planned_session_id`` values among ``activities`` that name a session of the ISO
    week starting ``monday`` (:func:`_week_links`): the set a commitment attribution of that week
    honours, so a link to a session no longer in the week does not shield a commute (the week
    reader's rule). None when the week's plan fails to load: no link can then be told dangling, so
    any stored link wins (``attribute_activities``' default), and a prescribed session is never
    read as a commitment."""
    try:
        session_dicts = prescribed_sessions_for_date(monday)
    except PlanLoadError:
        return None
    return _week_links(activities, session_dicts)


#: Sorts after every raw the lookup finds: a raw deleted since the week's activities were read
#: (an un-tick in flight) never wins a tie.
_RAW_GONE = (datetime.datetime.max, "", "")


def _raw_order(session: Session, raw_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[datetime.datetime, str, str]]:
    """``{raw id -> (ingested_at, provider, provider_activity_id)}``: when each raw was logged, then
    its natural key. A transform updates its raw in place, so none of the three ever changes."""
    rows = session.execute(
        select(RawActivity.id, RawActivity.ingested_at, RawActivity.provider, RawActivity.provider_activity_id)
        .where(RawActivity.id.in_(raw_ids))
    ).all()
    return {raw_id: (ingested_at, provider, key) for raw_id, ingested_at, provider, key in rows}


def _claim_winner(
    session: Session,
    contenders: list[ActivityResult],
    fit: Callable[[ActivityResult], tuple],
) -> ActivityResult:
    """The one activity of ``contenders`` that claims a planned session.

    ``fit`` is the claim's own keys, best first: the sync-linked claim's planned day, duration fit
    and start; the same-day inference's duration fit and start. A tie on all of them goes by the
    owner's rule (WORKLOG D43): to the log with more sets done (``performed_set_count``), then to
    the one logged first (``RawActivity.ingested_at``), then to the provider's activity key
    (``provider``, ``provider_activity_id``). Never to the order the rows arrived in: two hand logs
    of one session can tie on every fit key (an untimed log starts at the 12:00 placeholder, and a
    tick takes the plan's minutes), and a retransform re-inserts every result row, so they took
    turns claiming it. Each tie key is the raw's or its set log's, which a retransform keeps.
    """
    if len(contenders) == 1:
        return contenders[0]
    keys = {id(a): (*fit(a), -performed_set_count(a.strength_sets)) for a in contenders}
    best = min(keys.values())
    tied = [a for a in contenders if keys[id(a)] == best]
    if len(tied) == 1:
        return tied[0]
    # Only a tie on every key above reads the raws: one small query, and rare.
    logged = _raw_order(session, [a.raw_activity_id for a in tied])
    return min(tied, key=lambda a: logged.get(a.raw_activity_id, _RAW_GONE))


def _build_planned_summary(
    session: Session,
    activities: list[ActivityResult],
    days: list[DayEntry],
    week_label: str,
    monday: datetime.date,
) -> PlannedSummary:
    """Link planned sessions (the plan tables) to executed activities for the week.

    - Each planned session is marked executed (with its matched activity) or
      missed, via the ``planned_session_id`` the sync transform wrote onto each
      activity, or the same-day inference below. Its adherence is the execution
      report's (``traen.analytics.execution``), never the copy the sync stored on the
      activity against the session it linked then.
    - Each executed activity is marked ``matched`` (its plan id is in this
      week's file) or ``unplanned`` (no plan id, or an id not in this file).
    - Planned entries are attached to their day and rolled up into counts.
    - A commitment-shaped activity (gap 22) is never CLAIMED by the fallback
      inference — a commute leg must not complete a planned ride — but a
      sync-written or athlete-preset link still wins over its shape.

    Self-reported sessions (the dashboard tick, ``log_activity``) are real manual
    ``ActivityResult`` rows (traen/sync/manual.py), so they arrive in ``activities`` and match like any
    synced activity — non-tracked sessions (rehab/strength,
    ``export_to_garmin: false``) register as done through the same path.

    A missing/empty week yields an empty summary carrying a ``note``. A
    malformed stored week is reported in the note rather than raised, so the
    executed-side week view still renders.
    """
    try:
        session_dicts = prescribed_sessions_for_date(monday)
    except PlanLoadError as exc:
        return PlannedSummary(note=f"plan week for {week_label} failed to load: {exc}")

    day_by_date: dict[datetime.date, DayEntry] = {d.date: d for d in days}
    # The plan's days are the athlete's calendar days; every activity date
    # below is converted onto it (audit §2.14).
    zone = athlete_zone()

    planned_ids = {s["id"] for s in session_dicts}
    session_by_id = {s["id"]: s for s in session_dicts}
    # Every stored link that names a session in THIS week: what the commitment attribution and
    # the inference guard below compare a stored link against.
    resolving_links = _week_links(activities, session_dicts)

    # Gather every activity claiming each plan id. Sync matches each activity
    # independently and cannot see the future, so two same-sport activities in
    # the ±1-day window can both carry one session's id. Only RESOLVING links
    # count: a link to a session since moved out of the week, or removed, must not
    # hold its activity hostage (out of inference), or the week reads
    # missed+unplanned — the exact symptom the inference pass exists to fix.
    claims: dict[str, list[ActivityResult]] = {}
    for act in activities:
        if act.planned_session_id in resolving_links:
            claims.setdefault(act.planned_session_id, []).append(act)

    # One claimant per session, by FIT rather than arrival: on the planned day
    # first, then closest duration, then earliest start, and a tie on all three
    # by `_claim_winner`'s rule. Earliest-start-wins was the old rule, and it
    # handed the 2026-08-19 FTP test to a Tuesday commute that had claimed it a
    # day early (DATE_SHIFTED) — the real Wednesday test then read `unplanned`.
    # Losing claimants stay unplanned.
    entry_by_id: dict[str, ActivityResult] = {}
    for sid, claimants in claims.items():
        s = session_by_id[sid]
        session_date = monday + datetime.timedelta(days=s["day_of_week"])
        planned_minutes = s.get("duration_minutes")
        entry_by_id[sid] = _claim_winner(
            session,
            claimants,
            lambda a: (
                athlete_day(a.started_at, zone) != session_date,
                abs(a.duration_minutes - planned_minutes) if planned_minutes is not None else 0.0,
                a.started_at,
            ),
        )

    # Fallback inference: the sync transform is the only writer of
    # planned_session_id, so a plan written (or edited) AFTER an activity
    # synced can never have been linked — without this pass every executed
    # session reads as "missed" plus an "unplanned" twin. Claim each still
    # unmatched planned session with the best same-day, same-sport activity no
    # session already owns: closest duration, then earliest start, and a tie on
    # both by `_claim_winner`'s rule. Same-day only, on purpose: cross-day moves
    # are the sync matcher's judgment call, not a read-time guess.
    claimed_activity_ids = {str(a.id) for a in entry_by_id.values()}
    # Commitment-shaped activities (gap 22) are excluded from inference: a
    # commute leg on the same day as a planned ride must not be claimed as
    # that ride. Resolved here — after `resolving_links` — so a DANGLING link
    # (its session moved out of the week, or removed) does not shield a commute
    # from re-attribution, while a resolving link still wins over its shape.
    commitment_activity_ids = commitment_shaped_activity_ids(
        session, activities, resolving_session_ids=resolving_links
    )
    inferred_ids: set[str] = set()
    for s in session_dicts:
        sid = s["id"]
        if sid in entry_by_id:
            continue
        sdate = monday + datetime.timedelta(days=s["day_of_week"])
        candidates = [
            a
            for a in activities
            if str(a.id) not in claimed_activity_ids
            and str(a.id) not in commitment_activity_ids
            # A stored link is authoritative only while it RESOLVES: a dangling
            # one must not block re-inference, or the week reads missed+unplanned.
            and a.planned_session_id not in resolving_links
            and a.sport_type.value == s["session_type"]
            and athlete_day(a.started_at, zone) == sdate
        ]
        if not candidates:
            continue
        planned_min = s.get("duration_minutes")
        best = _claim_winner(
            session,
            candidates,
            lambda a: (
                abs(a.duration_minutes - planned_min) if planned_min is not None else 0.0,
                a.started_at,
            ),
        )
        entry_by_id[sid] = best
        claimed_activity_ids.add(str(best.id))
        inferred_ids.add(sid)

    # Canonical claimant per activity (sync-written or inferred) — used to
    # classify each executed activity as matched vs unplanned. A second
    # activity carrying an already-claimed plan session id stays `unplanned` —
    # the session is completed by its best-fitting claimant.
    sid_by_activity: dict[str, str] = {str(a.id): sid for sid, a in entry_by_id.items()}

    for day in days:
        for ae in day.activities:
            sid = sid_by_activity.get(ae.activity_id)
            if sid is not None and sid in planned_ids:
                ae.matched = True
                ae.planned_session_id = sid  # the resolving claim (a dangling sync id is replaced)
            else:
                ae.unplanned = True

    sessions_out: list[PlannedSessionEntry] = []
    completed = 0
    missed = 0

    for s in session_dicts:
        sid = s["id"]
        dow = s["day_of_week"]
        sdate = monday + datetime.timedelta(days=dow)
        matched_act = entry_by_id.get(sid)

        # A session is executed iff an activity matched it — synced from a
        # device or manually logged (both are ActivityResult rows; provenance
        # stays distinguishable via generated_by downstream).
        executed = matched_act is not None

        entry = PlannedSessionEntry(
            id=sid,
            date=sdate,
            weekday=WEEKDAY_NAMES[dow] if 0 <= dow <= 6 else "",
            sport=s["session_type"],
            title=s["title"],
            purpose=s["purpose"],
            duration_minutes=s.get("duration_minutes"),
            executed=executed,
            matched_activity_id=str(matched_act.id) if matched_act else None,
            match_inferred=sid in inferred_ids,
        )
        sessions_out.append(entry)
        if executed:
            completed += 1
        else:
            missed += 1

        day = day_by_date.get(sdate)
        if day is not None:
            day.planned.append(entry)

    unplanned_count = sum(1 for day in days for ae in day.activities if ae.unplanned)

    note: str | None = None
    if not session_dicts:
        note = f"no plan (or no planned sessions) for week {week_label}"

    return PlannedSummary(
        sessions=sessions_out,
        planned_count=len(session_dicts),
        completed_count=completed,
        missed_count=missed,
        unplanned_count=unplanned_count,
        note=note,
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def _activity_days(activities: list[ActivityResult], monday: datetime.date) -> list[DayEntry]:
    # --- Per-day structure ---
    days: list[DayEntry] = []
    for i in range(7):
        d = monday + datetime.timedelta(days=i)
        days.append(DayEntry(date=d, weekday=WEEKDAY_NAMES[i]))

    # Group into per-day buckets — on the athlete's calendar (audit §2.14): a
    # 00:30 Monday session in Copenhagen is 22:30 Sunday in UTC and would
    # otherwise be dropped from the week whose Monday it belongs to.
    zone = athlete_zone()
    day_lookup: dict[datetime.date, DayEntry] = {e.date: e for e in days}
    for act in activities:
        act_date = athlete_day(act.started_at, zone)
        day = day_lookup.get(act_date)
        if day is None:
            continue
        day.activities.append(
            ActivityEntry(
                activity_id=str(act.id),
                sport=act.sport_type.value,
                title=act.title,
                minutes=act.duration_minutes,
                distance_km=round(act.distance_km, 2) if act.distance_km is not None else None,
                load_score=round(act.load_score, 1) if act.load_score is not None else None,
                data_tier=act.data_tier,
                interval_summary=act.interval_summary,
                intensity_ratio=round(act.intensity_ratio, 3) if act.intensity_ratio is not None else None,
                planned_session_id=act.planned_session_id,
            )
        )

    return days


def get_planned_summary(session: Session, iso_week: str) -> PlannedSummary:
    """The canonical matching result, without unused wellness/efficiency analytics.

    Charts need plan adherence, not the full coaching review for each historical
    week. Keep the matching rules shared with that review and compute only what
    the consumer returns. Memoized only inside this athlete's current request.
    """
    planned = get_week_execution_summary(session, iso_week).planned
    assert planned is not None
    return planned


def get_week_execution_summary(session: Session, iso_week: str) -> WeekSummary:
    """Days, totals and plan matching for execution reports and adherence charts.

    These consumers do not use coaching wellness/efficiency signals. Keep the
    narrower result under its own request memo key so a subsequent coaching
    review still computes and returns those signals.
    """
    from traen.memo import tenant_key

    key = ("week_execution_summary", tenant_key(), iso_week)
    return memoized(key, lambda: _get_week_summary(session, iso_week, include_signals=False))


def illness_key(ill_days: Mapping[datetime.date, str] | None) -> tuple | None:
    """A memo key's part for the illness days a read was handed: a read with them and one
    without (the threshold pipeline's, on the read-only role) never share a result."""
    return None if ill_days is None else tuple(sorted(ill_days.items()))


def get_week_summary(
    session: Session,
    iso_week: str | None,
    *,
    ill_days: Mapping[datetime.date, str] | None = None,
) -> WeekSummary:
    """Compute the week summary, optionally with the planned-vs-executed view.

    Under an active ``traen.memo`` request memo the result is computed once per
    distinct argument set — three snapshot builders ask for overlapping weeks.

    ``ill_days`` (each day inside a recorded illness with its id, over the week and the reach
    before it) take those days out of the wellness flags' 28-day references
    (:func:`week_wellness`); ``week_review`` passes them, every other caller
    reads the summary without (its wellness flags are read by ``week_review`` alone).

    Parameters
    ----------
    session:
        SQLAlchemy sync Session.
    iso_week:
        ISO 8601 week string like "2026-W24", or None to use the most recent
        complete Mon-Sun week.
    Self-reported sessions (the dashboard tick, ``log_activity``) are real manual
    ``ActivityResult`` rows, fetched and matched like synced activities — no separate completion signal.

    Returns
    -------
    WeekSummary
        Pydantic model with per-day entries, totals, wellness flags, and
        the planned-vs-executed roll-up.
    """
    from traen.memo import tenant_key

    key = ("week_summary", tenant_key(), iso_week, illness_key(ill_days))
    return memoized(key, lambda: _get_week_summary(session, iso_week, ill_days=ill_days))


def _get_week_summary(
    session: Session,
    iso_week: str | None,
    *,
    include_signals: bool = True,
    ill_days: Mapping[datetime.date, str] | None = None,
) -> WeekSummary:
    week_label = _checked_iso_week(iso_week) if iso_week is not None else last_complete_iso_week()
    monday, sunday = week_span(week_label)

    activities = activities_on_days(session, monday, sunday)
    days = _activity_days(activities, monday)

    # --- Totals ---
    by_sport: dict[str, dict] = {}
    for act in activities:
        sport = act.sport_type.value
        if sport not in by_sport:
            by_sport[sport] = {
                "minutes": 0,
                "distance_km": None,
                "load_score": None,
                "session_count": 0,
            }
        by_sport[sport]["minutes"] += act.duration_minutes
        if act.distance_km is not None:
            prev = by_sport[sport]["distance_km"] or 0.0
            by_sport[sport]["distance_km"] = prev + act.distance_km
        if act.load_score is not None:
            prev_load = by_sport[sport]["load_score"] or 0.0
            by_sport[sport]["load_score"] = prev_load + act.load_score
        by_sport[sport]["session_count"] += 1

    sport_totals: dict[str, SportTotals] = {
        sport: SportTotals(
            minutes=v["minutes"],
            distance_km=round(v["distance_km"], 2) if v["distance_km"] is not None else None,
            load_score=round(v["load_score"], 1) if v["load_score"] is not None else None,
            session_count=v["session_count"],
        )
        for sport, v in by_sport.items()
    }

    total_minutes = sum(v.minutes for v in sport_totals.values())
    sport_loads = [v.load_score for v in sport_totals.values() if v.load_score is not None]
    # None (not 0.0) when no activity carried a load score, matching per-sport semantics.
    total_load: float | None = round(sum(sport_loads), 1) if sport_loads else None
    session_count = sum(v.session_count for v in sport_totals.values())

    basis_mix = load_basis_mix(activities)
    totals = WeekTotals(
        by_sport=sport_totals,
        total_minutes=total_minutes,
        total_load=total_load,
        session_count=session_count,
        load_basis_mix=basis_mix,
        load_basis_note=load_basis_note(basis_mix),
    )

    # --- Planned-vs-executed ---
    planned = _build_planned_summary(session, activities, days, week_label, monday)

    if not include_signals:
        return WeekSummary(
            week=week_label, start_date=monday, end_date=sunday,
            days=days, totals=totals, planned=planned,
        )

    # --- Wellness flags ---
    wellness = week_wellness(session, monday, sunday, ill_days=ill_days)

    # --- Efficiency signals (EF vs trailing baseline + RPE-vs-output trend) ---
    baseline_start, baseline_end, rpe_start = efficiency_windows(monday, sunday)
    baseline_acts = activities_on_days(session, baseline_start, baseline_end)
    # The RPE window ends with this week; reuse already-fetched week rows for
    # the overlap and fetch only the preceding tail.
    rpe_tail = (
        activities_on_days(session, rpe_start, monday - datetime.timedelta(days=1))
        if rpe_start < monday
        else []
    )
    # Records for the windows, fetched here so the assembly stays pure.
    from traen.interactions.session_report import reports_by_raw_id

    rpe_window = rpe_tail + activities
    from traen.analytics.activity_history import hydrate_activity_columns

    hydrate_activity_columns(session, rpe_window + baseline_acts, ActivityResult.weather)
    # The RPE trend's, and the EF trend's medians of each side (WORKLOG D235).
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in (*rpe_window, *baseline_acts)])
    # Gap 13: the conditions of BOTH sides of the EF comparison. The baseline is
    # 8 trailing weeks, so it routinely sits in a different season from the week
    # being judged — 74 of 243 of these comparisons in production put a week
    # against a baseline more than 5 °C away, and nothing said so. Fetched here
    # so the assembly stays pure, exactly as `reports` is.
    from traen.analytics.activity_history import provenance_by_raw_id as activity_provenance_by_raw_id

    provenance = activity_provenance_by_raw_id(
        session,
        [a.raw_activity_id for a in (*activities, *baseline_acts, *rpe_window)],
    )
    efficiency = weekly_efficiency_from_rows(
        activities, baseline_acts, rpe_window, reports=reports, provenance=provenance
    )
    if efficiency is not None and efficiency.flagged_ids:
        # Each flagged session by its activity_key, so the sentence names it (one query, only when one is).
        keys = activity_keys(session, efficiency.flagged_ids)
        efficiency.flagged_keys = [keys[i] for i in efficiency.flagged_ids if i in keys]

    return WeekSummary(
        week=week_label,
        start_date=monday,
        end_date=sunday,
        days=days,
        totals=totals,
        wellness_flags=wellness.flags,
        wellness_scored=wellness.scored,
        planned=planned,
        efficiency=efficiency,
    )
