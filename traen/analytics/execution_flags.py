"""Chronic execution aggregation — the ``execution_flags`` signal.

Roll the trailing window of executed sessions into a small set of evidence-bearing flags —
``overreach_candidate``, ``headroom_candidate``, ``anchor_stale_low``,
``neutral``. States reuse the ``hrv_trend`` epistemics: a *candidate* needs an
independent contemporaneous signal before it authorizes anything; ``confirmed``
means that corroboration is already present in the window. Every flag carries
the evidence rows (dates + values) that produced it, so the coach can cite
metrics with dates in either direction.

Surfaced by the ``week_review`` MCP tool (tool-layer assembly — deliberately
NOT inside ``get_week_summary``, whose memoized summaries this module reads),
and read standalone by the threshold pipeline for the
``execution_exceeds_zones`` retest reason (Phase 4).

Thresholds here are product heuristics, not validated physiology — tune
against real athlete data before trusting them hard.

**A recorded illness** (WORKLOG D220) reaches the flags only as an input: ``week_review`` hands
in its days (``ill_days``, each with the illness's id, ``traen.plan.items_read``), and nothing here
reads the plan store, so the threshold pipeline's read (``chronic_overshoot_sports``, run on the
read-only role too) is the same without it. With them, every evidence row inside an illness carries
its ``illness_id``, and an HRV concern inside one does not count toward confirming an overreach (the
rule, and when a concern is inside one: :func:`flags_from_rows`).
"""

from __future__ import annotations

import datetime
import statistics
from collections import defaultdict
from collections.abc import Mapping
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.efficiency import RPE_DELTA_BAND, decoupling_pct, session_efficiency
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.wellness_view import (
    HRV_TREND_DAYS,
    HRV_TREND_MIN_SAMPLES,
    PERSISTENT_CHANNELS,
    ROLLING_7D_DAYS,
    ROLLING_7D_MIN_SAMPLES,
    fetch_wellness_observations,
)
from traen.db.errors import log_swallowed
from traen.db.models import ActivityResult, WellnessMetric, WellnessStatus
from traen.plan.dates import iso_week_of, iso_weeks_between
from traen.timezone import athlete_day, athlete_zone
from traen.transformers.domain_classifier import DECOUPLING_MIN_PAIRS_PER_HALF

WINDOW_DAYS = 28

logger = structlog.get_logger(__name__)

#: The sports whose sessions are execution evidence, in the order their flags are read.
_EVIDENCE_SPORTS = ("bike", "run", "swim")
# Session-level gates, in PERCENT of the target (`_adherence_aggregate` scales the comparator's fractions).
_TARGET_DELTA_OVERSHOOT_PCT = 3.0  # mean executed-vs-target at/above this = beat the prescription
_TARGET_DELTA_UNDERSHOOT_PCT = -3.0
_DECOUPLING_HIGH_PCT = 5.0  # domain-classifier drift gate reused
#: The writer's floor (`DECOUPLING_MIN_PAIRS_PER_HALF`) as whole-session minutes: see `_is_steady`.
_STEADY_MIN_MINUTES = 2 * DECOUPLING_MIN_PAIRS_PER_HALF // 60
# Window-level gates.
_MIN_RPE_SESSIONS = 3
_MIN_OVERSHOOT_SESSIONS = 3
#: One session's HR drift is noisy (its test-retest typical error is about 40 % of the 5-point
#: cut, E-S187), so the drift leg needs this many sessions, and corroboration to confirm.
_MIN_ADVERSE_SESSIONS = 2
_HEADROOM_COMPLETION = 0.90
_MAX_EVIDENCE_ROWS = 6
# An HRV-trend concern corroborates an overreach pattern only when it is
# contemporaneous with the adverse sessions, not merely somewhere in the window.
_PROXIMITY_DAYS = 7
#: A day's wellness reads as ADVERSE only when this many independent channels are
#: persistently off on it: the doctrine's corroboration rule ("any single signal needs an
#: independent contemporaneous signal"), applied to wellness itself.
ADVERSE_CHANNELS_PER_DAY = 2
#: The HRV trend's channel, read off the overnight HRV (the trend flag's metric).
HRV_CHANNEL = "hrv"
#: Each metric an adverse-day channel (``persistent_channel``) is read from: the overnight
#: HRV for the HRV trend, and ``wellness_view.PERSISTENT_CHANNELS`` for resting HR and sleep.
CHANNEL_OF_METRIC: dict[WellnessMetric, str] = {
    WellnessMetric.OVERNIGHT_HRV: HRV_CHANNEL,
    **{WellnessMetric(metric): channel for metric, (channel, _adverse) in PERSISTENT_CHANNELS.items()},
}


def persistent_channel(flag) -> str | None:
    """The channel a week summary's wellness flag (``traen.analytics.week.WellnessFlag``)
    stands for when it reads as persistently adverse, else None: the HRV trend's
    concern/alarm candidate, or a 7-day mean beyond the band in its channel's adverse
    direction (``wellness_view.PERSISTENT_CHANNELS``). One night beyond the band
    (``daily_point``) is never a channel, and neither is the watch's stress or Body Battery."""
    if flag.basis == "hrv_7d_trend":
        return HRV_CHANNEL
    if flag.basis != "7d_mean" or flag.metric not in PERSISTENT_CHANNELS:
        return None
    channel, adverse = PERSISTENT_CHANNELS[flag.metric]
    return channel if flag.level.startswith(adverse) else None


def adverse_wellness_days(flags) -> dict[datetime.date, list]:
    """The days whose wellness reads as ADVERSE, each with the flags that make it so.

    A day is adverse when at least :data:`ADVERSE_CHANNELS_PER_DAY` independent channels —
    the HRV trend, resting HR, sleep — are each persistently beyond the athlete's reference
    on it (``persistent_channel``). The one reading, shared by the headroom gate here and
    Today's Overnight panel (``traen.pages.dashboard.readiness``), which reads it on one day.

    A day inside a recorded illness is adverse by the same rule: a recorded illness takes no
    day out of this reading, so an ill adverse day still withholds headroom
    (:func:`flags_from_rows`); its evidence rows carry the illness's id (:func:`wellness_evidence`).

    Why both persistence and a second channel (m007 finding F-1, 2026-10-15): when one night
    beyond the band on any of seven channels counted, ordinary day-to-day noise marked most
    days adverse (59 % of the athlete's own last 12 months, 59-74 % in simulation), so the
    headroom gate never opened and the fatigue sign never closed. Either requirement alone
    still left the gates shut in most months; together they mark, in noise-only simulation,
    1-3 % of days (``b5ff3d60:scripts/eval/wellness_flag_noise.py``; the numbers are in
    ``b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md``); shuffling an athlete's
    own nights by week within the year gave about 0-3 % (round 3), and a real athlete's share
    is higher by the true episodes (E-S180).
    """
    by_day: dict[datetime.date, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for flag in flags:
        channel = persistent_channel(flag)
        if channel is not None:
            by_day[flag.date][channel].append(flag)
    return {
        day: [flag for channel_flags in channels.values() for flag in channel_flags]
        for day, channels in sorted(by_day.items())
        if len(channels) >= ADVERSE_CHANNELS_PER_DAY
    }


def wellness_flag_label(flag) -> str:
    """How a wellness flag is named in evidence: ``hrv_trend:<state>``, ``<metric>_7d:<level>``
    for a 7-day mean, ``<metric>:<level>`` for one night."""
    if flag.basis == "hrv_7d_trend":
        return f"hrv_trend:{flag.level}"
    if flag.basis == "7d_mean":
        return f"{flag.metric}_7d:{flag.level}"
    return f"{flag.metric}:{flag.level}"


#: The nights a wellness flag's figure holds, ending on its date, by its basis: the HRV trend's and a
#: channel's 7-day mean, both of which keep ill nights (``wellness_view``). A ``daily_point`` flag
#: holds its own night alone.
FLAG_NIGHTS: Mapping[str, int] = {"hrv_7d_trend": HRV_TREND_DAYS, "7d_mean": ROLLING_7D_DAYS, "daily_point": 1}


def window_illness(day: datetime.date, ill_days: Mapping[datetime.date, str], nights: int) -> str | None:
    """The recorded illness a figure over the ``nights`` nights ending ``day`` lies inside: the id
    of the latest ill night among them, ``day`` less ``nights - 1`` through ``day``, else None. Why
    an HRV concern's mark decides confirmation: :func:`flags_from_rows`."""
    for back in range(nights):
        illness_id = ill_days.get(day - datetime.timedelta(days=back))
        if illness_id is not None:
            return illness_id
    return None


def flag_illness(flag, ill_days: Mapping[datetime.date, str]) -> str | None:
    """The recorded illness a wellness flag lies inside: a windowed flag (an HRV trend, a 7-day
    mean) by any of its nights, a ``daily_point`` flag by its own (:data:`FLAG_NIGHTS`,
    :func:`window_illness`)."""
    return window_illness(flag.date, ill_days, FLAG_NIGHTS[flag.basis])


def wellness_evidence(
    flags, ill_days: Mapping[datetime.date, str] | None = None
) -> tuple[list[EvidenceRow], list[EvidenceRow]]:
    """The two wellness inputs of :func:`flags_from_rows`, from one window's week-summary
    wellness flags: the adverse wellness days' rows, flag by flag, and every HRV-trend
    concern/alarm row. A row inside a recorded illness carries its ``illness_id`` (``ill_days``,
    read by :func:`flag_illness`)."""
    ill = ill_days or {}
    adverse = [
        EvidenceRow(date=day, metric=wellness_flag_label(flag), value=flag.observed,
                    illness_id=flag_illness(flag, ill))
        for day, day_flags in adverse_wellness_days(flags).items()
        for flag in day_flags
    ]
    hrv = [
        EvidenceRow(date=flag.date, metric=wellness_flag_label(flag), value=flag.observed,
                    illness_id=flag_illness(flag, ill))
        for flag in flags
        if flag.basis == "hrv_7d_trend"
    ]
    return adverse, hrv


FlagName = Literal["overreach_candidate", "headroom_candidate", "anchor_stale_low", "neutral"]
FlagState = Literal["candidate", "confirmed"]


class EvidenceRow(BaseModel):
    """One dated observation backing a flag (citable verbatim)."""

    model_config = ConfigDict(extra="forbid")

    date: datetime.date
    metric: str
    value: float
    target: float | None = None
    #: The recorded illness the row's day lies inside (its episode id), when one does.
    illness_id: str | None = None

    def agent_view(self) -> dict:
        view: dict = {"date": str(self.date), "metric": self.metric, "value": self.value}
        if self.target is not None:
            view["target"] = self.target
        if self.illness_id is not None:
            view["illness_id"] = self.illness_id
        return view


class ExecutionFlag(BaseModel):
    """One rolled-up execution signal for the window."""

    model_config = ConfigDict(extra="forbid")

    flag: FlagName
    state: FlagState = "candidate"
    sport: str | None = None
    window_days: int = WINDOW_DAYS
    evidence: list[EvidenceRow] = Field(default_factory=list)
    summary: str

    def agent_view(self) -> dict:
        view: dict = {
            "flag": self.flag,
            "state": self.state,
            "window_days": self.window_days,
            "summary": self.summary,
        }
        if self.sport is not None:
            view["sport"] = self.sport
        if self.evidence:
            view["evidence"] = [e.agent_view() for e in self.evidence]
        return view


class ExecutionFlagsResult(BaseModel):
    """The window roll-up surfaced on week_review."""

    model_config = ConfigDict(extra="forbid")

    as_of: datetime.date  # the window's last day: the athlete's today at the latest
    window_days: int = WINDOW_DAYS
    # Of the planned sessions DUE in the window (dated in it, by as_of), the share done;
    # None when none was due.
    completion_rate: float | None = None
    # At least two of the adverse-day channels (HRV trend, resting HR, sleep) were each observed
    # on their minimum of nights inside 7 consecutive days of the window (`observed_channels`): "no
    # adverse day" is otherwise no evidence.
    wellness_coverage: bool = False
    flags: list[ExecutionFlag] = Field(default_factory=list)
    #: The ``activity_key`` of each run, ride and swim in the window left out of every evidence class
    #: because its recording is flagged as a glitch (``athlete_flagged``, WP34), oldest first. Empty
    #: when none is, and then the view says nothing about it.
    flagged_left_out: list[str] = Field(default_factory=list)

    def agent_view(self) -> dict:
        view: dict = {
            "as_of": str(self.as_of),
            "window_days": self.window_days,
            "completion_rate": self.completion_rate,
            "wellness_coverage": self.wellness_coverage,
            "flags": [f.agent_view() for f in self.flags],
            "definitions": {
                "candidate": "needs an independent contemporaneous signal before it supports a change",
                "confirmed": (
                    "an independent signal in the window already corroborates it — "
                    "still one input, not a decision on its own"
                ),
                "overreach_candidate": "sessions cost more than their output justifies, with adverse execution",
                "headroom_candidate": (
                    "power-anchored prescriptions repeatedly beaten at low perceived cost, wellness clean "
                    "(no day with two wellness channels persistently off)"
                ),
                "anchor_stale_low": "the overshoot concentrates on prescribed targets — zones are likely set low",
            },
        }
        if any(e.illness_id is not None for f in self.flags for e in f.evidence):
            view["definitions"]["illness_id"] = (
                "the recorded illness the row lies inside (an HRV trend or 7-day mean row: any of its 7 nights "
                "ill); "
                "an HRV concern inside one does not count toward confirming an overreach"
            )
        if self.flagged_left_out:
            from traen.analytics.flagged_recording import flagged_count_sentence

            view["flagged_left_out"] = flagged_count_sentence(
                len(self.flagged_left_out), "left out of every execution flag in this window",
                keys=self.flagged_left_out,
            )
        return view


def _adherence_aggregate(comparison: dict | None) -> tuple[float | None, int, int, str | None]:
    """(mean target delta in PERCENT, over bouts, under bouts, target_metric) from one
    session's comparison (``SessionExecutionReport.comparison``, the comparator's dict).
    ``target_metric`` identifies what the targets were compared against ("power",
    "speed", "heart_rate", …) — an HR-fallback session must not indict a power/pace
    anchor (PR #49 review).

    The comparator (``adherence.classify``) stores each set's
    ``mean_target_delta_pct`` as a FRACTION of the target, whatever the name says
    (0.05 is +5 %; ``execution._round_pct`` reads it the same way), and counts the
    set's bouts as ``over_count`` / ``under_count``. The gates speak percent, so the
    mean is scaled here, once. Compared as stored, a session had to beat its targets
    by 300 % to read as an overshoot, so no overshoot or undershoot evidence ever came
    from real data, and headroom on overshoot, ``anchor_stale_low`` and the threshold
    retest it drives never fired; the tests stored percents, a shape the comparator
    never writes (bug hunt BH-21)."""
    if not comparison or not comparison.get("applicable"):
        return None, 0, 0, None
    deltas: list[float] = []
    over = under = 0
    for s in comparison.get("sets") or []:
        d = s.get("mean_target_delta_pct")
        if d is not None:
            deltas.append(float(d) * 100.0)
        over += int(s.get("over_count") or 0)
        under += int(s.get("under_count") or 0)
    return (
        (statistics.fmean(deltas) if deltas else None),
        over,
        under,
        comparison.get("target_metric"),
    )


def _is_steady(a: ActivityResult) -> bool:
    """Long enough and without detected work bouts — the only sessions whose stored
    decoupling reads as aerobic drift rather than workout shape.

    "Long enough" is the writer's floor as whole-session minutes
    (``_STEADY_MIN_MINUTES``), a necessary condition of any figure the writer
    stores today, compared with ``duration_minutes`` (the timer's, rounded half-up),
    so it never binds on a current row. It guards the rows the 300-pair writer
    stored, short sessions among them, until the retransform, and may go once the
    retransform's second dry run is empty. It does not fix the warm-up ramp's bias
    in an old row long enough to pass: only the retransform does (E-S186).

    "Without detected work bouts" is the bout detector's own verdict,
    ``session_intent.structure == "continuous"`` — the same verdict the
    transformer gates the stored figure on since audit 2.10, so the test is
    redundant with the writer. It stays because rows transformed before 2026-09-03
    hold the old whole-session, every-sport figure until a ``db retransform``, and
    because a reader's premise should survive a writer change. It used to be read off
    ``interval_summary`` being empty — but that column is the generated TITLE
    ("Bike: 60 min endurance @180w") and is populated on 98 % of production
    rows, steady sessions included, so the decoupling leg of the overreach
    trigger could never fire on real data.
    """
    if not a.duration_minutes or a.duration_minutes < _STEADY_MIN_MINUTES:
        return False
    intent = a.session_intent if isinstance(a.session_intent, dict) else {}
    return intent.get("structure") == "continuous"


def _mix_evidence(groups: list[list[EvidenceRow]], cap: int = _MAX_EVIDENCE_ROWS) -> list[EvidenceRow]:
    """Round-robin across evidence classes so every contributing metric keeps
    at least one dated row inside the cap (a flag must expose the evidence
    that caused or confirmed it — PR #49 review)."""
    out: list[EvidenceRow] = []
    idx = 0
    while len(out) < cap and any(idx < len(g) for g in groups):
        for g in groups:
            if idx < len(g) and len(out) < cap:
                out.append(g[idx])
        idx += 1
    return out


def _min_nights(metric: WellnessMetric) -> int:
    """The observed nights a metric's channel needs before it can read as persistently off:
    the HRV trend's floor for the overnight HRV, the 7-day mean's for the others."""
    return HRV_TREND_MIN_SAMPLES if metric is WellnessMetric.OVERNIGHT_HRV else ROLLING_7D_MIN_SAMPLES


def _holds_a_seven_day_reading(dates: list[datetime.date], minimum: int) -> bool:
    """Whether some 7 consecutive days hold at least ``minimum`` of the sorted, distinct ``dates``:
    what a 7-day reading (``ROLLING_7D_DAYS``) needs before it exists."""
    span = datetime.timedelta(days=ROLLING_7D_DAYS - 1)
    return any(dates[i + minimum - 1] - dates[i] <= span for i in range(len(dates) - minimum + 1))


def observed_channels(session: Session, start: datetime.date, end: datetime.date) -> set[str]:
    """The adverse-day channels (``CHANNEL_OF_METRIC``) with a metric OBSERVED on at least its
    7-day minimum of days (``_min_nights``) inside some 7 consecutive days of ``start``..``end``
    — what "wellness clean" can rest on.

    The sync writes eleven rows for every day it fetches, observed or not (a watch in a
    drawer is eleven rows of ``missing_*`` statuses), so counting rows read a month of
    nothing as coverage, and headroom claimed "wellness clean" with no wellness observed
    at all. And since an adverse day takes :data:`ADVERSE_CHANNELS_PER_DAY` channels, a
    window observing fewer could never show one: its "no adverse day" is no evidence
    either (bug hunt BH-23). The same holds for a channel observed on fewer nights than
    its 7-day reading needs: one night per channel cannot show an adverse day (OD-16,
    science pre-review R1 item 10), and neither can five nights scattered wider than one 7-day
    span (science post-review, Must 2)."""
    # Read as every wellness read is (`wellness_view.fetch_wellness_observations`): a stored
    # value below zero is no observation.
    dates_by_metric: dict[WellnessMetric, set[datetime.date]] = defaultdict(set)
    for reading in fetch_wellness_observations(session, start, end, metrics=list(CHANNEL_OF_METRIC)):
        if reading.status == WellnessStatus.OBSERVED and reading.value is not None:
            dates_by_metric[reading.metric].add(reading.date)
    return {
        CHANNEL_OF_METRIC[metric]
        for metric, dates in dates_by_metric.items()
        if _holds_a_seven_day_reading(sorted(dates), _min_nights(metric))
    }


def flags_first_day(as_of: datetime.date, window_days: int = WINDOW_DAYS) -> datetime.date:
    """The first day whose wellness flags the window ending ``as_of`` reads: its first week's
    Monday, since the window reads whole week summaries."""
    from traen.plan.dates import monday_of

    return monday_of(as_of - datetime.timedelta(days=window_days - 1))


def illness_reach_start(as_of: datetime.date, window_days: int = WINDOW_DAYS) -> datetime.date:
    """The first day whose illness the window ending ``as_of`` can read: :func:`flags_first_day`
    less the history a week's wellness flags read with a recorded illness
    (``wellness_view.HRV_ILL_CONTEXT_DAYS``). What ``week_review`` reads the illness days from."""
    from traen.analytics.wellness_view import HRV_ILL_CONTEXT_DAYS

    return flags_first_day(as_of, window_days) - datetime.timedelta(days=HRV_ILL_CONTEXT_DAYS)


def build_execution_flags(
    session: Session, *, as_of: datetime.date, window_days: int = WINDOW_DAYS,
    ill_days: Mapping[datetime.date, str] | None = None,
) -> ExecutionFlagsResult:
    """Aggregate the trailing window into evidence-bearing execution flags.

    ``as_of`` is a day on the athlete's calendar, and the window never ends after their
    today: a later ``as_of`` is read as today. ``week_review`` passes the reviewed week's
    Sunday, up to six days ahead for the running week, which dated the flags next Sunday
    and slid the 28-day window off its first days (bug hunt BH-22).

    ``ill_days`` (each day inside a recorded illness with its id, from
    :func:`illness_reach_start` through ``as_of``) are handed in by ``week_review``, never read
    here: the week summaries' baselines leave them out, the evidence rows carry their ids, and
    an HRV concern inside one does not count toward confirming an overreach (:func:`flags_from_rows`).
    None, as the threshold pipeline calls it: the flags as they were.

    Memoized per request: the threshold pipeline consults this (via
    ``chronic_overshoot_sports``) once per distinct argument shape, and the
    trailing-window walk repeats identically within one request.
    """
    from traen.analytics.week import illness_key
    from traen.memo import memoized, tenant_key
    from traen.timezone import athlete_today

    as_of = min(as_of, athlete_today())
    return memoized(
        ("execution_flags", tenant_key(), as_of, window_days, illness_key(ill_days)),
        lambda: _build_execution_flags_uncached(session, as_of=as_of, window_days=window_days, ill_days=ill_days),
    )


def _build_execution_flags_uncached(
    session: Session, *, as_of: datetime.date, window_days: int = WINDOW_DAYS,
    ill_days: Mapping[datetime.date, str] | None = None,
) -> ExecutionFlagsResult:
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.week import get_week_summary, status_on

    start = as_of - datetime.timedelta(days=window_days - 1)
    activities = activities_on_days(session, start, as_of)

    # Completion + wellness corroboration from the (memoized) week summaries.
    # Wellness is clean when no day in the window is ADVERSE — two independent
    # channels (HRV trend, resting HR, sleep) persistently off on it
    # (`adverse_wellness_days`); sleep and resting HR count beside HRV, since an
    # HRV-only read let headroom claim "wellness clean" past bad sleep/RHR (PR #49
    # review). Coverage is tracked separately: no wellness data at all is
    # unknown, never clean.
    #
    # Completion counts the sessions that were DUE: dated inside the window, read on
    # the week review's own ladder (`status_on`) as of `as_of`. A session still to
    # come, or due later today, is neither done nor missed yet. Summing whole ISO
    # weeks counted every one of them as not completed, and the first ISO week's
    # sessions before the window too, so an athlete who had done everything due read
    # 0.88 on a Wednesday, and the headroom confirmation (>= 0.90) could not hold
    # mid-week (bug hunt BH-22).
    #
    # A session's target deltas are its live comparison against the session its week's matching
    # gives it, on its own day's anchors, as every session view reads it (`matched_comparisons`),
    # never the copy the sync stored on the activity: that one was against whichever session the
    # sync linked then, and an activity whose session was replaced, or that lost its claim, kept it.
    #
    # A week whose report fails is left out of the window whole (its sessions, wellness and
    # activities), logged, never failing the review it sits behind: the reviewed week's own
    # report is built (and would fail) first, by `week_review` itself. A database error surfaces.
    from traen.analytics.execution import matched_comparisons

    planned_total = completed_total = 0
    window_flags = []
    comparisons: dict[str, dict | None] = {}
    left_out: set[str] = set()
    for label in iso_weeks_between(start, as_of):
        try:
            summary = get_week_summary(session, label, ill_days=ill_days)
        except ValueError:  # malformed label can't occur; defensive for week-53 edges
            continue
        try:
            comparisons |= matched_comparisons(session, label, as_of=as_of)
        except SQLAlchemyError:
            raise
        except Exception as exc:  # noqa: BLE001 — one bad week costs the flags that week alone
            log_swallowed(logger, "execution flags left a week out: its report failed", exc, iso_week=label)
            left_out.add(label)
            continue
        for entry in summary.planned.sessions if summary.planned is not None else []:
            if not start <= entry.date <= as_of:
                continue
            status = status_on(entry.date, entry.executed, as_of)
            if status in ("completed", "missed"):
                planned_total += 1
                completed_total += status == "completed"
        window_flags.extend(wf for wf in summary.wellness_flags if start <= wf.date <= as_of)
    if left_out:
        zone = athlete_zone()
        activities = [a for a in activities if iso_week_of(athlete_day(a.started_at, zone)) not in left_out]
    adverse_wellness_rows, hrv_concern_rows = wellness_evidence(window_flags, ill_days)
    completion_rate = (
        round(completed_total / planned_total, 2) if planned_total > 0 else None
    )
    wellness_coverage = len(observed_channels(session, start, as_of)) >= ADVERSE_CHANNELS_PER_DAY
    # Post-session records for the window, fetched HERE so `flags_from_rows`
    # stays session-free and unit-testable. Keyed on raw_activity_id, which is
    # what an ActivityResult carries across a rebuild.
    from traen.interactions.session_report import reports_by_raw_id

    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities])
    flags = flags_from_rows(
        activities,
        adverse_wellness_rows=adverse_wellness_rows,
        hrv_concern_rows=hrv_concern_rows,
        wellness_coverage=wellness_coverage,
        completion_rate=completion_rate,
        window_days=window_days,
        reports=reports,
        comparisons=comparisons,
        ill_days=ill_days,
    )
    return ExecutionFlagsResult(
        as_of=as_of,
        window_days=window_days,
        completion_rate=completion_rate,
        wellness_coverage=wellness_coverage,
        flags=flags,
        flagged_left_out=_flagged_keys(session, activities),
    )


def _flagged_keys(session: Session, activities: list[ActivityResult]) -> list[str]:
    """The window's flagged runs, rides and swims by ``activity_key``, oldest first: no query without one."""
    flagged = [a for a in activities if a.sport_type.value in _EVIDENCE_SPORTS and athlete_flagged(a.anomalies)]
    if not flagged:
        return []
    from traen.analytics.week import activity_keys

    keys = activity_keys(session, [str(a.id) for a in flagged])
    ordered = sorted(flagged, key=lambda a: (a.started_at, str(a.id)))
    return [keys[str(a.id)] for a in ordered if str(a.id) in keys]


def flags_from_rows(
    activities: list[ActivityResult],
    *,
    adverse_wellness_rows: list[EvidenceRow],
    hrv_concern_rows: list[EvidenceRow],
    wellness_coverage: bool,
    completion_rate: float | None,
    window_days: int = WINDOW_DAYS,
    reports: dict | None = None,
    comparisons: dict[str, dict | None] | None = None,
    ill_days: Mapping[datetime.date, str] | None = None,
) -> list[ExecutionFlag]:
    """The pure flag rules over pre-fetched rows (session-free, unit-testable).

    ``comparisons`` maps an activity's analytics id to the comparison of the planned session
    it completed (``execution.matched_comparisons``); an activity with none brings no
    target-delta evidence.

    ``adverse_wellness_rows`` are the window's adverse wellness DAYS, flag by flag
    (``adverse_wellness_days``): any of them withholds headroom. ``hrv_concern_rows``
    are every HRV-trend concern/alarm in the window, adverse day or not: one of them
    within :data:`_PROXIMITY_DAYS` of a sport's adverse sessions confirms its overreach.

    ``ill_days`` maps each day inside a recorded illness to its id (WORKLOG D220). A session's
    evidence row dated inside one carries that ``illness_id``. An HRV-trend concern is inside an
    illness when any night of its trend is ill, any day from its date less ``HRV_TREND_DAYS - 1``
    through its date (:func:`window_illness`): the trend keeps ill nights, so a concern can
    last from the last ill day through six days after it. Such a concern carries that illness's
    id and does not count toward confirming an overreach: illness confounds non-functional
    overreaching, and diagnosing the overtraining syndrome requires excluding infection (Meeusen
    2013, E-S201). The flag stays a candidate, the concern shown beside it with its mark. An
    adverse wellness day inside an illness still withholds headroom: an ill week is no week of
    clean wellness.

    ``reports`` maps ``raw_activity_id`` to a post-session record and is passed
    in rather than queried, so this stays session-free. It is what makes the
    RPE-delta evidence available on a device-synced session at all. A run has no
    ``rpe_delta`` (E-S168), so it raises neither overreach_candidate nor
    headroom_candidate, and its anchor_stale_low reads overshoot alone, as an unrated
    window does (``med_rpe is None``).

    A session's evidence is dated on the ATHLETE'S calendar (``athlete_day``), the
    calendar the wellness rows, the window and the plan already speak: on the UTC
    date a 00:30 Monday session in Copenhagen was Sunday's, counted in the previous
    ISO week for the headroom confirmation, and every evening session west of UTC
    was the next day's (bug hunt BH-58).
    """
    reports = reports or {}
    comparisons = comparisons or {}
    ill = ill_days or {}

    def marked(row: EvidenceRow) -> EvidenceRow:
        illness_id = row.illness_id or window_illness(row.date, ill, FLAG_NIGHTS["hrv_7d_trend"])
        return row if illness_id == row.illness_id else row.model_copy(update={"illness_id": illness_id})

    hrv_rows = [marked(r) for r in hrv_concern_rows]
    # Only a concern outside every recorded illness can confirm an overreach (the docstring).
    hrv_concern_dates = {r.date for r in hrv_rows if r.illness_id is None}
    ill_hrv_dates = {r.date for r in hrv_rows if r.illness_id is not None}
    zone = athlete_zone()
    flags: list[ExecutionFlag] = []
    for sport in _EVIDENCE_SPORTS:
        # A recording flagged as a glitch is no evidence in any class: each is an effort measured
        # against an anchor or a target (WP34). Its time and load still count elsewhere.
        rows = [a for a in activities if a.sport_type.value == sport and not athlete_flagged(a.anomalies)]
        if not rows:
            continue

        rpe_rows: list[EvidenceRow] = []
        decoupling_rows: list[EvidenceRow] = []
        anchored_overshoot_rows: list[EvidenceRow] = []
        undershoot_rows: list[EvidenceRow] = []
        for a in rows:
            date = athlete_day(a.started_at, zone)
            illness_id = ill.get(date)
            eff = session_efficiency(a, reports.get(a.raw_activity_id))
            if eff.rpe_delta is not None:
                rpe_rows.append(
                    EvidenceRow(date=date, metric="rpe_delta", value=eff.rpe_delta, target=0.0,
                                illness_id=illness_id)
                )
            # One formula across the window: an older run's figure is converted (`decoupling_pct`).
            decoupling = decoupling_pct(a)
            if _is_steady(a) and decoupling is not None and decoupling >= _DECOUPLING_HIGH_PCT:
                decoupling_rows.append(
                    EvidenceRow(
                        date=date,
                        metric="hr_pace_decoupling_pct",
                        value=round(float(decoupling), 1),
                        target=_DECOUPLING_HIGH_PCT,
                        illness_id=illness_id,
                    )
                )
            mean_delta, _over, _under, target_metric = _adherence_aggregate(comparisons.get(str(a.id)))
            if mean_delta is not None:
                if mean_delta >= _TARGET_DELTA_OVERSHOOT_PCT:
                    # Only power/pace-anchored targets can indict an anchor —
                    # HR-fallback (or unknown-metric) overshoot cannot.
                    if target_metric not in (None, "heart_rate"):
                        anchored_overshoot_rows.append(
                            EvidenceRow(
                                date=date,
                                metric="target_delta_pct",
                                value=round(mean_delta, 1),
                                target=_TARGET_DELTA_OVERSHOOT_PCT,
                                illness_id=illness_id,
                            )
                        )
                elif mean_delta <= _TARGET_DELTA_UNDERSHOOT_PCT:
                    undershoot_rows.append(
                        EvidenceRow(
                            date=date,
                            metric="target_delta_pct",
                            value=round(mean_delta, 1),
                            target=_TARGET_DELTA_UNDERSHOOT_PCT,
                            illness_id=illness_id,
                        )
                    )

        rpe_deltas = [r.value for r in rpe_rows]
        med_rpe = statistics.median(rpe_deltas) if len(rpe_deltas) >= _MIN_RPE_SESSIONS else None

        # Overreach: costlier than output justifies + adverse execution.
        if med_rpe is not None and med_rpe >= RPE_DELTA_BAND and (
            len(decoupling_rows) >= _MIN_ADVERSE_SESSIONS
            or len(undershoot_rows) >= _MIN_ADVERSE_SESSIONS
        ):
            # Confirmation needs the HRV concern to be contemporaneous with
            # THIS sport's adverse sessions, not merely inside the window.
            sport_dates = {r.date for r in rpe_rows + decoupling_rows + undershoot_rows}

            def near(dates: set[datetime.date]) -> bool:
                return any(abs((h - d).days) <= _PROXIMITY_DAYS for h in dates for d in sport_dates)

            corroborated = near(hrv_concern_dates)
            # A concern inside a recorded illness is shown beside the candidate, never counted.
            set_aside = not corroborated and near(ill_hrv_dates)
            shown_hrv = (
                [r for r in hrv_rows if r.illness_id is None] if corroborated
                else [r for r in hrv_rows if r.illness_id is not None] if set_aside else []
            )
            state: FlagState = "confirmed" if corroborated else "candidate"
            flags.append(
                ExecutionFlag(
                    flag="overreach_candidate",
                    state=state,
                    sport=sport,
                    window_days=window_days,
                    evidence=_mix_evidence([decoupling_rows, undershoot_rows, shown_hrv, rpe_rows]),
                    summary=(
                        f"{sport}: median rpe_delta +{med_rpe:.1f} with "
                        f"{len(decoupling_rows)} high-decoupling (steady) and "
                        f"{len(undershoot_rows)} under-target sessions in {window_days}d"
                        + (
                            f" — HRV trend corroborates within {_PROXIMITY_DAYS}d"
                            if corroborated
                            else f" — the HRV trend's concern within {_PROXIMITY_DAYS}d lies inside a recorded "
                            "illness, so it does not count toward confirmation"
                            if set_aside
                            else ""
                        )
                    ),
                )
            )

        # Headroom: prescriptions repeatedly beaten at low perceived cost, wellness clean. It can
        # lead Claude to raise load, so it counts only the power- and pace-anchored overshoots:
        # an HR-fallback one cannot indict an anchor (above), nor show headroom (OD-14, science
        # pre-review R1 item 10).
        if (
            med_rpe is not None
            and med_rpe <= -RPE_DELTA_BAND
            and len(anchored_overshoot_rows) >= _MIN_OVERSHOOT_SESSIONS
            # "Wellness clean" requires wellness DATA and no adverse wellness
            # day in the window (two independent channels persistently off,
            # `adverse_wellness_days`) — no coverage is unknown, never clean.
            and wellness_coverage
            and not adverse_wellness_rows
        ):
            overshoot_weeks = {iso_week_of(r.date) for r in anchored_overshoot_rows}
            # Confirmation needs OBSERVED completion — an unplanned window
            # cannot upgrade the flag.
            confirmed = (
                len(overshoot_weeks) >= 2
                and completion_rate is not None
                and completion_rate >= _HEADROOM_COMPLETION
            )
            flags.append(
                ExecutionFlag(
                    flag="headroom_candidate",
                    state="confirmed" if confirmed else "candidate",
                    sport=sport,
                    window_days=window_days,
                    evidence=_mix_evidence([anchored_overshoot_rows, rpe_rows]),
                    summary=(
                        f"{sport}: {len(anchored_overshoot_rows)} sessions beat prescribed targets "
                        f"with median rpe_delta {med_rpe:.1f} in {window_days}d"
                        + (f", completion {completion_rate:.0%}" if completion_rate is not None else "")
                    ),
                )
            )

        # Stale-low anchor: the overshoot concentrates on prescribed targets and
        # the athlete is not grinding for it.
        if len(anchored_overshoot_rows) >= _MIN_OVERSHOOT_SESSIONS and (
            med_rpe is None or med_rpe <= 0
        ):
            mean_over = statistics.fmean(r.value for r in anchored_overshoot_rows)
            flags.append(
                ExecutionFlag(
                    flag="anchor_stale_low",
                    state="candidate",
                    sport=sport,
                    window_days=window_days,
                    evidence=anchored_overshoot_rows[:_MAX_EVIDENCE_ROWS],
                    summary=(
                        f"{sport}: executions exceed power/pace-anchored targets by "
                        f"{mean_over:.1f}% mean across {len(anchored_overshoot_rows)} sessions "
                        "— the anchor is likely set low; a retest would settle it before more "
                        "sessions are targeted on it"
                    ),
                )
            )

    if not flags:
        flags.append(
            ExecutionFlag(
                flag="neutral",
                state="candidate",
                window_days=window_days,
                summary=f"no chronic over/under pattern in the last {window_days}d",
            )
        )
    return flags


def chronic_overshoot_sports(session: Session, *, as_of: datetime.date) -> set[str]:
    """Sports whose window shows ``anchor_stale_low`` — the Phase-4 hook the
    threshold pipeline reads for its ``execution_exceeds_zones`` retest reason."""
    result = build_execution_flags(session, as_of=as_of)
    return {f.sport for f in result.flags if f.flag == "anchor_stale_low" and f.sport}
