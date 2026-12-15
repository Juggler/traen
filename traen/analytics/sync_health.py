"""Is the mirror COMPLETE? — the checks that catch data which never arrived.

Distinct from validity. Pipeline gap 8 asks whether the data we hold can be
trusted (implausible streams, HR dropouts, device quirks); this module asks
whether the data we hold is all of it. They share a reporting surface
(``sync_status``), so gap 8 should extend this report rather than build a second.

Why this exists. Two failures ran undetected in production:

1. Friday 2026-08-07's two bike rides uploaded from the watch two days late. The
   sync window was keyed on activity START DATE and had already advanced past
   them, so no future sync could ever list them again. (The wide listing window
   in ``traen.sync.service`` is the fix; ``LATE_ARRIVAL`` reports it working.)
2. One athlete's feed returned zero observed wellness metrics for nine
   consecutive days — behind syncs that completed green every eight hours,
   because the only freshness signal was "did a sync run", which was always yes.

Each check below is keyed to an observed failure, not to a hypothetical one. All
are read-only and athlete-scoped by RLS like every other query. One reports the
opposite of a gap, on the same surface: MANUAL_OVERLAP_KEPT, a self-report and a
watch recording of its sport that both stand, both counted in load (:func:`kept_overlaps`).

**Two kinds of finding, and ``ok`` answers for one** (the toolkit evaluation's #10,
2026-10-17). Most findings are about the SYNC: whether the mirror is complete
(SYNC_FAILING, MIRROR_STALE, SILENT_SYNC, TRANSFORM_BACKLOG, and the information-level
RESCORE_QUEUED and LATE_ARRIVAL, which are the sync pipeline working). Two are about the
athlete's SESSIONS (:data:`ADHERENCE_CODES`): a planned session nothing was recorded for,
and a self-report kept beside a recording. Both are questions for the athlete, and
``ok`` is sync health only, so neither ever turns it false: a skipped session read as
``ok: false``, a sync problem that was not there.

Every day in this module is a day on the ATHLETE'S calendar (``traen.timezone``,
audit §2.14): the anchor ``today``, the wellness dates, the plan's days, the day a
recorded activity is keyed to, and both sides of the late-arrival lag. That lag
once subtracted the date written in the session's GMT start string from the UTC
date of ``ingested_at``, under an anchor read from the host's clock — three
calendars in one subtraction — and around local midnight it read a day short.
Stored instants (``started_at``, ``ingested_at``; naive UTC on read) convert
through ``athlete_day``; ``as_of`` defaults to ``athlete_today``, never to
``date.today()``.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session

from traen.db.models import (
    ActivityResult,
    RawActivity,
    SyncRun,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.enums import SportType
from traen.sync.supersession import overlaps
from traen.timezone import athlete_day, athlete_today, athlete_zone, naive_utc, utc_bounds_for_local_days
from traen.transformers.garmin import recorded_swim_minutes

# Syncs are scheduled hourly (the Scaleway Job mirror-sync, infra/scaleway/jobs.tf), so 12h without one
# that finished means the runner or the feed has been down for half a day — not that a run was skipped
# or Garmin had a short outage (a failed run alone is SYNC_FAILING, a warning).
STALE_AFTER_HOURS = 12
# Consecutive all-missing wellness days before the feed is called dead. Three is
# past any single travel day or forgotten charge.
SILENT_WELLNESS_DAYS = 3
# Days of upload lag that count as normal. Measured against the archive on
# 2026-08-09: of activities arriving under a working window, 9 landed same-day
# and 10 the next day — lag 0 and 1 ARE the normal distribution. So a planned
# session is only "not recorded" once it is older than this, and an arrival at
# or beyond it is the anomaly worth reporting. (Measured on the UTC-date
# subtraction the lag used then; on the athlete's calendar a session ingested
# just after local midnight counts one day more. Not re-measured.)
NORMAL_UPLOAD_LAG_DAYS = 2
PLANNED_LOOKBACK_DAYS = 14
LATE_ARRIVAL_LOOKBACK_DAYS = 30
#: How far back MANUAL_OVERLAP_KEPT asks about a kept pair: the two weeks PLANNED_NOT_RECORDED
#: asks about a missing session — what an athlete can still answer "one session" or "two"
#: about. ``recent_activities`` marks a pair's rows whenever it lists them.
KEPT_OVERLAP_LOOKBACK_DAYS = PLANNED_LOOKBACK_DAYS
#: The channels only a WORN watch reports — what SILENT_SYNC counts. Weight comes from
#: a scale (or a manual entry) and endurance score is a vendor composite: a weigh-in
#: every third day broke the silent streak of a watch left in a drawer, and the check
#: certified a dead feed (bug hunt BH-55).
WATCH_METRICS = (
    WellnessMetric.OVERNIGHT_HRV,
    WellnessMetric.RESTING_HR,
    WellnessMetric.SLEEP_DURATION,
    WellnessMetric.STRESS_SCORE,
    WellnessMetric.BODY_BATTERY_HIGH,
    WellnessMetric.BODY_BATTERY_LOW,
)


def watch_reading() -> ColumnElement[bool]:
    """A stored wellness row that is the watch reporting: one of :data:`WATCH_METRICS`, observed,
    at a value of 0 or more.

    A value below zero is no reading, whatever status it was stored under: no wellness metric can
    be negative. The legacy stress rows stored as observed at Garmin's -1/-2 "not measured"
    sentinel (BH-36) stay in the mirror until the wellness re-fetch (repair R4) rewrites them, and
    a day whose only watch row was one read as a day the watch reported. Every wellness read draws
    the same line (``wellness_view.wellness_reading``, WP6), and so does the sync's upsert
    (``traen.sync.wellness``, WP5): SILENT_SYNC and ``sync_status.latest_wellness`` read this one
    predicate, so the three agree about which days the watch reported."""
    return and_(
        WellnessObservation.metric.in_(WATCH_METRICS),
        WellnessObservation.status == WellnessStatus.OBSERVED,
        WellnessObservation.value >= 0,
    )


def _utc_now() -> dt.datetime:
    """Now as NAIVE UTC — the form every DB datetime is read back in (UTCDateTime)."""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


#: The one ``SyncRun.status`` that did not finish. ``ok`` and ``degraded`` both finished.
FAILED = "failed"


class SyncAttempt(BaseModel):
    """One sync attempt (a ``SyncRun`` row): when it ended, how, and what failed inside it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    completed_at: dt.datetime  # when it ended: naive UTC, as the column reads back
    status: str  # ok | degraded | failed (``SyncRun.status``)
    error: str | None = None
    fit_failures: int | None = None
    transform_failed: int | None = None

    def failures(self) -> dict[str, int]:
        """Each failure count that is not zero, by its column: what made a finished attempt ``degraded``."""
        counts = {"fit_failures": self.fit_failures, "transform_failed": self.transform_failed}
        return {name: n for name, n in counts.items() if n}


class LastSync(BaseModel):
    """What "the last sync" is, the one answer every surface states (:func:`last_sync`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finished: SyncAttempt | None  # the newest attempt that finished
    window_end: dt.date | None  # the furthest day a finished attempt reached
    latest: SyncAttempt | None  # the newest attempt, finished or failed

    @property
    def failed_attempt(self) -> SyncAttempt | None:
        """The newest attempt when it failed, else None: an event apart from ``finished``. A degraded
        newest attempt is ``finished`` itself, so it is stated there, once."""
        return self.latest if self.latest is not None and self.latest.status == FAILED else None


def _attempt(run: SyncRun | None) -> SyncAttempt | None:
    if run is None:
        return None
    return SyncAttempt(
        completed_at=naive_utc(run.completed_at), status=run.status, error=run.error, fit_failures=run.fit_failures,
        transform_failed=run.transform_failed,
    )


def last_sync(session: Session) -> LastSync:
    """The last sync that finished and the newest attempt, from the ``SyncRun`` log — the one
    reader of "the last sync" for every surface that states it (``sync_status``, the overview,
    ``query_training_data``'s note, :func:`check_sync_health`) and for where the next sync
    starts (``SyncService``).

    An attempt FINISHED unless its status is ``failed``: a ``degraded`` one finished with some
    activity's FIT file not downloaded or its transform failed, and it advances the window like
    an ``ok`` one (``SyncService._get_last_completed_window_end`` says why). ``finished`` is the
    newest such attempt and ``window_end`` the furthest day any of them reached, which is where
    the next sync starts. ``latest`` is the newest attempt of any status, so a failed one stands
    beside the last that finished instead of passing for it: an empty day after a failed attempt
    is missing, not empty. Newest is by ``completed_at``, every attempt's end, failures included.
    """
    newest = select(SyncRun).order_by(SyncRun.completed_at.desc(), SyncRun.id.desc()).limit(1)
    latest = session.execute(newest).scalar_one_or_none()
    if latest is None:
        return LastSync(finished=None, window_end=None, latest=None)
    finished = (
        latest if latest.status != FAILED
        else session.execute(newest.where(SyncRun.status != FAILED)).scalar_one_or_none()
    )
    window_end = (
        session.execute(select(func.max(SyncRun.window_end)).where(SyncRun.status != FAILED)).scalar_one()
        if finished is not None else None
    )
    return LastSync(finished=_attempt(finished), window_end=window_end, latest=_attempt(latest))


FindingCode = Literal[
    "SYNC_FAILING",
    "MIRROR_STALE",
    "SILENT_SYNC",
    "PLANNED_NOT_RECORDED",
    "TRANSFORM_BACKLOG",
    "RESCORE_QUEUED",
    "LATE_ARRIVAL",
    "MANUAL_OVERLAP_KEPT",
]


#: The findings about the athlete's sessions rather than the sync: a planned session nothing
#: was recorded for (skipped, or never uploaded) and a self-report kept beside a recording of
#: its sport (one session counted twice, or two sessions). The athlete answers both; neither
#: says the mirror is incomplete, so neither sets ``ok`` false (the toolkit evaluation's #10).
#: Every other code is the sync's own. A reader that needs one kind filters on
#: :attr:`SyncFinding.kind`; ``SyncHealth.findings`` holds both, in check order.
ADHERENCE_CODES: frozenset[FindingCode] = frozenset({"PLANNED_NOT_RECORDED", "MANUAL_OVERLAP_KEPT"})


class SyncFinding(BaseModel):
    """One completeness problem, stated so a coach can act on it."""

    code: FindingCode
    severity: Literal["info", "warn", "critical"]
    detail: str
    dates: list[dt.date] = Field(default_factory=list)

    @property
    def kind(self) -> Literal["sync", "adherence"]:
        """``adherence`` for a finding about the athlete's sessions (:data:`ADHERENCE_CODES`),
        ``sync`` for one about the mirror."""
        return "adherence" if self.code in ADHERENCE_CODES else "sync"

    def agent_view(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "detail": self.detail,
            **({"dates": [d.isoformat() for d in self.dates]} if self.dates else {}),
        }


class SyncHealth(BaseModel):
    checked_on: dt.date
    findings: list[SyncFinding] = Field(default_factory=list)

    @property
    def sync_findings(self) -> list[SyncFinding]:
        """The findings about the sync, in check order."""
        return [f for f in self.findings if f.kind == "sync"]

    @property
    def adherence(self) -> list[SyncFinding]:
        """The findings about the athlete's sessions (:data:`ADHERENCE_CODES`), in check order."""
        return [f for f in self.findings if f.kind == "adherence"]

    @property
    def ok(self) -> bool:
        """True when the sync found nothing beyond informational. Sync health only: an
        adherence finding, whatever its severity, never turns it false."""
        return not [f for f in self.sync_findings if f.severity != "info"]

    def agent_view(self) -> dict:
        """Compact dict for the MCP/tool surface: ``ok``, the sync ``findings`` and, apart, the
        ``adherence`` findings, each list omitted when empty."""
        out: dict = {"checked_on": self.checked_on.isoformat(), "ok": self.ok}
        if self.sync_findings:
            out["findings"] = [f.agent_view() for f in self.sync_findings]
        if self.adherence:
            out["adherence"] = [f.agent_view() for f in self.adherence]
        return out


def check_sync_health(
    session: Session, *, as_of: dt.date | None = None, runs: LastSync | None = None
) -> SyncHealth:
    """Run every completeness check for the athlete in scope.

    ``as_of`` is a day on the athlete's calendar — the one the wellness rows and
    the plan's days are on — and defaults to ``athlete_today()``. Anchored on the
    UTC or host date instead, the newest local day of every window below sits
    outside it for the hours the two calendars disagree. ``runs`` is :func:`last_sync`
    when the caller has read it already, so a surface that states it reads it once.
    """
    today = as_of or athlete_today()
    runs = runs or last_sync(session)
    findings: list[SyncFinding] = []
    findings.extend(_check_runs(runs))
    findings.extend(_check_silent_wellness(session, today))
    findings.extend(_check_planned_not_recorded(session, today))
    findings.extend(_check_transform_backlog(session, runs))
    findings.extend(_check_late_arrivals(session, today))
    findings.extend(_check_kept_overlaps(session, today))
    return SyncHealth(checked_on=today, findings=findings)


def _check_runs(runs: LastSync) -> list[SyncFinding]:
    """The sync process itself: is it running, and is it finishing?"""
    latest = runs.latest
    out: list[SyncFinding] = []
    if runs.finished is None:
        # No completed run ever. On a brand-new athlete this is simply the truth.
        if latest is not None:
            out.append(
                SyncFinding(
                    code="SYNC_FAILING",
                    severity="critical",
                    detail=f"no sync has ever completed; last attempt failed: {latest.error or 'unknown error'}",
                )
            )
        return out

    # completed_at is stored as naive UTC; compare on the same footing.
    age_hours = (_utc_now() - runs.finished.completed_at).total_seconds() / 3600
    if age_hours > STALE_AFTER_HOURS:
        out.append(
            SyncFinding(
                code="MIRROR_STALE",
                severity="critical",
                detail=(
                    f"last completed sync was {age_hours:.0f}h ago "
                    f"(stale after {STALE_AFTER_HOURS}h) — recent days are missing, not empty"
                ),
            )
        )
    if latest is not None and latest.status == FAILED:
        out.append(
            SyncFinding(
                code="SYNC_FAILING",
                severity="warn",
                detail=f"most recent sync attempt failed: {latest.error or 'unknown error'}",
            )
        )
    return out


def _check_silent_wellness(session: Session, today: dt.date) -> list[SyncFinding]:
    """A feed that is fetched but reports nothing.

    The signature that made this necessary: ten wellness rows written per day,
    every one of them a ``missing_*`` status, for nine days running, while sync
    reported success throughout. Counting ROWS says the sync worked; only
    counting OBSERVED values says the watch stopped — and only the watch's own
    channels, at a real value (:func:`watch_reading`): a scale weigh-in is not the
    watch reporting, and nor is a legacy stress row at the -1 "not measured" sentinel.
    """
    # Walk back from yesterday — today is still being written by the trailing-edge
    # re-ingest, so a partial day is not evidence of anything.
    observed_dates = set(
        session.execute(
            select(WellnessObservation.date)
            .where(watch_reading(), WellnessObservation.date >= today - dt.timedelta(days=60))
            .distinct()
        ).scalars()
    )
    any_row = session.execute(select(func.count(WellnessObservation.id))).scalar_one()
    if not any_row:
        return []  # never synced wellness at all — not this check's business

    silent: list[dt.date] = []
    day = today - dt.timedelta(days=1)
    while day >= today - dt.timedelta(days=60):
        if day in observed_dates:
            break
        silent.append(day)
        day -= dt.timedelta(days=1)

    if len(silent) < SILENT_WELLNESS_DAYS:
        return []
    return [
        SyncFinding(
            code="SILENT_SYNC",
            severity="critical",
            detail=(
                f"{len(silent)} consecutive days with no watch metric observed (HRV, resting HR, "
                f"sleep, stress, Body Battery; since {silent[-1].isoformat()}) while sync reported "
                "success — the watch is not reporting, or the Garmin token is dead. Do not read "
                "this as recovered/rested."
            ),
            dates=sorted(silent),
        )
    ]


def _check_planned_not_recorded(session: Session, today: dt.date) -> list[SyncFinding]:
    """A session the plan prescribed, on a day now past the normal upload lag,
    that no activity was matched to — device OR self-reported.

    This is the check that would have surfaced the lost Friday rides: the plan
    already knew a bike session belonged there. It cannot decide WHY the session
    is absent — a watch that never uploaded and an athlete who skipped look
    identical from here — so it reports, and the athlete's Claude can ask. It is an
    adherence finding (:data:`ADHERENCE_CODES`): the athlete answers it, and it never
    turns ``ok`` false; a sync that stopped delivering shows as MIRROR_STALE or
    SYNC_FAILING, and a watch that stopped reporting as SILENT_SYNC.

    "Matched" is the completion rule (``traen.plan.completion``) as the week
    summary reads it (``analytics.week``'s ``get_planned_summary``), as the
    past/done guard does (``analytics.executed_sessions``): the sync's link, a
    date-shifted one included, else the same-day, same-sport inference, which
    never lets a standing commitment's occurrence claim a session. So this and
    ``week_review`` cannot disagree. A private same-day, same-sport rule here reported a session
    done a day late as not recorded ("ask before assuming"), while ``week_review``
    counted it completed, and let a commute make a missed ride "recorded" (bug
    hunt BH-32). The plan's days and the matcher's are the athlete's calendar
    (audit §2.14).
    """
    # Imported here: ``analytics.week`` brings the plan, the commitments and the
    # transform's intent chain with it, which none of this module's other checks need.
    from traen.analytics.week import get_planned_summary
    from traen.plan.dates import iso_week_of

    newest = today - dt.timedelta(days=NORMAL_UPLOAD_LAG_DAYS)
    oldest = today - dt.timedelta(days=PLANNED_LOOKBACK_DAYS)
    if newest < oldest:
        return []

    days = [oldest + dt.timedelta(days=i) for i in range((newest - oldest).days + 1)]
    # One summary per ISO week the lookback touches (three at most), each loading its
    # plan week once — never one load per day, which put 13 plan-week loads behind
    # every `sync_status` call (pipeline audit §2.15).
    missing: list[tuple[dt.date, str]] = []
    for iso_week in sorted({iso_week_of(d) for d in days}):
        # A malformed stored week is the week reader's to say (its summary carries a note and no
        # sessions), so it never takes the report down; nothing else is caught here: a database
        # error has aborted the shared transaction, and the next check would only fail with a
        # less useful one.
        sessions = get_planned_summary(session, iso_week).sessions
        missing.extend((s.date, s.title or s.sport) for s in sessions if oldest <= s.date <= newest and not s.executed)
    missing.sort(key=lambda m: m[0])

    if not missing:
        return []
    listed = ", ".join(f"{d.isoformat()} {title}" for d, title in missing[:6])
    more = f" (+{len(missing) - 6} more)" if len(missing) > 6 else ""
    return [
        SyncFinding(
            code="PLANNED_NOT_RECORDED",
            severity="warn",
            detail=(
                f"{len(missing)} planned session(s) have no activity matched to them "
                f"and are now older than the normal {NORMAL_UPLOAD_LAG_DAYS}-day upload lag: "
                f"{listed}{more}. Either it was not done, or it never uploaded — ask before "
                "assuming a missed session."
            ),
            dates=sorted({d for d, _ in missing}),
        )
    ]


def _check_transform_backlog(session: Session, runs: LastSync) -> list[SyncFinding]:
    """Raw rows that arrived but never became results — invisible to every read —
    and, apart from them, the re-score queue.

    An unprocessed raw that HAS a result is queued for re-scoring: a threshold
    declaration re-flags the sport's recent raws (``threshold_state.declare``), as
    ``traen db retransform`` does, and leaves each result in place until a sync
    re-derives it. Every read still serves those activities, so they are
    RESCORE_QUEUED, information only. Counted as the backlog, a declaration turned
    ``ok`` false and called half a year of sessions "absent from load" until the
    next sync (bug hunt BH-33).

    A re-score can fail: the raw then stays queued, its previous result still served,
    and every sync retries it. Nothing records when a raw was queued, so the queue
    alone cannot tell a failing re-score from a declaration made since the last sync;
    but every sync tries the whole queue and records how many transforms failed
    (``SyncRun.transform_failed``). When the last sync that finished failed some, the
    finding says so, still as information: those activities are served, with their
    previous results. Read as "the next sync re-derives them", a re-score that kept
    failing would have sat in the queue unremarked for good.
    """
    cutoff = _utc_now() - dt.timedelta(days=1)
    has_result = select(ActivityResult.id).where(ActivityResult.raw_activity_id == RawActivity.id).exists()
    stuck, queued = session.execute(
        select(
            func.count(RawActivity.id).filter(~has_result, RawActivity.ingested_at < cutoff),
            func.count(RawActivity.id).filter(has_result),
        ).where(RawActivity.processed == False)  # noqa: E712
    ).one()
    last_failed = runs.finished.transform_failed if runs.finished is not None else None
    out: list[SyncFinding] = []
    if stuck:
        out.append(
            SyncFinding(
                code="TRANSFORM_BACKLOG",
                severity="warn",
                detail=(
                    f"{stuck} activity(ies) ingested over a day ago still have no result row — "
                    "they are absent from load, zones and benchmarks"
                ),
            )
        )
    if queued:
        detail = (
            f"{queued} activity(ies) queued to be re-scored (a threshold declaration or a retransform "
            "re-flags them); every read serves their current results until a sync re-derives them"
        )
        if last_failed:
            detail += (
                f". The last sync could not transform {last_failed} activity(ies), so a re-score may be "
                "failing: sync_now retries them and names any still waiting"
            )
        out.append(SyncFinding(code="RESCORE_QUEUED", severity="info", detail=detail))
    return out


def _garmin_activity_day(gmt: str | None, local: str | None, zone: dt.tzinfo) -> dt.date | None:
    """The session's day on the athlete's calendar, from the two start keys a
    Garmin listing row carries.

    ``startTimeGMT`` is the instant the transform stores as ``started_at``,
    parsed by the same function (``parse_start_time_gmt``) and converted
    through the athlete's zone, so this and every other day-keyed read agree
    about which day the activity is on. ``startTimeLocal`` is the device's own
    clock — already a calendar date, taken as written — and only consulted when
    there is no GMT key. ``None`` when neither parses; the caller skips the row.
    """
    # Imported here, like the plan loader above: ``traen.transformers.garmin``
    # brings the whole transform chain with it, and none of this module's
    # importers — ``pipeline_health``, ``evidence_plan``, the ``sync_status``
    # tool — load that chain otherwise.
    from traen.transformers.garmin import parse_start_time_gmt

    if gmt:
        try:
            return athlete_day(parse_start_time_gmt(str(gmt)), zone)
        except ValueError:
            pass
    if local:
        try:
            return dt.date.fromisoformat(str(local)[:10])
        except ValueError:
            return None
    return None


def _check_late_arrivals(session: Session, today: dt.date) -> list[SyncFinding]:
    """Informational: activities the WIDE listing window rescued.

    Every row here would have been lost permanently under the old incremental
    window, so a non-zero count is the lookback earning its keep — and the
    measurement that says whether ``sync_listing_lookback_days`` is set right.

    The lag is counted in days of the ATHLETE'S calendar on both sides: the
    session's day (``_garmin_activity_day``) and the day it arrived
    (``athlete_day(ingested_at)``). That is the calendar the listing window is
    measured in — the sync reaches back ``sync_listing_lookback_days`` from
    ``athlete_today`` — so a lag here is comparable to the setting it judges.
    It was the UTC date of ``ingested_at`` minus the date written in the GMT
    (or, when absent, the local) start string: a day short around local
    midnight, and never on the calendar the rest of this module anchors on.
    """
    # Project the two date keys in SQL rather than loading `raw_data`: the blob
    # is the whole Garmin activity summary, and a month of them was pulled here
    # to read ten characters each (the `activity_provenance_by_raw_id` pattern).
    started_gmt = RawActivity.raw_data["startTimeGMT"].as_string()
    started_local = RawActivity.raw_data["startTimeLocal"].as_string()
    rows = session.execute(
        select(started_gmt, started_local, RawActivity.ingested_at).where(
            RawActivity.provider == "garmin",
            RawActivity.ingested_at >= _utc_now() - dt.timedelta(days=LATE_ARRIVAL_LOOKBACK_DAYS),
        )
    ).all()

    zone = athlete_zone()
    lags: list[int] = []
    for gmt, local, ingested in rows:
        day = _garmin_activity_day(gmt, local, zone)
        if day is None:
            continue
        lag = (athlete_day(ingested, zone) - day).days
        if lag >= NORMAL_UPLOAD_LAG_DAYS:
            lags.append(lag)

    if not lags:
        return []
    return [
        SyncFinding(
            code="LATE_ARRIVAL",
            severity="info",
            detail=(
                f"{len(lags)} activity(ies) in the last {LATE_ARRIVAL_LOOKBACK_DAYS} days arrived "
                f"{min(lags)}-{max(lags)} days after the session — recovered by the listing "
                "lookback, and lost entirely without it"
            ),
        )
    ]


class KeptOverlap(BaseModel):
    """A self-report and a device recording of its sport that both stand, so both count in
    load: perhaps one session counted twice, perhaps two sessions (a ride and a commute)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    day: dt.date  # the self-report's day on the athlete's calendar
    sport: str
    report_key: str  # the self-report's activity_key (``man_…``)
    recording_key: str  # the recording's activity_key (the Garmin activity id)


def kept_overlaps(session: Session, *, start: dt.date, end: dt.date) -> list[KeptOverlap]:
    """Every live self-report dated ``start``..``end`` on the athlete's calendar, paired with
    each live recording of its sport it meets — the pairs the supersession rule left side by
    side (``traen.sync.supersession``).

    Re-derived from the live rows on every read, never from the recording's
    ``manual_overlap_kept`` anomaly: that code names no report, and it is re-derived only when
    THAT recording is transformed, so a tick kept beside the morning commute and later
    superseded by the ride itself leaves the commute flagged (WP8's review). A pair is the
    rule's own candidate: a self-report not superseded, not confirmed a separate session
    (``confirmed_distinct``: ``log_activity(allow_duplicate=true)``), of the recording's sport,
    meeting it as :func:`traen.sync.supersession.overlaps` says. It is not judged again: the
    sync judges a pair when the recording is transformed, and a pair still standing is one it
    kept or one it never saw (a report written after the recording) — two rows in load either
    way, which is what the athlete can settle.

    Two reads: the self-reports (none, nothing more), then the recordings of their sports
    around them. ``RawActivity.raw_data`` is projected to the keys the rule reads, a swim's
    two clocks among them, never loaded."""
    zone = athlete_zone()
    since, until = utc_bounds_for_local_days(start, end, zone)
    stated_start = RawActivity.raw_data["start_time"].as_string()
    confirmed_distinct = RawActivity.raw_data["confirmed_distinct"].as_string()
    reports = [
        row for row in session.execute(
            select(
                ActivityResult.sport_type, ActivityResult.started_at, ActivityResult.duration_minutes,
                RawActivity.provider_activity_id, stated_start, confirmed_distinct,
            )
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(
                RawActivity.provider == "manual",
                RawActivity.superseded_by.is_(None),
                ActivityResult.started_at >= since,
                ActivityResult.started_at <= until,
            )
        ).all()
        if row[5] != "true"
    ]
    if not reports:
        return []
    # A timed report meets a recording by wall clock, which can cross a day's edge.
    recordings = session.execute(
        select(
            ActivityResult.sport_type, ActivityResult.started_at, ActivityResult.duration_minutes,
            RawActivity.provider_activity_id, RawActivity.raw_data["duration"],
            RawActivity.raw_data["elapsedDuration"], RawActivity.detail_data[("summaryDTO", "elapsedDuration")],
        )
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(
            RawActivity.provider == "garmin",
            ActivityResult.sport_type.in_(list({row[0] for row in reports})),
            ActivityResult.started_at >= since - dt.timedelta(days=1),
            ActivityResult.started_at <= until + dt.timedelta(days=1),
        )
    ).all()
    lasting = []
    for rec_sport, rec_started, rec_minutes, recording_key, timer, elapsed, detail_elapsed in recordings:
        if rec_sport == SportType.SWIM:  # to the later of timer and clock, as the sync judges it
            clock = recorded_swim_minutes(
                {"duration": timer, "elapsedDuration": elapsed}, {"summaryDTO": {"elapsedDuration": detail_elapsed}},
            )
            rec_minutes = max(rec_minutes, clock)
        lasting.append((rec_sport, rec_started, rec_minutes, recording_key))
    pairs = [
        KeptOverlap(
            day=athlete_day(started, zone), sport=sport.value, report_key=report_key, recording_key=recording_key,
        )
        for sport, started, minutes, report_key, stated, _ in reports
        for rec_sport, rec_started, rec_minutes, recording_key in lasting
        if rec_sport == sport and overlaps(
            timed=bool(stated), report_start=started, report_minutes=minutes,
            recording_start=rec_started, recording_minutes=rec_minutes, zone=zone,
        )
    ]
    return sorted(pairs, key=lambda p: (p.day, p.report_key, p.recording_key))


def _check_kept_overlaps(session: Session, today: dt.date) -> list[SyncFinding]:
    """Information: self-reports standing beside a watch recording of their sport, in the
    last :data:`KEPT_OVERLAP_LOOKBACK_DAYS` days — both count in load, so ask which they were.

    WP8's supersession rule retires a self-report only when something says the recording IS
    that session; otherwise it keeps both, and the recording's ``manual_overlap_kept`` anomaly
    was the only trace, in ``activity_detail`` alone. Information, not a warning: nothing is
    missing from the mirror, which is what ``ok`` answers, and a kept pair is as often two
    real sessions — the trainer ride and the commute the rule exists to keep apart. A tick has
    no way to say "two sessions" after the fact, so a warning would hold ``ok`` false for two
    weeks over a correct mirror. It is an adherence finding (:data:`ADHERENCE_CODES`), listed
    apart from the sync's. The finding names each pair's day and both keys."""
    pairs = kept_overlaps(session, start=today - dt.timedelta(days=KEPT_OVERLAP_LOOKBACK_DAYS), end=today)
    if not pairs:
        return []
    listed = ", ".join(f"{p.day.isoformat()} {p.report_key} and {p.recording_key}" for p in pairs[:6])
    more = f" (+{len(pairs) - 6} more)" if len(pairs) > 6 else ""
    # Pairs, not reports: one report kept beside two commutes is two pairs.
    counted = "1 kept pair" if len(pairs) == 1 else f"{len(pairs)} kept pairs"
    return [
        SyncFinding(
            code="MANUAL_OVERLAP_KEPT",
            severity="info",
            detail=(
                f"{counted} (a self-report and a watch recording of its sport, both counted in load): "
                f"{listed}{more}. Ask the athlete whether each pair was one session counted twice or two "
                "sessions (a ride and a commute often are)."
            ),
            dates=sorted({p.day for p in pairs}),
        )
    ]
